"""Dashboard aggregates (spec §4.1 "Dashboard: Overview, Usage, Job Statuses") and data drift (spec §14)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import Principal, require
from app.database.base import Document, InferenceRun, Job, Model, Page, PIIEntity, Region
from app.database.session import get_db
from app.pipeline.types import LAYOUT_CLASSES
from app.services.models import baseline_distribution

router = APIRouter(prefix="/stats", tags=["stats"])


def _iso_utc(dt: datetime | None) -> str | None:
    """SQLite returns naive datetimes (stored as UTC); without an offset the browser would read them as local time."""
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


@router.get("")
def dashboard(
    days: int = Query(14, ge=1, le=90), _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)
) -> dict:
    since = datetime.now(UTC) - timedelta(days=days)

    def grouped(col, where=None) -> dict:  # noqa: ANN001
        stmt = select(col, func.count()).group_by(col)
        if where is not None:
            stmt = stmt.where(where)
        return {k: v for k, v in db.execute(stmt).all()}

    docs_by_status = grouped(Document.status)
    jobs_by_status = grouped(Job.status)
    jobs_by_type = grouped(Job.job_type)
    regions_by_class = grouped(Region.class_name, Region.created_at >= since)
    entities_by_type = grouped(PIIEntity.entity_type)
    doc_types = grouped(Document.doc_type, Document.doc_type.is_not(None))

    # usage: documents uploaded and pages processed per day
    day = func.date(Document.created_at)
    uploads = {
        str(d): n
        for d, n in db.execute(select(day, func.count()).where(Document.created_at >= since).group_by(day)).all()
    }
    run_day = func.date(InferenceRun.created_at)
    runs = db.execute(
        select(run_day, func.count(), func.avg(InferenceRun.inference_ms))
        .where(InferenceRun.created_at >= since)
        .group_by(run_day)
    ).all()
    usage = []
    for i in range(days - 1, -1, -1):
        d = (datetime.now(UTC) - timedelta(days=i)).date().isoformat()
        r = next((x for x in runs if str(x[0]) == d), None)
        usage.append(
            {
                "date": d,
                "uploads": uploads.get(d, 0),
                "runs": r[1] if r else 0,
                "avgInferenceMs": round(float(r[2]), 1) if r and r[2] is not None else None,
            }
        )

    # spec §14 data drift: class distribution of recent predictions vs the PubLayNet evaluation baseline
    baseline = baseline_distribution(db)
    total = sum(regions_by_class.values())
    drift = None
    if baseline and total:
        current = {c: round(regions_by_class.get(c, 0) / total, 4) for c in LAYOUT_CLASSES}
        drift = {
            "value": round(sum(abs(current[c] - float(baseline.get(c, 0))) for c in LAYOUT_CLASSES), 4),
            "current": current,
            "baseline": baseline,
            "regions": total,
            "windowDays": days,
        }

    recent = db.execute(
        select(Job, Document.original_filename)
        .join(Document, Document.id == Job.document_id)
        .order_by(Job.queued_at.desc())
        .limit(8)
    ).all()
    production = db.execute(select(Model).where(Model.status == "PRODUCTION")).scalars().all()
    return {
        "totals": {
            "documents": sum(docs_by_status.values()),
            "pages": db.execute(select(func.count()).select_from(Page)).scalar_one(),
            "runs": db.execute(select(func.count()).select_from(InferenceRun)).scalar_one(),
            "regions": db.execute(select(func.count()).select_from(Region)).scalar_one(),
            "sensitiveEntities": sum(entities_by_type.values()),
            "queueDepth": jobs_by_status.get("QUEUED", 0),
            "processing": jobs_by_status.get("PROCESSING", 0),
        },
        "documentsByStatus": docs_by_status,
        "jobsByStatus": jobs_by_status,
        "jobsByType": jobs_by_type,
        "regionsByClass": {c: regions_by_class.get(c, 0) for c in LAYOUT_CLASSES},
        "entitiesByType": entities_by_type,
        "documentTypes": doc_types,
        "usage": usage,
        "drift": drift,
        "recentJobs": [
            {
                "id": j.id,
                "documentId": j.document_id,
                "filename": fn,
                "jobType": j.job_type,
                "status": j.status,
                "progress": j.progress,
                "stage": j.stage,
                "queuedAt": _iso_utc(j.queued_at),
            }
            for j, fn in recent
        ],
        "productionModels": [
            {
                "id": m.id,
                "engine": m.engine,
                "version": m.version,
                "mIoU": m.metrics.get("mIoU"),
                "maskAP": m.metrics.get("mask_AP"),
            }
            for m in production
        ],
    }
