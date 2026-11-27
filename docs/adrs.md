# Architecture Decision Records (spec §20)

ADR-001, ADR-003 and ADR-004 are carried over from the specification unchanged. ADR-005 records the
production layout model, ADR-002 is deferred to future work, and ADR-006 records how quality gates run
locally and in GitHub Actions.

## ADR-001: Unified Python backend with FastAPI
**Decision.** Use FastAPI instead of a separate Node.js gateway in front of a Python ML service.
**Why.** There is no cross-process tensor serialisation. The API, the worker and the evaluation all share one
language and one dependency set. Pydantic schemas generate the OpenAPI document (`/api/docs`).
**Status.** Implemented (`backend/app`).

## ADR-002: Mask R-CNN (Detectron2) for pixel-accurate segmentation
**Decision.** Use instance segmentation with pixel masks, not bounding-box-only detection.
**Status.** **Deferred, not in the codebase.** The pixel-mask requirement is met today by YOLOv8-seg (ADR-005).
Mask R-CNN is planned as an additional engine and ensemble verifier. The design, integration points and acceptance
gates are in `docs/future-mask-rcnn.md`.

## ADR-003: Separate relational metadata from object storage
**Decision.** PostgreSQL holds documents, pages, jobs, runs, regions and OCR results. S3/MinIO holds originals,
page rasters, mask PNGs, redacted pages and PDFs, and archived model weights.
**Status.** Implemented. Compose runs RustFS, a MinIO-compatible S3 server, because MinIO no longer publishes free
container images. Any S3 endpoint works through `DLA_S3_ENDPOINT_URL`.

## ADR-004: Database-backed async queue (`FOR UPDATE SKIP LOCKED`)
**Decision.** Workers claim jobs from the `jobs` table with row-level locks. There is no Redis.
**Status.** Implemented (`backend/app/services/queue.py`). It adds heartbeats, stale-job reclaim, a
`job_attempts` log, and the RETRY flag.

## ADR-005: YOLOv8-seg as the production layout model (owner's decision)
**Context.** Spec §10.1 argues against "pure object detectors (e.g. YOLO)" because they "output only axis-aligned
rectangles". That holds for YOLO *detection* models. **YOLOv8-seg is an instance-segmentation model.** It has a
prototype-mask head (YOLACT-style) that outputs a per-instance pixel mask with every box. So it meets the same
requirement that ADR-002 set out to meet (BR-006: boxes and PNG/polygon masks).

**Decision.** Serve YOLOv8n-seg, fine-tuned on PubLayNet, as the only layout engine. Mask R-CNN is future work
(ADR-002, `docs/future-mask-rcnn.md`).

**Evidence.** The model was measured with the spec's protocol on official PubLayNet validation data
(`docs/evaluation.md`): **mIoU 0.807** against the ≥ 0.75 target (OBJ-002) and the W6–W7 gate of ≥ 0.70. Mask
AP / AP50 / AP75 are 0.702 / 0.857 / 0.745. It takes about 101 ms per page on CPU, well under the ≤ 800 ms GPU
target (§5.3). Training took 0.58 h on one T4.

**Consequences.**
* Every inference run still records an immutable model version, with SHA-256 and `model_id` (OBJ-006).
* `list` is the weakest class because it is rare in PubLayNet. Class-score calibration (gain 1.6) lifts its IoU from 0.576 to 0.618 and mIoU to 0.816 (`docs/evaluation.md`).

## ADR-006: Quality gates locally and in GitHub Actions
**Context.** The code is hosted at https://github.com/Aath1812/document-layout-analyzer (published 2026-11-27,
ahead of the Mask R-CNN work at the owner's request). Trained weights are not stored in the repository.
**Decision.** Every quality gate of spec §13 runs locally with `make check`: Ruff, Black, Bandit, the backend
tests, frontend lint and build, and `scripts/verify_weights.py --gate 0.75`. Run it before every deploy.
GitHub Actions (`.github/workflows/ci.yml`) runs the same gates on every push and pull request, except the
weights gate, then builds the backend and frontend images and scans them with Trivy (report only).
**Status.** Implemented (`Makefile`, `.github/workflows/ci.yml`).
