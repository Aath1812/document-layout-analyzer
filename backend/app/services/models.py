"""Model registry (spec §3.2 "Model Registry & Versioning", §7.2 `models`, OBJ-006).

Every weights file in models/weights/ (plus the configured ones) becomes one immutable `models` row keyed by
`<stem>@<sha256[:12]>` — the same version string the engines report and every inference run records.
The weights themselves are copied once into object storage under models/<version>/ so a run can always be
traced back to the exact bytes that produced it. The weights currently configured for an engine are
PRODUCTION; everything else is STAGING unless an ML engineer marks it otherwise.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, get_settings
from app.database.base import Model
from app.pipeline.layout.yolo import file_sha256
from app.storage.base import get_storage

log = logging.getLogger(__name__)

_sha_cache: dict[tuple[str, float, int], str] = {}


def _sha(path: Path) -> str:
    st = path.stat()
    key = (str(path), st.st_mtime, st.st_size)
    if key not in _sha_cache:
        _sha_cache[key] = file_sha256(path)
    return _sha_cache[key]


def _candidates() -> list[tuple[Path, dict]]:
    s = get_settings()
    seen: dict[Path, dict] = {}
    weights = [p for p in s.models_dir.glob("*.pt")]
    weights += [s.weights_path(s.yolo_weights)]
    for w in weights:
        w = w.resolve()
        if not w.exists() or w in seen:
            continue
        manifest = {}
        mpath = w.with_suffix(".json")
        if mpath.exists():
            try:
                manifest = json.loads(mpath.read_text(encoding="utf-8"))
            except ValueError:
                log.warning("Ignoring unreadable manifest %s", mpath)
        seen[w] = manifest
    return list(seen.items())


def sync_registry(db: Session, upload: bool = True) -> list[Model]:
    s = get_settings()
    configured = s.weights_path(s.yolo_weights).resolve()
    storage = get_storage()
    rows: list[Model] = []
    for path, manifest in _candidates():
        sha = _sha(path)
        version = f"{path.stem}@{sha[:12]}"
        engine = "yolo"
        row = db.execute(select(Model).where(Model.version == version)).scalar_one_or_none()
        key = f"models/{version}/{path.name}"
        if upload:
            try:
                if not storage.exists(key):
                    storage.put(key, path.read_bytes(), "application/octet-stream")
            except Exception as exc:  # noqa: BLE001 - registry must not block startup
                log.warning("Could not archive weights %s: %s", path.name, exc)
        framework = manifest.get("framework") or "ultralytics"
        arch = manifest.get("architecture") or "YOLOv8-seg"
        if row is None:
            row = Model(
                name=manifest.get("name", path.stem),
                engine=engine,
                version=version,
                sha256=sha,
                framework=framework,
                architecture=arch,
                weights_storage_key=key,
                status="STAGING",
            )
            db.add(row)
        row.metrics = manifest.get("metrics", {})
        row.manifest = {k: v for k, v in manifest.items() if k != "metrics"} | {"file": path.name}
        row.framework, row.architecture = framework, arch
        if configured == path:
            row.status = "PRODUCTION"
        elif row.status == "PRODUCTION":
            row.status = "STAGING"  # no longer the deployed weights
        rows.append(row)
    db.commit()
    return rows


def model_id_for_version(db: Session, version: str | None) -> str | None:
    if not version:
        return None
    row = db.execute(select(Model.id).where(Model.version == version)).scalar_one_or_none()
    if row is None:  # weights changed since startup -> register them now
        sync_registry(db, upload=False)
        row = db.execute(select(Model.id).where(Model.version == version)).scalar_one_or_none()
    return row


def ensure_model_id(db: Session, engine: str, version: str) -> str:
    """`inference_runs.model_id` is NOT NULL (spec §7.2, OBJ-006). Weights loaded from outside the scanned folder are
    registered on the fly as STAGING so no inference is ever unattributed."""
    primary = version.split("+")[0]
    mid = model_id_for_version(db, primary)
    if mid:
        return mid
    stem, _, sha = primary.partition("@")
    row = Model(
        name=stem or primary,
        engine="yolo",
        version=primary[:100],
        sha256=(sha or "0").ljust(64, "0")[:64],
        framework="unknown",
        architecture=engine,
        weights_storage_key=f"unregistered/{primary}",
        status="STAGING",
    )
    db.add(row)
    db.flush()
    return row.id


def baseline_distribution(db: Session) -> dict[str, float] | None:
    """PubLayNet class distribution recorded by the evaluator for the production YOLO model (drift baseline)."""
    row = db.execute(select(Model).where(Model.engine == "yolo", Model.status == "PRODUCTION")).scalars().first()
    if row and row.manifest.get("classDistribution"):
        return row.manifest["classDistribution"]
    return None


__all__ = ["PROJECT_ROOT", "baseline_distribution", "ensure_model_id", "model_id_for_version", "sync_registry"]
