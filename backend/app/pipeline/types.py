"""Plain data types passed between pipeline stages (framework-agnostic)."""

from __future__ import annotations

from dataclasses import dataclass, field

LAYOUT_CLASSES: tuple[str, ...] = ("text", "title", "list", "table", "figure")

Quad = list[list[float]]  # 4 points [[x,y], ...] clockwise from top-left


@dataclass(frozen=True)
class BoundingBox:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    @property
    def width(self) -> float:
        return self.x_max - self.x_min

    @property
    def height(self) -> float:
        return self.y_max - self.y_min

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    @property
    def center(self) -> tuple[float, float]:
        return (self.x_min + self.x_max) / 2, (self.y_min + self.y_max) / 2

    def iou(self, other: BoundingBox) -> float:
        ix = max(0.0, min(self.x_max, other.x_max) - max(self.x_min, other.x_min))
        iy = max(0.0, min(self.y_max, other.y_max) - max(self.y_min, other.y_min))
        inter = ix * iy
        union = self.area + other.area - inter
        return inter / union if union > 0 else 0.0

    def intersection_over_self(self, other: BoundingBox) -> float:
        """Fraction of *this* box covered by `other`."""
        ix = max(0.0, min(self.x_max, other.x_max) - max(self.x_min, other.x_min))
        iy = max(0.0, min(self.y_max, other.y_max) - max(self.y_min, other.y_min))
        return (ix * iy) / self.area if self.area > 0 else 0.0

    def clip(self, width: int, height: int) -> BoundingBox:
        return BoundingBox(
            max(0.0, min(self.x_min, width)),
            max(0.0, min(self.y_min, height)),
            max(0.0, min(self.x_max, width)),
            max(0.0, min(self.y_max, height)),
        )

    def as_list(self) -> list[float]:
        return [round(self.x_min, 2), round(self.y_min, 2), round(self.x_max, 2), round(self.y_max, 2)]

    @staticmethod
    def from_quad(quad: Quad) -> BoundingBox:
        xs = [p[0] for p in quad]
        ys = [p[1] for p in quad]
        return BoundingBox(min(xs), min(ys), max(xs), max(ys))


@dataclass
class LayoutRegion:
    class_name: str
    confidence: float
    bbox: BoundingBox
    polygon: list[list[float]] | None = None  # mask contour in page pixel coords
    sources: dict = field(default_factory=dict)  # {"yolov8-seg": {"class": .., "conf": ..}, ...}
    reading_order: int = 0
    # filled by OCR stage
    text: str | None = None
    text_confidence: float | None = None


@dataclass
class OCRLine:
    text: str
    confidence: float
    quad: Quad
    region_index: int | None = None  # index into the page's region list, None = unassigned
    line_index: int = 0
    words: list[tuple[str, Quad]] = field(default_factory=list)  # recogniser-aligned word boxes

    @property
    def bbox(self) -> BoundingBox:
        return BoundingBox.from_quad(self.quad)


@dataclass
class PIIMatch:
    entity_type: str
    value: str
    start: int  # char offsets within the line text
    end: int
    confidence: float
    recognizer: str
    validated: bool = False
    line_index: int | None = None  # which OCRLine it came from (None = image-level, e.g. face/QR)
    quad: Quad | None = None  # image-space polygon to redact
    masked_value: str = ""


@dataclass
class PageResult:
    page_number: int
    width: int
    height: int
    regions: list[LayoutRegion]
    lines: list[OCRLine]
    entities: list[PIIMatch]
    timings_ms: dict[str, int] = field(default_factory=dict)
