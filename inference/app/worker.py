"""Asynchronous task polling daemon (spec §19: inference/app/worker.py) — entrypoint of the GPU worker image.

The worker shares its job, storage and pipeline code with the API (backend/app) so a job is executed by
exactly the code the API validated it against. This module only adds the inference-image specifics:
it reports which layout frameworks are importable (torch / ultralytics) and then runs
the standard polling loop (`FOR UPDATE SKIP LOCKED` claim, heartbeats, retries).

    python -m inference.app.worker
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for candidate in (ROOT / "backend", ROOT):
    if (candidate / "app" / "worker.py").exists() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


def frameworks() -> dict[str, bool]:
    return {name: importlib.util.find_spec(name) is not None for name in ("torch", "ultralytics")}


def main() -> None:
    from app.worker import main as run_worker

    logging.getLogger("dla.worker").info("Layout frameworks available: %s", frameworks())
    run_worker()


if __name__ == "__main__":
    main()
