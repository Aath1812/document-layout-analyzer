"""Deterministic object-storage key layout."""

from __future__ import annotations


def original_key(document_id: str, ext: str) -> str:
    return f"documents/{document_id}/original.{ext}"


def page_key(document_id: str, page_number: int) -> str:
    return f"documents/{document_id}/pages/{page_number:04d}.png"


def redacted_page_key(document_id: str, run_id: str, page_number: int) -> str:
    return f"documents/{document_id}/runs/{run_id}/redacted/{page_number:04d}.png"


def redacted_pdf_key(document_id: str, run_id: str) -> str:
    return f"documents/{document_id}/runs/{run_id}/redacted.pdf"


def mask_key(document_id: str, run_id: str, page_number: int, region_index: int) -> str:
    """Binary region mask PNG (spec §8.2 sample: masks/doc-uuid/run-uuid/page-1/region-1.png)."""
    return f"masks/{document_id}/{run_id}/page-{page_number}/region-{region_index}.png"


def mask_prefix(document_id: str) -> str:
    return f"masks/{document_id}"


def document_prefix(document_id: str) -> str:
    return f"documents/{document_id}"
