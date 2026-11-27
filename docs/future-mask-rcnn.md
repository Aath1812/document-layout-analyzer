# Future development: Mask R-CNN layout engine

**Status: planned. No Mask R-CNN code is in the codebase.**
Today the platform serves one layout engine, **YOLOv8-seg** (`engine=yolo`). This document is the full
architectural plan for adding Mask R-CNN later, and the guide for whoever builds it. It lists the design, the
acceptance gates, the integration points in the current code and the order of work. The repository and a first CI
workflow already exist (published early at the owner's request). Phase M5 below completes the CI/CD work.

---

## 1. Why add Mask R-CNN

| Need | YOLOv8-seg today | What Mask R-CNN adds |
|---|---|---|
| Pixel masks | Prototype masks (YOLACT-style), 160×160 proto grid, upsampled | A dedicated 28×28 per-instance FCN mask head on RoIAlign features, so mask borders are sharper on irregular regions (figures, wrapped text) |
| Rare classes (`list`) | One-stage detector. A rare class competes with `text` in every anchor | A two-stage detector. The RPN finds objects without regard to class, then a second stage classifies them. Combined with repeat-factor sampling, this usually helps rare classes |
| Second opinion | None | Can serve as an **ensemble verifier**: regions both engines agree on are trusted more, and a disagreement on class is re-voted |
| Spec alignment | ADR-005 (owner's decision) | The original spec §10 / ADR-002 model, kept as the additional engine |

Mask R-CNN does **not** replace YOLOv8-seg. YOLOv8-seg stays the default, because it is fast (~101 ms per page on
CPU) and already passes the gate (mIoU 0.807).

## 2. Model architecture

```
 page image (BGR, short side 800–1024 px)
      │
      ▼
 ResNet-50 backbone (ImageNet → COCO pre-trained), stages C2–C5
      │
      ▼
 Feature Pyramid Network  P2 (1/4) · P3 (1/8) · P4 (1/16) · P5 (1/32) · P6 (1/64), 256 channels
      │
      ├─► Region Proposal Network
      │     anchors: sizes 32/64/128/256/512 (one per level)
      │     aspect ratios 0.25 · 0.5 · 1 · 2 · 4      ← documents have very wide (titles) and tall (columns) regions
      │     objectness + box deltas → NMS 0.7 → 2000 train / 1000 test proposals
      ▼
 RoIAlign (box head 7×7, mask head 14×14), sampling ratio 2, aligned = True
      │
      ├─► Box head: 2×FC-1024 → class logits (5 classes + background) + class-specific box deltas
      └─► Mask head: 4× conv3×3-256 → deconv 2× → 28×28 × 5 class masks (sigmoid)
      │
      ▼
 Post-processing (shared with YOLO, backend/app/pipeline/layout/base.py)
   score ≥ threshold → mask paste to page → polygon (mask_to_polygon) → class_aware_nms → reading order
```

**Loss.** `L = L_rpn_cls + L_rpn_box + L_cls (cross-entropy) + L_box (smooth-L1) + L_mask (per-pixel BCE on the GT class only)`.

**Classes.** These are the same 5 classes, with the same index mapping as YOLO (`CLASS_MAPPING` in
`backend/app/pipeline/interfaces.py`): `0 text, 1 title, 2 list, 3 table, 4 figure`. In COCO json,
PubLayNet category ids are 1..5.

## 3. Framework choice

| Option | Pros | Cons | Decision |
|---|---|---|---|
| **Detectron2** `mask_rcnn_R_50_FPN_3x` | Reference implementation, config-driven, built-in `RepeatFactorTrainingSampler`, model zoo | Must be compiled from source (no Windows wheels); about 10 min Docker build | **Primary** (spec ADR-002) |
| torchvision `maskrcnn_resnet50_fpn_v2` | pip only, runs on Windows, same architecture | Fewer training utilities, no repeat-factor sampler (write one) | Fallback for local development |

The checkpoint format sets the loader. Both produce the same `LayoutRegion` output, so the rest of the pipeline
does not change.

## 4. Training plan (Colab T4 or any CUDA GPU)

| Item | Plan |
|---|---|
| Data | PubLayNet train parquet → `python -m inference.app.dataset.prepare_publaynet` already writes `coco_train.json` / `coco_val.json` (85/15 split, seed 42). Start with the same ~1.6k-page subset as YOLO. Then scale to ≥ 20k pages. |
| Init | COCO-pretrained Mask R-CNN R50-FPN 3x (model zoo) |
| Input | `MIN_SIZE_TRAIN = (640, 672, 704, 736, 768, 800)`, `MAX_SIZE = 1333`, test 800. Horizontal flip **off**, because it breaks reading direction and list bullets. |
| Schedule | SGD, LR 0.01 with batch 4 (linear scaling), warm-up 1000 iterations, 6k iterations for the subset and 60k for ≥ 20k pages, LR steps at 70 % and 90 % |
| Rare class | `SAMPLER_TRAIN = RepeatFactorTrainingSampler`, `REPEAT_THRESHOLD = 0.1`. This is the same idea as YOLO's `--oversample list=3`. |
| Detections | `DETECTIONS_PER_IMAGE = 100`, `SCORE_THRESH_TEST = 0.05` (AP), served at 0.35 (same as YOLO) |
| Output | `models/weights/maskrcnn_publaynet.pth` plus a `maskrcnn_publaynet.json` manifest (sha256, iterations, framework, metrics) and a `.yaml` config sidecar |
| Time estimate | T4: about 1 h for 6k iterations at batch 4 |

## 5. Evaluation and acceptance gates

Mask R-CNN is evaluated by the **same** evaluator and protocol as YOLO (`inference/app/eval/evaluate.py`,
`docs/evaluation.md`): pixel mIoU over the whole split, and COCO mask/box AP. Calibration is done on validation
shard 1. The reported numbers come from validation shard 0.

A Mask R-CNN checkpoint is merged only when **all** of these hold:

| Gate | Threshold |
|---|---|
| mIoU on PubLayNet val shard 0 | ≥ 0.75 (OBJ-002) |
| Usefulness | Beats the production YOLO on `list` IoU **or** mask AP, or the ensemble beats YOLO alone on mIoU |
| Latency | ≤ 800 ms per page on GPU (spec §5.3). CPU is reported but is not a gate. |
| Integrity | `scripts/verify_weights.py --gate 0.75` passes (SHA-256 matches the manifest) |
| Safety | Loaded with `torch.load(weights_only=True)`. Model code comes from the framework, not from pickles. |

## 6. Integration design (where it plugs into the current code)

The codebase was kept engine-agnostic, so adding the engine means **adding** code, not rewriting it:

| Layer | File | Change |
|---|---|---|
| Engine | `backend/app/pipeline/layout/maskrcnn.py` (new) | `MaskRCNNLayoutEngine(LayoutEngine)`: `predict(image, conf) -> list[LayoutRegion]`, converts masks with `mask_to_polygon`, ends with `class_aware_nms`. `info()` returns architecture, framework and sha256. |
| Registry | `backend/app/pipeline/layout/__init__.py` | `ENGINE_NAMES = ("yolo", "maskrcnn", "ensemble")`. Add `_load()` branches and `engine_status()` labels and weight files. |
| Config | `backend/app/core/config.py`, `.env.example`, `docker-compose.yml`, `deploy/vultr/deploy.sh` | `DLA_MASKRCNN_WEIGHTS=maskrcnn_publaynet.pth` |
| §9.1 contract | `backend/app/pipeline/interfaces.py` | `MaskRCNNSegmentationModel(_EngineAdapter)` with `load_model(weights_path, config_path)`, where `config_path` is the Detectron2 yaml |
| API | `backend/app/schemas/api.py` | `engine: Literal["yolo", "maskrcnn", "ensemble"]` |
| Model registry | `backend/app/services/models.py` | Scan `*.pth`. Set `engine="maskrcnn"`, framework `detectron2` / `torchvision`. Mark the configured file PRODUCTION. |
| Pipeline | `backend/app/pipeline/orchestrator.py` | No change. It already calls `get_engine(options.engine)`. |
| Evaluator | `inference/app/engine/__init__.py`, `inference/app/eval/evaluate.py` | `build_engine("maskrcnn" / "ensemble", maskrcnn_weights=...)`, `--engine` choices, `--maskrcnn-weights` |
| Worker image | `inference/Dockerfile.gpu` | Build-only stage that compiles Detectron2 against the installed torch, then removes the compilers |
| Frontend | `frontend/src/api/types.ts`, `Inspector.tsx` | `EngineName` union. Show per-engine `sources` and the fusion verdict. `AnalyzeOptionsForm` already lists whatever `/models` reports. |
| Training | `inference/app/training/train_detectron2.py`, `inference/configs/detectron2_mask_rcnn_R_50_FPN.yaml`, notebook step "Mask R-CNN" | New |
| Tests | `backend/tests/unit/` | Engine output contract (fake predictor), fusion voting, registry engine detection, API accepts `engine=maskrcnn` |

The database needs **no migration**: `models.engine` is `VARCHAR(32)` and `inference_runs.engine` is
`VARCHAR(64)`.

## 7. Ensemble design (`engine=ensemble`)

```
 YOLO regions ─┐
               ├─► IoU matching (≥ 0.5, Hungarian / greedy by score)
 R-CNN regions ┘        │
                         ├─ matched, same class   → weighted box fusion, confidence boosted, sources = both
                         ├─ matched, class differs → class re-voted by confidence (weights tuned on val shard 1)
                         └─ unmatched              → kept only if confidence ≥ 0.6 (single-source rule)
                         ▼
          mask = union of the matched masks (or the higher-scoring engine's mask), then class_aware_nms
```

Every fused region keeps `sources = {"yolov8-seg": {...}, "mask-rcnn": {...}, "fusion": {agreement, iou}}`, so the
viewer can show which engine said what. An ensemble run records both model versions, `yolo@sha+maskrcnn@sha`, in
`inference_runs.model_versions`. Its `model_id` points to the YOLO model.

## 8. Phases and order of work

| Phase | Deliverable | Done when |
|---|---|---|
| **M1 Train & evaluate** | Detectron2 config, training script, notebook cell, first checkpoint plus manifest | The checkpoint passes the §5 gates on val shard 0 |
| **M2 Engine** | `MaskRCNNLayoutEngine`, registry, config, API literal, §9.1 adapter, unit tests | `engine=maskrcnn` works end to end in the UI. All tests pass. |
| **M3 Ensemble** | Fusion engine, calibration of the fusion weights on val shard 1, inspector "fusion" row | The ensemble mIoU and `list` IoU are measured and documented in `docs/evaluation.md` |
| **M4 Worker image & deploy** | Detectron2 in `inference/Dockerfile.gpu`, weights shipped by `deploy/vultr/deploy.sh` | `docker compose up` serves all three engines. Latency gate met on GPU. |
| **M5 GitHub integration** | Done early: repository and CI workflow (lint, Bandit, tests, frontend build, image build, image scan). Remaining: `verify_weights` gate in CI, staging smoke test, branch protection, PR template, `CONTRIBUTING.md` | Every merge to `main` goes through CI. The weights gate blocks a weaker model. |

Until M5 is complete, the weights gate runs locally with `make check`; everything else also runs in GitHub Actions.

## 9. Contribution guide (for M1–M4)

1. **Read first:** `docs/architecture.md` (pipeline), `docs/evaluation.md` (protocol), this file (plan).
2. **Never change the evaluation protocol** when adding a model. If a protocol change is necessary, re-run
   **every** engine with it and update all reported numbers together.
3. **Calibrate on shard 1, report on shard 0.** No threshold, gain or fusion weight may be tuned on the
   numbers you report.
4. **Keep the engine interface.** New engines return `LayoutRegion` objects in page pixels. Post-processing,
   OCR anchoring, redaction and storage must not need engine-specific code.
5. **Privacy rules still apply.** Engines never see or log OCR text. Weights are loaded with `weights_only=True`.
6. **Definition of done:** `make check` passes, new unit tests cover the change, the weights manifest has an
   `evaluation` block, and `docs/evaluation.md` and `README.md` show the new numbers.

## 10. Risks

| Risk | Mitigation |
|---|---|
| Detectron2 build breaks with a new torch version | Pin `DETECTRON2_REF` to a commit, and keep the torchvision fallback |
| Mask R-CNN is slower than YOLO (about 5–10× on CPU) | GPU-only for `maskrcnn` / `ensemble`. YOLO stays the default. |
| The ensemble does not beat YOLO alone | It ships only if the M3 measurement shows a gain. Otherwise only `maskrcnn` is offered. |
| Class imbalance (`list`) persists | Repeat-factor sampler, more data (≥ 20k pages), class-score calibration as already done for YOLO |
