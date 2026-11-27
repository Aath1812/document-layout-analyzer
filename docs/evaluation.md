# Model evaluation (spec BR-009, TR-011, TEST-018, OBJ-002)

The acceptance metric is **mean Intersection-over-Union ≥ 0.75** on PubLayNet validation data.
COCO mask/box AP is reported next to it.

## Protocol

| Item | Value |
|---|---|
| Data | Official PubLayNet **validation** split, shard 0 (`jordanparker6/publaynet`, `data/validation-00000-of-00008-a39835b959a7216c.parquet`). This data was never used for training. |
| Size | 1,406 pages, 16,023 ground-truth instances |
| mIoU | Per class, the predicted and ground-truth masks are rasterised per page. Intersections and unions are **summed over the whole split**, then `IoU_c = ΣI / ΣU`. mIoU is the mean over the 5 classes. Predictions use the deployment threshold (score ≥ 0.35). |
| AP | `pycocotools.COCOeval`, IoU 0.50:0.95, official `maxDets = 100`, score floor 0.05. Reported for `segm` and `bbox`. |
| Code | `inference/app/eval/metrics.py` (unit-tested in `backend/tests/unit/test_eval_metrics.py`) and `inference/app/eval/evaluate.py` |

```bash
python -m inference.app.eval.evaluate --engine yolo \
    --data data/raw/publaynet/validation-00000.parquet --update-manifest --gate 0.75
```

`--update-manifest` writes the results into `models/weights/<weights>.json`. The API's model registry and the
**Model evaluation** page read them from there. `--gate` exits 1 below the target, so CI or deploy stops.

## Results — YOLOv8n-seg, 40 epochs (Colab T4, `yolov8_publaynet_seg@a8d192030bfa`)

| Metric | Value | Target |
|---|---|---|
| **mIoU** | **0.807** | ≥ 0.75 ✅ |
| Mask AP / AP50 / AP75 | 0.702 / 0.857 / 0.745 | — |
| Box AP / AP50 / AP75 | 0.736 / 0.865 / 0.782 | — |
| CPU latency per page (mean / p95) | 101 ms / 166 ms | — |

| Class | Pixel IoU | Mask AP | Box AP |
|---|---|---|---|
| text | 0.945 | 0.850 | 0.874 |
| title | 0.861 | 0.604 | 0.707 |
| list | 0.576 | 0.379 | 0.429 |
| table | 0.861 | 0.885 | 0.884 |
| figure | 0.793 | 0.790 | 0.786 |

## Weak-class fix: `list` (served configuration)

**Root cause.** `list` is rare. The official PubLayNet *train* shard 0 has 1,614 pages with only **4** list
instances, against 11,671 text instances. A one-stage detector then scores list blocks a little below `text`,
so they are labelled `text` or dropped. On the calibration shard the model predicted list for 1.22 % of
instances, while the ground truth has 1.61 %.

**Fix 1: class-score calibration (deployed).** Before the per-anchor argmax and NMS, the raw sigmoid score of
`list` is multiplied by a gain (`YoloLayoutEngine(class_gain=...)`, `DLA_YOLO_CLASS_GAIN`, default
`{"list": 1.6}`). This is prior-shift correction for an under-represented class. Training is unchanged.

| Calibration on val **shard 1**, first 500 pages (`data/evaluation/class_gain_calibration_a8d192030bfa.json`) | gain 1.0 | 1.3 | **1.6** | 2.0 |
|---|---|---|---|---|
| list IoU | 0.616 | 0.637 | **0.678** | 0.652 |
| mIoU | 0.829 | 0.833 | **0.841** | 0.836 |

The gain was chosen on shard 1 only. The result on the untouched official shard 0 (all 1,406 pages):

| Metric (val shard 0) | gain 1.0 (before) | gain 1.6 (served) |
|---|---|---|
| **list IoU** | 0.576 | **0.618** |
| **mIoU** | 0.807 | **0.816** |
| list mask AP | 0.379 | 0.375 |
| mask AP / AP50 / AP75 | 0.702 / 0.857 / 0.745 | 0.701 / 0.864 / 0.742 |
| box AP | 0.736 | 0.735 |

Report: `data/evaluation/yolo_yolov8_publaynet_seg_a8d192030bfa_gain_list1.6.json`. Pixel accuracy (IoU) improves.
Ranking quality (AP) stays the same within ±0.005. **Re-calibrate the gain whenever the weights change** (notebook step 5).

**Fix 2: training-side fine-tune (tried, not deployed).** `prepare_publaynet --oversample list=3` repeats every
training page that contains a list (repeat-factor sampling). `scripts/build_list_finetune_set.py` collects list-rich
pages from further train shards. A CPU fine-tune of the served weights ran for 6 epochs on PubLayNet train shards 1–3
(204 list pages ×3 plus 204 ordinary pages, 756 images per epoch). The result was measured with the same protocol:

| Metric | served (gain 1.6) | fine-tuned (`listft@a3950099fcca`, best gain 1.0) |
|---|---|---|
| val shard 1, list IoU (calibration) | 0.678 | 0.787 |
| **val shard 0, mIoU** | **0.816** | 0.748 (below the 0.75 gate) |
| val shard 0, list IoU | **0.618** | 0.389 |
| val shard 0, list mask AP | 0.375 | **0.512** |
| val shard 0, mask AP / box AP | 0.701 / 0.735 | **0.713 / 0.765** |

The fine-tune **overfitted**. Its list pages come from only 3 neighbouring train shards, so it helps on the calibration
shard and hurts on the test shard. On shard 0 its ranking improves (AP up), but its list scores fall below the 0.35
serving threshold (IoU down), and the other classes also lose a little. It fails the gate, so it is **not deployed**.
The report is `data/evaluation/yolo_yolov8_publaynet_seg_listft_a3950099fcca_gain_list1.0.json`.

**Next step for `list` (GPU).** Retrain on Colab with list pages sampled from **many** shards (not 3), mixed into the full
training set, for 40+ epochs (notebook steps 3–6). Then re-calibrate the gain on shard 1 and accept only on shard 0.

## Data drift (spec §14)

`D_drift = Σ_c |P_inference(c) − P_baseline(c)|`

The baseline is the evaluation's ground-truth class distribution, stored as `classDistribution` in the manifest.
The current distribution is computed over all stored regions. Each analysis updates the `dla_class_distribution_drift`
gauge. The Dashboard shows both distributions.

## Mask R-CNN

Mask R-CNN is not part of the current codebase. It is planned future work. Its architecture, training plan and
acceptance gates are in `docs/future-mask-rcnn.md`, and it will be evaluated with this same protocol and evaluator.

## API performance (spec §12 NFR, `tests/performance/bench_api.py`)

Measured on the full Docker stack: laptop CPU, 8 concurrent clients, 100 requests per endpoint.

| Endpoint | p50 | p95 | Errors |
|---|---|---|---|
| `GET /health` | 18 ms | 39 ms | 0 % |
| `GET /documents` | 64 ms | 99 ms | 0 % |
| `GET /stats` | 145 ms | 167 ms | 0 % |
| `GET /models` | 78 ms | 175 ms | 0 % |
| `POST /documents` (upload) | 187 ms | 246 ms | 0 % |
| `POST /analyze` → 202 Accepted | 43 ms | 65 ms | 0 % |
| End-to-end page (layout + OCR + masking + redacted PDF, CPU) | 6.8 s mean | 8.0 s | — |

Re-run on the server: `python3 tests/performance/bench_api.py --base https://<domain> --password <admin password>`.
