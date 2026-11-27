"""Visual redaction of sensitive spans, faces and QR codes on page images."""

from __future__ import annotations

import logging
from typing import Literal

import cv2
import numpy as np

from app.pipeline.types import BoundingBox, PIIMatch

log = logging.getLogger(__name__)

RedactionStyle = Literal["masked_text", "blur", "pixelate", "fill"]
REDACTION_STYLES: tuple[str, ...] = ("masked_text", "blur", "pixelate", "fill")


# --- image-level detectors -------------------------------------------------------------------------


def _cascade(name: str) -> cv2.CascadeClassifier | None:
    try:
        path = cv2.data.haarcascades + name  # type: ignore[attr-defined]
        c = cv2.CascadeClassifier(path)
        return None if c.empty() else c
    except Exception:  # noqa: BLE001
        return None


_FACE = _cascade("haarcascade_frontalface_default.xml")


def detect_faces(image: np.ndarray) -> list[PIIMatch]:
    """ID-card photo detection (Haar cascade; fast and dependency-free)."""
    if _FACE is None:
        return []
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    min_side = max(24, int(min(h, w) * 0.06))
    faces = _FACE.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_side, min_side))
    out: list[PIIMatch] = []
    for x, y, fw, fh in faces:
        # expand to cover hair/neck — ID photos are framed portraits
        ex, ey = int(fw * 0.35), int(fh * 0.5)
        x0, y0 = max(0, x - ex), max(0, y - ey)
        x1, y1 = min(w, x + fw + ex), min(h, y + fh + ey)
        out.append(PIIMatch("FACE", "", 0, 0, 0.8, "haar-face", quad=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]]))
    return out


def detect_qr_codes(image: np.ndarray) -> list[PIIMatch]:
    """Aadhaar 'Secure QR' encodes the holder's full demographic data + photo — always redact."""
    out: list[PIIMatch] = []
    try:
        det = cv2.QRCodeDetector()
        ok, points = det.detectMulti(image)
        if ok and points is not None:
            for quad in points:
                q = quad.reshape(-1, 2)
                b = BoundingBox.from_quad(q.tolist())
                pad = 0.08 * max(b.width, b.height)
                out.append(
                    PIIMatch(
                        "QR_CODE",
                        "",
                        0,
                        0,
                        0.9,
                        "opencv-qr",
                        quad=[
                            [b.x_min - pad, b.y_min - pad],
                            [b.x_max + pad, b.y_min - pad],
                            [b.x_max + pad, b.y_max + pad],
                            [b.x_min - pad, b.y_max + pad],
                        ],
                    )
                )
    except Exception as exc:  # noqa: BLE001
        log.debug("QR detection failed: %s", exc)
    return out


# --- drawing ---------------------------------------------------------------------------------------


def _poly(quad: list[list[float]], w: int, h: int) -> np.ndarray:
    pts = np.array(quad, dtype=np.float32)
    pts[:, 0] = np.clip(pts[:, 0], 0, w - 1)
    pts[:, 1] = np.clip(pts[:, 1], 0, h - 1)
    return pts.astype(np.int32)


def _fit_text(img: np.ndarray, text: str, box: tuple[int, int, int, int], color: tuple[int, int, int]) -> None:
    x0, y0, x1, y1 = box
    bw, bh = max(x1 - x0, 1), max(y1 - y0, 1)
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 1.0
    (tw, th), _ = cv2.getTextSize(text, font, scale, 1)
    scale = min(bw / max(tw, 1), (bh * 0.75) / max(th, 1))
    scale = max(scale, 0.2)
    thickness = max(1, int(scale * 1.6))
    (tw, th), base = cv2.getTextSize(text, font, scale, thickness)
    org = (x0 + max(0, (bw - tw) // 2), y0 + (bh + th) // 2)
    cv2.putText(img, text, org, font, scale, color, thickness, cv2.LINE_AA)


def redact(image: np.ndarray, entities: list[PIIMatch], style: RedactionStyle = "masked_text") -> np.ndarray:
    out = image.copy()
    h, w = out.shape[:2]
    for ent in entities:
        if not ent.quad:
            continue
        pts = _poly(ent.quad, w, h)
        x, y, bw, bh = cv2.boundingRect(pts)
        if bw < 2 or bh < 2:
            continue
        mask = np.zeros((h, w), np.uint8)
        cv2.fillPoly(mask, [pts], 255)
        roi = (slice(y, y + bh), slice(x, x + bw))
        image_like = ent.entity_type in ("FACE", "QR_CODE", "SIGNATURE")
        eff_style = style
        if style == "masked_text" and image_like:
            eff_style = "pixelate"

        if eff_style == "blur":
            k = max(31, (max(bw, bh) // 2) | 1)
            blurred = cv2.GaussianBlur(out[roi], (k, k), 0)
            blurred = cv2.GaussianBlur(blurred, (k, k), 0)  # double pass: single blur on text is reversible
            region = out[roi]
            m = mask[roi] > 0
            region[m] = blurred[m]
        elif eff_style == "pixelate":
            block = max(6, min(bw, bh) // 6)
            small = cv2.resize(out[roi], (max(1, bw // block), max(1, bh // block)), interpolation=cv2.INTER_AREA)
            pix = cv2.resize(small, (bw, bh), interpolation=cv2.INTER_NEAREST)
            region = out[roi]
            m = mask[roi] > 0
            region[m] = pix[m]
        elif eff_style == "fill":
            cv2.fillPoly(out, [pts], (0, 0, 0))
        else:  # masked_text: cover with the local paper colour and print the masked value, e.g. XXXX XXXX 1234
            ring = cv2.dilate(mask, np.ones((7, 7), np.uint8)) - mask
            bg = np.median(out[ring > 0], axis=0) if (ring > 0).any() else np.array([255, 255, 255])
            bg_col = tuple(int(c) for c in bg)
            cv2.fillPoly(out, [pts], bg_col)
            lum = 0.114 * bg_col[0] + 0.587 * bg_col[1] + 0.299 * bg_col[2]
            ink = (20, 20, 20) if lum > 110 else (235, 235, 235)
            cv2.polylines(out, [pts], True, (60, 60, 200), max(1, bh // 18), cv2.LINE_AA)
            _fit_text(out, ent.masked_value or "XXXX", (x, y, x + bw, y + bh), ink)
    return out
