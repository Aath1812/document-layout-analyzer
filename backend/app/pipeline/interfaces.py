"""Core domain interfaces exactly as specified in spec §9.1 (LLD), with the project's implementations.

    LayoutSegmentationModel.load_model(weights_path, config_path) / predict_page(page_image)
        -> Sequence[RegionPrediction(class_id, class_name, confidence, bbox, mask_matrix)]
    OCRExtractor.extract_text(cropped_region) -> str

Implementations:
    YOLOv8SegmentationModel  - production model (ultralytics YOLOv8-seg, PubLayNet, mIoU 0.807)
    PaddleOCRExtractor       - PaddleOCR PP-OCR models (RapidOCR / ONNX Runtime)
The worker pipeline uses the richer LayoutEngine API underneath (polygons, reading order, per-region sources);
these adapters expose the spec's contract on top of the same engines.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from app.pipeline.types import LAYOUT_CLASSES, BoundingBox

# spec §10.3: Class Mapping = {0: 'text', 1: 'title', 2: 'list', 3: 'table', 4: 'figure'}
CLASS_MAPPING: dict[int, str] = dict(enumerate(LAYOUT_CLASSES))

__all__ = [
    "CLASS_MAPPING",
    "BoundingBox",
    "LayoutSegmentationModel",
    "OCRExtractor",
    "PaddleOCRExtractor",
    "RegionPrediction",
    "YOLOv8SegmentationModel",
]


@dataclass
class RegionPrediction:
    class_id: int
    class_name: str
    confidence: float
    bbox: BoundingBox
    mask_matrix: np.ndarray  # H x W bool, full page


class LayoutSegmentationModel(ABC):
    @abstractmethod
    def load_model(self, weights_path: str, config_path: str) -> None:
        """Initialize model weights and FPN configurations."""

    @abstractmethod
    def predict_page(self, page_image: np.ndarray) -> Sequence[RegionPrediction]:
        """Execute single-page inference, yielding bounding boxes and masks."""


class OCRExtractor(ABC):
    @abstractmethod
    def extract_text(self, cropped_region: np.ndarray) -> str:
        """Perform text recognition on an isolated visual layout region."""


class _EngineAdapter(LayoutSegmentationModel):
    def __init__(self, confidence: float = 0.35, device: str = "cpu", iou: float = 0.5) -> None:
        self.confidence = confidence
        self.device = device
        self.iou = iou
        self.engine = None

    @property
    def version(self) -> str:
        return getattr(self.engine, "version", "unloaded")

    def predict_page(self, page_image: np.ndarray) -> Sequence[RegionPrediction]:
        if self.engine is None:
            raise RuntimeError("call load_model() first")
        h, w = page_image.shape[:2]
        out: list[RegionPrediction] = []
        for r in self.engine.predict(page_image, self.confidence):
            mask = np.zeros((h, w), dtype=np.uint8)
            if r.polygon and len(r.polygon) >= 3:
                cv2.fillPoly(mask, [np.round(np.asarray(r.polygon)).astype(np.int32).reshape(-1, 1, 2)], 1)
            else:
                b = r.bbox
                mask[int(b.y_min) : int(np.ceil(b.y_max)), int(b.x_min) : int(np.ceil(b.x_max))] = 1
            out.append(
                RegionPrediction(
                    class_id=LAYOUT_CLASSES.index(r.class_name),
                    class_name=r.class_name,
                    confidence=float(r.confidence),
                    bbox=r.bbox,
                    mask_matrix=mask.astype(bool),
                )
            )
        return out


class YOLOv8SegmentationModel(_EngineAdapter):
    """config_path is optional for YOLO (the architecture is stored inside the .pt); imgsz comes from it if given."""

    def load_model(self, weights_path: str, config_path: str = "") -> None:
        from app.pipeline.layout.yolo import YoloLayoutEngine

        imgsz = 640
        if config_path and Path(config_path).exists():
            import yaml

            imgsz = int((yaml.safe_load(Path(config_path).read_text()) or {}).get("imgsz", 640))
        from app.core.config import get_settings

        self.engine = YoloLayoutEngine(
            Path(weights_path),
            device=self.device,
            imgsz=imgsz,
            iou=self.iou,
            class_gain=get_settings().yolo_class_gain,
        )


class PaddleOCRExtractor(OCRExtractor):
    def __init__(self, min_confidence: float = 0.5) -> None:
        from app.pipeline.ocr import get_ocr

        self.ocr = get_ocr()
        self.min_confidence = min_confidence

    @property
    def version(self) -> str:
        return self.ocr.version

    def extract_text(self, cropped_region: np.ndarray) -> str:
        if cropped_region is None or cropped_region.size == 0:
            return ""
        results = self.ocr.read(cropped_region)
        results = [r for r in results if r[2] >= self.min_confidence]
        # reading order inside the crop: top-to-bottom, then left-to-right
        results.sort(key=lambda r: (round(min(p[1] for p in r[0]) / 10), min(p[0] for p in r[0])))
        return "\n".join(r[1] for r in results)
