from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import ConflictError, NotFoundError, PayloadTooLarge
from app.core.security import Principal, require
from app.database.base import Document, InferenceRun, Job
from app.database.session import get_db
from app.pipeline.layout import engine_status
from app.schemas.api import (
    AnalyzeRequest,
    DocumentDetail,
    DocumentList,
    DocumentOut,
    JobAccepted,
    JobOut,
    OcrRequest,
    PageOut,
    RunOut,
)
from app.services import queue
from app.services.documents import delete_document, ingest_document
from app.storage.base import get_storage

router = APIRouter(prefix="/documents", tags=["documents"])


def get_document_or_404(db: Session, document_id: str) -> Document:
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFoundError("Document not found")
    return doc


def run_out(run: InferenceRun | None) -> RunOut | None:
    if run is None:
        return None
    out = RunOut.model_validate(run)
    out.has_redacted_pdf = bool(run.redacted_pdf_key)
    return out


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    p: Principal = Depends(require("OPERATOR")),
    db: Session = Depends(get_db),
) -> DocumentOut:
    limit = get_settings().max_upload_bytes
    chunks, size = [], 0
    while chunk := await file.read(1 << 20):  # stream, abort early on oversize payloads
        size += len(chunk)
        if size > limit:
            raise PayloadTooLarge(f"File exceeds {get_settings().max_upload_mb} MB limit")
        chunks.append(chunk)
    doc = ingest_document(db, data=b"".join(chunks), filename=file.filename, uploaded_by=p.user_id)
    return DocumentOut.model_validate(doc)


@router.get("", response_model=DocumentList)
def list_documents(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100, alias="pageSize"),
    status_filter: str | None = Query(None, alias="status"),
    q: str | None = Query(None, max_length=200),
    _: Principal = Depends(require("VIEWER")),
    db: Session = Depends(get_db),
) -> DocumentList:
    stmt = select(Document)
    if status_filter:
        stmt = stmt.where(Document.status == status_filter.upper())
    if q:
        stmt = stmt.where(Document.original_filename.ilike(f"%{q}%"))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(Document.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
    return DocumentList(
        items=[DocumentOut.model_validate(d) for d in rows.scalars()], total=total, page=page, page_size=page_size
    )


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(
    document_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)
) -> DocumentDetail:
    doc = get_document_or_404(db, document_id)
    run = db.get(InferenceRun, doc.latest_run_id) if doc.latest_run_id else None
    job = db.execute(select(Job).where(Job.document_id == doc.id).order_by(Job.queued_at.desc()).limit(1)).scalar()
    base = DocumentOut.model_validate(doc).model_dump()
    return DocumentDetail(
        **base,
        pages=[PageOut.model_validate(pg) for pg in doc.pages],
        latest_run=run_out(run),
        latest_job=JobOut.model_validate(job) if job else None,
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_document(
    document_id: str, _: Principal = Depends(require("OPERATOR")), db: Session = Depends(get_db)
) -> Response:
    doc = get_document_or_404(db, document_id)
    if doc.status in BUSY_STATUSES:
        raise ConflictError("Document is being processed; try again when the job finishes")
    delete_document(db, doc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


BUSY_STATUSES = ("QUEUED", "PROCESSING", "RETRY", "OCR_PENDING")


def _accepted(job: Job, doc: Document) -> JSONResponse:
    payload = JobAccepted(job_id=job.id, status=job.status, document_id=doc.id, poll_url=f"/api/v1/jobs/{job.id}")
    return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=payload.model_dump(by_alias=True))


def _dispatch(document_id: str, body: AnalyzeRequest, db: Session, *, chain_ocr: bool) -> JSONResponse:
    doc = get_document_or_404(db, document_id)
    if doc.status in BUSY_STATUSES:
        raise ConflictError("A job is already pending for this document")
    status_by_engine = {e["engine"]: e for e in engine_status()}
    eng = status_by_engine.get(body.engine)
    if eng and not eng["available"]:
        from app.core.exceptions import ModelUnavailable

        missing = ", ".join(eng["missingWeights"]) or eng.get("error") or "unknown error"
        raise ModelUnavailable(
            f"Engine '{body.engine}' is not available (missing: {missing}). " "See models/README.md to install weights."
        )
    options = body.model_dump(exclude={"priority"})
    chain_ocr = chain_ocr and (options.get("ocr") or options.get("redact"))
    if not chain_ocr:
        options.update(ocr=False, redact=False)
    options["chainOcr"] = bool(chain_ocr)
    job = queue.enqueue(db, doc, options, priority=body.priority, job_type="SEGMENTATION")
    return _accepted(job, doc)


@router.post("/{document_id}/analyze", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def analyze_document(
    document_id: str,
    body: AnalyzeRequest | None = None,
    _: Principal = Depends(require("OPERATOR")),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Full pipeline: a SEGMENTATION job that, on success, queues the OCR job (OCR -> sensitive data ->
    masking/redaction). Returns the segmentation job; the document's latestJob then follows the OCR job."""
    return _dispatch(document_id, body or AnalyzeRequest(), db, chain_ocr=True)


@router.post("/{document_id}/segment", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def segment_document(
    document_id: str,
    body: AnalyzeRequest | None = None,
    _: Principal = Depends(require("OPERATOR")),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Spec 8.1: layout segmentation only (boxes + masks). Follow with POST /ocr for text."""
    return _dispatch(document_id, body or AnalyzeRequest(ocr=False, redact=False), db, chain_ocr=False)


@router.post("/{document_id}/ocr", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def ocr_document(
    document_id: str,
    body: OcrRequest | None = None,
    _: Principal = Depends(require("OPERATOR")),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Spec 8.1: region-bound OCR (+ sensitive-data detection/redaction) over a completed segmentation run.
    The document moves COMPLETED -> OCR_PENDING -> OCR_COMPLETED (spec 3.4)."""
    body = body or OcrRequest()
    doc = get_document_or_404(db, document_id)
    if doc.status in BUSY_STATUSES:
        raise ConflictError("A job is already pending for this document")
    run_id = body.run_id or doc.latest_run_id
    run = db.get(InferenceRun, run_id) if run_id else None
    if run is None or run.document_id != doc.id:
        raise ConflictError("No segmentation run for this document yet - POST /segment first")
    options = body.model_dump(exclude={"priority", "run_id"})
    job = queue.enqueue(db, doc, options, priority=body.priority, job_type="OCR", run_id=run.id)
    return _accepted(job, doc)


@router.get("/{document_id}/original")
def download_original(
    document_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)
) -> Response:
    doc = get_document_or_404(db, document_id)
    data = get_storage().get(doc.storage_key)
    return Response(
        data,
        media_type=doc.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{doc.original_filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{document_id}/redacted.pdf")
def download_redacted_pdf(
    document_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)
) -> Response:
    doc = get_document_or_404(db, document_id)
    run = db.get(InferenceRun, doc.latest_run_id) if doc.latest_run_id else None
    if run is None or not run.redacted_pdf_key:
        raise NotFoundError("No redacted output yet — run an analysis with redaction enabled")
    stem = doc.original_filename.rsplit(".", 1)[0]
    return Response(
        get_storage().get(run.redacted_pdf_key),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{stem}.redacted.pdf"',
            "Cache-Control": "private, no-store",
        },
    )
