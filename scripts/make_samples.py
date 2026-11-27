"""Generate SYNTHETIC sample documents for demos/tests (no real person's data).

Numbers are fabricated but structurally valid (Aadhaar passes Verhoeff, PAN matches the format),
so the sensitive-information engine can be exercised end-to-end.

    python scripts/make_samples.py  ->  samples/*.png, samples/*.pdf
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.pipeline.pii.checksums import verhoeff_check_digit  # noqa: E402

OUT = ROOT / "samples"

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial.ttf",
]
BOLD_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for p in (BOLD_CANDIDATES if bold else []) + FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def fake_aadhaar_number() -> str:
    base = "52834719036"
    full = base + verhoeff_check_digit(base)
    return f"{full[:4]} {full[4:8]} {full[8:]}"


def id_card() -> Image.Image:
    w, h = 1300, 820
    im = Image.new("RGB", (w, h), (250, 246, 236))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, 120], fill=(236, 120, 40))
    d.text((40, 30), "GOVERNMENT OF INDIA", font=font(46, True), fill=(255, 255, 255))
    d.text((w - 420, 40), "SPECIMEN / SAMPLE", font=font(34, True), fill=(255, 255, 255))
    # photo placeholder (simple drawn face so the face detector has something to find)
    d.rectangle([60, 180, 360, 560], fill=(205, 215, 230), outline=(120, 120, 120), width=3)
    d.ellipse([120, 230, 300, 450], fill=(232, 190, 160), outline=(90, 60, 40), width=2)
    d.ellipse([160, 300, 190, 325], fill=(40, 40, 40))
    d.ellipse([230, 300, 260, 325], fill=(40, 40, 40))
    d.arc([175, 360, 245, 410], 20, 160, fill=(120, 40, 40), width=4)
    f = font(40)
    d.text((420, 200), "Rahul Sharma", font=font(44, True), fill=(20, 20, 20))
    d.text((420, 270), "DOB: 14/08/1992", font=f, fill=(20, 20, 20))
    d.text((420, 330), "Gender: MALE", font=f, fill=(20, 20, 20))
    d.text((420, 390), "Mobile: +91 98765 43210", font=f, fill=(20, 20, 20))
    d.text((420, 450), "Address: 12 MG Road, Pune", font=f, fill=(20, 20, 20))
    d.text((420, 500), "Maharashtra 411001", font=f, fill=(20, 20, 20))
    d.line([40, 620, w - 40, 620], fill=(200, 60, 60), width=4)
    d.text((330, 650), fake_aadhaar_number(), font=font(72, True), fill=(10, 10, 10))
    d.text((420, 750), "Aadhaar - Unique Identification Authority of India", font=font(28), fill=(60, 60, 60))
    return im


def contract_page() -> Image.Image:
    w, h = 1654, 2339  # A4 @ 200 dpi
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.text((140, 120), "SERVICE AGREEMENT", font=font(64, True), fill=(0, 0, 0))
    body = font(30)
    paras = [
        'This Service Agreement (the "Agreement") is entered into on 01/04/2025 by and between',
        'Acme Analytics Pvt Ltd, GSTIN 27AAPFU0939F1ZV, hereinafter referred to as the "Provider",',
        "and the Client whose details are given below. WHEREAS the Provider is engaged in document",
        "processing services and the Client wishes to obtain such services, the parties agree as follows.",
    ]
    y = 260
    for p in paras:
        d.text((140, y), p, font=body, fill=(0, 0, 0))
        y += 48
    d.text((140, y + 40), "1. Client Details", font=font(40, True), fill=(0, 0, 0))
    y += 120
    details = [
        "Name: Priya Verma",
        "PAN: ABCPV1234K",
        "Email: priya.verma@example.com",
        "Phone: 9123456780",
        "Bank Account No: 123456789012   IFSC: HDFC0001234",
    ]
    for line in details:
        d.text((180, y), line, font=body, fill=(0, 0, 0))
        y += 52
    d.text((140, y + 40), "2. Fees and Payment", font=font(40, True), fill=(0, 0, 0))
    y += 120
    table_top = y
    rows = [
        ("Service", "Unit", "Rate (INR)"),
        ("Layout analysis", "page", "2.50"),
        ("OCR extraction", "page", "1.75"),
        ("Redaction", "document", "10.00"),
    ]
    for r_i, row in enumerate(rows):
        for c_i, cell in enumerate(row):
            x = 180 + c_i * 420
            d.rectangle([x, y, x + 420, y + 64], outline=(0, 0, 0), width=2)
            d.text((x + 16, y + 14), cell, font=font(30, r_i == 0), fill=(0, 0, 0))
        y += 64
    y += 60
    for p in [
        "The Client shall pay all invoices within thirty (30) days. This Agreement shall be governed by",
        "the laws of India and the courts at Pune shall have exclusive jurisdiction over any dispute.",
    ]:
        d.text((140, y), p, font=body, fill=(0, 0, 0))
        y += 48
    d.text((140, h - 200), "SPECIMEN - synthetic document generated for testing", font=font(26), fill=(120, 120, 120))
    _ = table_top
    return im


def main() -> None:
    OUT.mkdir(exist_ok=True)
    card = id_card()
    card.save(OUT / "sample_id_card.png")
    page = contract_page()
    page.save(OUT / "sample_contract.png")
    page.save(OUT / "sample_contract.pdf", "PDF", resolution=200.0)
    print(f"Wrote samples to {OUT}")


if __name__ == "__main__":
    main()
