# Document Layout Analyzer

[![CI](https://github.com/Aath1812/document-layout-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/Aath1812/document-layout-analyzer/actions/workflows/ci.yml)
**Live demo:** https://64-176-145-121.sslip.io

End-to-end Document AI platform: **layout segmentation → region-anchored OCR → sensitive-information
detection → masking/redaction**, for legal/enterprise documents and Indian government IDs
(Aadhaar, PAN, Passport, Voter ID, Driving Licence).

```
 PDF / image ──► upload & magic-byte validation ──► object storage (S3 / RustFS) + PostgreSQL
                                                          │  async job queue (SKIP LOCKED, retries)
                                                          ▼
 ┌──────────────── worker ────────────────────────────────────────────────────────────────────┐
 │ 1. Layout      YOLOv8-seg (Colab-trained on PubLayNet) + calibrated class scores           │
 │                → text / title / list / table / figure  + boxes + pixel masks + reading order│
 │ 2. OCR         RapidOCR (PaddleOCR PP-OCR models on ONNX Runtime), word-level boxes,        │
 │                every line anchored to its layout region                                     │
 │ 3. Doc type    Aadhaar / PAN / Passport / Voter ID / DL / Legal / Financial / General       │
 │ 4. Sensitive   checksum-validated IDs (Verhoeff, Luhn, GSTIN mod-36, PAN structure),        │
 │    data        label→value fields (name, father's name, address, DOB), optional Presidio NER,│
 │                faces + Aadhaar secure-QR on ID documents                                    │
 │ 5. Redaction   masked text "XXXX XXXX 1234" · blur · pixelate · solid fill → redacted PDF    │
 └─────────────────────────────────────────────────────────────────────────────────────────────┘
                                                          ▼
 React + Tailwind viewer: canvas overlay (boxes, masks, OCR lines, sensitive spans), confidence
 slider, class filters, original ↔ redacted, region inspector, JSON export, redacted-PDF download
 Dashboard (usage, jobs, class mix, data drift) · Model evaluation (mIoU, per-class IoU, AP, loss curve)
```

## Results (official PubLayNet validation shard 0, 1,406 pages — `docs/evaluation.md`)

| Model | mIoU (target ≥ 0.75) | Mask AP / AP50 / AP75 | Box AP | CPU ms/page |
|---|---|---|---|---|
| YOLOv8n-seg, 40 epochs (Colab T4) | **0.807 ✅** | 0.702 / 0.857 / 0.745 | 0.736 | 101 (p95 166) |
| + `list` score gain 1.6 (**served**, weak-class fix) | **0.816 ✅** (list IoU 0.576 → 0.618) | 0.701 / 0.864 / 0.742 | 0.735 | same |

## Quick start (local, no Docker — SQLite + local disk, worker inside the API)

```bash
python -m venv .venv && .venv/Scripts/activate          # Windows  (Linux/mac: source .venv/bin/activate)
pip install torch torchvision                            # CPU wheels; use the CUDA index for GPUs
pip install -r backend/requirements-dev.txt

# put the trained weights in place (see models/README.md)
#   models/weights/yolov8_publaynet_seg.pt   (Colab best.pt)

cd backend && uvicorn app.main:app --port 8000          # API  http://localhost:8000/api/docs
cd frontend && npm install && npm run dev                # UI   http://localhost:5173
```

Default login (change via `DLA_BOOTSTRAP_ADMIN_*`): `admin@dla.local` / `admin12345`.
Synthetic test documents: `python scripts/make_samples.py` → `samples/`.

## Production (Docker Compose)

```bash
cp .env.example .env            # set DLA_JWT_SECRET, admin password, DB/S3 secrets
docker compose up -d --build    # postgres, s3 (RustFS), api, worker (inference/Dockerfile.gpu), frontend (nginx)
# GPU worker:
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```
UI `http://localhost:8080` · API docs `http://localhost:8080/api/docs` · metrics `/api/v1/metrics` ·
readiness `/api/v1/ready`. PostgreSQL, object storage and the worker sit on an internal Docker network
with no internet egress. The schema is managed by Alembic (`backend/migrations`) and applied automatically at startup.

**Public deployment (Vultr, HTTPS):** `bash deploy/vultr/deploy.sh`. See [`deploy/README.md`](deploy/README.md).
Scale workers with `DLA_WORKER_REPLICAS=n` — the PostgreSQL `FOR UPDATE SKIP LOCKED` queue guarantees each
job is claimed by exactly one worker; crashed workers' jobs are re-queued (max 3 attempts, full attempt log).

## Training the models (Colab T4)

Open `notebooks/train_layout_models.ipynb` in Colab → *Run all*. It converts your PubLayNet parquet
(`MyDrive/training_set/training-set`) once into YOLO-seg **and** COCO format (with `--oversample list=3`), trains
YOLOv8-seg, calibrates the `list` score gain on validation shard 1, evaluates on the official validation shard 0
(`python -m inference.app.eval.evaluate`, which writes mIoU and AP into the weights' `.json` manifest), and saves
everything to `MyDrive/dla_weights/`.
`notebooks/01_yolov8_baseline_colab.ipynb` is the original 2-epoch baseline (mask mAP50 0.77).

## API (all under `/api/v1`, JWT bearer auth, RBAC: VIEWER < OPERATOR < ML_ENGINEER < ADMIN)

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/login` | email/password → JWT |
| POST | `/documents` | upload (multipart) → **201** + UUID; 415 spoofed type, 413 > 50 MB / > 100 pages |
| GET | `/documents`, `/documents/{id}` | list / detail (pages, latest run, latest job) |
| POST | `/documents/{id}/analyze` | full pipeline → **202** + SEGMENTATION job id; its OCR job is queued automatically |
| POST | `/documents/{id}/segment` | layout + per-region mask PNGs only → **202** (state QUEUED → COMPLETED) |
| POST | `/documents/{id}/ocr` | OCR + masking over the latest regions → **202** (OCR_PENDING → OCR_COMPLETED; 409 if not segmented) |
| GET | `/documents/{id}/regions/{rid}/mask` | binary mask PNG (stored in S3 as `masks/{doc}/{run}/page-n/region-k.png`) |
| GET | `/jobs/{id}` | status, progress, stage, attempts log · `POST /jobs/{id}/retry` |
| GET | `/documents/{id}/pages/{n}/regions` | regions (bbox, polygon, class, confidence, text), OCR lines, masked entities |
| GET | `/documents/{id}/pages/{n}/image?variant=original\|redacted` | page raster |
| GET | `/documents/{id}/redacted.pdf` · `/export` | redacted PDF · full JSON (regions, OCR, table cell grids, figure assets, LayoutLM tokens) |
| GET | `/documents/{id}/regions/{rid}/crop` | region crop PNG (figure visual asset; taken from the redacted page) |
| GET | `/models` · `POST /models/sync` · `PATCH /models/{id}` | engine, model registry (version, SHA-256, metrics, status), evaluation manifests |
| GET | `/stats?days=14` | dashboard aggregates, class distribution drift |

Analyze options: `engine` (`yolo`), `confidence`, `ocr`, `ocrMode`
(`page` \| `region`), `redact`, `redactionStyle` (`masked_text` \| `blur` \| `pixelate` \| `fill`),
`entityTypes`, `redactFaces`, `redactQr`.

## Privacy by design
* Raw sensitive values are **never persisted or returned**: the DB stores masked values and HMAC hashes;
  region/line text is stored in masked form (`DLA_STORE_RAW_TEXT=false`).
* Redacted PDFs are re-rasterised — no hidden text layer can leak the original.
* Uploads are validated by magic bytes (not extension), size and page count; containers run as
  non-root UID 10001 with read-only root filesystems.

## Tests and quality gates (`make check` locally; GitHub Actions CI on every push and PR, ADR-006)
```bash
make check                                 # all of the below in one go
cd backend && pytest                       # unit (checksums, PII, class gain, reading order, redaction, IoU/mIoU/AP) + API
cd frontend && npm run lint && npm run build
ruff check backend/app inference scripts && black --check backend/app inference scripts && bandit -c pyproject.toml -r backend/app inference
python scripts/verify_weights.py --gate 0.75 # SHA-256 + mIoU gate on deployed weights
python tests/performance/bench_api.py --base http://localhost:8080 --password <admin password>   # p95 latency
```

See `docs/architecture.md` (design and spec mapping), `docs/evaluation.md` (metrics protocol and results),
`docs/adrs.md` (ADR-001…006, incl. why YOLOv8-seg), `docs/future-mask-rcnn.md` (planned Mask R-CNN engine), `docs/operations.md` (monitoring, backups, incidents) and `deploy/README.md` (Vultr).
