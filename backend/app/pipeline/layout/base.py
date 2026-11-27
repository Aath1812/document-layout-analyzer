"""Layout-engine interface and shared post-processing."""

from __future__ import annotations

from abc import ABC, abstractmethod

import cv2
import numpy as np

from app.pipeline.types import LAYOUT_CLASSES, BoundingBox, LayoutRegion


class LayoutEngine(ABC):
    name: str = "base"
    version: str = "unknown"

    @abstractmethod
    def predict(self, image: np.ndarray, conf: float) -> list[LayoutRegion]:
        """Return regions in page pixel coordinates for a BGR image."""

    def info(self) -> dict:
        return {"name": self.name, "version": self.version, "classes": list(LAYOUT_CLASSES)}


def mask_to_polygon(
    mask: np.ndarray, offset: tuple[int, int] = (0, 0), max_points: int = 64
) -> list[list[float]] | None:
    """Largest external contour of a binary mask, simplified to <= max_points vertices."""
    mask_u8 = (mask > 0).astype(np.uint8)
    contours, _ = cv2.findContours(mask_u8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    eps = 0.002 * cv2.arcLength(c, True)
    approx = cv2.approxPolyDP(c, eps, True)
    while len(approx) > max_points:
        eps *= 1.5
        approx = cv2.approxPolyDP(c, eps, True)
    if len(approx) < 3:
        return None
    ox, oy = offset
    return [[float(p[0][0] + ox), float(p[0][1] + oy)] for p in approx]


def class_aware_nms(regions: list[LayoutRegion], iou_thr: float = 0.5) -> list[LayoutRegion]:
    """Suppress duplicates; also suppress cross-class near-duplicates (layout regions should not stack)."""
    kept: list[LayoutRegion] = []
    for r in sorted(regions, key=lambda r: r.confidence, reverse=True):
        dup = False
        for k in kept:
            iou = r.bbox.iou(k.bbox)
            if (k.class_name == r.class_name and iou > iou_thr) or iou > 0.85:
                dup = True
                break
            # a small region almost entirely inside a same-class bigger one is redundant
            if k.class_name == r.class_name and r.bbox.intersection_over_self(k.bbox) > 0.9:
                dup = True
                break
        if not dup:
            kept.append(r)
    return kept


def assign_reading_order(regions: list[LayoutRegion], page_width: int) -> list[LayoutRegion]:
    """Column-aware reading order: full-width blocks split the page into bands; inside a band,
    the left column is read before the right column."""
    if not regions:
        return regions
    full = [r for r in regions if r.bbox.width >= 0.55 * page_width]
    narrow = [r for r in regions if r.bbox.width < 0.55 * page_width]
    ordered: list[LayoutRegion] = []
    band_top = -1.0
    for f in sorted(full, key=lambda r: r.bbox.y_min) + [None]:  # type: ignore[list-item]
        band_bottom = f.bbox.y_min if f is not None else float("inf")
        band = [r for r in narrow if band_top <= r.bbox.center[1] < band_bottom]
        left = sorted([r for r in band if r.bbox.center[0] < page_width / 2], key=lambda r: r.bbox.y_min)
        right = sorted([r for r in band if r.bbox.center[0] >= page_width / 2], key=lambda r: r.bbox.y_min)
        ordered.extend(left + right)
        if f is not None:
            ordered.append(f)
            band_top = f.bbox.center[1]
    seen = {id(r) for r in ordered}
    ordered.extend(r for r in regions if id(r) not in seen)
    for i, r in enumerate(ordered):
        r.reading_order = i
    return ordered


def normalise_class(name: str) -> str | None:
    n = name.strip().lower()
    aliases = {
        "paragraph": "text",
        "plain text": "text",
        "section-header": "title",
        "header": "title",
        "list-item": "list",
        "picture": "figure",
        "image": "figure",
    }
    n = aliases.get(n, n)
    return n if n in LAYOUT_CLASSES else None


def box_from_xyxy(xyxy, w: int, h: int) -> BoundingBox:  # noqa: ANN001
    x0, y0, x1, y1 = (float(v) for v in xyxy)
    return BoundingBox(x0, y0, x1, y1).clip(w, h)
