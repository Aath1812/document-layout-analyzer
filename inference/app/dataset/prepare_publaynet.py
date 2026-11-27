"""Convert the PubLayNet parquet export (columns: id, image{bytes}, annotations[...]) into
   * YOLO-seg format   (images/{train,val}, labels/{train,val}, data.yaml)  -> YOLOv8 training
   * COCO json format  (coco_{train,val}.json)                               -> official COCO evaluation

This is the extraction layer from the project's Colab notebook, made reusable and deterministic.

    python -m inference.app.dataset.prepare_publaynet --parquet /content/drive/MyDrive/training_set/training-set \
        --out /content/PubLayNet_YOLO --val-ratio 0.15 --oversample list=3

`--oversample list=3` is the training-side weak-class fix (docs/evaluation.md). Every *training* page that
contains a `list` instance is written 3 times in total (repeat-factor sampling), so the rare class (about 1-2 %
of instances) is seen more often. Validation pages are never repeated, so the metrics stay unbiased.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import random
import shutil
from pathlib import Path

CLASSES = ["text", "title", "list", "table", "figure"]  # PubLayNet category ids 1..5


def parse_oversample(spec: str) -> dict[int, int]:
    """'list=3,title=2' -> {2: 3, 1: 2} (class index -> total copies of a training page containing that class)."""
    out: dict[int, int] = {}
    for part in filter(None, (p.strip() for p in spec.split(","))):
        name, _, n = part.partition("=")
        if name not in CLASSES or not n.isdigit() or int(n) < 1:
            raise SystemExit(f"--oversample: bad entry {part!r}")
        out[CLASSES.index(name)] = int(n)
    return out


def _link_or_copy(src: Path, dst: Path) -> None:
    try:
        os.link(src, dst)  # no extra disk space where hard links are supported
    except OSError:
        shutil.copy2(src, dst)


def main() -> None:
    import pyarrow.parquet as pq
    from PIL import Image
    from tqdm import tqdm

    ap = argparse.ArgumentParser()
    ap.add_argument("--parquet", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--val-ratio", type=float, default=0.15)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--limit", type=int, default=0, help="0 = all rows")
    ap.add_argument("--oversample", default="", help="repeat training pages containing a class, e.g. list=3")
    args = ap.parse_args()
    repeats = parse_oversample(args.oversample)
    extra_copies = 0

    out = Path(args.out)
    for s in ("train", "val"):
        (out / "images" / s).mkdir(parents=True, exist_ok=True)
        (out / "labels" / s).mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)  # nosec B311 - reproducible train/val split, not security
    coco = {
        s: {"images": [], "annotations": [], "categories": [{"id": i + 1, "name": c} for i, c in enumerate(CLASSES)]}
        for s in ("train", "val")
    }
    ann_id, img_num, skipped = 1, 0, 0

    pf = pq.ParquetFile(args.parquet)
    for batch in pf.iter_batches(batch_size=150):
        for row in tqdm(batch.to_pylist(), desc="Converting"):
            if args.limit and img_num >= args.limit:
                break
            image = row.get("image") or {}
            if not image.get("bytes"):
                skipped += 1
                continue
            split = "train" if rng.random() >= args.val_ratio else "val"
            try:
                img = Image.open(io.BytesIO(image["bytes"])).convert("RGB")
            except Exception:  # noqa: BLE001
                skipped += 1
                continue
            w, h = img.size
            stem = str(row.get("id", img_num))
            img.save(out / "images" / split / f"{stem}.jpg", "JPEG", quality=95)
            coco[split]["images"].append({"id": img_num, "file_name": f"{stem}.jpg", "width": w, "height": h})
            yolo_lines = []
            for a in row.get("annotations") or []:
                cat = a.get("category_id")
                if cat is None or not 1 <= int(cat) <= 5:
                    continue
                seg = a.get("segmentation")
                bbox = a.get("bbox")
                pts: list[float] = []
                if seg is not None and len(seg) > 0 and len(seg[0]) >= 6:
                    pts = [float(p) for p in seg[0]]
                elif bbox is not None and len(bbox) == 4:
                    x, y, bw, bh = (float(v) for v in bbox)
                    pts = [x, y, x + bw, y, x + bw, y + bh, x, y + bh]
                if not pts:
                    continue
                xs, ys = pts[0::2], pts[1::2]
                bx = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
                norm = " ".join(f"{min(max(pts[k] / (w if k % 2 == 0 else h), 0), 1):.6f}" for k in range(len(pts)))
                yolo_lines.append(f"{int(cat) - 1} {norm}")
                coco[split]["annotations"].append(
                    {
                        "id": ann_id,
                        "image_id": img_num,
                        "category_id": int(cat),
                        "bbox": bx,
                        "area": float(a.get("area") or bx[2] * bx[3]),
                        "segmentation": [pts],
                        "iscrowd": 0,
                    }
                )
                ann_id += 1
            (out / "labels" / split / f"{stem}.txt").write_text("\n".join(yolo_lines))
            if split == "train" and repeats:
                present = {int(line.split(" ", 1)[0]) for line in yolo_lines}
                copies = max((repeats.get(c, 1) for c in present), default=1)
                for k in range(1, copies):  # YOLO training only; the COCO json keeps one entry per page
                    for sub, ext in (("images", "jpg"), ("labels", "txt")):
                        _link_or_copy(
                            out / sub / "train" / f"{stem}.{ext}", out / sub / "train" / f"{stem}_rep{k}.{ext}"
                        )
                    extra_copies += 1
            img_num += 1

    for s in ("train", "val"):
        (out / f"coco_{s}.json").write_text(json.dumps(coco[s]))
    (out / "data.yaml").write_text(
        f"path: {out.resolve().as_posix()}\ntrain: images/train\nval: images/val\nnames:\n"
        + "".join(f"  {i}: {c}\n" for i, c in enumerate(CLASSES))
    )
    print(f"Converted {img_num} pages ({skipped} skipped) -> {out}")
    if repeats:
        print(f"Oversampling {args.oversample}: {extra_copies} extra training copies")
    print({s: (len(coco[s]["images"]), len(coco[s]["annotations"])) for s in coco})


if __name__ == "__main__":
    main()
