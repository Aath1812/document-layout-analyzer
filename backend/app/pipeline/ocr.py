"""Region-anchored OCR using RapidOCR (PaddleOCR PP-OCR detection+recognition models on ONNX Runtime).

Strategy (spec §1.5 / BR-010):
  1. every detected layout region is cropped (with padding) and OCR'd on its own, so text is
     anchored to its layout node;
  2. the page is then OCR'd once more with all regions blanked out, so text the layout model
     missed (common on ID cards, which are not PubLayNet-like) is still captured as "unassigned" —
     nothing sensitive escapes redaction just because layout detection missed it.
"""

from __future__ import annotations

import logging
import threading

import cv2
import numpy as np

from app.pipeline.types import BoundingBox, LayoutRegion, OCRLine

log = logging.getLogger(__name__)


class OCRUnavailable(RuntimeError):
    pass


class RapidOCREngine:
    name = "rapidocr-ppocr"

    def __init__(self) -> None:
        self._lock = threading.Lock()  # onnxruntime sessions are not guaranteed re-entrant across threads
        self.version = "unknown"
        try:
            from rapidocr import RapidOCR  # rapidocr >= 2.x

            self._engine = (
                RapidOCR(params={"Global.log_level": "warning"}) if self._accepts_params(RapidOCR) else RapidOCR()
            )
            self._api = 3
            try:
                from importlib.metadata import version

                self.version = f"rapidocr-{version('rapidocr')}"
            except Exception:  # noqa: BLE001 - version string is informational only
                log.debug("rapidocr version lookup failed")
        except ImportError:
            try:
                from rapidocr_onnxruntime import RapidOCR  # legacy 1.x package

                self._engine = RapidOCR()
                self._api = 1
                self.version = "rapidocr_onnxruntime-1.x"
            except ImportError as exc:
                raise OCRUnavailable("Install `rapidocr` + `onnxruntime` to enable OCR") from exc

    @staticmethod
    def _accepts_params(cls) -> bool:  # noqa: ANN001
        import inspect

        try:
            return "params" in inspect.signature(cls.__init__).parameters
        except (TypeError, ValueError):
            return False

    def read(self, image: np.ndarray) -> list[tuple[list[list[float]], str, float, list]]:
        """OCR a BGR image -> [(quad, text, score, words)] in the image's own pixel coordinates.
        `words` = [(word, quad)] from the recogniser's CTC alignment — used for precise redaction boxes."""
        if image.size == 0 or min(image.shape[:2]) < 8:
            return []
        out: list[tuple[list[list[float]], str, float, list]] = []
        if self._api == 3:
            with self._lock:
                try:
                    result = self._engine(image, return_word_box=True)
                except TypeError:
                    result = self._engine(image)
            boxes = getattr(result, "boxes", None)
            txts = getattr(result, "txts", None)
            scores = getattr(result, "scores", None)
            if boxes is None or txts is None:
                return []
            word_results = getattr(result, "word_results", None) or [()] * len(txts)
            for b, t, s, wr in zip(boxes, txts, scores, word_results):
                words = []
                for w in wr or ():
                    try:
                        words.append(
                            (str(w[0]), [[float(x), float(y)] for x, y in np.asarray(w[2]).reshape(-1, 2)[:4]])
                        )
                    except (IndexError, TypeError, ValueError):
                        continue
                out.append(
                    ([[float(x), float(y)] for x, y in np.asarray(b).reshape(-1, 2)[:4]], str(t), float(s), words)
                )
        else:
            with self._lock:
                result = self._engine(image)
            res = result[0] if isinstance(result, tuple) else result
            for b, t, s in res or []:
                out.append(([[float(x), float(y)] for x, y in b[:4]], str(t), float(s), []))
        return out


_engine: RapidOCREngine | None = None
_engine_lock = threading.Lock()


def get_ocr() -> RapidOCREngine:
    global _engine
    with _engine_lock:
        if _engine is None:
            _engine = RapidOCREngine()
        return _engine


def _crop(image: np.ndarray, box: BoundingBox, pad: int = 6) -> tuple[np.ndarray, int, int, float]:
    h, w = image.shape[:2]
    x0, y0 = max(0, int(box.x_min) - pad), max(0, int(box.y_min) - pad)
    x1, y1 = min(w, int(np.ceil(box.x_max)) + pad), min(h, int(np.ceil(box.y_max)) + pad)
    crop = image[y0:y1, x0:x1]
    scale = 1.0
    # tiny crops (single-line titles at low DPI) recognise far better when upscaled
    if crop.size and crop.shape[0] < 48:
        scale = 48.0 / crop.shape[0]
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return crop, x0, y0, scale


def _sort_lines(lines: list[OCRLine]) -> list[OCRLine]:
    """Top-to-bottom, then left-to-right, treating lines whose vertical centres are close as one row."""
    if not lines:
        return lines
    lines = sorted(lines, key=lambda ln: ln.bbox.center[1])
    rows: list[list[OCRLine]] = []
    for ln in lines:
        if rows:
            ref = rows[-1][0].bbox
            if abs(ln.bbox.center[1] - ref.center[1]) < 0.5 * max(ref.height, 1):
                rows[-1].append(ln)
                continue
        rows.append([ln])
    return [ln for row in rows for ln in sorted(row, key=lambda x: x.bbox.x_min)]


def _to_line(quad, text, score, words, scale=1.0, ox=0.0, oy=0.0, region_index=None) -> OCRLine:  # noqa: ANN001
    tf = lambda q: [[x / scale + ox, y / scale + oy] for x, y in q]  # noqa: E731
    return OCRLine(
        text=text.strip(),
        confidence=score,
        quad=tf(quad),
        region_index=region_index,
        words=[(w, tf(wq)) for w, wq in words],
    )


def _best_region(line: OCRLine, regions: list[LayoutRegion]) -> int | None:
    best, best_cov = None, 0.5
    for i, r in enumerate(regions):
        cov = line.bbox.intersection_over_self(r.bbox)
        if cov > best_cov or (best is not None and cov == best_cov and r.bbox.area < regions[best].bbox.area):
            best, best_cov = i, cov
    return best


def merge_row_fragments(lines: list[OCRLine], max_gap_ratio: float = 1.5) -> list[OCRLine]:
    """Re-assemble text lines that the recogniser returned as separate fragments.

    On tight region crops the detector often splits a spaced number group ("5283 4719 0367") into one box per
    group. Sensitive-data rules (Aadhaar Verhoeff, card Luhn, ...) need the whole line, so fragments on the same
    visual row whose horizontal gap is below `max_gap_ratio` x line height (word spacing, not a table-column
    gap) are joined, keeping every fragment's word boxes for precise redaction."""
    if len(lines) < 2:
        return lines
    merged: list[OCRLine] = []
    for ln in sorted(lines, key=lambda x: (x.region_index if x.region_index is not None else -1, x.bbox.x_min)):
        target = None
        for m in merged:
            if m.region_index != ln.region_index:
                continue
            a, b = m.bbox, ln.bbox
            h = max(1.0, min(a.height, b.height))
            same_row = abs(a.center[1] - b.center[1]) < 0.5 * h and 0.5 < (a.height / max(1.0, b.height)) < 2.0
            gap = b.x_min - a.x_max
            if same_row and -0.3 * h <= gap <= max_gap_ratio * h:
                target = m
                break
        if target is None:
            merged.append(ln)
            continue
        tb, lb = target.bbox, ln.bbox
        target.words = (target.words or [(target.text, target.quad)]) + (ln.words or [(ln.text, ln.quad)])
        target.text = f"{target.text} {ln.text}"
        target.confidence = min(target.confidence, ln.confidence)
        x0, y0 = min(tb.x_min, lb.x_min), min(tb.y_min, lb.y_min)
        x1, y1 = max(tb.x_max, lb.x_max), max(tb.y_max, lb.y_max)
        target.quad = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return merged


def _region_crop_ocr(
    ocr: RapidOCREngine, image: np.ndarray, idx: int, region: LayoutRegion, min_conf: float
) -> list[OCRLine]:
    crop, ox, oy, scale = _crop(image, region.bbox)
    lines = [_to_line(q, t, s, w, scale, ox, oy, idx) for q, t, s, w in ocr.read(crop) if s >= min_conf and t.strip()]
    return lines if region.class_name == "table" else merge_row_fragments(lines)  # tables keep cell fragments


def run_ocr(image: np.ndarray, regions: list[LayoutRegion], min_conf: float = 0.5, mode: str = "page") -> list[OCRLine]:
    """mode="page"  : one full-page OCR pass, every line anchored to the layout region that contains it, plus
                  a crop-level pass for regions that received no text (small/low-contrast text).
                  Lines are never cut by imperfect region boundaries, which keeps redaction boxes exact.
    mode="region": strictly per-region crops, then a residual pass outside all regions."""
    ocr = get_ocr()
    lines: list[OCRLine] = []

    if mode == "region":
        for idx, region in enumerate(regions):
            lines.extend(_sort_lines(_region_crop_ocr(ocr, image, idx, region, min_conf)))
        residual = image.copy()
        for region in regions:
            b = region.bbox
            cv2.rectangle(
                residual,
                (int(b.x_min), int(b.y_min)),
                (int(np.ceil(b.x_max)), int(np.ceil(b.y_max))),
                (255, 255, 255),
                thickness=-1,
            )
        for q, t, s, w in ocr.read(residual):
            if s >= min_conf and t.strip():
                ln = _to_line(q, t, s, w)
                if not any(ln.bbox.intersection_over_self(r.bbox) > 0.5 for r in regions):
                    lines.append(ln)
    else:
        page_lines = [_to_line(q, t, s, w) for q, t, s, w in ocr.read(image) if s >= min_conf and t.strip()]
        for ln in page_lines:
            ln.region_index = _best_region(ln, regions)
        lines.extend(page_lines)
        covered = {ln.region_index for ln in page_lines}
        for idx, region in enumerate(regions):
            if idx in covered or region.class_name == "figure" or region.bbox.area < 400:
                continue
            for ln in _region_crop_ocr(ocr, image, idx, region, min_conf):
                if not any(ln.bbox.intersection_over_self(o.bbox) > 0.5 for o in lines):
                    lines.append(ln)

    # order: regions in reading order, then unassigned text
    ordered: list[OCRLine] = []
    for idx, region in enumerate(regions):
        rl = _sort_lines([ln for ln in lines if ln.region_index == idx])
        if rl:
            region.text = "\n".join(ln.text for ln in rl)
            region.text_confidence = float(np.mean([ln.confidence for ln in rl]))
        ordered.extend(rl)
    ordered.extend(_sort_lines([ln for ln in lines if ln.region_index is None]))
    for i, ln in enumerate(ordered):
        ln.line_index = i
    return ordered
