"""Sensitive-information engine: classifies OCR'd text into entity types and locates them on the page."""

from __future__ import annotations

import logging
from functools import lru_cache

from app.pipeline.pii.doc_classifier import ID_DOCUMENTS
from app.pipeline.pii.masking import mask_value
from app.pipeline.pii.recognizers import LABEL_RULES, RECOGNIZERS, looks_like_name
from app.pipeline.types import BoundingBox, OCRLine, PIIMatch, Quad

log = logging.getLogger(__name__)

MIN_SCORE = 0.5
BLOCK_TERMINATORS = (
    "aadhaar",
    "authority",
    "government",
    "income tax",
    "signature",
    "vid:",
    "mobile",
    "phone",
    "dob",
    "date of birth",
    "gender",
    "email",
    "issue date",
    "valid",
    "www.",
    "help@",
    "1947",
)

ENTITY_TYPES = sorted(
    {r.entity for r in RECOGNIZERS} | {e for e, _, _ in LABEL_RULES} | {"PERSON_NAME", "FACE", "QR_CODE"}
)


@lru_cache(maxsize=1)
def _presidio():  # noqa: ANN202
    """Optional Microsoft Presidio analyzer (adds NER-based PERSON/LOCATION). None when not installed."""
    try:
        from presidio_analyzer import AnalyzerEngine

        return AnalyzerEngine(supported_languages=["en"])
    except Exception as exc:  # noqa: BLE001
        log.info("Presidio not available (%s); using built-in recognizers only", type(exc).__name__)
        return None


def _lerp(a: list[float], b: list[float], t: float) -> list[float]:
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]


def _sub_quad(q: Quad, t0: float, t1: float) -> Quad:
    """Horizontal slice [t0, t1] (0..1) of a quadrilateral tl,tr,br,bl."""
    return [_lerp(q[0], q[1], t0), _lerp(q[0], q[1], t1), _lerp(q[3], q[2], t1), _lerp(q[3], q[2], t0)]


def _pad_quad(q: Quad, px: float) -> Quad:
    """Grow a quad horizontally by `px` pixels on each side (along its own baseline direction)."""
    import math

    dx, dy = q[1][0] - q[0][0], q[1][1] - q[0][1]
    norm = math.hypot(dx, dy) or 1.0
    ux, uy = dx / norm * px, dy / norm * px
    return [
        [q[0][0] - ux, q[0][1] - uy],
        [q[1][0] + ux, q[1][1] + uy],
        [q[2][0] + ux, q[2][1] + uy],
        [q[3][0] - ux, q[3][1] - uy],
    ]


def span_quad(line: OCRLine, start: int, end: int) -> Quad:
    """Image-space polygon covering characters [start, end) of an OCR line.

    Uses the recogniser's word boxes when available (exact), otherwise expands the span to whole
    whitespace-delimited tokens and projects proportionally with generous padding — erring on the
    side of covering a little too much rather than leaving an edge character readable."""
    text = line.text
    height = max(BoundingBox.from_quad(line.quad).height, 1.0)
    if line.words:
        spans: list[tuple[int, int, Quad]] = []
        cursor = 0
        for word, wq in line.words:
            pos = text.find(word, cursor) if word else -1
            if pos < 0:
                spans = []
                break
            spans.append((pos, pos + len(word), wq))
            cursor = pos + len(word)
        hit = [(s, e, q) for s, e, q in spans if s < end and start < e]
        if hit:
            pieces = []
            for s, e, q in hit:
                n = max(e - s, 1)
                t0 = max(0.0, (start - s) / n) if start > s else 0.0
                t1 = min(1.0, (end - s) / n) if end < e else 1.0
                pieces.append(_sub_quad(q, t0, t1))
            quad = [pieces[0][0], pieces[-1][1], pieces[-1][2], pieces[0][3]]
            # vertical extent of the full line (word boxes can be tight on ascenders/descenders)
            lb = BoundingBox.from_quad(line.quad)
            quad = [
                [quad[0][0], min(quad[0][1], lb.y_min)],
                [quad[1][0], min(quad[1][1], lb.y_min)],
                [quad[2][0], max(quad[2][1], lb.y_max)],
                [quad[3][0], max(quad[3][1], lb.y_max)],
            ]
            return _pad_quad(quad, 0.12 * height)
    # fallback: snap to token boundaries, then proportional projection with ~1 char padding
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    while end < len(text) and not text[end].isspace():
        end += 1
    n = max(len(text), 1)
    pad = 1.0 / n
    return _sub_quad(line.quad, max(0.0, start / n - pad), min(1.0, end / n + pad))


def _below(lines: list[OCRLine], i: int, max_lines: int) -> list[int]:
    """Indices of lines directly below line i (same column, small vertical gap)."""
    cur = lines[i].bbox
    out: list[int] = []
    ref = cur
    candidates = sorted(
        (j for j in range(len(lines)) if j != i and lines[j].bbox.center[1] > cur.center[1]),
        key=lambda j: lines[j].bbox.y_min,
    )
    for j in candidates:
        b = lines[j].bbox
        h = max(ref.height, b.height, 1)
        gap = b.y_min - ref.y_max
        overlap_x = min(b.x_max, cur.x_max + cur.width) - max(b.x_min, cur.x_min - 0.5 * cur.width)
        if gap > (1.2 if out else 2.2) * h:
            break
        if overlap_x <= 0:
            continue
        # a change of font size or a header/label means the field value has ended
        if not 0.6 <= b.height / max(cur.height, 1) <= 1.6:
            break
        low = lines[j].text.lower()
        if any(k in low for k in BLOCK_TERMINATORS):
            break
        if any(rule.match(lines[j].text) for _, rule, _ in LABEL_RULES):
            break
        out.append(j)
        ref = b
        if len(out) >= max_lines:
            break
    return out


def _window(lines: list[OCRLine], i: int) -> str:
    lo, hi = max(0, i - 2), min(len(lines), i + 2)
    return " ".join(ln.text for ln in lines[lo:hi]).lower()


class PIIEngine:
    def __init__(self, use_presidio: bool = True) -> None:
        self.use_presidio = use_presidio

    def analyze(self, lines: list[OCRLine], doc_type: str = "GENERAL") -> list[PIIMatch]:
        found: list[PIIMatch] = []
        for i in range(len(lines)):
            found.extend(self._patterns(lines, i, doc_type))
            found.extend(self._labels(lines, i))
        found.extend(self._id_card_heuristics(lines, doc_type))
        if self.use_presidio:
            found.extend(self._presidio_matches(lines))
        resolved = self._resolve(found)
        for m in resolved:
            if m.line_index is not None:
                m.quad = span_quad(lines[m.line_index], m.start, m.end)
            m.masked_value = mask_value(m.entity_type, m.value)
        return resolved

    # -- regex recognizers ----------------------------------------------------------------------
    def _patterns(self, lines: list[OCRLine], i: int, doc_type: str) -> list[PIIMatch]:
        text = lines[i].text
        ctx = _window(lines, i)
        out: list[PIIMatch] = []
        for rec in RECOGNIZERS:
            for m in rec.pattern.finditer(text):
                value = m.group(rec.group)
                has_ctx = any(c in ctx for c in rec.context)
                doc_match = doc_type in rec.doc_types
                validated = False
                if rec.validator is not None:
                    validated = bool(rec.validator(value))
                    if validated:
                        score = rec.validated_score
                    elif (has_ctx or doc_match) and rec.base_score > 0:
                        score = rec.base_score
                    else:
                        continue
                else:
                    if rec.require_context and not (has_ctx or doc_match):
                        continue
                    score = rec.base_score + (rec.context_boost if (has_ctx or doc_match) else 0.0)
                if score < MIN_SCORE:
                    continue
                out.append(
                    PIIMatch(
                        rec.entity,
                        value,
                        m.start(rec.group),
                        m.end(rec.group),
                        min(score, 0.99),
                        "pattern" + ("+checksum" if validated else ""),
                        validated,
                        line_index=i,
                    )
                )
        return out

    # -- label -> value rules (names, addresses, ...) ------------------------------------------
    def _labels(self, lines: list[OCRLine], i: int) -> list[PIIMatch]:
        text = lines[i].text
        out: list[PIIMatch] = []
        for entity, rule, span_lines in LABEL_RULES:
            m = rule.match(text)
            if not m:
                continue
            value = m.group(1).strip(" :-.")
            if value:
                if entity in ("PERSON_NAME", "FATHER_NAME") and not looks_like_name(value):
                    continue
                start = text.rfind(value)
                out.append(PIIMatch(entity, value, start, start + len(value), 0.85, "label-inline", line_index=i))
                if entity == "ADDRESS":  # addresses continue on the following lines
                    for j in _below(lines, i, span_lines - 1):
                        t = lines[j].text
                        out.append(PIIMatch(entity, t, 0, len(t), 0.8, "label-block", line_index=j))
            else:
                for j in _below(lines, i, span_lines):
                    t = lines[j].text
                    if entity in ("PERSON_NAME", "FATHER_NAME") and not looks_like_name(t):
                        break
                    out.append(PIIMatch(entity, t, 0, len(t), 0.85, "label-below", line_index=j))
            break  # one label rule per line
        return out

    # -- layout heuristics for unlabeled ID-card fields ----------------------------------------
    def _id_card_heuristics(self, lines: list[OCRLine], doc_type: str) -> list[PIIMatch]:
        if doc_type not in ID_DOCUMENTS:
            return []
        out: list[PIIMatch] = []
        anchors = [
            i
            for i, ln in enumerate(lines)
            if any(k in ln.text.lower() for k in ("dob", "date of birth", "year of birth", "जन्म"))
        ]
        for a in anchors:  # Aadhaar/Voter: holder name sits just above the DOB line
            above = sorted(
                (j for j in range(len(lines)) if lines[j].bbox.center[1] < lines[a].bbox.y_min),
                key=lambda j: -lines[j].bbox.y_max,
            )[:2]
            for j in above:
                if (
                    looks_like_name(lines[j].text)
                    and lines[a].bbox.y_min - lines[j].bbox.y_max < 3 * lines[a].bbox.height
                ):
                    t = lines[j].text
                    out.append(PIIMatch("PERSON_NAME", t, 0, len(t), 0.7, "layout-heuristic", line_index=j))
        if doc_type == "PAN":  # legacy PAN layout: name, father's name follow the header
            hdr = [i for i, ln in enumerate(lines) if "income tax" in ln.text.lower() or "govt" in ln.text.lower()]
            if hdr:
                names = [
                    j
                    for j in range(len(lines))
                    if lines[j].bbox.y_min > lines[hdr[-1]].bbox.y_max and looks_like_name(lines[j].text)
                ]
                names.sort(key=lambda j: lines[j].bbox.y_min)
                for k, j in enumerate(names[:2]):
                    t = lines[j].text
                    out.append(
                        PIIMatch(
                            "PERSON_NAME" if k == 0 else "FATHER_NAME",
                            t,
                            0,
                            len(t),
                            0.65,
                            "layout-heuristic",
                            line_index=j,
                        )
                    )
        return out

    # -- optional NER ----------------------------------------------------------------------------
    def _presidio_matches(self, lines: list[OCRLine]) -> list[PIIMatch]:
        analyzer = _presidio()
        if analyzer is None:
            return []
        mapping = {
            "PERSON": "PERSON_NAME",
            "EMAIL_ADDRESS": "EMAIL",
            "CREDIT_CARD": "CREDIT_CARD",
            "IP_ADDRESS": "IP_ADDRESS",
            "LOCATION": "ADDRESS",
            "PHONE_NUMBER": "PHONE",
        }
        out: list[PIIMatch] = []
        for i, ln in enumerate(lines):
            try:
                results = analyzer.analyze(text=ln.text, language="en", entities=list(mapping))
            except Exception as exc:  # noqa: BLE001 - optional NER must never break redaction
                log.debug("Presidio failed on a line: %s", exc)
                continue
            for r in results:
                if r.score < 0.85 or r.entity_type not in mapping:
                    continue
                out.append(
                    PIIMatch(
                        mapping[r.entity_type],
                        ln.text[r.start : r.end],
                        r.start,
                        r.end,
                        float(r.score),
                        "presidio",
                        line_index=i,
                    )
                )
        return out

    @staticmethod
    def _resolve(matches: list[PIIMatch]) -> list[PIIMatch]:
        """Keep the strongest non-overlapping match per character span of each line."""
        kept: list[PIIMatch] = []
        for m in sorted(matches, key=lambda m: (-m.confidence, -(m.end - m.start))):
            if any(k.line_index == m.line_index and m.start < k.end and k.start < m.end for k in kept):
                continue
            kept.append(m)
        return sorted(kept, key=lambda m: (m.line_index if m.line_index is not None else -1, m.start))
