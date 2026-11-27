from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import Principal, require
from app.database.base import Job
from app.database.session import get_db
from app.schemas.api import JobAttemptOut, JobDetail, JobOut

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobOut])
def list_jobs(
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    _: Principal = Depends(require("VIEWER")),
    db: Session = Depends(get_db),
) -> list[JobOut]:
    stmt = select(Job).order_by(Job.queued_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(Job.status == status.upper())
    return [JobOut.model_validate(j) for j in db.execute(stmt).scalars()]


@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)) -> JobDetail:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    base = JobOut.model_validate(job).model_dump()
    return JobDetail(**base, attempts_log=[JobAttemptOut.model_validate(a) for a in job.attempts_log])


@router.post("/{job_id}/retry", response_model=JobOut)
def retry_job(job_id: str, _: Principal = Depends(require("OPERATOR")), db: Session = Depends(get_db)) -> JobOut:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    if job.status != "FAILED":
        raise ConflictError("Only FAILED jobs can be retried")
    job.status, job.attempts, job.error_message, job.progress, job.stage = "QUEUED", 0, None, 0.0, "manual retry"
    job.document.status = "QUEUED"
    db.commit()
    return JobOut.model_validate(job)
