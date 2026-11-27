"""Pydantic request/response contracts (camelCase on the wire, spec §8.2)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)

    @field_serializer("*", when_used="json", check_fields=False)
    def _ser_dt(self, v):  # noqa: ANN001, ANN202
        if isinstance(v, datetime):
            return (v if v.tzinfo else v.replace(tzinfo=UTC)).isoformat()
        return v


# --- auth -------------------------------------------------------------------------------------------
class LoginRequest(ApiModel):
    email: str
    password: str


class TokenResponse(ApiModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth2 token type, not a secret
    expires_in: int
    user: UserOut


class UserOut(ApiModel):
    id: str | None
    email: str
    role: str


class UserCreate(ApiModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=320)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["ADMIN", "OPERATOR", "ML_ENGINEER", "VIEWER"] = "OPERATOR"


# --- documents --------------------------------------------------------------------------------------
class PageOut(ApiModel):
    page_number: int
    width_pixels: int
    height_pixels: int


class DocumentOut(ApiModel):
    id: str
    original_filename: str
    media_type: str
    file_size_bytes: int
    sha256_hash: str
    page_count: int
    status: str
    doc_type: str | None = None
    doc_type_confidence: float | None = None
    latest_run_id: str | None = None
    created_at: datetime


class DocumentDetail(DocumentOut):
    pages: list[PageOut]
    latest_run: RunOut | None = None
    latest_job: JobOut | None = None


class DocumentList(ApiModel):
    items: list[DocumentOut]
    total: int
    page: int
    page_size: int


class AnalyzeRequest(ApiModel):
    engine: Literal["yolo"] = "yolo"
    confidence: float = Field(0.35, ge=0.05, le=0.95)
    ocr: bool = True
    ocr_mode: Literal["page", "region"] = "region"  # spec BR-010: isolated region crops feed the OCR engine
    redact: bool = True
    redaction_style: Literal["masked_text", "blur", "pixelate", "fill"] = "masked_text"
    entity_types: list[str] | None = None
    redact_faces: bool | None = None
    redact_qr: bool | None = None
    priority: int = Field(100, ge=0, le=1000)


class OcrRequest(ApiModel):
    """POST /documents/{id}/ocr - region-anchored OCR (+ sensitive-data redaction) over an existing run."""

    run_id: str | None = None  # default: the document's latest segmentation run
    ocr_mode: Literal["page", "region"] = "region"  # spec BR-010: isolated region crops feed the OCR engine
    redact: bool = True
    redaction_style: Literal["masked_text", "blur", "pixelate", "fill"] = "masked_text"
    entity_types: list[str] | None = None
    redact_faces: bool | None = None
    redact_qr: bool | None = None
    priority: int = Field(100, ge=0, le=1000)


class JobAttemptOut(ApiModel):
    attempt_number: int
    worker_id: str | None
    status: str
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None


class JobOut(ApiModel):
    id: str
    document_id: str
    job_type: str
    run_id: str | None = None
    status: str
    progress: float
    stage: str | None
    attempts: int
    max_attempts: int
    error_message: str | None
    options: dict
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class JobDetail(JobOut):
    attempts_log: list[JobAttemptOut] = []


class JobAccepted(ApiModel):
    job_id: str
    status: str
    document_id: str
    poll_url: str


class RunOut(ApiModel):
    id: str
    model_id: str | None = None
    engine: str
    model_versions: dict
    options: dict
    confidence_threshold: float
    device: str
    inference_ms: int
    summary: dict
    has_redacted_pdf: bool = False
    created_at: datetime


# --- regions ----------------------------------------------------------------------------------------
class BBoxOut(ApiModel):
    x_min: float
    y_min: float
    x_max: float
    y_max: float


class MaskOut(ApiModel):
    available: bool
    storage_key: str | None = None
    url: str | None = None  # API route serving the binary PNG (cropped to the bbox)


class RegionOut(ApiModel):
    id: str
    reading_order: int
    class_name: str
    confidence: float
    bbox: BBoxOut
    mask: MaskOut
    polygon: list[list[float]] | None
    sources: dict
    text: str | None
    text_confidence: float | None
    pii_count: int


class TextLineOut(ApiModel):
    id: str
    region_id: str | None
    line_index: int
    text: str
    confidence: float
    quad: list[list[float]]
    has_pii: bool


class EntityOut(ApiModel):
    id: str
    region_id: str | None
    entity_type: str
    masked_value: str
    confidence: float
    recognizer: str
    validated: bool
    quad: list[list[float]] | None
    redacted: bool


class PageRegions(ApiModel):
    page_number: int
    dimensions: dict
    run_id: str | None
    regions: list[RegionOut]
    lines: list[TextLineOut]
    entities: list[EntityOut]


class ModelOut(ApiModel):
    id: str
    name: str
    engine: str
    version: str
    framework: str
    architecture: str
    weights_storage_key: str
    sha256: str
    metrics: dict
    manifest: dict
    status: str
    created_at: datetime


class ModelStatusUpdate(ApiModel):
    status: Literal["TRAINING", "STAGING", "PRODUCTION"]


class Envelope(ApiModel):
    data: PageRegions
    request_id: str | None = None


TokenResponse.model_rebuild()
DocumentDetail.model_rebuild()
