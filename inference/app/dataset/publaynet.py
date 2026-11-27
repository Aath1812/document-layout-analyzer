"""Readers that turn any of the three PubLayNet layouts used by this project into one stream of samples.

* parquet   — the Hugging Face PubLayNet export (columns: id, image{bytes}, annotations[...]); this is the
              format of the Colab notebook's `training-set` file and of the official validation shards.
* coco      — a COCO json + image folder (official PubLayNet release, `prepare_publaynet.py` output).
* yolo      — images/<split> + labels/<split> polygon files (the Colab notebook's working copy).

Class mapping (spec §10.3): {0: text, 1: title, 2: list, 3: table, 4: figure}; COCO category id = index + 1.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

CLASSES: tuple[str, ...] = ("text", "title", "list", "table", "figure")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")


@dataclass
class GroundTruth:
    class_index: int  # 0..4
    polygons: list[list[float]]  # flat [x0, y0, x1, y1, ...] lists in pixel coordinates
    bbox: tuple[float, float, float, float]  # x_min, y_min, x_max, y_max

    @property
    def area(self) -> float:
        return max(0.0, self.bbox[2] - self.bbox[0]) * max(0.0, self.bbox[3] - self.bbox[1])


@dataclass
class Sample:
    image_id: str
    image: np.ndarray  # BGR uint8
    annotations: list[GroundTruth] = field(default_factory=list)

    @property
    def size(self) -> tuple[int, int]:
        h, w = self.image.shape[:2]
        return w, h


def _decode(data: bytes) -> np.ndarray:
    from PIL import Image

    rgb = np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))
    return np.ascontiguousarray(rgb[:, :, ::-1])


def _gt_from_coco_ann(cat: int, seg, bbox) -> GroundTruth | None:  # noqa: ANN001
    """Build a GroundTruth from COCO-style fields (category id 1..5, polygon list, [x, y, w, h])."""
    if cat is None or not 1 <= int(cat) <= len(CLASSES):
        return None
    polys: list[list[float]] = []
    if seg is not None and not isinstance(seg, dict):
        for p in seg:
            p = [float(v) for v in p]
            if len(p) >= 6:
                polys.append(p)
    if not polys and bbox is not None and len(bbox) == 4:
        x, y, w, h = (float(v) for v in bbox)
        polys = [[x, y, x + w, y, x + w, y + h, x, y + h]]
    if not polys:
        return None
    xs = [v for p in polys for v in p[0::2]]
    ys = [v for p in polys for v in p[1::2]]
    return GroundTruth(int(cat) - 1, polys, (min(xs), min(ys), max(xs), max(ys)))


def iter_parquet(paths: list[Path]) -> Iterator[Sample]:
    import pyarrow.parquet as pq

    for path in paths:
        pf = pq.ParquetFile(path)
        for batch in pf.iter_batches(batch_size=64):
            for row in batch.to_pylist():
                img = (row.get("image") or {}).get("bytes")
                if not img:
                    continue
                anns = [
                    g
                    for a in row.get("annotations") or []
                    if (g := _gt_from_coco_ann(a.get("category_id"), a.get("segmentation"), a.get("bbox")))
                ]
                yield Sample(str(row.get("id")), _decode(img), anns)


def iter_coco(ann_file: Path, image_dir: Path) -> Iterator[Sample]:
    data = json.loads(ann_file.read_text(encoding="utf-8"))
    by_image: dict[int, list] = {}
    for a in data["annotations"]:
        by_image.setdefault(a["image_id"], []).append(a)
    for im in data["images"]:
        anns = [
            g
            for a in by_image.get(im["id"], [])
            if (g := _gt_from_coco_ann(a["category_id"], a.get("segmentation"), a.get("bbox")))
        ]
        yield Sample(str(im["id"]), _decode((image_dir / im["file_name"]).read_bytes()), anns)


def iter_yolo(root: Path, split: str = "val") -> Iterator[Sample]:
    img_dir, lbl_dir = root / "images" / split, root / "labels" / split
    for img_path in sorted(p for p in img_dir.iterdir() if p.suffix.lower() in IMAGE_EXTS):
        image = _decode(img_path.read_bytes())
        h, w = image.shape[:2]
        anns: list[GroundTruth] = []
        lbl = lbl_dir / f"{img_path.stem}.txt"
        if lbl.exists():
            for line in lbl.read_text().splitlines():
                v = line.split()
                if len(v) < 7:
                    continue
                pts = np.asarray(v[1:], dtype=float).reshape(-1, 2) * [w, h]
                flat = pts.reshape(-1).tolist()
                anns.append(
                    GroundTruth(int(v[0]), [flat], (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()))
                )
        yield Sample(img_path.stem, image, anns)


def iter_samples(data: str, split: str = "val", limit: int = 0) -> Iterator[Sample]:
    """Auto-detect the dataset layout from `data` and stream at most `limit` samples (0 = all)."""
    p = Path(data)
    if p.is_file() and p.suffix == ".json":
        it = iter_coco(p, p.parent / "images" / split if (p.parent / "images" / split).is_dir() else p.parent)
    elif p.is_dir() and (p / "images" / split).is_dir() and (p / "labels" / split).is_dir():
        it = iter_yolo(p, split)
    elif p.is_dir() and (p / f"coco_{split}.json").exists():
        it = iter_coco(p / f"coco_{split}.json", p / "images" / split)
    elif p.is_dir():
        it = iter_parquet(sorted(p.glob("*.parquet")))
    else:  # a parquet file, with or without extension (the Colab `training-set` file has none)
        it = iter_parquet([p])
    for i, s in enumerate(it):
        if limit and i >= limit:
            return
        yield s
