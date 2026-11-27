from __future__ import annotations

import io
import sys
from pathlib import Path

import numpy as np
import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))  # inference.app.eval


class FakeLayoutEngine:
    """Deterministic layout engine for API tests: one title band + one text block per page."""

    name = "fake"
    version = "fake@test"

    def predict(self, image: np.ndarray, conf: float):  # noqa: ANN201
        from app.pipeline.types import BoundingBox, LayoutRegion

        h, w = image.shape[:2]
        return [
            LayoutRegion("title", 0.95, BoundingBox(0, 0, w, h * 0.15), sources={"fake": {"class": "title", "confidence": 0.95}}),
            LayoutRegion("text", 0.9, BoundingBox(w * 0.3, h * 0.2, w, h * 0.7), polygon=[[w * 0.3, h * 0.2], [w, h * 0.2], [w, h * 0.7], [w * 0.3, h * 0.7]],
                         sources={"fake": {"class": "text", "confidence": 0.9}}),
        ]

    def info(self) -> dict:
        return {"name": self.name, "version": self.version}


@pytest.fixture()
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("DLA_DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("DLA_STORAGE_BACKEND", "local")
    monkeypatch.setenv("DLA_LOCAL_STORAGE_ROOT", str(tmp_path / "storage"))
    monkeypatch.setenv("DLA_RUN_WORKER_IN_PROCESS", "false")
    monkeypatch.setenv("DLA_AUTH_ENABLED", "true")
    monkeypatch.setenv("DLA_BOOTSTRAP_ADMIN_EMAIL", "admin@test.local")
    monkeypatch.setenv("DLA_BOOTSTRAP_ADMIN_PASSWORD", "admin-password-1")
    monkeypatch.setenv("DLA_PRESIDIO_ENABLED", "false")
    monkeypatch.setenv("DLA_LOG_JSON", "false")
    monkeypatch.setenv("DLA_MODELS_DIR", str(tmp_path / "weights"))
    (tmp_path / "weights").mkdir()

    from app.core.config import get_settings
    from app.database import session as db_session
    from app.storage.base import get_storage

    get_settings.cache_clear()
    get_storage.cache_clear()
    db_session.reset_engine()

    import app.pipeline.layout as layout

    fake = FakeLayoutEngine()
    monkeypatch.setattr(layout, "get_engine", lambda name: fake)
    monkeypatch.setattr("app.pipeline.orchestrator.get_engine", lambda name: fake)
    monkeypatch.setattr("app.api.v1.documents.engine_status",
                        lambda: [{"engine": e, "available": True, "missingWeights": []} for e in ("yolo",)])

    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as client:
        r = client.post("/api/v1/auth/login", json={"email": "admin@test.local", "password": "admin-password-1"})
        assert r.status_code == 200, r.text
        client.headers["Authorization"] = f"Bearer {r.json()['accessToken']}"
        yield client
    db_session.reset_engine()
    get_settings.cache_clear()
    get_storage.cache_clear()


def png_bytes(img) -> bytes:  # noqa: ANN001
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
