"""Document ingestion (spec §9.2 steps 1-2) and page rendering (step 6).

Upload = multi-stage validation (magic bytes, size <= 50 MB, page count <= 100, decodability), then the
original goes to S3 and the record to PostgreSQL. Rendering pages to images is done later by the worker
(`ensure_pages`), inside the unprivileged container that has no network egress (spec §6.1c, §11)."""

from __future__ import annotations

import hashlib
import logging
import re

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import PayloadTooLarge, ValidationFailed
from app.database.base import Document, Page, User, new_id
from app.pipeline.render import count_pages, encode_png, render_pages, sniff_media_type, verify_image
from app.storage import keys
from app.storage.base import get_storage

log = logging.getLogger(__name__)


def safe_filename(name: str | None) -> str:
    name = (name or "upload").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^\w.\- ()]", "_", name).strip() or "upload"
    return name[:200]


def _owner_id(db: Session, uploaded_by: str | None) -> str:
    """`documents.uploaded_by` is NOT NULL (spec §7.2). With auth disabled (local dev) uploads are attributed to
    the bootstrap administrator."""
    if uploaded_by:
        return uploaded_by
    admin = db.query(User).filter(User.role == "ADMIN").order_by(User.created_at).first()
    if admin is None:
        import secrets

        from app.core.security import hash_password

        admin = User(email="system@dla.local", password_hash=hash_password(secrets.token_urlsafe(32)), role="ADMIN")
        db.add(admin)
        db.flush()
    return admin.id


def ingest_document(db: Session, *, data: bytes, filename: str | None, uploaded_by: str | None) -> Document:
    s = get_settings()
    if not data:
        raise ValidationFailed("Empty file", code="EMPTY_FILE", status_code=400)
    if len(data) > s.max_upload_bytes:
        raise PayloadTooLarge(f"File exceeds {s.max_upload_mb} MB limit")
    sniff = sniff_media_type(data)
    if sniff is None:
        raise ValidationFailed(
            "Unsupported or spoofed file type. Accepted: PDF, PNG, JPEG, TIFF, BMP, WEBP "
            "(validated by magic bytes, not extension)."
        )
    try:
        n_pages = count_pages(data, sniff.media_type)
        if sniff.media_type != "application/pdf":
            verify_image(data)
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed(
            f"Corrupted or unreadable document: {exc}", code="CORRUPT_FILE", status_code=422
        ) from exc
    if n_pages < 1:
        raise ValidationFailed("Document has no pages", code="CORRUPT_FILE", status_code=422)
    if n_pages > s.max_pages:
        raise PayloadTooLarge(f"Document has {n_pages} pages; the limit is {s.max_pages}")

    storage = get_storage()
    doc_id = new_id()
    original_key = keys.original_key(doc_id, sniff.extension)
    storage.put(original_key, data, sniff.media_type)
    doc = Document(
        id=doc_id,
        uploaded_by=_owner_id(db, uploaded_by),
        original_filename=safe_filename(filename),
        media_type=sniff.media_type,
        file_size_bytes=len(data),
        sha256_hash=hashlib.sha256(data).hexdigest(),
        storage_bucket=storage.bucket,
        storage_key=original_key,
        page_count=n_pages,
        status="UPLOADED",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    log.info("Ingested document %s (%s, %d pages)", doc_id, sniff.media_type, n_pages)
    return doc


def ensure_pages(db: Session, doc: Document) -> list[Page]:
    """Worker step (spec §9.2.6): fetch the original from S3 and render it to page images (Poppler for PDFs,
    OpenCV/Pillow for images), store each page PNG and register `pages` rows. Idempotent."""
    if doc.pages:
        return list(doc.pages)
    s = get_settings()
    storage = get_storage()
    images = render_pages(
        storage.get(doc.storage_key),
        doc.media_type,
        dpi=s.pdf_render_dpi,
        max_side=s.max_image_side,
        max_pages=s.max_pages,
    )
    for i, img in enumerate(images, start=1):
        key = keys.page_key(doc.id, i)
        storage.put(key, encode_png(img), "image/png")
        h, w = img.shape[:2]
        db.add(
            Page(
                document_id=doc.id,
                page_number=i,
                width_pixels=w,
                height_pixels=h,
                storage_bucket=storage.bucket,
                storage_key=key,
            )
        )
    doc.page_count = len(images)
    db.commit()
    db.refresh(doc)
    log.info("Rendered %d page(s) of %s", len(images), doc.id)
    return list(doc.pages)


def delete_document(db: Session, doc: Document) -> None:
    get_storage().delete_prefix(keys.document_prefix(doc.id))
    get_storage().delete_prefix(keys.mask_prefix(doc.id))
    db.delete(doc)
    db.commit()
