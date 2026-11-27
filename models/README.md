# Model weights

The backend loads layout models from `models/weights/` (override with `DLA_MODELS_DIR`). Weights are not
committed to git.

Mask R-CNN is not part of the current codebase. Its planned design is in `docs/future-mask-rcnn.md`.

| File | Engine | How to get it |
|---|---|---|
| `yolov8_publaynet_seg.pt` | `yolo` (the layout engine, required) | Colab: `notebooks/train_layout_models.ipynb` step 4, **or** copy the `best.pt` from the baseline run (`/content/runs/segment/DocumentLayoutAnalyzer/yolov8_segment_run/weights/best.pt`) and rename it |

Each training script also writes a `*.json` manifest (sha256, epochs, metrics) next to the weights; the
`/api/v1/models` endpoint and the **Models** page display them.

The YOLO engine refuses weights whose class names are not the PubLayNet classes
(`text, title, list, table, figure`), so a generic COCO `yolov8n-seg.pt` cannot be loaded by mistake.

`models/weights/smoke/` (optional, git-ignored) holds tiny CPU-trained weights built from synthetic pages by
`scripts/synth_layout_dataset.py` — only for offline end-to-end tests, not for real documents:

```bash
python scripts/synth_layout_dataset.py --out data/synth --n 72
python -m inference.app.training.train_yolo --data data/synth/data.yaml --epochs 12 --device cpu --workers 0 \
       --export-dir models/weights/smoke --export-name yolov8_smoke_seg.pt --dataset synthetic
DLA_YOLO_WEIGHTS=smoke/yolov8_smoke_seg.pt uvicorn app.main:app
```
