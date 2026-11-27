"""Synthetic PubLayNet-style pages (text/title/list/table/figure) with YOLO-seg labels.

Used ONLY to build tiny smoke-test weights for offline end-to-end tests. Production weights
come from real PubLayNet training (notebooks/train_layout_models.ipynb).

    python scripts/synth_layout_dataset.py --out data/synth --n 60
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CLASSES = ["text", "title", "list", "table", "figure"]
WORDS = (
    "layout analysis document region model segmentation table figure page text detection mask network "
    "feature pyramid training evaluation dataset results method approach performance accuracy"
).split()


def _font(size: int) -> ImageFont.ImageFont:
    for p in ["C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def _sentence(n: int) -> str:
    return " ".join(random.choice(WORDS) for _ in range(n)).capitalize()


def make_page(w: int = 850, h: int = 1100) -> tuple[Image.Image, list[tuple[int, list[float]]]]:
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    boxes: list[tuple[int, list[float]]] = []
    y = random.randint(40, 80)
    margin = 60
    while y < h - 140:
        kind = random.choices(CLASSES, weights=[5, 2, 2, 1.5, 1.5])[0]
        x0, x1 = margin, w - margin
        if kind == "title":
            f = _font(random.randint(26, 34))
            txt = _sentence(random.randint(3, 6))
            d.text((x0, y), txt, font=f, fill="black")
            bb = d.textbbox((x0, y), txt, font=f)
            boxes.append((1, list(bb)))
            y = bb[3] + random.randint(18, 30)
        elif kind == "text":
            f = _font(16)
            top = y
            for _ in range(random.randint(3, 8)):
                d.text((x0, y), _sentence(random.randint(9, 13)), font=f, fill="black")
                y += 22
            boxes.append((0, [x0, top, x1, y]))
            y += random.randint(14, 26)
        elif kind == "list":
            f = _font(16)
            top = y
            for _ in range(random.randint(3, 6)):
                d.ellipse([x0 + 4, y + 7, x0 + 10, y + 13], fill="black")
                d.text((x0 + 22, y), _sentence(random.randint(5, 9)), font=f, fill="black")
                y += 24
            boxes.append((2, [x0, top, x1 - 120, y]))
            y += random.randint(14, 26)
        elif kind == "table":
            rows, cols = random.randint(3, 6), random.randint(3, 5)
            cw, rh = (x1 - x0) // cols, 30
            top = y
            for _r in range(rows):
                for c in range(cols):
                    d.rectangle([x0 + c * cw, y, x0 + (c + 1) * cw, y + rh], outline="black")
                    d.text((x0 + c * cw + 6, y + 6), random.choice(WORDS), font=_font(14), fill="black")
                y += rh
            boxes.append((3, [x0, top, x0 + cols * cw, y]))
            y += random.randint(18, 30)
        else:
            fh = random.randint(140, 260)
            fw = random.randint(250, x1 - x0)
            fx = x0 + random.randint(0, x1 - x0 - fw)
            col = tuple(random.randint(80, 220) for _ in range(3))
            d.rectangle([fx, y, fx + fw, y + fh], fill=col)
            for _ in range(6):
                px, py = random.randint(fx, fx + fw - 20), random.randint(y, y + fh - 20)
                d.ellipse([px, py, px + 20, py + 20], fill=(30, 30, 30))
            boxes.append((4, [fx, y, fx + fw, y + fh]))
            y += fh + random.randint(18, 30)
    return im, [(c, b) for c, b in boxes if b[3] < h]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/synth")
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    random.seed(args.seed)
    out = Path(args.out)
    coco = {
        s: {"images": [], "annotations": [], "categories": [{"id": i + 1, "name": c} for i, c in enumerate(CLASSES)]}
        for s in ("train", "val")
    }
    ann_id = 1
    for i in range(args.n):
        split = "val" if i % 6 == 0 else "train"
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)
        im, boxes = make_page()
        w, h = im.size
        name = f"synth_{i:04d}"
        im.save(out / "images" / split / f"{name}.jpg", quality=92)
        lines = []
        coco[split]["images"].append({"id": i, "file_name": f"{name}.jpg", "width": w, "height": h})
        for c, (x0, y0, x1, y1) in boxes:
            poly = [x0, y0, x1, y0, x1, y1, x0, y1]
            lines.append(f"{c} " + " ".join(f"{poly[k] / (w if k % 2 == 0 else h):.6f}" for k in range(8)))
            coco[split]["annotations"].append(
                {
                    "id": ann_id,
                    "image_id": i,
                    "category_id": c + 1,
                    "bbox": [x0, y0, x1 - x0, y1 - y0],
                    "area": (x1 - x0) * (y1 - y0),
                    "segmentation": [poly],
                    "iscrowd": 0,
                }
            )
            ann_id += 1
        (out / "labels" / split / f"{name}.txt").write_text("\n".join(lines))
    for s in ("train", "val"):
        (out / f"coco_{s}.json").write_text(json.dumps(coco[s]))
    (out / "data.yaml").write_text(
        f"path: {out.resolve().as_posix()}\ntrain: images/train\nval: images/val\nnames:\n"
        + "".join(f"  {i}: {c}\n" for i, c in enumerate(CLASSES))
    )
    print(f"Wrote {args.n} synthetic pages to {out}")


if __name__ == "__main__":
    main()
