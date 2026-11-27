"""Fine-tune YOLOv8-seg on PubLayNet (YOLO format from prepare_publaynet.py) and export the
weights the backend loads (`models/weights/yolov8_publaynet_seg.pt`) plus a manifest.

    python -m inference.app.training.train_yolo --data /content/PubLayNet_YOLO/data.yaml --epochs 40 --model yolov8s-seg.pt
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> None:
    from ultralytics import YOLO

    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--model", default="yolov8n-seg.pt", help="yolov8n-seg.pt (fast) | yolov8s-seg.pt (better)")
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--device", default="0")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--project", default="DocumentLayoutAnalyzer")
    ap.add_argument("--name", default="yolov8_segment_run")
    ap.add_argument("--export-dir", default="models/weights")
    ap.add_argument("--export-name", default="yolov8_publaynet_seg.pt")
    ap.add_argument("--dataset", default="PubLayNet")
    args = ap.parse_args()

    model = YOLO(args.model)
    model.train(
        data=args.data,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        workers=args.workers,
        project=args.project,
        name=args.name,
        exist_ok=True,
        # documents are not natural images: no flips/rotations that break reading layout
        fliplr=0.0,
        flipud=0.0,
        degrees=0.0,
        mosaic=0.5,
        close_mosaic=max(1, args.epochs // 5),
        patience=max(10, args.epochs // 3),
        plots=True,
    )
    best = Path(model.trainer.best)
    metrics = model.val(data=args.data, imgsz=args.imgsz, device=args.device, split="val", plots=False)
    names = model.names
    summary = {
        "box_mAP50": float(metrics.box.map50),
        "box_mAP50_95": float(metrics.box.map),
        "mask_mAP50": float(metrics.seg.map50),
        "mask_mAP50_95": float(metrics.seg.map),
        "per_class_mask_mAP50_95": {
            names[int(c)]: float(v)
            for c, v in zip(metrics.seg.ap_class_index, metrics.seg.maps[metrics.seg.ap_class_index])
        },
    }
    out_dir = Path(args.export_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / args.export_name
    shutil.copy2(best, target)
    # per-epoch losses from ultralytics' results.csv -> loss chart on the Model evaluation page
    history = []
    results_csv = Path(model.trainer.save_dir) / "results.csv"
    if results_csv.exists():
        import csv

        with results_csv.open() as f:
            for row in csv.DictReader(f):
                row = {k.strip(): v for k, v in row.items()}
                parts = [float(row[k]) for k in row if k.startswith("train/") and k.endswith("_loss") and row[k]]
                history.append(
                    {
                        "epoch": int(float(row["epoch"])),
                        "loss": round(sum(parts), 5),
                        "mask_mAP50": float(row.get("metrics/mAP50(M)") or 0),
                    }
                )
    manifest = {
        "name": "yolov8-seg-publaynet",
        "engine": "yolo",
        "framework": "ultralytics",
        "architecture": f"YOLOv8-seg ({Path(args.model).stem})",
        "history": history,
        "file": target.name,
        "sha256": sha256(target),
        "base": args.model,
        "epochs": args.epochs,
        "imgsz": args.imgsz,
        "classes": list(names.values()),
        "metrics": summary,
        "createdAt": datetime.now(UTC).isoformat(),
        "dataset": args.dataset,
    }
    (out_dir / f"{target.stem}.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
