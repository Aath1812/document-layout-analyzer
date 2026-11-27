"""SQLAlchemy relational definitions (spec §19 `backend/app/models/`).

The ORM classes live in `app.database.base` next to the engine/session setup; this package is the
spec's import path for them:  `from app.models import Document, Region, Model, ...`
"""

from app.database.base import (
    DOCUMENT_STATUSES,
    JOB_STATUSES,
    JOB_TYPES,
    LAYOUT_CLASSES,
    MODEL_STATUSES,
    ROLES,
    Base,
    Document,
    InferenceRun,
    Job,
    JobAttempt,
    Model,
    OCRResult,
    Page,
    PIIEntity,
    Region,
    TextLine,
    User,
)

__all__ = [
    "DOCUMENT_STATUSES",
    "JOB_STATUSES",
    "JOB_TYPES",
    "LAYOUT_CLASSES",
    "MODEL_STATUSES",
    "ROLES",
    "Base",
    "Document",
    "InferenceRun",
    "Job",
    "JobAttempt",
    "Model",
    "OCRResult",
    "PIIEntity",
    "Page",
    "Region",
    "TextLine",
    "User",
]
