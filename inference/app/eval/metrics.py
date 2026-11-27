"""Evaluation metrics exactly as defined in spec §12.1.

IoU   = |P ∩ G| / |P ∪ G|                       (predicted mask P, ground-truth mask G)
mIoU  = (1/C) · Σ_c IoU_c,  C = 5 classes         (per-class pixel IoU accumulated over the whole split)
AP    = COCO AP@[0.50:0.95:0.05] (+ AP50, AP75)   via pycocotools, for both `segm` and `bbox`

mIoU protocol: for every page, all ground-truth instances of class c are rasterised into one binary mask
G_c and all predictions of class c (score >= threshold) into P_c. Intersections and unions are summed over
the split before dividing, so large and small pages are weighted by their pixels (standard semantic-
segmentation mIoU). A class with no ground truth and no prediction in the split is reported as null and
left out of the mean.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from inference.app.dataset.publaynet import CLASSES, GroundTruth


@dataclass
class Prediction:
    class_index: int
    score: float
    bbox: tuple[float, float, float, float]  # x_min, y_min, x_max, y_max
    polygon: list[list[float]] | None  # [[x, y], ...] in page pixels


def rasterize(polygons: list[np.ndarray], h: int, w: int) -> np.ndarray:
    mask = np.zeros((h, w), dtype=np.uint8)
    pts = [np.round(p).astype(np.int32).reshape(-1, 1, 2) for p in polygons if len(p) >= 3]
    if pts:
        cv2.fillPoly(mask, pts, 1)
    return mask


def _pred_polygon(p: Prediction) -> np.ndarray:
    if p.polygon and len(p.polygon) >= 3:
        return np.asarray(p.polygon, dtype=float)
    x0, y0, x1, y1 = p.bbox
    return np.asarray([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=float)


def iou(pred: np.ndarray, gt: np.ndarray) -> float:
    """Spec formula for a single pair of binary masks."""
    union = np.logical_or(pred, gt).sum()
    return float(np.logical_and(pred, gt).sum() / union) if union else 1.0


@dataclass
class MIoUAccumulator:
    num_classes: int = len(CLASSES)
    intersection: np.ndarray = field(init=False)
    union: np.ndarray = field(init=False)
    gt_pixels: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        self.intersection = np.zeros(self.num_classes, dtype=np.float64)
        self.union = np.zeros(self.num_classes, dtype=np.float64)
        self.gt_pixels = np.zeros(self.num_classes, dtype=np.float64)

    def add(self, h: int, w: int, gts: list[GroundTruth], preds: list[Prediction], threshold: float) -> None:
        for c in range(self.num_classes):
            g_polys = [np.asarray(p, dtype=float).reshape(-1, 2) for g in gts if g.class_index == c for p in g.polygons]
            p_polys = [_pred_polygon(p) for p in preds if p.class_index == c and p.score >= threshold]
            if not g_polys and not p_polys:
                continue
            g = rasterize(g_polys, h, w).astype(bool)
            p = rasterize(p_polys, h, w).astype(bool)
            self.intersection[c] += np.logical_and(g, p).sum()
            self.union[c] += np.logical_or(g, p).sum()
            self.gt_pixels[c] += g.sum()

    def result(self) -> dict:
        per_class: dict[str, float | None] = {}
        for c, name in enumerate(CLASSES[: self.num_classes]):
            per_class[name] = round(float(self.intersection[c] / self.union[c]), 4) if self.union[c] else None
        vals = [v for v in per_class.values() if v is not None]
        return {"mIoU": round(float(np.mean(vals)), 4) if vals else 0.0, "perClassIoU": per_class}


def coco_evaluate(images: list[dict], gts: dict[int, list[GroundTruth]], preds: dict[int, list[Prediction]]) -> dict:
    """Official COCO evaluation (pycocotools) for segm and bbox; returns AP, AP50, AP75 and per-class AP."""
    import contextlib
    import io

    from pycocotools import mask as mask_utils
    from pycocotools.coco import COCO
    from pycocotools.cocoeval import COCOeval

    categories = [{"id": i + 1, "name": n} for i, n in enumerate(CLASSES)]
    gt_anns, ann_id = [], 1
    for im in images:
        for g in gts.get(im["id"], []):
            x0, y0, x1, y1 = g.bbox
            gt_anns.append(
                {
                    "id": ann_id,
                    "image_id": im["id"],
                    "category_id": g.class_index + 1,
                    "segmentation": g.polygons,
                    "bbox": [x0, y0, x1 - x0, y1 - y0],
                    "area": g.area,
                    "iscrowd": 0,
                }
            )
            ann_id += 1
    dt_anns = []
    size = {im["id"]: (im["height"], im["width"]) for im in images}
    for img_id, plist in preds.items():
        h, w = size[img_id]
        for p in plist:
            poly = _pred_polygon(p).reshape(-1).tolist()
            rle = mask_utils.merge(mask_utils.frPyObjects([poly], h, w))
            rle["counts"] = rle["counts"].decode("ascii")
            x0, y0, x1, y1 = p.bbox
            dt_anns.append(
                {
                    "image_id": img_id,
                    "category_id": p.class_index + 1,
                    "segmentation": rle,
                    "bbox": [x0, y0, x1 - x0, y1 - y0],
                    "score": float(p.score),
                }
            )

    out: dict = {}
    with contextlib.redirect_stdout(io.StringIO()):
        coco_gt = COCO()
        coco_gt.dataset = {"images": images, "annotations": gt_anns, "categories": categories}
        coco_gt.createIndex()
        coco_dt = coco_gt.loadRes(dt_anns) if dt_anns else None
    for iou_type in ("segm", "bbox"):
        if coco_dt is None:
            out[iou_type] = {"AP": 0.0, "AP50": 0.0, "AP75": 0.0, "perClassAP": {n: 0.0 for n in CLASSES}}
            continue
        with contextlib.redirect_stdout(io.StringIO()):
            ev = COCOeval(coco_gt, coco_dt, iou_type)
            ev.evaluate()
            ev.accumulate()
            ev.summarize()
        precision = ev.eval["precision"]  # [T, R, K, A, M]
        per_class = {}
        for k, name in enumerate(CLASSES):
            p = precision[:, :, k, 0, -1]
            p = p[p > -1]
            per_class[name] = round(float(p.mean()), 4) if p.size else None
        out[iou_type] = {
            "AP": round(float(ev.stats[0]), 4),
            "AP50": round(float(ev.stats[1]), 4),
            "AP75": round(float(ev.stats[2]), 4),
            "perClassAP": per_class,
        }
    return out
