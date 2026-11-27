"""API performance benchmark (spec §12 NFR: p95 latency of read endpoints, upload/analyze acceptance time).

    python tests/performance/bench_api.py --base http://localhost:8088 --email admin@dla.local --password ...
    python tests/performance/bench_api.py ... --out data/evaluation/perf_api.json --concurrency 8 --requests 200

Measures, with N concurrent clients:
  * GET  /api/v1/health, /documents, /stats, /models       -> p50 / p95 / p99 ms, error rate
  * POST /documents (upload)                                -> 201 latency
  * POST /documents/{id}/analyze                            -> 202 acceptance latency (queueing, not inference)
  * end-to-end: analyze accepted -> job COMPLETED            -> seconds per page
Only the standard library is used so it runs anywhere (the Vultr server, a laptop).
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, round(p / 100 * (len(s) - 1))))
    return s[k]


class Client:
    def __init__(self, base: str, token: str | None = None) -> None:
        self.base = base.rstrip("/")
        self.token = token

    def call(self, method: str, path: str, body: bytes | None = None, ctype: str | None = None) -> tuple[int, bytes]:
        req = urllib.request.Request(self.base + path, data=body, method=method)  # noqa: S310 - operator-given URL
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310  # nosec B310
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def json(self, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
        status, raw = self.call(
            method,
            path,
            json.dumps(payload).encode() if payload is not None else None,
            "application/json" if payload is not None else None,
        )
        try:
            return status, json.loads(raw or b"{}")
        except ValueError:
            return status, {}


def multipart(path: Path) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    ctype = "application/pdf" if path.suffix.lower() == ".pdf" else "image/png"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode()
        + path.read_bytes()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return body, f"multipart/form-data; boundary={boundary}"


def timed(fn) -> tuple[float, int]:  # noqa: ANN001
    t0 = time.perf_counter()
    status = fn()
    return (time.perf_counter() - t0) * 1000, status


def summarize(samples: list[tuple[float, int]], ok=(200,)) -> dict:  # noqa: B006
    lat = [ms for ms, _ in samples]
    errors = sum(1 for _, st in samples if st not in ok)
    return {
        "n": len(samples),
        "p50_ms": round(pct(lat, 50), 1),
        "p95_ms": round(pct(lat, 95), 1),
        "p99_ms": round(pct(lat, 99), 1),
        "mean_ms": round(statistics.fmean(lat), 1) if lat else 0,
        "error_rate": round(errors / max(1, len(samples)), 4),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8080")
    ap.add_argument("--email", default="admin@dla.local")
    ap.add_argument("--password", required=True)
    ap.add_argument("--requests", type=int, default=100, help="requests per read endpoint")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--uploads", type=int, default=5)
    ap.add_argument("--sample", default=str(ROOT / "samples" / "sample_contract.png"))
    ap.add_argument("--e2e-timeout", type=float, default=600)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    anon = Client(args.base)
    st, tok = anon.json("POST", "/api/v1/auth/login", {"email": args.email, "password": args.password})
    if st != 200:
        raise SystemExit(f"login failed: HTTP {st} {tok}")
    c = Client(args.base, tok["accessToken"] if "accessToken" in tok else tok["access_token"])

    report: dict = {
        "base": args.base,
        "concurrency": args.concurrency,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    reads = {
        "health": "/api/v1/health",
        "documents": "/api/v1/documents?limit=20",
        "stats": "/api/v1/stats?days=14",
        "models": "/api/v1/models",
    }
    with ThreadPoolExecutor(args.concurrency) as pool:
        for name, path in reads.items():
            client = anon if name == "health" else c
            samples = list(
                pool.map(lambda _, cl=client, pa=path: timed(lambda: cl.call("GET", pa)[0]), range(args.requests))
            )
            report[f"GET {name}"] = summarize(samples)
            print(f"GET {name:10s} {report[f'GET {name}']}")

    sample = Path(args.sample)
    body, ctype = multipart(sample)
    uploads, accepts, e2e, doc_ids = [], [], [], []
    for _ in range(args.uploads):
        holder: dict = {}

        def up(holder: dict = holder) -> int:
            st, raw = c.call("POST", "/api/v1/documents", body, ctype)
            holder.update(json.loads(raw or b"{}"))
            return st

        uploads.append(timed(up))
        doc_id = holder.get("id")
        if not doc_id:
            continue
        doc_ids.append(doc_id)
        job: dict = {}

        def analyze(doc_id: str = doc_id, job: dict = job) -> int:
            st, j = c.json(
                "POST", f"/api/v1/documents/{doc_id}/analyze", {"engine": "yolo", "ocr": True, "redact": True}
            )
            job.update(j)
            return st

        t_start = time.perf_counter()
        accepts.append(timed(analyze))
        job_id = job.get("jobId")
        while job_id and time.perf_counter() - t_start < args.e2e_timeout:
            _, j = c.json("GET", f"/api/v1/jobs/{job_id}")
            if j.get("status") in ("COMPLETED", "FAILED", "CANCELLED"):
                e2e.append({"status": j.get("status"), "seconds": round(time.perf_counter() - t_start, 2)})
                break
            time.sleep(0.5)
    report["POST upload"] = summarize(uploads, ok=(200, 201))
    report["POST analyze (202 accepted)"] = summarize(accepts, ok=(202,))
    secs = [r["seconds"] for r in e2e if r["status"] == "COMPLETED"]
    report["analysis end-to-end (1 page, OCR + redaction)"] = {
        "n": len(e2e),
        "completed": len(secs),
        "mean_s": round(statistics.fmean(secs), 2) if secs else None,
        "p95_s": round(pct(secs, 95), 2) if secs else None,
    }
    for k in ("POST upload", "POST analyze (202 accepted)", "analysis end-to-end (1 page, OCR + redaction)"):
        print(f"{k:45s} {report[k]}")
    for doc_id in doc_ids:  # clean up benchmark documents
        c.call("DELETE", f"/api/v1/documents/{doc_id}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2))
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
