"""Application configuration, loaded from environment variables (or a .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", BACKEND_ROOT / ".env"),
        env_prefix="DLA_",
        extra="ignore",
    )

    # --- service ---------------------------------------------------------------
    app_name: str = "Document Layout Analyzer"
    environment: Literal["development", "staging", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = True
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://localhost:8080"])

    # --- database --------------------------------------------------------------
    # PostgreSQL in compose/production, SQLite for zero-dependency local runs.
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'data' / 'dla.sqlite3').as_posix()}"

    # --- object storage --------------------------------------------------------
    storage_backend: Literal["local", "s3"] = "local"
    local_storage_root: Path = PROJECT_ROOT / "data" / "storage"
    s3_endpoint_url: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "us-east-1"
    s3_bucket: str = "dla-documents"

    # --- auth / RBAC -----------------------------------------------------------
    auth_enabled: bool = True
    # dev-only defaults; production refuses to start with them (see app.main lifespan)
    jwt_secret: str = "change-me-in-production-please-32-bytes-min"  # noqa: S105
    jwt_algorithm: str = "HS256"
    jwt_ttl_minutes: int = 12 * 60
    bootstrap_admin_email: str = "admin@dla.local"
    bootstrap_admin_password: str = "admin12345"  # noqa: S105

    # --- upload validation -----------------------------------------------------
    max_upload_mb: int = 50
    max_pages: int = 100
    pdf_render_dpi: int = 200
    max_image_side: int = 4000

    # --- worker / queue --------------------------------------------------------
    run_worker_in_process: bool = True
    worker_poll_interval_s: float = 1.0
    job_max_attempts: int = 3
    job_stale_after_s: int = 900  # PROCESSING jobs without heartbeat are reclaimed

    # --- layout models ---------------------------------------------------------
    models_dir: Path = PROJECT_ROOT / "models" / "weights"
    yolo_weights: str = "yolov8_publaynet_seg.pt"
    yolo_imgsz: int = 640
    # Per-class score gain applied before NMS (weak-class fix for `list`, docs/evaluation.md). None = use the
    # calibration stored in the weights' manifest ("classGain"), so swapping weights can never pair them with
    # another model's gain. Set DLA_YOLO_CLASS_GAIN='{"list": 1.6}' only to override it.
    yolo_class_gain: dict[str, float] | None = None
    device: str = "auto"  # auto | cpu | cuda | cuda:0
    default_confidence: float = 0.35
    nms_iou: float = 0.5

    # --- OCR / PII -------------------------------------------------------------
    ocr_enabled: bool = True
    ocr_min_confidence: float = 0.5
    presidio_enabled: bool = True  # used only when presidio-analyzer is installed
    # When False, raw OCR text containing PII is never persisted (only its masked form).
    store_raw_text: bool = False

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def weights_path(self, name: str) -> Path:
        p = Path(name)
        return p if p.is_absolute() else self.models_dir / p


@lru_cache
def get_settings() -> Settings:
    return Settings()
