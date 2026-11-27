# Operations runbook (spec §14 observability, §15 deployment)

## Health and metrics

| Signal | Where |
|---|---|
| Liveness | `GET /api/v1/health` |
| Readiness (database and object storage) | `GET /api/v1/ready` returns 200, or 503 with the failing check |
| API metrics | `api:8000/api/v1/metrics`, internal network only (nginx returns 404 for it publicly) |
| Worker metrics | `worker:9101/metrics` |
| Logs | JSON on stdout, carrying `requestId`. Read them with `docker compose logs -f api worker`. |

Key Prometheus series:

* `dla_http_requests_total` — API traffic by route and status
* `dla_inference_duration_seconds{model_version,device}` — layout inference time per page
* `dla_jobs_total{status}`, `dla_queue_wait_duration_seconds` — job outcomes and queue wait
* `dla_processed_pages_total`, `dla_pii_entities_total{entity_type}` — throughput and masked entities
* `dla_class_distribution_drift` — data-drift score D_drift. Investigate if it stays above about 0.3.
* `dla_gpu_vram_used_bytes` — GPU worker memory

## Job lifecycle

The document states run `UPLOADED → QUEUED → PROCESSING → COMPLETED`, followed by `OCR_PENDING → OCR_COMPLETED` when OCR runs. A failed attempt goes `RETRY → … → FAILED` once attempts are exhausted.

Jobs are claimed with `FOR UPDATE SKIP LOCKED`. A worker that dies leaves its heartbeat stale, and the job is
re-queued. A job gets at most 3 attempts, and every attempt is logged on the job. A missing model or a
missing segmentation run fails at once, without retrying. You can retry a failed job from the UI or with
`POST /jobs/{id}/retry`.

## Model rollout

1. Train (notebook). Then evaluate with `python -m inference.app.eval.evaluate … --update-manifest --gate 0.75`.
2. Copy the `.pt` file and its `.json` manifest to `models/weights/`. Set `DLA_YOLO_WEIGHTS`, and `DLA_YOLO_CLASS_GAIN` to the gain calibrated for those weights.
3. Run `bash deploy/vultr/deploy.sh --update`. The deploy runs `scripts/verify_weights.py`, which checks SHA-256 and the mIoU gate.
4. On startup the registry (`models` table) records the new version as PRODUCTION and demotes the previous one
   to STAGING. Every run stores the `model_id` it used, so you can audit which model produced which output.
5. To roll back, point `DLA_YOLO_WEIGHTS` (and `DLA_YOLO_CLASS_GAIN`) at the previous values and run `--update` again.

## Backups and restore

* A nightly `deploy/backup.sh` writes `/var/backups/dla/dla-<ts>.sql.gz` and keeps 14 days.
* To restore: `gunzip -c <file> | docker compose exec -T postgres psql -U dla dla`
* Object storage lives in the `s3data` volume. Use Vultr snapshots, or point `DLA_S3_ENDPOINT_URL` at Vultr
  Object Storage for managed durability.

## Data retention and privacy

* Raw sensitive values are never stored. The database keeps masked values and HMAC hashes only.
* Deleting a document removes the original, page rasters, masks, redacted outputs and database rows.
* Re-analysing a document purges its older runs (regions, lines, masks, redacted files); only the latest run is kept.

## Incidents

| Symptom | Check |
|---|---|
| UI loads but login fails | `docker compose logs api`. Production refuses to start with default secrets. |
| Jobs stuck in QUEUED | Is the worker up (`docker compose ps worker`)? Check `dla_queue_wait_duration_seconds` and the worker logs. |
| `/ready` returns 503 `storage` | The `s3` container and its volume. Check credentials in `.env`. |
| HTTPS certificate error | `docker compose logs caddy`. Ports 80/443 must be reachable, and DNS must point at the server. |
| Startup error "tables exist without alembic_version" | The database predates migrations. Back it up, then recreate it or `alembic stamp head`. |
