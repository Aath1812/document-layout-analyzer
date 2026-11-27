"""SQLAlchemy ORM models (spec §7.2 DDL, extended with job attempts, OCR lines and PII entities).

Schema changes are versioned with Alembic (backend/migrations/); keep both in sync."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    CHAR,
    JSON,
    REAL,
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


NIL_UUID = "00000000-0000-0000-0000-000000000000"


class GUID(TypeDecorator):
    """spec §7.2 UUID keys: native `uuid` on PostgreSQL, CHAR(32) on SQLite; Python values are str.
    A malformed id from a URL binds as the nil UUID, so lookups return "not found" (404) instead of a DB error."""

    impl = Uuid(as_uuid=False)
    cache_ok = True

    def process_bind_param(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        try:
            return str(uuid.UUID(str(value)))
        except ValueError:
            return NIL_UUID


UUID = GUID()
JSONType = JSON().with_variant(JSONB(), "postgresql")  # spec: JSONB on PostgreSQL

# spec §3.4: UPLOADED -> QUEUED -> PROCESSING -> COMPLETED; PROCESSING -> FAILED -> RETRY;
#           COMPLETED -> OCR_PENDING -> OCR_COMPLETED
DOCUMENT_STATUSES = (
    "UPLOADED",
    "QUEUED",
    "PROCESSING",
    "COMPLETED",
    "FAILED",
    "RETRY",
    "OCR_PENDING",
    "OCR_COMPLETED",
)
JOB_STATUSES = ("QUEUED", "PROCESSING", "COMPLETED", "FAILED")  # spec §7.2 jobs.status
JOB_TYPES = ("SEGMENTATION", "OCR")  # spec §7.2 jobs.job_type
# job_attempts.status: PROCESSING | COMPLETED | RETRY (failed, will be retried) | FAILED (final)
MODEL_STATUSES = ("TRAINING", "STAGING", "PRODUCTION")
ROLES = ("ADMIN", "OPERATOR", "ML_ENGINEER", "VIEWER")
LAYOUT_CLASSES = ("text", "title", "list", "table", "figure")


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="OPERATOR")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (CheckConstraint(f"role IN {ROLES}", name="ck_users_role"),)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    uploaded_by: Mapped[str] = mapped_column(UUID, ForeignKey("users.id"), nullable=False)
    original_filename: Mapped[str] = mapped_column(Text, nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    storage_bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="UPLOADED")
    doc_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    doc_type_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_run_id: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    pages: Mapped[list[Page]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="Page.page_number"
    )
    jobs: Mapped[list[Job]] = relationship(back_populates="document", cascade="all, delete-orphan")
    runs: Mapped[list[InferenceRun]] = relationship(back_populates="document", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("file_size_bytes > 0", name="ck_documents_size"),
        CheckConstraint(f"status IN {DOCUMENT_STATUSES}", name="ck_documents_status"),
        Index("idx_docs_status", "status"),
    )


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(UUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    width_pixels: Mapped[int] = mapped_column(Integer, nullable=False)
    height_pixels: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped[Document] = relationship(back_populates="pages")
    __table_args__ = (UniqueConstraint("document_id", "page_number", name="uq_pages_doc_page"),)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(UUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    job_type: Mapped[str] = mapped_column(String(32), nullable=False, default="ANALYZE")
    run_id: Mapped[str | None] = mapped_column(UUID, nullable=True)  # OCR jobs: the segmentation run to read
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="QUEUED")
    options: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    document: Mapped[Document] = relationship(back_populates="jobs")
    attempts_log: Mapped[list[JobAttempt]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobAttempt.attempt_number"
    )
    __table_args__ = (
        CheckConstraint(f"job_type IN {JOB_TYPES}", name="ck_jobs_type"),
        CheckConstraint(f"status IN {JOB_STATUSES}", name="ck_jobs_status"),
        Index("idx_jobs_processing", "status", "priority", "queued_at"),
    )


class JobAttempt(Base):
    """One row per execution attempt — the audit trail behind retries (spec §7.1)."""

    __tablename__ = "job_attempts"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(UUID, ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    job: Mapped[Job] = relationship(back_populates="attempts_log")


class Model(Base):
    """Model registry (spec §7.2 `models`). Rows are synced from the weight manifests in models/weights/."""

    __tablename__ = "models"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    engine: Mapped[str] = mapped_column(String(32), nullable=False)  # yolo
    version: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)  # <stem>@<sha256[:12]>
    framework: Mapped[str] = mapped_column(String(100), nullable=False)
    architecture: Mapped[str] = mapped_column(String(255), nullable=False)
    weights_storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    metrics: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    manifest: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="STAGING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (CheckConstraint(f"status IN {MODEL_STATUSES}", name="ck_models_status"),)


class InferenceRun(Base):
    __tablename__ = "inference_runs"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(UUID, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    model_id: Mapped[str] = mapped_column(UUID, ForeignKey("models.id"), nullable=False)
    job_id: Mapped[str | None] = mapped_column(UUID, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    engine: Mapped[str] = mapped_column(String(64), nullable=False)
    model_versions: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    options: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    confidence_threshold: Mapped[float] = mapped_column(REAL, nullable=False)
    device: Mapped[str] = mapped_column(String(32), nullable=False)
    inference_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    summary: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)
    redacted_pdf_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    document: Mapped[Document] = relationship(back_populates="runs")


class Region(Base):
    __tablename__ = "regions"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    inference_run_id: Mapped[str] = mapped_column(UUID, ForeignKey("inference_runs.id", ondelete="CASCADE"))
    page_id: Mapped[str] = mapped_column(UUID, ForeignKey("pages.id", ondelete="CASCADE"), nullable=False)
    reading_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    class_name: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(REAL, nullable=False)
    x_min: Mapped[float] = mapped_column(REAL, nullable=False)
    y_min: Mapped[float] = mapped_column(REAL, nullable=False)
    x_max: Mapped[float] = mapped_column(REAL, nullable=False)
    y_max: Mapped[float] = mapped_column(REAL, nullable=False)
    polygon: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    mask_storage_key: Mapped[str | None] = mapped_column(Text, nullable=True)  # binary PNG in S3/MinIO
    sources: Mapped[dict] = mapped_column(JSONType, nullable=False, default=dict)  # per-engine votes
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    pii_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (
        CheckConstraint(f"class_name IN {LAYOUT_CLASSES}", name="ck_regions_class"),
        CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_regions_conf"),
        CheckConstraint("x_max >= x_min AND y_max >= y_min", name="ck_regions_bbox"),
        Index("idx_regions_lookup", "page_id", "class_name"),
        Index("idx_regions_run", "inference_run_id"),
    )


class OCRResult(Base):
    """Region-level OCR text (spec §7.2 `ocr_results`). Sensitive values are stored masked."""

    __tablename__ = "ocr_results"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    region_id: Mapped[str] = mapped_column(UUID, ForeignKey("regions.id", ondelete="CASCADE"), nullable=False)
    engine: Mapped[str] = mapped_column(String(64), nullable=False)
    text_content: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float | None] = mapped_column(REAL, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    __table_args__ = (Index("idx_ocr_region", "region_id"),)


class TextLine(Base):
    """OCR output, anchored to a layout region (or unassigned when outside all regions)."""

    __tablename__ = "text_lines"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    inference_run_id: Mapped[str] = mapped_column(UUID, ForeignKey("inference_runs.id", ondelete="CASCADE"))
    page_id: Mapped[str] = mapped_column(UUID, ForeignKey("pages.id", ondelete="CASCADE"), nullable=False)
    region_id: Mapped[str | None] = mapped_column(UUID, ForeignKey("regions.id", ondelete="CASCADE"))
    line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    quad: Mapped[list] = mapped_column(JSONType, nullable=False)
    has_pii: Mapped[bool] = mapped_column(default=False)
    __table_args__ = (Index("idx_lines_page_run", "page_id", "inference_run_id"),)


class PIIEntity(Base):
    """Detected sensitive value. The raw value is never stored — only its mask and a salted hash."""

    __tablename__ = "pii_entities"
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=new_id)
    inference_run_id: Mapped[str] = mapped_column(UUID, ForeignKey("inference_runs.id", ondelete="CASCADE"))
    page_id: Mapped[str] = mapped_column(UUID, ForeignKey("pages.id", ondelete="CASCADE"), nullable=False)
    region_id: Mapped[str | None] = mapped_column(UUID, ForeignKey("regions.id", ondelete="CASCADE"))
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    masked_value: Mapped[str] = mapped_column(Text, nullable=False)
    value_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    recognizer: Mapped[str] = mapped_column(String(64), nullable=False)
    validated: Mapped[bool] = mapped_column(default=False)
    quad: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    redacted: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (Index("idx_pii_page_run", "page_id", "inference_run_id"),)
