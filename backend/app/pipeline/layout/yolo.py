"""Primary layout engine: YOLOv8-seg fine-tuned on PubLayNet (the Colab-trained model)."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import numpy as np

from app.pipeline.layout.base import LayoutEngine, box_from_xyxy, class_aware_nms, normalise_class
from app.pipeline.types import LayoutRegion

log = logging.getLogger(__name__)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest_class_gain(weights: Path) -> dict[str, float]:
    """`classGain` from the `<weights>.json` manifest; {} when absent or unreadable."""
    path = weights.with_suffix(".json")
    try:
        gain = json.loads(path.read_text(encoding="utf-8")).get("classGain") if path.exists() else None
    except (OSError, ValueError):
        log.warning("Could not read classGain from %s", path)
        return {}
    return {str(k): float(v) for k, v in (gain or {}).items()}


class YoloLayoutEngine(LayoutEngine):
    name = "yolov8-seg"

    def __init__(
        self,
        weights: Path,
        device: str = "cpu",
        imgsz: int = 640,
        iou: float = 0.5,
        class_gain: dict[str, float] | None = None,
    ) -> None:
        from ultralytics import YOLO

        if not weights.exists():
            raise FileNotFoundError(f"YOLO weights not found: {weights}")
        self.weights = weights
        self.device = device
        self.imgsz = imgsz
        self.iou = iou
        self.model = YOLO(str(weights), task="segment")
        self.sha256 = file_sha256(weights)
        self.version = f"{weights.stem}@{self.sha256[:12]}"
        self.class_map: dict[int, str] = {}
        for idx, raw in self.model.names.items():
            canon = normalise_class(raw)
            if canon:
                self.class_map[int(idx)] = canon
        if not self.class_map:
            raise ValueError(
                f"Weights {weights.name} expose classes {list(self.model.names.values())[:8]}…, none of which "
                "are layout classes (text/title/list/table/figure). Use the PubLayNet-trained best.pt."
            )
        # Class-score calibration (weak-class fix, docs/evaluation.md): the sigmoid score of each class is
        # multiplied by its gain on the raw head output, *before* the per-anchor argmax and NMS. A gain > 1 for
        # `list` lets an anchor whose list score is close to its text score be labelled list. This is
        # prior-shift correction for a class that is ~1 % of the training instances.
        # The right gain belongs to specific weights, so by default (class_gain=None) it is read from the weights'
        # manifest ("classGain", written when the weights are calibrated). An explicit dict overrides it.
        if class_gain is None:
            class_gain = manifest_class_gain(weights)
        gains = {normalise_class(k): float(v) for k, v in (class_gain or {}).items()}
        self.class_gain = {k: v for k, v in gains.items() if k and v > 0 and v != 1.0}
        self._gain_rows = [(4 + i, self.class_gain[n]) for i, n in self.class_map.items() if n in self.class_gain]
        self._gain_installed = False
        log.info(
            "Loaded YOLO layout model %s classes=%s device=%s class_gain=%s",
            self.version,
            self.class_map,
            device,
            self.class_gain,
        )

    def _install_gain(self) -> None:
        """Wrap the ultralytics predictor's forward pass so the gains apply to the raw class scores."""
        predictor = self.model.predictor
        if self._gain_installed or not self._gain_rows or predictor is None:
            return
        forward = predictor.inference
        rows = self._gain_rows

        def inference(im, *args, **kwargs):  # noqa: ANN001, ANN202
            out = forward(im, *args, **kwargs)
            head = out[0] if isinstance(out, (list, tuple)) else out
            raw = head[0] if isinstance(head, (list, tuple)) else head  # (B, 4 + nc + nm, anchors)
            for row, gain in rows:
                raw[:, row].mul_(gain).clamp_(max=1.0)
            return out

        predictor.inference = inference
        self._gain_installed = True

    def predict(self, image: np.ndarray, conf: float) -> list[LayoutRegion]:
        h, w = image.shape[:2]
        if self._gain_rows and not self._gain_installed:
            # the predictor only exists after the first call; warm it up so no page is scored without the gains
            self.model.predict(image, conf=conf, imgsz=self.imgsz, device=self.device, verbose=False)
            self._install_gain()
        res = self.model.predict(
            image, conf=conf, iou=self.iou, imgsz=self.imgsz, device=self.device, retina_masks=False, verbose=False
        )[0]
        regions: list[LayoutRegion] = []
        if res.boxes is None or len(res.boxes) == 0:
            return regions
        xyxy = res.boxes.xyxy.cpu().numpy()
        cls = res.boxes.cls.cpu().numpy().astype(int)
        scores = res.boxes.conf.cpu().numpy()
        polys = res.masks.xy if res.masks is not None else [None] * len(xyxy)  # already in original-image coords
        for box, c, s, poly in zip(xyxy, cls, scores, polys):
            name = self.class_map.get(int(c))
            if name is None:
                continue
            polygon = None
            if poly is not None and len(poly) >= 3:
                step = max(1, len(poly) // 64)
                polygon = [[float(x), float(y)] for x, y in poly[::step]]
            regions.append(
                LayoutRegion(
                    class_name=name,
                    confidence=float(s),
                    bbox=box_from_xyxy(box, w, h),
                    polygon=polygon,
                    sources={self.name: {"class": name, "confidence": round(float(s), 4)}},
                )
            )
        return class_aware_nms(regions, self.iou)

    def info(self) -> dict:
        return {
            **super().info(),
            "weights": self.weights.name,
            "sha256": self.sha256,
            "imgsz": self.imgsz,
            "classGain": self.class_gain,
            "architecture": "YOLOv8-seg (CSPDarknet + PAN-FPN, proto-mask head)",
        }
