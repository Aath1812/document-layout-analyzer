"""Input validation and page rendering (spec §6.1c: "Rendering pages using Poppler/OpenCV").

PDFs are rasterised with Poppler (`pdftoppm`, installed in the Docker images); PyMuPDF is the fallback where
Poppler is not installed (e.g. a Windows dev box). Images are decoded with Pillow and normalised with OpenCV.
DLA_PDF_RENDERER = auto | poppler | pymupdf.
"""

from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess  # nosec B404 - fixed argv, no shell
import tempfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

# Magic-byte signatures -> (canonical media type, extension)
_SIGNATURES: list[tuple[bytes, str, str]] = [
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"II*\x00", "image/tiff", "tiff"),
    (b"MM\x00*", "image/tiff", "tiff"),
    (b"BM", "image/bmp", "bmp"),
]


@dataclass(frozen=True)
class SniffResult:
    media_type: str
    extension: str


def sniff_media_type(data: bytes) -> SniffResult | None:
    """Detect file type from content, never from the (spoofable) filename or client MIME header."""
    head = data[:16]
    for sig, mt, ext in _SIGNATURES:
        if head.startswith(sig):
            return SniffResult(mt, ext)
    if head[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return SniffResult("image/webp", "webp")
    # PDFs may have leading junk bytes before the header (allowed by spec within first 1 KB)
    if b"%PDF-" in data[:1024]:
        return SniffResult("application/pdf", "pdf")
    return None


log = logging.getLogger(__name__)


def verify_image(data: bytes) -> None:
    """Reject truncated/corrupted images at upload (BR-002) without fully decoding them."""
    with Image.open(io.BytesIO(data)) as im:
        im.verify()


def count_pages(data: bytes, media_type: str) -> int:
    if media_type == "application/pdf":
        import pymupdf as fitz

        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("Encrypted PDFs are not supported")
            return doc.page_count
    if media_type == "image/tiff":
        with Image.open(io.BytesIO(data)) as im:
            return getattr(im, "n_frames", 1)
    return 1


def _limit_size(img: np.ndarray, max_side: int) -> np.ndarray:
    h, w = img.shape[:2]
    scale = max_side / max(h, w)
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return img


def _pil_to_bgr(im: Image.Image) -> np.ndarray:
    im = ImageOps.exif_transpose(im)  # honour camera orientation (phone photos of ID cards)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    return cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR)


def render_pages(
    data: bytes, media_type: str, *, dpi: int = 200, max_side: int = 4000, max_pages: int = 100
) -> list[np.ndarray]:
    """Return BGR uint8 page images."""
    pages: list[np.ndarray] = []
    if media_type == "application/pdf":
        renderer = os.environ.get("DLA_PDF_RENDERER", "auto").lower()
        if renderer in ("auto", "poppler") and shutil.which("pdftoppm"):
            return [_limit_size(p, max_side) for p in _render_poppler(data, dpi, max_pages)]
        if renderer == "poppler":
            raise RuntimeError("DLA_PDF_RENDERER=poppler but pdftoppm is not installed")
        import pymupdf as fitz

        with fitz.open(stream=data, filetype="pdf") as doc:
            zoom = dpi / 72.0
            for i, page in enumerate(doc):
                if i >= max_pages:
                    break
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, colorspace=fitz.csRGB)
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                pages.append(_limit_size(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), max_side))
        return pages

    with Image.open(io.BytesIO(data)) as im:
        n = getattr(im, "n_frames", 1)
        for i in range(min(n, max_pages)):
            im.seek(i)
            pages.append(_limit_size(_pil_to_bgr(im.copy()), max_side))
    return pages


def _render_poppler(data: bytes, dpi: int, max_pages: int) -> list[np.ndarray]:
    with tempfile.TemporaryDirectory(prefix="dla-render-") as tmp:
        src = Path(tmp) / "in.pdf"
        src.write_bytes(data)
        cmd = [
            shutil.which("pdftoppm") or "pdftoppm",
            "-r",
            str(int(dpi)),
            "-png",
            "-f",
            "1",
            "-l",
            str(int(max_pages)),
            str(src),
            str(Path(tmp) / "page"),
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=600, check=False)  # nosec B603
        if proc.returncode != 0:
            raise ValueError(f"pdftoppm failed: {proc.stderr.decode(errors='replace')[:300]}")
        files = sorted(Path(tmp).glob("page-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        out = []
        for f in files:
            img = cv2.imread(str(f), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"could not decode rendered page {f.name}")
            out.append(img)
        return out


def encode_png(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img, [cv2.IMWRITE_PNG_COMPRESSION, 6])
    if not ok:
        raise RuntimeError("PNG encoding failed")
    return buf.tobytes()


def decode_image(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Could not decode image")
    return img


def images_to_pdf(images: list[np.ndarray], dpi: int = 200) -> bytes:
    """Assemble (redacted) page rasters into a PDF. Rasterising guarantees no hidden text layer leaks PII."""
    import pymupdf as fitz

    out = fitz.open()
    for img in images:
        h, w = img.shape[:2]
        page = out.new_page(width=w * 72.0 / dpi, height=h * 72.0 / dpi)
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        page.insert_image(page.rect, stream=jpg.tobytes())
    data = out.tobytes(garbage=4, deflate=True)
    out.close()
    return data
