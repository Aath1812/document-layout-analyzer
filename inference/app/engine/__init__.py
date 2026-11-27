"""Inference wrappers for offline evaluation and benchmarking (spec §19: inference/app/engine/).

The serving code lives in `backend/app/pipeline/layout/` so the API, worker and evaluation all run the
*same* engine classes (same post-processing, same NMS). This module builds them straight from weight files,
without the API settings layer, for `inference.app.eval`.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def resolve_device(device: str = "auto") -> str:
    if device != "auto":
        return device
    try:
        import torch

        return "cuda:0" if torch.cuda.is_available() else "cpu"
    except Exception:  # noqa: BLE001
        return "cpu"


def build_engine(
    engine: str = "yolo",
    *,
    yolo_weights: str | None = None,
    device: str = "auto",
    imgsz: int = 640,
    iou: float = 0.5,
    class_gain: dict[str, float] | None = None,
):  # noqa: ANN201
    """Return the backend YOLOv8-seg LayoutEngine loaded from an explicit weight path."""
    if engine != "yolo":
        raise ValueError(f"unknown engine {engine!r}; the only layout engine is 'yolo'")
    from app.pipeline.layout.yolo import YoloLayoutEngine

    return YoloLayoutEngine(
        Path(yolo_weights or ROOT / "models/weights/yolov8_publaynet_seg.pt"),
        device=resolve_device(device),
        imgsz=imgsz,
        iou=iou,
        class_gain=class_gain,
    )
