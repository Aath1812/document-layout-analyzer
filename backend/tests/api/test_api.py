"""API tests — mirror spec §12.2 TEST-001..006."""

from __future__ import annotations

import io

from PIL import Image

from conftest import png_bytes


def _upload(client, data: bytes, name: str = "doc.png"):  # noqa: ANN001, ANN202
    return client.post("/api/v1/documents", files={"file": (name, io.BytesIO(data), "application/octet-stream")})


def _run_worker_once() -> None:
    from app.worker import Worker

    assert Worker("test-worker").run_once()


def _drain() -> int:
    """Run the worker until the queue is empty (e.g. SEGMENTATION followed by its chained OCR job)."""
    from app.worker import Worker

    w, n = Worker("test-worker"), 0
    while w.run_once():
        n += 1
    return n


def test_auth_required(app_client):
    r = app_client.get("/api/v1/documents", headers={"Authorization": ""})
    assert r.status_code == 401


def test_upload_valid_pdf_returns_201(app_client):  # TEST-001
    buf = io.BytesIO()
    Image.new("RGB", (400, 500), "white").save(buf, "PDF")
    r = _upload(app_client, buf.getvalue(), "contract.pdf")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["mediaType"] == "application/pdf" and body["pageCount"] == 1 and len(body["id"]) == 36


def test_spoofed_extension_rejected_415(app_client):  # TEST-002
    r = _upload(app_client, b"#!/bin/bash\necho pwned\n" * 10, "invoice.pdf")
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "UNSUPPORTED_MEDIA"


def test_oversize_rejected_413(app_client, monkeypatch):  # TEST-003
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    r = _upload(app_client, b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10), "big.pdf")
    assert r.status_code == 413


def test_full_pipeline_with_redaction(app_client):  # TEST-004 (pipeline output) + US-004 JSON contract
    from make_samples import id_card

    doc = _upload(app_client, png_bytes(id_card()), "card.png").json()
    r = app_client.post(f"/api/v1/documents/{doc['id']}/analyze", json={"engine": "yolo", "redactionStyle": "masked_text"})
    assert r.status_code == 202
    job_id = r.json()["jobId"]
    assert app_client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "QUEUED"

    _run_worker_once()  # SEGMENTATION: renders pages, layout, masks -> COMPLETED, then queues OCR

    job = app_client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "COMPLETED" and job["jobType"] == "SEGMENTATION", job
    assert job["attemptsLog"][0]["status"] == "COMPLETED"
    detail = app_client.get(f"/api/v1/documents/{doc['id']}").json()
    assert detail["status"] == "OCR_PENDING" and detail["latestJob"]["jobType"] == "OCR"

    _run_worker_once()  # chained OCR job -> OCR_COMPLETED
    detail = app_client.get(f"/api/v1/documents/{doc['id']}").json()
    assert detail["status"] == "OCR_COMPLETED"
    assert detail["docType"] == "AADHAAR"
    assert detail["latestRun"]["hasRedactedPdf"] is True

    page = app_client.get(f"/api/v1/documents/{doc['id']}/pages/1/regions").json()["data"]
    assert {r["className"] for r in page["regions"]} == {"title", "text"}
    assert all(set(r["bbox"]) == {"xMin", "yMin", "xMax", "yMax"} for r in page["regions"])
    ents = {e["entityType"]: e for e in page["entities"]}
    assert "AADHAAR" in ents and ents["AADHAAR"]["maskedValue"].startswith("XXXX XXXX ")
    assert ents["AADHAAR"]["validated"] is True
    # raw Aadhaar digits must not leak through any text field. Random UUIDs and HMAC hashes are removed first:
    # they are hex and contain "4719" by chance in ~1 % of runs, which made this check flaky.
    import json
    import re

    blob = json.dumps(page)
    blob = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uuid>", blob)
    blob = re.sub(r"\b[0-9a-f]{32,}\b", "<hash>", blob)
    assert "4719" not in blob and "528347190367" not in blob.replace(" ", "")

    img = app_client.get(f"/api/v1/documents/{doc['id']}/pages/1/image", params={"variant": "redacted"})
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert "no-store" in img.headers["cache-control"]  # a re-analysis must never show a cached old redaction
    pdf = app_client.get(f"/api/v1/documents/{doc['id']}/redacted.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    export = app_client.get(f"/api/v1/documents/{doc['id']}/export").json()
    assert export["document"]["docType"] == "AADHAAR" and len(export["pages"]) == 1


def test_worker_crash_requeues_with_attempts(app_client, monkeypatch):  # TEST-005
    doc = _upload(app_client, png_bytes(Image.new("RGB", (300, 300), "white"))).json()
    job_id = app_client.post(f"/api/v1/documents/{doc['id']}/analyze", json={}).json()["jobId"]

    def boom(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("simulated worker crash")

    monkeypatch.setattr("app.worker.run_job", boom)
    _run_worker_once()
    job = app_client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "QUEUED" and job["attempts"] == 1 and "simulated" in job["errorMessage"]
    assert job["attemptsLog"][0]["status"] == "RETRY"  # TEST-005: job flags RETRY; attempts tick
    assert app_client.get(f"/api/v1/documents/{doc['id']}").json()["status"] == "RETRY"
    _run_worker_once()
    _run_worker_once()
    job = app_client.get(f"/api/v1/jobs/{job_id}").json()
    assert job["status"] == "FAILED" and job["attempts"] == 3 and len(job["attemptsLog"]) == 3
    assert [a["status"] for a in job["attemptsLog"]] == ["RETRY", "RETRY", "FAILED"]


def test_blank_page_returns_empty_entities(app_client):  # TEST-006
    doc = _upload(app_client, png_bytes(Image.new("RGB", (600, 800), "white"))).json()
    app_client.post(f"/api/v1/documents/{doc['id']}/analyze", json={})
    _drain()
    page = app_client.get(f"/api/v1/documents/{doc['id']}/pages/1/regions").json()["data"]
    assert page["entities"] == [] and page["lines"] == []
    assert isinstance(page["regions"], list)


def test_viewer_cannot_upload(app_client):
    r = app_client.post("/api/v1/auth/users", json={"email": "v@test.local", "password": "viewer-pass-1", "role": "VIEWER"})
    assert r.status_code == 201
    tok = app_client.post("/api/v1/auth/login", json={"email": "v@test.local", "password": "viewer-pass-1"}).json()["accessToken"]
    r = app_client.post("/api/v1/documents", files={"file": ("a.png", io.BytesIO(png_bytes(Image.new("RGB", (10, 10)))))},
                        headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 403


def test_segment_then_ocr_states_masks_and_ocr_results(app_client):  # spec 3.4 + 8.1 + 8.2
    from make_samples import id_card

    doc = _upload(app_client, png_bytes(id_card()), "card.png").json()
    # OCR before any segmentation is a client error
    assert app_client.post(f"/api/v1/documents/{doc['id']}/ocr", json={}).status_code == 409

    r = app_client.post(f"/api/v1/documents/{doc['id']}/segment", json={})
    assert r.status_code == 202
    assert app_client.get(f"/api/v1/jobs/{r.json()['jobId']}").json()["jobType"] == "SEGMENTATION"
    _drain()
    detail = app_client.get(f"/api/v1/documents/{doc['id']}").json()
    assert detail["status"] == "COMPLETED"
    page = app_client.get(f"/api/v1/documents/{doc['id']}/pages/1/regions").json()["data"]
    assert page["lines"] == [] and all(reg["text"] is None for reg in page["regions"])
    region = page["regions"][0]
    assert region["mask"]["available"] is True
    assert region["mask"]["storageKey"].startswith(f"masks/{doc['id']}/{detail['latestRunId']}/page-1/region-")
    mask = app_client.get(region["mask"]["url"])
    assert mask.status_code == 200 and mask.content.startswith(b"\x89PNG")

    r = app_client.post(f"/api/v1/documents/{doc['id']}/ocr", json={"redactionStyle": "fill"})
    assert r.status_code == 202
    job = app_client.get(f"/api/v1/jobs/{r.json()['jobId']}").json()
    assert job["jobType"] == "OCR" and job["runId"] == detail["latestRunId"]
    assert app_client.get(f"/api/v1/documents/{doc['id']}").json()["status"] == "OCR_PENDING"
    _drain()
    detail2 = app_client.get(f"/api/v1/documents/{doc['id']}").json()
    assert detail2["status"] == "OCR_COMPLETED" and detail2["latestRunId"] == detail["latestRunId"]
    assert detail2["docType"] == "AADHAAR" and detail2["latestRun"]["hasRedactedPdf"] is True
    page = app_client.get(f"/api/v1/documents/{doc['id']}/pages/1/regions").json()["data"]
    assert page["lines"] and any(reg["text"] for reg in page["regions"])

    from sqlalchemy import select

    from app.database.base import OCRResult
    from app.database.session import SessionLocal

    with SessionLocal() as db:
        rows = db.execute(select(OCRResult)).scalars().all()
    assert rows and all(r.engine.startswith("rapidocr") for r in rows)
    assert not any("4719" in r.text_content for r in rows)  # stored masked


def test_registry_stats_and_drift(app_client):
    from app.services.analysis import class_drift

    models = app_client.get("/api/v1/models").json()
    assert "registry" in models and isinstance(models["registry"], list)
    doc = _upload(app_client, png_bytes(Image.new("RGB", (400, 400), "white"))).json()
    app_client.post(f"/api/v1/documents/{doc['id']}/segment", json={})
    _drain()
    stats = app_client.get("/api/v1/stats").json()
    assert stats["totals"]["documents"] == 1 and stats["regionsByClass"]["title"] == 1
    assert stats["jobsByType"] == {"SEGMENTATION": 1} and len(stats["usage"]) == 14
    # timestamps must carry a UTC offset, or browsers show them shifted by the local zone (e.g. "5 h ago" in IST)
    assert stats["recentJobs"] and all(j["queuedAt"].endswith("+00:00") for j in stats["recentJobs"])
    # spec 14: D_drift = sum |P_inf - P_base| ; identical -> 0, disjoint -> 2
    base = {"text": 0.5, "title": 0.5, "list": 0.0, "table": 0.0, "figure": 0.0}
    assert class_drift(None, {"text": 1, "title": 1}, base)["value"] == 0.0
    assert class_drift(None, {"table": 3}, base)["value"] == 2.0
