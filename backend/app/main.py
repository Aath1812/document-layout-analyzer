"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, request_id_var
from app.core.metrics import HTTP_REQUESTS
from app.core.security import ensure_bootstrap_admin
from app.database.session import SessionLocal, init_db

log = logging.getLogger("dla.api")


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201
    s = get_settings()
    configure_logging(s.log_level, s.log_json, service="dla-api")
    if s.environment == "production":
        if s.jwt_secret.startswith("change-me") or len(s.jwt_secret) < 32:
            raise RuntimeError("DLA_JWT_SECRET must be set to a random value of >= 32 characters in production")
        if s.bootstrap_admin_password in ("admin12345", "replace-me-strong-password"):
            raise RuntimeError("DLA_BOOTSTRAP_ADMIN_PASSWORD must be changed in production")
    init_db()
    from app.services.models import sync_registry

    with SessionLocal() as db:
        ensure_bootstrap_admin(db)
        try:
            sync_registry(db)
        except Exception:  # noqa: BLE001 - the registry must never stop the API from starting
            log.exception("Model registry sync failed")
    worker = None
    if s.run_worker_in_process:
        from app.worker import start_background_worker

        worker = start_background_worker()
    log.info(
        "API started (env=%s, storage=%s, db=%s)",
        s.environment,
        s.storage_backend,
        "sqlite" if s.is_sqlite else "postgresql",
    )
    yield
    if worker:
        worker.stop()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title=s.app_name,
        version="1.0.0",
        description="Layout segmentation (YOLOv8-seg), region-anchored OCR and "
        "sensitive-information redaction for documents and Indian ID cards.",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "Content-Disposition"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # noqa: ANN001, ANN202
        rid = request.headers.get("X-Request-ID") or f"req-{uuid.uuid4().hex[:16]}"
        request_id_var.set(rid)
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        route = request.scope.get("route")
        HTTP_REQUESTS.labels(request.method, getattr(route, "path", "unmatched"), response.status_code).inc()
        return response

    register_exception_handlers(app)
    app.include_router(api_router)
    return app


app = create_app()
