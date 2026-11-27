"""Verify model weights against their manifests (spec §11/§13: SHA-256 integrity + mIoU quality gate).

    python scripts/verify_weights.py                      # every manifest in models/weights
    python scripts/verify_weights.py --gate 0.75 --require yolov8_publaynet_seg.pt

Checks for each `<weights>.json` manifest next to a weights file:
  * the file's SHA-256 equals manifest["sha256"]  (tampered / truncated weights fail)
  * if --gate is given, manifest["evaluation"]["mIoU"] >= gate  (unevaluated weights fail)
Exit code 1 on any failure, so `make check` / the deploy stops before serving bad weights.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=str(ROOT / "models" / "weights"))
    ap.add_argument("--gate", type=float, default=None, help="minimum evaluated mIoU (spec OBJ-002: 0.75)")
    ap.add_argument("--require", nargs="*", default=[], help="weights files that must exist and pass")
    args = ap.parse_args()

    wdir = Path(args.dir)
    failures: list[str] = []
    checked: set[str] = set()
    for manifest_path in sorted(wdir.glob("*.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            failures.append(f"{manifest_path.name}: invalid JSON ({exc})")
            continue
        fname = manifest.get("file") or manifest.get("weights") or ""
        weights = wdir / fname
        if not fname or not weights.is_file():
            continue  # manifest for weights that are not deployed here
        checked.add(weights.name)
        expected = manifest.get("sha256")
        actual = sha256(weights)
        status = "OK"
        if not expected:
            failures.append(f"{weights.name}: manifest has no sha256")
            status = "NO-HASH"
        elif actual != expected:
            failures.append(f"{weights.name}: sha256 mismatch (manifest {expected[:12]}…, file {actual[:12]}…)")
            status = "MISMATCH"
        miou = (manifest.get("evaluation") or {}).get("mIoU")
        if args.gate is not None:
            if miou is None:
                failures.append(f"{weights.name}: not evaluated (run inference.app.eval.evaluate --update-manifest)")
            elif miou < args.gate:
                failures.append(f"{weights.name}: mIoU {miou:.4f} < gate {args.gate}")
        print(f"{status:9s} {weights.name:40s} sha256 {actual[:16]}  mIoU {miou if miou is not None else 'n/a'}")
    for name in args.require:
        if name not in checked:
            failures.append(f"{name}: required weights or manifest missing in {wdir}")
    for f in failures:
        print(f"FAIL  {f}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
