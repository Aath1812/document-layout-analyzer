"""Job worker. Run standalone (`python -m app.worker`) for GPU worker pools, or embedded in the API
process for single-node deployments (DLA_RUN_WORKER_IN_PROCESS=true)."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import traceback

from app.core.config import get_settings
from app.core.exceptions import ModelUnavailable
from app.core.logging import configure_logging, document_id_var, job_id_var
from app.core.metrics import GPU_VRAM, JOBS, QUEUE_WAIT_SECONDS
from app.database.session import SessionLocal, init_db
from app.services import queue
from app.services.analysis import JobInputError, run_job

log = logging.getLogger("dla.worker")


class Worker:
    def __init__(self, name: str | None = None) -> None:
        self.host_prefix = f"{socket.gethostname()}:"
        self.worker_id = name or f"{self.host_prefix}{os.getpid()}:{threading.get_ident() % 10000}"
        self._stop = threading.Event()
        self._last_reclaim = 0.0

    def stop(self) -> None:
        self._stop.set()

    def run_forever(self) -> None:
        s = get_settings()
        with SessionLocal() as db:
            queue.recover_own_orphans(db, self.host_prefix)
        log.info("Worker %s started", self.worker_id)
        while not self._stop.is_set():
            try:
                worked = self.run_once()
            except Exception:  # noqa: BLE001 - never let the loop die
                log.exception("Worker loop error")
                worked = False
            if not worked:
                self._stop.wait(s.worker_poll_interval_s)
        log.info("Worker %s stopped", self.worker_id)

    def run_once(self) -> bool:
        with SessionLocal() as db:
            now = time.monotonic()
            if now - self._last_reclaim > 30:
                self._last_reclaim = now
                if n := queue.reclaim_stale(db):
                    log.warning("Re-queued %d stale job(s)", n)
            job = queue.claim_next(db, self.worker_id)
            if job is None:
                return False
            job_id_var.set(job.id)
            document_id_var.set(job.document_id)
            if job.queued_at:
                wait = (queue.utcnow() - job.queued_at.replace(tzinfo=queue.utcnow().tzinfo)).total_seconds()
                QUEUE_WAIT_SECONDS.observe(max(0.0, wait))
            log.info("Claimed job (attempt %d/%d)", job.attempts, job.max_attempts)
            try:
                run = run_job(db, job)
                queue.complete(db, job)
                JOBS.labels(status="completed").inc()
                log.info("Job completed in %d ms", run.inference_ms)
            except (ModelUnavailable, JobInputError) as exc:
                db.rollback()
                job = db.merge(job)
                queue.fail(db, job, str(exc), retryable=False)  # retrying cannot fix missing weights/input
                JOBS.labels(status="failed").inc()
                log.error("Job failed permanently: %s", exc)
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                job = db.merge(job)
                queue.fail(db, job, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=5)}")
                JOBS.labels(status="retry" if job.status == "QUEUED" else "failed").inc()
                log.exception("Job attempt failed")
            finally:
                self._record_gpu()
                job_id_var.set(None)
                document_id_var.set(None)
            return True

    @staticmethod
    def _record_gpu() -> None:
        try:
            import torch

            if torch.cuda.is_available():
                GPU_VRAM.set(torch.cuda.memory_allocated())
        except Exception:  # noqa: BLE001 - metrics are best-effort
            log.debug("GPU memory probe failed")


def start_background_worker() -> Worker:
    worker = Worker()
    threading.Thread(target=worker.run_forever, name="dla-worker", daemon=True).start()
    return worker


def main() -> None:
    s = get_settings()
    configure_logging(s.log_level, s.log_json, service="dla-worker")
    init_db()
    from app.services.models import sync_registry

    with SessionLocal() as db:
        sync_registry(db, upload=False)
    worker = Worker()
    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    try:
        from prometheus_client import start_http_server

        start_http_server(int(os.environ.get("DLA_WORKER_METRICS_PORT", "9101")))
    except Exception:  # noqa: BLE001
        log.warning("Could not start worker metrics server")
    worker.run_forever()


if __name__ == "__main__":
    main()
