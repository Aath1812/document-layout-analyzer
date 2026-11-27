"""End-to-end page pipeline:

    page image ─► layout engine (YOLOv8-seg)                       ─► regions (+ reading order)
               ─► region-anchored OCR (+ residual pass)              ─► text lines per region
               ─► document-type classification                       ─► redaction policy
               ─► sensitive-entity recognition (checksums, labels, NER)
               ─► face / QR detection (ID documents)
               ─► visual redaction                                    ─► redacted page image
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import numpy as np

from app.pipeline.layout import get_engine
from app.pipeline.layout.base import assign_reading_order
from app.pipeline.pii import ID_DOCUMENTS, PIIEngine
from app.pipeline.redaction import detect_faces, detect_qr_codes, redact
from app.pipeline.types import PageResult

log = logging.getLogger(__name__)


@dataclass
class PipelineOptions:
    engine: str = "yolo"  # the only layout engine (Mask R-CNN is future work, docs/future-mask-rcnn.md)
    confidence: float = 0.35
    ocr: bool = True
    ocr_mode: str = "region"  # region (spec BR-010: OCR on isolated region crops) | page (full page, anchored)
    redact: bool = True
    redaction_style: str = "masked_text"
    entity_types: list[str] | None = None  # None -> all detected types
    redact_faces: bool | None = None  # None -> automatic for ID documents
    redact_qr: bool | None = None

    @classmethod
    def from_dict(cls, d: dict) -> PipelineOptions:
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in (d or {}).items() if k in known})


@dataclass
class PageOutput:
    result: PageResult
    redacted: np.ndarray | None
    timings: dict[str, int] = field(default_factory=dict)


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


class DocumentPipeline:
    def __init__(self, options: PipelineOptions, min_ocr_conf: float = 0.5, use_presidio: bool = True) -> None:
        self.options = options
        self.min_ocr_conf = min_ocr_conf
        self._use_presidio = use_presidio
        self._layout = None
        self._pii: PIIEngine | None = None

    @property
    def layout(self):  # noqa: ANN201 - loaded lazily: OCR-only jobs never touch the layout model
        if self._layout is None:
            self._layout = get_engine(self.options.engine)
        return self._layout

    @property
    def pii(self) -> PIIEngine:
        if self._pii is None:
            self._pii = PIIEngine(use_presidio=self._use_presidio)
        return self._pii

    @property
    def wants_text(self) -> bool:
        return self.options.ocr or self.options.redact  # redaction needs text

    def segment(self, image: np.ndarray, page_number: int) -> PageResult:
        """Stage 1 (SEGMENTATION): layout regions with masks, in reading order."""
        h, w = image.shape[:2]
        t0 = time.perf_counter()
        regions = self.layout.predict(image, self.options.confidence)
        regions = assign_reading_order(regions, w)
        return PageResult(page_number, w, h, regions, [], [], {"layout": _ms(t0)})

    def ocr(self, image: np.ndarray, page: PageResult) -> PageResult:
        """Stage 2 (OCR): text lines anchored to the page's regions (fills region.text)."""
        from app.pipeline.ocr import run_ocr

        t0 = time.perf_counter()
        page.lines = run_ocr(image, page.regions, self.min_ocr_conf, mode=self.options.ocr_mode)
        page.timings_ms["ocr"] = _ms(t0)
        return page

    def layout_and_ocr(self, image: np.ndarray, page_number: int) -> PageResult:
        page = self.segment(image, page_number)
        return self.ocr(image, page) if self.wants_text else page

    def sensitive(self, image: np.ndarray, page: PageResult, doc_type: str) -> PageOutput:
        t0 = time.perf_counter()
        entities = self.pii.analyze(page.lines, doc_type) if page.lines else []
        is_id = doc_type in ID_DOCUMENTS
        faces = self.options.redact_faces if self.options.redact_faces is not None else is_id
        qr = self.options.redact_qr if self.options.redact_qr is not None else is_id
        if faces:
            entities.extend(detect_faces(image))
        if qr:
            entities.extend(detect_qr_codes(image))
        if self.options.entity_types:
            allowed = set(self.options.entity_types)
            entities = [e for e in entities if e.entity_type in allowed]
        page.entities = entities
        page.timings_ms["pii"] = _ms(t0)

        redacted = None
        if self.options.redact:
            t0 = time.perf_counter()
            redacted = redact(image, entities, self.options.redaction_style)  # type: ignore[arg-type]
            page.timings_ms["redaction"] = _ms(t0)
        return PageOutput(page, redacted, page.timings_ms)
