"""Database-backed job queue (ADR-004).

PostgreSQL: `SELECT ... FOR UPDATE SKIP LOCKED` lets many GPU/CPU workers claim jobs without contention.
SQLite (dev): a compare-and-set UPDATE gives the same at-most-once claim semantics for a single host.
Crashed workers (e.g. SIGKILL) stop heartbeating; their jobs are re-queued until `max_attempts`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import Document, InferenceRun, Job, JobAttempt


def utcnow() -> datetime:
    return datetime.now(UTC)


def _pending_status(job: Job) -> str:
    return "OCR_PENDING" if job.job_type == "OCR" else "QUEUED"


def _done_status(job: Job) -> str:
    """Spec §3.4: segmentation ends COMPLETED; once OCR has run the document is OCR_COMPLETED."""
    return "OCR_COMPLETED" if job.job_type == "OCR" else "COMPLETED"


def _active_status(job: Job) -> str:
    return "OCR_PENDING" if job.job_type == "OCR" else "PROCESSING"


def enqueue(
    db: Session,
    document: Document,
    options: dict,
    priority: int = 100,
    *,
    job_type: str = "SEGMENTATION",
    run_id: str | None = None,
) -> Job:
    job = Job(
        document_id=document.id,
        job_type=job_type,
        run_id=run_id,
        options=options,
        priority=priority,
        max_attempts=get_settings().job_max_attempts,
    )
    document.status = _pending_status(job)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def claim_next(db: Session, worker_id: str) -> Job | None:
    s = get_settings()
    if s.is_sqlite:
        candidate = db.execute(
            select(Job.id).where(Job.status == "QUEUED").order_by(Job.priority.asc(), Job.queued_at.asc()).limit(1)
        ).scalar_one_or_none()
        if candidate is None:
            return None
        res = db.execute(
            update(Job)
            .where(Job.id == candidate, Job.status == "QUEUED")
            .values(
                status="PROCESSING",
                worker_id=worker_id,
                started_at=utcnow(),
                heartbeat_at=utcnow(),
                attempts=Job.attempts + 1,
            )
        )
        db.commit()
        if res.rowcount != 1:
            return None  # another worker won the race
        job = db.get(Job, candidate)
    else:
        job = db.execute(
            select(Job)
            .where(Job.status == "QUEUED")
            .order_by(Job.priority.asc(), Job.queued_at.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        ).scalar_one_or_none()
        if job is None:
            db.rollback()
            return None
        job.status = "PROCESSING"
        job.worker_id = worker_id
        job.started_at = job.heartbeat_at = utcnow()
        job.attempts += 1
        db.commit()
    assert job is not None
    db.add(JobAttempt(job_id=job.id, attempt_number=job.attempts, worker_id=worker_id, status="PROCESSING"))
    job.document.status = _active_status(job)  # OCR keeps OCR_PENDING until it completes (spec §3.4)
    db.commit()
    db.refresh(job)
    return job


def heartbeat(db: Session, job: Job, progress: float, stage: str) -> None:
    job.progress = round(min(max(progress, 0.0), 1.0), 4)
    job.stage = stage
    job.heartbeat_at = utcnow()
    db.commit()


def _close_attempt(db: Session, job: Job, status: str, error: str | None = None) -> None:
    attempt = db.execute(
        select(JobAttempt).where(JobAttempt.job_id == job.id, JobAttempt.attempt_number == job.attempts)
    ).scalar_one_or_none()
    if attempt:
        attempt.status = status
        attempt.error_message = error
        attempt.finished_at = utcnow()


def complete(db: Session, job: Job) -> Job | None:
    """Finish a job. A SEGMENTATION job dispatched by /analyze (options.chainOcr) queues its OCR job in the
    same transaction, so the document moves COMPLETED -> OCR_PENDING -> OCR_COMPLETED (spec §3.4)."""
    job.status = "COMPLETED"
    job.progress = 1.0
    job.stage = "done"
    job.completed_at = utcnow()
    job.error_message = None
    job.document.status = _done_status(job)
    _close_attempt(db, job, "COMPLETED")
    follow_up = None
    if job.job_type == "SEGMENTATION" and job.options.get("chainOcr"):
        run_id = db.execute(
            select(InferenceRun.id).where(InferenceRun.job_id == job.id).order_by(InferenceRun.created_at.desc())
        ).scalar()
        if run_id:
            follow_up = Job(
                document_id=job.document_id,
                job_type="OCR",
                run_id=run_id,
                options={k: v for k, v in job.options.items() if k != "chainOcr"} | {"parentJobId": job.id},
                priority=job.priority,
                max_attempts=job.max_attempts,
            )
            db.add(follow_up)
            job.document.status = "OCR_PENDING"
    db.commit()
    return follow_up


def fail(db: Session, job: Job, error: str, *, retryable: bool = True) -> None:
    retry = retryable and job.attempts < job.max_attempts
    # TEST-005: the failed attempt is flagged RETRY, attempts tick, the job goes back to the queue
    _close_attempt(db, job, "RETRY" if retry else "FAILED", error[:4000])
    job.error_message = error[:4000]
    if retry:
        job.status = "QUEUED"
        job.stage = f"retry {job.attempts}/{job.max_attempts}"
        job.worker_id = None
        job.document.status = "RETRY"  # spec §3.4: PROCESSING -> FAILED -> RETRY
    else:
        job.status = "FAILED"
        job.completed_at = utcnow()
        job.document.status = "FAILED"
    db.commit()


def reclaim_stale(db: Session) -> int:
    """Re-queue PROCESSING jobs whose worker stopped heartbeating (crash/SIGKILL)."""
    cutoff = utcnow() - timedelta(seconds=get_settings().job_stale_after_s)
    stale = db.execute(select(Job).where(Job.status == "PROCESSING", Job.heartbeat_at < cutoff)).scalars().all()
    for job in stale:
        fail(db, job, f"Worker {job.worker_id} stopped responding (stale heartbeat)", retryable=True)
    return len(stale)


def recover_own_orphans(db: Session, worker_id_prefix: str) -> None:
    """At startup, any PROCESSING job owned by this host's previous incarnation is dead."""
    orphans = (
        db.execute(select(Job).where(Job.status == "PROCESSING", Job.worker_id.like(f"{worker_id_prefix}%")))
        .scalars()
        .all()
    )
    for job in orphans:
        fail(db, job, "Worker restarted while processing", retryable=True)
