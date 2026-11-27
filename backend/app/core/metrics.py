"""Prometheus metrics (spec §14)."""

from prometheus_client import Counter, Gauge, Histogram

INFERENCE_SECONDS = Histogram(
    "dla_inference_duration_seconds",
    "Layout inference time per page",
    ["model_version", "device"],
    buckets=(0.1, 0.25, 0.5, 0.8, 1, 2, 4, 8, 16, 32),
)
QUEUE_WAIT_SECONDS = Histogram(
    "dla_queue_wait_duration_seconds", "Time a job waited in the queue", buckets=(0.1, 0.5, 1, 2, 5, 10, 30, 60, 300)
)
PAGES_PROCESSED = Counter("dla_processed_pages_total", "Pages processed", ["status"])
PII_FOUND = Counter("dla_pii_entities_total", "Sensitive entities detected", ["entity"])
JOBS = Counter("dla_jobs_total", "Jobs finished", ["status"])
GPU_VRAM = Gauge("dla_gpu_vram_used_bytes", "GPU memory allocated by the worker")
HTTP_REQUESTS = Counter("dla_http_requests_total", "HTTP requests", ["method", "route", "status"])
CLASS_DRIFT = Gauge(
    "dla_class_distribution_drift",
    "D_drift = sum_c |P_inference(c) - P_baseline(c)| for the latest run vs the PubLayNet baseline",
)
