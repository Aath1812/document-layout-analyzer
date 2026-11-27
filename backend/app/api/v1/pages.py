from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.documents import get_document_or_404, run_out
from app.core.exceptions import NotFoundError
from app.core.logging import request_id_var
from app.core.security import Principal, require
from app.database.base import Document, InferenceRun, Page, PIIEntity, Region, TextLine
from app.database.session import get_db
from app.pipeline.render import decode_image, encode_png
from app.pipeline.structure import layoutlm_tokens, page_structure
from app.schemas.api import BBoxOut, EntityOut, Envelope, MaskOut, PageRegions, RegionOut, TextLineOut
from app.storage import keys
from app.storage.base import get_storage

router = APIRouter(prefix="/documents", tags=["pages"])


def _page(db: Session, doc: Document, page_no: int) -> Page:
    page = db.execute(select(Page).where(Page.document_id == doc.id, Page.page_number == page_no)).scalar()
    if page is None:
        raise NotFoundError(f"Page {page_no} not found")
    return page


def _page_payload(db: Session, doc: Document, page: Page, min_conf: float) -> PageRegions:
    run_id = doc.latest_run_id
    regions, lines, entities = [], [], []
    if run_id:
        regions = (
            db.execute(
                select(Region)
                .where(Region.page_id == page.id, Region.inference_run_id == run_id, Region.confidence >= min_conf)
                .order_by(Region.reading_order)
            )
            .scalars()
            .all()
        )
        lines = (
            db.execute(
                select(TextLine)
                .where(TextLine.page_id == page.id, TextLine.inference_run_id == run_id)
                .order_by(TextLine.line_index)
            )
            .scalars()
            .all()
        )
        entities = (
            db.execute(select(PIIEntity).where(PIIEntity.page_id == page.id, PIIEntity.inference_run_id == run_id))
            .scalars()
            .all()
        )
    return PageRegions(
        page_number=page.page_number,
        dimensions={"width": page.width_pixels, "height": page.height_pixels},
        run_id=run_id,
        regions=[
            RegionOut(
                id=r.id,
                reading_order=r.reading_order,
                class_name=r.class_name,
                confidence=r.confidence,
                bbox=BBoxOut(x_min=r.x_min, y_min=r.y_min, x_max=r.x_max, y_max=r.y_max),
                mask=MaskOut(
                    available=bool(r.mask_storage_key),
                    storage_key=r.mask_storage_key,
                    url=f"/api/v1/documents/{doc.id}/regions/{r.id}/mask" if r.mask_storage_key else None,
                ),
                polygon=r.polygon,
                sources=r.sources,
                text=r.text,
                text_confidence=r.text_confidence,
                pii_count=r.pii_count,
            )
            for r in regions
        ],
        lines=[TextLineOut.model_validate(ln) for ln in lines],
        entities=[EntityOut.model_validate(e) for e in entities],
    )


@router.get("/{document_id}/pages/{page_no}/regions", response_model=Envelope)
def page_regions(
    document_id: str,
    page_no: int,
    min_confidence: float = Query(0.0, ge=0, le=1, alias="minConfidence"),
    _: Principal = Depends(require("VIEWER")),
    db: Session = Depends(get_db),
) -> Envelope:
    doc = get_document_or_404(db, document_id)
    return Envelope(
        data=_page_payload(db, doc, _page(db, doc, page_no), min_confidence), request_id=request_id_var.get()
    )


@router.get("/{document_id}/pages/{page_no}/image")
def page_image(
    document_id: str,
    page_no: int,
    variant: Literal["original", "redacted"] = "original",
    _: Principal = Depends(require("VIEWER")),
    db: Session = Depends(get_db),
) -> Response:
    doc = get_document_or_404(db, document_id)
    page = _page(db, doc, page_no)
    key = page.storage_key
    if variant == "redacted":
        if not doc.latest_run_id:
            raise NotFoundError("No analysis run yet")
        key = keys.redacted_page_key(doc.id, doc.latest_run_id, page_no)
        if not get_storage().exists(key):
            raise NotFoundError("Redacted image not available for the latest run")
        # Same URL for every run: a re-analysis must never be shown a cached redaction from an earlier run.
        return Response(get_storage().get(key), media_type="image/png", headers={"Cache-Control": "private, no-store"})
    return Response(get_storage().get(key), media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.get("/{document_id}/regions/{region_id}/mask")
def region_mask(
    document_id: str, region_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)
) -> Response:
    """Binary segmentation mask (PNG, 0/255) cropped to the region's bounding box."""
    doc = get_document_or_404(db, document_id)
    region = db.get(Region, region_id)
    page = db.get(Page, region.page_id) if region else None
    if region is None or page is None or page.document_id != doc.id or not region.mask_storage_key:
        raise NotFoundError("Mask not found")
    return Response(
        get_storage().get(region.mask_storage_key),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/{document_id}/regions/{region_id}/crop")
def region_crop(
    document_id: str, region_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)
) -> Response:
    """Visual asset of a region (spec §1.5 Figure Region -> Visual Asset). Cut from the redacted page when the run
    produced one, so a crop can never expose masked sensitive data."""
    doc = get_document_or_404(db, document_id)
    region = db.get(Region, region_id)
    page = db.get(Page, region.page_id) if region else None
    if region is None or page is None or page.document_id != doc.id:
        raise NotFoundError("Region not found")
    storage = get_storage()
    key = keys.redacted_page_key(doc.id, region.inference_run_id, page.page_number)
    img = decode_image(storage.get(key if storage.exists(key) else page.storage_key))
    h, w = img.shape[:2]
    x0, y0 = max(0, int(region.x_min)), max(0, int(region.y_min))
    x1, y1 = min(w, int(round(region.x_max))), min(h, int(round(region.y_max)))
    if x1 <= x0 or y1 <= y0:
        raise NotFoundError("Empty region")
    return Response(
        encode_png(img[y0:y1, x0:x1]), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"}
    )


@router.get("/{document_id}/export")
def export_document(document_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)) -> dict:
    """Full structured output for downstream chunking/indexing tools (US-004)."""
    doc = get_document_or_404(db, document_id)
    run = db.get(InferenceRun, doc.latest_run_id) if doc.latest_run_id else None
    pages = [_page_payload(db, doc, pg, 0.0).model_dump(by_alias=True, mode="json") for pg in doc.pages]
    crop_url = f"/api/v1/documents/{doc.id}/regions/{{region_id}}/crop"
    for pg in pages:
        pg["structure"] = page_structure(pg, crop_url)  # spec §1.5: title/text/list/table cells/figure assets
        pg["layoutlmTokens"] = layoutlm_tokens(pg)  # words + 0-1000 boxes for a LayoutLM model (spec §10.1)
    ro = run_out(run)
    return {
        "document": {
            "id": doc.id,
            "filename": doc.original_filename,
            "mediaType": doc.media_type,
            "sha256": doc.sha256_hash,
            "pageCount": doc.page_count,
            "docType": doc.doc_type,
            "docTypeConfidence": doc.doc_type_confidence,
        },
        "run": ro.model_dump(by_alias=True, mode="json") if ro else None,
        "pages": pages,
    }
