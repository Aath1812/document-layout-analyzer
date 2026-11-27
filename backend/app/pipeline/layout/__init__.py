"""Layout engine registry with lazy, thread-safe model loading."""

from __future__ import annotations

import logging
import threading

from app.core.config import get_settings
from app.core.exceptions import ModelUnavailable
from app.pipeline.layout.base import LayoutEngine

log = logging.getLogger(__name__)

ENGINE_NAMES = ("yolo",)

_lock = threading.Lock()
_cache: dict[str, LayoutEngine] = {}
_errors: dict[str, str] = {}


def resolve_device() -> str:
    dev = get_settings().device
    if dev != "auto":
        return dev
    try:
        import torch

        return "cuda:0" if torch.cuda.is_available() else "cpu"
    except Exception:  # noqa: BLE001
        return "cpu"


def _load(name: str) -> LayoutEngine:
    s = get_settings()
    device = resolve_device()
    if name == "yolo":
        from app.pipeline.layout.yolo import YoloLayoutEngine

        return YoloLayoutEngine(
            s.weights_path(s.yolo_weights),
            device=device,
            imgsz=s.yolo_imgsz,
            iou=s.nms_iou,
            class_gain=s.yolo_class_gain,
        )
    raise ModelUnavailable(f"Unknown layout engine '{name}'. Choose one of {ENGINE_NAMES}.")


def get_engine(name: str) -> LayoutEngine:
    with _lock:
        if name in _cache:
            return _cache[name]
    try:
        engine = _load(name)
    except ModelUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        _errors[name] = str(exc)
        raise ModelUnavailable(f"Layout engine '{name}' is unavailable: {exc}") from exc
    with _lock:
        _cache[name] = engine
        _errors.pop(name, None)
    return engine


def engine_status() -> list[dict]:
    """Availability report used by /api/v1/models (does not force-load models)."""
    s = get_settings()
    out = []
    files = {"yolo": [s.weights_path(s.yolo_weights)]}
    labels = {"yolo": "YOLOv8-seg"}
    for name in ENGINE_NAMES:
        missing = [p.name for p in files[name] if not p.exists()]
        entry = {
            "engine": name,
            "label": labels[name],
            "available": not missing and name not in _errors,
            "loaded": name in _cache,
            "missingWeights": missing,
            "error": _errors.get(name),
        }
        if name in _cache:
            entry["info"] = _cache[name].info()
        out.append(entry)
    return out


def clear_cache() -> None:
    with _lock:
        _cache.clear()
        _errors.clear()
