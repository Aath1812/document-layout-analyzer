# Architecture & design decisions

The full requirements live in *Document Layout Analyzer — Complete Technical Project Documentation*
(BRD/PRD/TRD/HLD/LLD). This note records how the implementation realises them and where it deliberately
differs.

## Hybrid model strategy

| Stage | Component | Why |
|---|---|---|
| Layout segmentation | **YOLOv8-seg** fine-tuned on PubLayNet (40 epochs on a Colab T4; official PubLayNet val: **mIoU 0.807**, mask AP 0.702; ~101 ms/page on CPU). This is the owner's decision; see `docs/adrs.md` ADR-005 | Fast single-stage instance segmentation (boxes + pixel masks); the only layout engine |
| Weak-class calibration | Per-class score gain on the raw YOLO head before NMS (`DLA_YOLO_CLASS_GAIN`), calibrated on val shard 1 | Lifts the rare `list` class without retraining; see `docs/evaluation.md` |
| OCR | RapidOCR = PaddleOCR PP-OCRv4 det/rec on ONNX Runtime | Spec names PaddleOCR; this packaging is pip-only (no system binaries, Windows/Linux), CPU-fast, and returns **word-level boxes** used for precise redaction |
| Sensitive info | Built-in recognizers + optional Microsoft Presidio | See below |

**Mask R-CNN** (spec §10, ADR-002) is **not** in the codebase. It is planned future work, and its full
architecture, integration points and acceptance gates are in `docs/future-mask-rcnn.md`.

The model is evaluated by one script (`inference/app/eval/evaluate.py`, see `docs/evaluation.md`): pixel mIoU
plus COCO mask/box AP on the official PubLayNet validation split.

## OCR anchoring
`ocrMode=region` (default, spec BR-010): each region crop is OCR'd on its own, then a residual pass reads text outside all regions.
`ocrMode=page`: one full-page OCR pass; each line is assigned to the layout region covering ≥50 %
of it (smallest region wins ties); regions that received no text get a crop-level pass (catches small
titles). Lines are never cut by imperfect region borders — important on ID cards, which are not
PubLayNet-like and where any layout model's regions are approximate.


## Sensitive-information engine
1. **Document type** (keyword + structural scoring): AADHAAR, PAN, PASSPORT, VOTER_ID, DRIVING_LICENSE,
   LEGAL, FINANCIAL, GENERAL. ID types switch on face and QR redaction automatically.
2. **Pattern recognizers with validation**: Aadhaar (Verhoeff checksum, first digit 2–9), VID, PAN
   (holder-type letter), GSTIN (mod-36 check char), card numbers (Luhn), passport + MRZ, EPIC, DL, IFSC,
   bank account, Indian phone, email, DOB, PIN code, IP. A checksum failure is kept only with nearby
   context words (OCR digit errors) — over-redaction beats a leak.
3. **Label → value rules** for free-form fields: Name / नाम, Father's name / S/O / D/O / W/O, Address / पता
   (multi-line block that stops at font-size change, a new label or a header), DOB.
4. **ID-card layout heuristics**: on Aadhaar the unlabeled holder name sits directly above the DOB line;
   on legacy PAN cards name and father's name follow the "Income Tax Department" header.
5. **Presidio** (optional) adds NER PERSON/LOCATION when installed.
6. Overlaps are resolved by confidence then span length (e.g. a GSTIN contains a PAN-shaped substring).

Masking: identifiers keep the last 4 characters (`XXXX XXXX 1234`, `XXXXXX234K`), names/addresses/DOB are
fully masked, emails keep the domain. Visual redaction uses the recogniser's word boxes (sub-word
interpolation for partial words, padded), so edge characters cannot survive.

## Pipeline stages and states (spec §3.4, §7.2, §9.2)
The jobs table has only the spec's two job types, `SEGMENTATION` and `OCR`.
* Upload validates the file (magic bytes, ≤ 50 MB, ≤ 100 pages, decodable). It stores the original in S3 and
  registers it in PostgreSQL (`UPLOADED`). **The API does not render pages.**
* `POST /segment` creates a SEGMENTATION job (`QUEUED → PROCESSING → COMPLETED`). The worker fetches the original,
  renders the pages (Poppler `pdftoppm` / OpenCV) inside the no-egress container, runs the layout model, and stores
  one binary mask PNG per region (`masks/{doc}/{run}/page-n/region-k.png`, `regions.mask_storage_key`).
* `POST /ocr` creates an OCR job over those regions (`COMPLETED → OCR_PENDING → OCR_COMPLETED`). Isolated region crops
  feed the PaddleOCR models (BR-010). The job writes `ocr_results` (masked text per region), lines, sensitive
  entities and the redacted outputs.
* `POST /analyze` is a SEGMENTATION job that queues its OCR job when it completes, so the document follows
  exactly the same states.
* A failed attempt is flagged `RETRY` on `job_attempts`, and the document shows `RETRY` (`PROCESSING → FAILED → RETRY`).
  The job returns to `QUEUED` until `max_attempts`.

## Spec §9.1 interfaces and §1.5 structure
`app/pipeline/interfaces.py` implements the LLD contract exactly: `BoundingBox`, `RegionPrediction(class_id,
class_name, confidence, bbox, mask_matrix)`, `LayoutSegmentationModel.load_model/predict_page` (YOLOv8 implementation;
Mask R-CNN is planned, `docs/future-mask-rcnn.md`) and `OCRExtractor.extract_text` (PaddleOCR models).
`GET /documents/{id}/export` adds, per page:
* `structure`: title → text, text → paragraphs, list → items, table → **row × column cell grid**, figure →
  **crop PNG asset** (`/regions/{id}/crop`, cut from the redacted page) plus metadata.
* `layoutlmTokens`: words with 0–1000 boxes, ready for a LayoutLM model.

## Platform
* FastAPI under `/api/v1`, Pydantic camelCase contracts (spec §8.2 payload shape: `bbox.xMin…yMax`).
* PostgreSQL with the spec DDL types (native `UUID` keys defaulting to `uuid_generate_v4()`, `REAL` coordinates, `JSONB`,
  `CHAR(64)` hashes; `uploaded_by` and `model_id` NOT NULL). SQLite for dev. S3-compatible storage (RustFS in compose, local disk for dev) — ADR-003.
* Schema via Alembic migrations (`backend/migrations`). They run at startup under a PostgreSQL advisory lock, so
  several API/worker replicas can start at the same time. Run `alembic check` before a deploy to catch model/migration drift.
* Queue: `jobs` table, `FOR UPDATE SKIP LOCKED` on PostgreSQL (ADR-004), heartbeats, stale-job reclaim,
  `job_attempts` audit rows, retry up to `max_attempts`; missing-weights errors fail fast without retries.
* Model registry (`models` table): version `name@sha256[:12]`, framework, metrics and manifest. Weights are uploaded
  to S3 `models/<version>/`, with status TRAINING / STAGING / PRODUCTION. Every run references its `model_id`
  and stores its OCR version (OBJ-006). Deploys are gated by `scripts/verify_weights.py` (SHA-256 + mIoU ≥ 0.75).
* Observability: JSON logs with `requestId`/`jobId`/`documentId`, Prometheus metrics
  (`dla_inference_duration_seconds{model_version,device}`, `dla_class_distribution_drift`, `dla_queue_wait_duration_seconds`,
  `dla_processed_pages_total{status}`, `dla_pii_entities_total{entity}`, `dla_gpu_vram_used_bytes`).
* Security: JWT + RBAC, bcrypt, magic-byte validation, upload streaming with early size abort, path-traversal
  guard on local storage, non-root read-only containers, security headers and CSP, no raw PII at rest.
  The database, object storage and the worker (which parses untrusted files) are on an `internal: true` Docker
  network with no internet egress. Checkpoints are loaded with `torch.load(weights_only=True)`. `make check` runs Ruff, Black, Bandit and the tests locally (GitHub CI is future work, ADR-006).

## Spec corrections applied
* The API stores and returns `[x_min, y_min, x_max, y_max]`. The spec mixed this with `[x, y, w, h]`, which the inspector also displays.
* `job_attempts` table added (described in the ERD, missing from the DDL).
* Retry is modelled as `FAILED attempt → QUEUED` with an attempts log rather than a separate `RETRY` status.
