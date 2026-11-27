"""Job execution for the spec's two job types (§7.2 jobs.job_type).

SEGMENTATION  original document (S3) -> page rendering (Poppler/OpenCV, in the no-egress worker)
              -> layout engine -> regions (bbox, polygon, binary mask PNG in S3) -> PostgreSQL
OCR           regions of an existing run -> region-bound OCR -> ocr_results + text lines
              -> document type -> sensitive entities -> masked text / redacted pages / PDF
POST /analyze is SEGMENTATION followed automatically by OCR (queue.complete chains the second job).

Pages are re-read from object storage per stage rather than held in memory, so a 100-page PDF does not
keep 100 decoded images alive.
"""

from __future__ import annotations

import logging
import time

import cv2
import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import document_id_var, job_id_var
from app.core.metrics import CLASS_DRIFT, INFERENCE_SECONDS, PAGES_PROCESSED, PII_FOUND
from app.database.base import Document, InferenceRun, Job, OCRResult, Page, PIIEntity, Region, TextLine
from app.pipeline.layout import resolve_device
from app.pipeline.orchestrator import DocumentPipeline, PipelineOptions
from app.pipeline.pii import classify_document, value_hash
from app.pipeline.render import decode_image, encode_png, images_to_pdf
from app.pipeline.types import LAYOUT_CLASSES, BoundingBox, LayoutRegion, PageResult
from app.services import queue
from app.services.documents import ensure_pages
from app.services.models import baseline_distribution, ensure_model_id
from app.storage import keys
from app.storage.base import get_storage

log = logging.getLogger(__name__)


class JobInputError(AppError):
    """The job cannot succeed no matter how often it is retried (e.g. OCR requested before segmentation)."""

    status_code = 409
    code = "JOB_INPUT_INVALID"


def run_job(db: Session, job: Job) -> InferenceRun:
    job_id_var.set(job.id)
    document_id_var.set(job.document_id)
    if job.job_type == "OCR":
        return run_ocr_job(db, job)
    return run_segmentation(db, job)


# kept for callers/tests written against the original single-stage API
run_analysis = run_job


# --------------------------------------------------------------------------------------------- stage 1
def region_mask_png(region: LayoutRegion) -> bytes:
    """Binary mask (0/255) of the region, cropped to its bounding box (placement = bbox.xMin/yMin)."""
    b = region.bbox
    x0, y0 = int(np.floor(b.x_min)), int(np.floor(b.y_min))
    w, h = max(1, int(np.ceil(b.x_max)) - x0), max(1, int(np.ceil(b.y_max)) - y0)
    mask = np.zeros((h, w), dtype=np.uint8)
    if region.polygon and len(region.polygon) >= 3:
        pts = np.round(np.asarray(region.polygon, dtype=float) - [x0, y0]).astype(np.int32).reshape(-1, 1, 2)
        cv2.fillPoly(mask, [pts], 255)
    else:
        mask[:] = 255
    ok, buf = cv2.imencode(".png", mask, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return buf.tobytes()


def run_segmentation(db: Session, job: Job, *, with_ocr: bool = False) -> InferenceRun:
    s = get_settings()
    storage = get_storage()
    doc: Document = job.document
    opts = PipelineOptions.from_dict(job.options)
    if not with_ocr:
        opts.ocr, opts.redact = False, False
    t_start = time.perf_counter()
    device = resolve_device()

    queue.heartbeat(db, job, 0.01, "rendering pages")
    ensure_pages(db, doc)
    queue.heartbeat(db, job, 0.02, "loading model")
    pipeline = DocumentPipeline(opts, min_ocr_conf=s.ocr_min_confidence, use_presidio=s.presidio_enabled)
    version = pipeline.layout.version
    pages = list(doc.pages)
    n = max(len(pages), 1)
    span = 0.45 if with_ocr else 0.9

    run = InferenceRun(
        document_id=doc.id,
        job_id=job.id,
        engine=opts.engine,
        model_id=ensure_model_id(db, opts.engine, version),
        model_versions={"layout": version},
        options=job.options,
        confidence_threshold=opts.confidence,
        device=device,
    )
    db.add(run)
    db.flush()

    results: list[PageResult] = []
    rows: list[list[Region]] = []
    by_class: dict[str, int] = {}
    layout_ms = 0
    for i, page in enumerate(pages):
        queue.heartbeat(db, job, 0.05 + span * i / n, f"segmentation page {page.page_number}/{n}")
        img = decode_image(storage.get(page.storage_key))
        t0 = time.perf_counter()
        res = pipeline.segment(img, page.page_number)
        INFERENCE_SECONDS.labels(model_version=version, device=device).observe(time.perf_counter() - t0)
        layout_ms += res.timings_ms.get("layout", 0)
        page_rows = []
        for ri, r in enumerate(res.regions):
            mkey = keys.mask_key(doc.id, run.id, page.page_number, ri + 1)
            storage.put(mkey, region_mask_png(r), "image/png")
            page_rows.append(
                Region(
                    inference_run_id=run.id,
                    page_id=page.id,
                    reading_order=r.reading_order,
                    class_name=r.class_name,
                    confidence=round(r.confidence, 4),
                    x_min=r.bbox.x_min,
                    y_min=r.bbox.y_min,
                    x_max=r.bbox.x_max,
                    y_max=r.bbox.y_max,
                    polygon=r.polygon,
                    mask_storage_key=mkey,
                    sources=r.sources,
                )
            )
            by_class[r.class_name] = by_class.get(r.class_name, 0) + 1
        db.add_all(page_rows)
        db.flush()
        results.append(res)
        rows.append(page_rows)
        if not with_ocr:
            PAGES_PROCESSED.labels(status="ok").inc()

    run.summary = {
        "regions": sum(by_class.values()),
        "byClass": by_class,
        "pages": len(pages),
        "lines": 0,
        "pii": 0,
        "byEntity": {},
        "timingsMs": {"layout": layout_ms},
        "drift": class_drift(db, by_class),
    }
    doc.latest_run_id = run.id
    if with_ocr and pipeline.wants_text:
        _ocr_stage(db, job, run, doc, pages, results, rows, pipeline, progress=(0.5, 0.97))
    run.inference_ms = int((time.perf_counter() - t_start) * 1000)
    db.commit()
    return run


# --------------------------------------------------------------------------------------------- stage 2
def run_ocr_job(db: Session, job: Job) -> InferenceRun:
    s = get_settings()
    doc: Document = job.document
    run = db.get(InferenceRun, job.run_id or doc.latest_run_id or "")
    if run is None or run.document_id != doc.id:
        raise JobInputError("No segmentation run to OCR — run POST /documents/{id}/segment first")
    t_start = time.perf_counter()
    opts = PipelineOptions.from_dict({**run.options, **job.options, "engine": run.engine, "ocr": True})
    pipeline = DocumentPipeline(opts, min_ocr_conf=s.ocr_min_confidence, use_presidio=s.presidio_enabled)

    pages = list(doc.pages)
    results, rows = [], []
    for page in pages:
        page_rows = (
            db.execute(
                select(Region)
                .where(Region.inference_run_id == run.id, Region.page_id == page.id)
                .order_by(Region.reading_order)
            )
            .scalars()
            .all()
        )
        regions = [
            LayoutRegion(
                class_name=r.class_name,
                confidence=r.confidence,
                bbox=BoundingBox(r.x_min, r.y_min, r.x_max, r.y_max),
                polygon=r.polygon,
                sources=r.sources,
                reading_order=r.reading_order,
            )
            for r in page_rows
        ]
        results.append(PageResult(page.page_number, page.width_pixels, page.height_pixels, regions, [], [], {}))
        rows.append(list(page_rows))
    _ocr_stage(db, job, run, doc, pages, results, rows, pipeline, progress=(0.05, 0.97))
    run.options = {**run.options, "ocrJob": job.options}
    run.inference_ms += int((time.perf_counter() - t_start) * 1000)
    doc.latest_run_id = run.id
    db.commit()
    return run


def _ocr_stage(
    db: Session,
    job: Job,
    run: InferenceRun,
    doc: Document,
    pages: list[Page],
    results: list[PageResult],
    rows: list[list[Region]],
    pipeline: DocumentPipeline,
    progress: tuple[float, float],
) -> None:
    s = get_settings()
    storage = get_storage()
    opts = pipeline.options
    lo, hi = progress
    n = max(len(pages), 1)
    from app.pipeline.ocr import get_ocr

    ocr_version = get_ocr().version
    run.model_versions = {**run.model_versions, "ocr": ocr_version}

    # an OCR re-run replaces the previous text/entities of this run
    region_ids = [r.id for page_rows in rows for r in page_rows]
    db.execute(delete(TextLine).where(TextLine.inference_run_id == run.id))
    db.execute(delete(PIIEntity).where(PIIEntity.inference_run_id == run.id))
    if region_ids:
        db.execute(delete(OCRResult).where(OCRResult.region_id.in_(region_ids)))

    for i, (page, res) in enumerate(zip(pages, results)):
        queue.heartbeat(db, job, lo + (hi - lo) * 0.6 * i / n, f"ocr page {page.page_number}/{n}")
        pipeline.ocr(decode_image(storage.get(page.storage_key)), res)

    full_text = "\n".join(ln.text for r in results for ln in r.lines)
    doc_type, doc_conf = classify_document(full_text)

    redacted_images = []
    summary = dict(run.summary or {})
    totals = {"lines": 0, "pii": 0, "byEntity": {}}
    timings = dict(summary.get("timingsMs", {}))
    for i, (page, res, page_rows) in enumerate(zip(pages, results, rows)):
        queue.heartbeat(db, job, lo + (hi - lo) * (0.6 + 0.4 * i / n), f"sensitive data page {page.page_number}/{n}")
        img = decode_image(storage.get(page.storage_key))
        out = pipeline.sensitive(img, res, doc_type)
        for k, v in res.timings_ms.items():
            if k != "layout":
                timings[k] = timings.get(k, 0) + v

        lines_with_pii = {e.line_index for e in res.entities if e.line_index is not None}
        pii_per_region: dict[int, int] = {}
        for e in res.entities:
            if e.line_index is not None and res.lines[e.line_index].region_index is not None:
                ri = res.lines[e.line_index].region_index
                pii_per_region[ri] = pii_per_region.get(ri, 0) + 1
        for ri, (r, row) in enumerate(zip(res.regions, page_rows)):
            region_lines = [ln for ln in res.lines if ln.region_index == ri]
            text = r.text
            if text and not s.store_raw_text:
                text = _redact_text(region_lines, res.entities)
            row.text, row.text_confidence, row.pii_count = text, r.text_confidence, pii_per_region.get(ri, 0)
            if text:
                db.add(
                    OCRResult(
                        region_id=row.id,
                        engine=ocr_version,
                        text_content=text,
                        confidence=round(r.text_confidence, 4) if r.text_confidence is not None else None,
                    )
                )

        for ln in res.lines:
            text = ln.text
            if ln.line_index in lines_with_pii and not s.store_raw_text:
                text = _redact_text([ln], res.entities)
            db.add(
                TextLine(
                    inference_run_id=run.id,
                    page_id=page.id,
                    region_id=page_rows[ln.region_index].id if ln.region_index is not None else None,
                    line_index=ln.line_index,
                    text=text,
                    confidence=round(ln.confidence, 4),
                    quad=ln.quad,
                    has_pii=ln.line_index in lines_with_pii,
                )
            )
        for e in res.entities:
            region_id = None
            if e.line_index is not None and res.lines[e.line_index].region_index is not None:
                region_id = page_rows[res.lines[e.line_index].region_index].id
            db.add(
                PIIEntity(
                    inference_run_id=run.id,
                    page_id=page.id,
                    region_id=region_id,
                    entity_type=e.entity_type,
                    masked_value=e.masked_value,
                    value_hash=value_hash(e.value or f"{e.entity_type}:{e.quad}", s.jwt_secret),
                    confidence=round(e.confidence, 4),
                    recognizer=e.recognizer,
                    validated=e.validated,
                    quad=e.quad,
                    redacted=opts.redact,
                )
            )
            totals["byEntity"][e.entity_type] = totals["byEntity"].get(e.entity_type, 0) + 1
            PII_FOUND.labels(entity=e.entity_type).inc()
        totals["lines"] += len(res.lines)
        totals["pii"] += len(res.entities)
        if out.redacted is not None:
            storage.put(keys.redacted_page_key(doc.id, run.id, page.page_number), encode_png(out.redacted), "image/png")
            redacted_images.append(out.redacted)
        PAGES_PROCESSED.labels(status="ok").inc()

    if redacted_images:
        queue.heartbeat(db, job, hi, "building redacted PDF")
        pdf_key = keys.redacted_pdf_key(doc.id, run.id)
        storage.put(pdf_key, images_to_pdf(redacted_images, s.pdf_render_dpi), "application/pdf")
        run.redacted_pdf_key = pdf_key
    run.summary = {**summary, **totals, "docType": doc_type, "docTypeConfidence": doc_conf, "timingsMs": timings}
    doc.doc_type, doc.doc_type_confidence = doc_type, doc_conf


# --------------------------------------------------------------------------------------------- helpers
def class_drift(db: Session, by_class: dict[str, int], baseline: dict[str, float] | None = None) -> dict | None:
    """Spec §14: D_drift = Σ_c |P_inference(c) − P_baseline(c)|  (0 = identical, 2 = disjoint)."""
    baseline = baseline or baseline_distribution(db)
    total = sum(by_class.values())
    if not baseline or not total:
        return None
    d = sum(abs(by_class.get(c, 0) / total - float(baseline.get(c, 0.0))) for c in LAYOUT_CLASSES)
    CLASS_DRIFT.set(d)
    return {"value": round(d, 4), "baseline": baseline}


def _redact_text(lines, entities) -> str:  # noqa: ANN001
    """Rebuild text for the given lines with every detected entity replaced by its masked value."""
    by_line: dict[int, list] = {}
    for e in entities:
        if e.line_index is not None:
            by_line.setdefault(e.line_index, []).append(e)
    out = []
    for ln in lines:
        text = ln.text
        for e in sorted(by_line.get(ln.line_index, []), key=lambda e: e.start, reverse=True):
            text = text[: e.start] + e.masked_value + text[e.end :]
        out.append(text)
    return "\n".join(out)


def purge_runs(db: Session, document_id: str, keep_run_id: str | None) -> None:
    q = delete(InferenceRun).where(InferenceRun.document_id == document_id)
    if keep_run_id:
        q = q.where(InferenceRun.id != keep_run_id)
    db.execute(q)
    db.commit()
