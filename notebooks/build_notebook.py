"""Generates notebooks/train_layout_models.ipynb (kept as code so the notebook stays reviewable in diffs)."""

import json
from pathlib import Path

CELLS = [
    ("markdown", """# Document Layout Analyzer — YOLOv8-seg training (Colab, T4 GPU)

Trains the platform's layout model on **PubLayNet** and saves it to Google Drive:

| Model | Role in the pipeline | Output file |
|---|---|---|
| **YOLOv8-seg** | layout segmentation (text / title / list / table / figure, boxes + masks) | `yolov8_publaynet_seg.pt` |

Mask R-CNN is **not** trained here: it is planned future work (`docs/future-mask-rcnn.md`).

`Runtime → Change runtime type → T4 GPU`, then *Run all*. Copy the `.pt` **and** its `.json` manifest into
`models/weights/` of the project. Step 6 measures the acceptance metric (mIoU ≥ 0.75 on PubLayNet val)."""),
    ("code", r"""# 1. Environment
!nvidia-smi --query-gpu=name,memory.total --format=csv
!pip install -q ultralytics pycocotools pyarrow
import torch; print("CUDA:", torch.cuda.is_available())
from google.colab import drive
drive.mount('/content/drive')"""),
    ("code", r"""# 2. Get the training code: upload the project folder (at least backend/ and inference/) to Google Drive once
CODE = '/content/drive/MyDrive/document-layout-analyzer'
!rm -rf /content/dla && cp -r "$CODE" /content/dla
%cd /content/dla"""),
    ("code", r"""# 3. Parquet -> YOLO-seg + COCO (85/15 split, seed 42).
#    --oversample list=3 is the weak-class fix: training pages that contain a list are repeated 3x.
PARQUET = '/content/drive/MyDrive/training_set/training-set'
DATA = '/content/PubLayNet_YOLO'
!python -m inference.app.dataset.prepare_publaynet --parquet "$PARQUET" --out $DATA --val-ratio 0.15 --oversample list=3"""),
    ("code", r"""# 4. YOLOv8-seg. yolov8n-seg = fastest (deployed today); yolov8s-seg.pt gives more accuracy, mostly on `list`
#    (~2x training time, ~1.6x CPU latency).
!python -m inference.app.training.train_yolo --data $DATA/data.yaml --model yolov8n-seg.pt --epochs 60 --batch 16 --device 0 \
        --export-dir /content/weights"""),
    ("code", r"""# 5. Calibrate the `list` score gain on validation shard 1 (never used for the reported numbers) — pick the best mIoU
!pip install -q -r backend/requirements.txt
!mkdir -p /content/val && wget -q -nc -O /content/val/validation-00001.parquet \
   "https://huggingface.co/datasets/jordanparker6/publaynet/resolve/main/data/validation-00001-of-00008-55d49c1129bdb061.parquet"
for g in [1.0, 1.3, 1.6, 2.0, 2.5]:
    !python -m inference.app.eval.evaluate --yolo-weights /content/weights/yolov8_publaynet_seg.pt \
        --data /content/val/validation-00001.parquet --limit 500 --class-gain list={g} --out /content/val/gain_{g}.json"""),
    ("code", r"""# 6. Evaluate on the OFFICIAL PubLayNet validation shard 0 (pixel mIoU + COCO mask/box AP), write it into the manifest.
#    Set GAIN to the best value from step 5 and use the same value for DLA_YOLO_CLASS_GAIN when serving.
GAIN = 1.0
!wget -q -nc -O /content/val/validation-00000.parquet \
   "https://huggingface.co/datasets/jordanparker6/publaynet/resolve/main/data/validation-00000-of-00008-a39835b959a7216c.parquet"
!python -m inference.app.eval.evaluate --yolo-weights /content/weights/yolov8_publaynet_seg.pt \
    --data /content/val/validation-00000.parquet --class-gain list={GAIN} --update-manifest --gate 0.75"""),
    ("code", r"""# 7. Save to Drive + download
!mkdir -p /content/drive/MyDrive/dla_weights && cp -v /content/weights/* /content/drive/MyDrive/dla_weights/
from google.colab import files
for f in ['yolov8_publaynet_seg.pt', 'yolov8_publaynet_seg.json']:
    files.download(f'/content/weights/{f}')"""),
    ("markdown", """**Already have `best.pt` from the earlier run?** It is fully compatible — copy
`/content/runs/segment/DocumentLayoutAnalyzer/yolov8_segment_run/weights/best.pt` to `models/weights/yolov8_publaynet_seg.pt`."""),
]

def main() -> None:
    nb = {
        "nbformat": 4, "nbformat_minor": 0,
        "metadata": {"accelerator": "GPU", "colab": {"provenance": [], "gpuType": "T4"},
                     "kernelspec": {"name": "python3", "display_name": "Python 3"}},
        "cells": [
            {"cell_type": t, "metadata": {}, "source": src.splitlines(keepends=True),
             **({"outputs": [], "execution_count": None} if t == "code" else {})}
            for t, src in CELLS
        ],
    }
    out = Path(__file__).with_name("train_layout_models.ipynb")
    out.write_text(json.dumps(nb, indent=1), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()
