"""Benchmark a layout engine on a PubLayNet split: mIoU + COCO AP/AP50/AP75 (BR-009, TR-011, TEST-018).

    # official PubLayNet validation shard (Hugging Face parquet), 500 pages, the deployed YOLOv8 model
    python -m inference.app.eval.evaluate --engine yolo --data data/raw/publaynet/validation-00000.parquet \
        --limit 500 --update-manifest

    # weak-class fix: evaluate with the calibrated class-score gain (docs/evaluation.md)
    python -m inference.app.eval.evaluate --data data/raw/publaynet/validation-00000.parquet --class-gain list=1.8

    # the Colab working copy (YOLO polygon labels) or a COCO json both work for --data
    python -m inference.app.eval.evaluate --data /content/PubLayNet_YOLO --split val

The report is written to data/evaluation/<engine>_<weights>.json. With --update-manifest the metrics are
merged into the weights' manifest (models/weights/<name>.json), which the API's model registry syncs
into the `models` table and the UI's Model Evaluation page charts. --gate makes the command exit non-zero
when mIoU is below the target (OBJ-002: mIoU >= 0.75), so a deploy can block a weaker model.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from inference.app.dataset.publaynet import CLASSES, iter_samples
from inference.app.engine import ROOT, build_engine, resolve_device
from inference.app.eval.metrics import MIoUAccumulator, Prediction, coco_evaluate

TARGET_MIOU = 0.75  # OBJ-002 baseline; W6-W7 gate is 0.70


def evaluate(
    engine_name: str,
    data: str,
    *,
    split: str = "val",
    limit: int = 0,
    conf_ap: float = 0.05,
    conf_miou: float = 0.35,
    device: str = "auto",
    yolo_weights: str | None = None,
    imgsz: int = 640,
    class_gain: dict[str, float] | None = None,
    progress: bool = True,
) -> dict:
    engine = build_engine(engine_name, yolo_weights=yolo_weights, device=device, imgsz=imgsz, class_gain=class_gain)
    class_index = {n: i for i, n in enumerate(CLASSES)}
    acc = MIoUAccumulator()
    images, gts, preds = [], {}, {}
    latencies: list[float] = []
    gt_counts, pred_counts = Counter(), Counter()

    t_all = time.perf_counter()
    for n, sample in enumerate(iter_samples(data, split=split, limit=limit)):
        h, w = sample.image.shape[:2]
        t0 = time.perf_counter()
        regions = engine.predict(sample.image, conf_ap)
        latencies.append(time.perf_counter() - t0)
        plist = [
            Prediction(
                class_index[r.class_name],
                r.confidence,
                (r.bbox.x_min, r.bbox.y_min, r.bbox.x_max, r.bbox.y_max),
                r.polygon,
            )
            for r in regions
            if r.class_name in class_index
        ]
        images.append({"id": n, "width": w, "height": h, "file_name": sample.image_id})
        gts[n], preds[n] = sample.annotations, plist
        acc.add(h, w, sample.annotations, plist, conf_miou)
        gt_counts.update(CLASSES[g.class_index] for g in sample.annotations)
        pred_counts.update(CLASSES[p.class_index] for p in plist if p.score >= conf_miou)
        if progress and (n + 1) % 50 == 0:
            print(f"  {n + 1} pages, {np.mean(latencies) * 1000:.0f} ms/page", file=sys.stderr, flush=True)
    if not images:
        raise SystemExit(f"No samples found in {data!r} (split={split})")

    coco = coco_evaluate(images, gts, preds)
    miou = acc.result()
    lat = np.asarray(latencies) * 1000
    total_gt = sum(gt_counts.values()) or 1
    total_pred = sum(pred_counts.values()) or 1
    return {
        "engine": engine_name,
        "modelVersion": engine.version,
        "classGain": engine.class_gain,
        "dataset": {"source": str(data), "split": split, "pages": len(images), "instances": sum(gt_counts.values())},
        "protocol": {
            "mIoU": f"per-class pixel IoU summed over the split, predictions with score >= {conf_miou}",
            "AP": f"pycocotools COCOeval, IoU 0.50:0.95, maxDets 100 (official COCO protocol), predictions with score >= {conf_ap}",
        },
        "mIoU": miou["mIoU"],
        "perClassIoU": miou["perClassIoU"],
        "segm": coco["segm"],
        "bbox": coco["bbox"],
        "mask_AP": coco["segm"]["AP"],
        "mask_AP50": coco["segm"]["AP50"],
        "mask_AP75": coco["segm"]["AP75"],
        "box_AP": coco["bbox"]["AP"],
        "box_AP50": coco["bbox"]["AP50"],
        "box_AP75": coco["bbox"]["AP75"],
        "classDistribution": {c: round(gt_counts[c] / total_gt, 4) for c in CLASSES},
        "predictedDistribution": {c: round(pred_counts[c] / total_pred, 4) for c in CLASSES},
        "latencyMs": {
            "mean": round(float(lat.mean()), 1),
            "p50": round(float(np.percentile(lat, 50)), 1),
            "p95": round(float(np.percentile(lat, 95)), 1),
        },
        "device": resolve_device(device),
        "target": {"mIoU": TARGET_MIOU, "passed": miou["mIoU"] >= TARGET_MIOU},
        "evaluatedAt": datetime.now(UTC).isoformat(),
        "wallSeconds": round(time.perf_counter() - t_all, 1),
    }


def update_manifest(weights: Path, report: dict) -> Path:
    """Merge the evaluation into <weights>.json so the model registry / UI pick it up."""
    manifest_path = weights.with_suffix(".json")
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {"name": weights.stem, "weights": weights.name, "classes": list(CLASSES)}
    )
    evaluation = {
        k: report[k]
        for k in (
            "mIoU",
            "perClassIoU",
            "segm",
            "bbox",
            "dataset",
            "protocol",
            "latencyMs",
            "device",
            "target",
            "evaluatedAt",
            "modelVersion",
            "classGain",
        )
    }
    manifest.setdefault("evaluations", [])
    manifest["evaluations"] = [
        e for e in manifest["evaluations"] if e.get("dataset", {}).get("source") != report["dataset"]["source"]
    ] + [evaluation]
    manifest["evaluation"] = evaluation  # latest, shown by the UI
    manifest["classDistribution"] = report["classDistribution"]  # drift baseline (spec §14)
    metrics = manifest.setdefault("metrics", {})
    metrics.update(
        {
            "mIoU": report["mIoU"],
            "mask_AP": report["mask_AP"],
            "mask_AP50": report["mask_AP50"],
            "mask_AP75": report["mask_AP75"],
            "box_AP": report["box_AP"],
            "box_AP50": report["box_AP50"],
            "box_AP75": report["box_AP75"],
        }
    )
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest_path


def parse_gain(spec: str) -> dict[str, float]:
    """'list=1.8,title=1.1' -> {'list': 1.8, 'title': 1.1}"""
    out: dict[str, float] = {}
    for part in filter(None, (p.strip() for p in spec.split(","))):
        name, _, val = part.partition("=")
        if name not in CLASSES or not val:
            raise SystemExit(f"--class-gain: bad entry {part!r} (classes: {', '.join(CLASSES)})")
        out[name] = float(val)
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", choices=["yolo"], default="yolo")
    ap.add_argument("--data", required=True, help="parquet file/dir, YOLO dataset dir, or COCO json")
    ap.add_argument("--split", default="val")
    ap.add_argument("--limit", type=int, default=0, help="max pages (0 = all)")
    ap.add_argument("--yolo-weights")
    ap.add_argument(
        "--class-gain",
        default="",
        help="per-class score gain before NMS, e.g. list=1.8,title=1.0 (default: none)",
    )
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--conf-ap", type=float, default=0.05, help="score floor for COCO AP (low, as in COCO)")
    ap.add_argument("--conf-miou", type=float, default=0.35, help="deployment threshold used for mIoU")
    ap.add_argument("--out", help="report path (default data/evaluation/<engine>_<model>.json)")
    ap.add_argument("--update-manifest", action="store_true", help="write metrics into the weights' manifest")
    ap.add_argument("--gate", type=float, default=None, help="exit 1 if mIoU is below this value")
    args = ap.parse_args()

    report = evaluate(
        args.engine,
        args.data,
        split=args.split,
        limit=args.limit,
        conf_ap=args.conf_ap,
        conf_miou=args.conf_miou,
        device=args.device,
        yolo_weights=args.yolo_weights,
        imgsz=args.imgsz,
        class_gain=parse_gain(args.class_gain),
    )
    out = (
        Path(args.out)
        if args.out
        else (ROOT / "data" / "evaluation" / f"{args.engine}_{report['modelVersion'].replace('@', '_')}.json")
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(
        f"\n{args.engine}  {report['modelVersion']}  on {report['dataset']['pages']} pages "
        f"({report['dataset']['instances']} instances)"
    )
    print(f"{'class':8s} {'IoU':>7s} {'mask AP':>8s} {'box AP':>8s}")
    for c in CLASSES:
        iou_c = report["perClassIoU"][c]
        print(
            f"{c:8s} {f'{iou_c:.3f}' if iou_c is not None else '   n/a':>7s} "
            f"{report['segm']['perClassAP'][c] or 0:8.3f} {report['bbox']['perClassAP'][c] or 0:8.3f}"
        )
    print(
        f"\nmIoU          {report['mIoU']:.4f}   (target >= {TARGET_MIOU}: "
        f"{'PASS' if report['target']['passed'] else 'FAIL'})"
    )
    print(f"mask AP/50/75 {report['mask_AP']:.4f} / {report['mask_AP50']:.4f} / {report['mask_AP75']:.4f}")
    print(f"box  AP/50/75 {report['box_AP']:.4f} / {report['box_AP50']:.4f} / {report['box_AP75']:.4f}")
    print(
        f"latency       mean {report['latencyMs']['mean']} ms, p95 {report['latencyMs']['p95']} ms "
        f"on {report['device']}"
    )
    print(f"report        {out}")

    if args.update_manifest:
        w = Path(args.yolo_weights or ROOT / "models/weights/yolov8_publaynet_seg.pt")
        print(f"manifest      {update_manifest(w, report)}")
    if args.gate is not None and report["mIoU"] < args.gate:
        print(f"GATE FAILED: mIoU {report['mIoU']:.4f} < {args.gate}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
