from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import PROJECT_ROOT, get_settings
from app.core.exceptions import NotFoundError
from app.core.security import Principal, require
from app.database.base import Model
from app.database.session import get_db
from app.pipeline.layout import engine_status, resolve_device
from app.pipeline.pii import ENTITY_TYPES
from app.pipeline.redaction import REDACTION_STYLES
from app.pipeline.types import LAYOUT_CLASSES
from app.schemas.api import ModelOut, ModelStatusUpdate
from app.services.models import sync_registry

log = logging.getLogger(__name__)
router = APIRouter(prefix="/models", tags=["models"])


def _manifests() -> list[dict]:
    """Training/evaluation manifests (metrics, loss history, evaluations) shipped next to the weights."""
    out = []
    s = get_settings()
    files = sorted((PROJECT_ROOT / "models" / "manifests").glob("*.json")) + sorted(s.models_dir.glob("*.json"))
    for p in files:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")) | {"manifestFile": p.name})
        except ValueError as exc:
            log.warning("Skipping unreadable manifest %s: %s", p.name, exc)
            continue
    return out


@router.get("")
def list_models(_: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)) -> dict:
    s = get_settings()
    registry = db.execute(select(Model).order_by(Model.engine, Model.created_at.desc())).scalars().all()
    return {
        "device": resolve_device(),
        "engines": engine_status(),
        "defaultEngine": "yolo",
        "layoutClasses": list(LAYOUT_CLASSES),
        "entityTypes": ENTITY_TYPES,
        "redactionStyles": list(REDACTION_STYLES),
        "defaults": {"confidence": s.default_confidence},
        "registry": [ModelOut.model_validate(m).model_dump(by_alias=True, mode="json") for m in registry],
        "manifests": _manifests(),
    }


@router.post("/sync", response_model=list[ModelOut])
def sync_models(_: Principal = Depends(require("ML_ENGINEER")), db: Session = Depends(get_db)) -> list[ModelOut]:
    """Re-scan models/weights/ (after dropping in new weights or running the evaluator)."""
    return [ModelOut.model_validate(m) for m in sync_registry(db)]


@router.get("/{model_id}", response_model=ModelOut)
def get_model(model_id: str, _: Principal = Depends(require("VIEWER")), db: Session = Depends(get_db)) -> ModelOut:
    row = db.get(Model, model_id)
    if row is None:
        raise NotFoundError("Model not found")
    return ModelOut.model_validate(row)


@router.patch("/{model_id}", response_model=ModelOut)
def update_model_status(
    model_id: str,
    body: ModelStatusUpdate,
    _: Principal = Depends(require("ML_ENGINEER")),
    db: Session = Depends(get_db),
) -> ModelOut:
    """Promote/demote a registry entry. Serving weights are chosen by DLA_*_WEIGHTS; this records the decision."""
    row = db.get(Model, model_id)
    if row is None:
        raise NotFoundError("Model not found")
    row.status = body.status
    db.commit()
    db.refresh(row)
    return ModelOut.model_validate(row)
