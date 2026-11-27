"""Masking rules: turn a sensitive value into a safe display form, e.g. `XXXX XXXX 1234`."""

from __future__ import annotations

import hashlib
import hmac

KEEP_LAST_4 = {
    "AADHAAR",
    "AADHAAR_VID",
    "PAN",
    "PASSPORT",
    "VOTER_ID",
    "DRIVING_LICENSE",
    "GSTIN",
    "BANK_ACCOUNT",
    "CREDIT_CARD",
    "PHONE",
    "IFSC",
}
FULL_MASK = {"PERSON_NAME", "FATHER_NAME", "ADDRESS", "DATE_OF_BIRTH", "PIN_CODE", "MRZ", "IP_ADDRESS"}
IMAGE_ENTITIES = {"FACE": "[FACE]", "QR_CODE": "[QR CODE]", "SIGNATURE": "[SIGNATURE]"}


def _x_out(value: str, keep_last: int = 0) -> str:
    alnum_positions = [i for i, ch in enumerate(value) if ch.isalnum()]
    keep = set(alnum_positions[-keep_last:]) if keep_last else set()
    return "".join(("X" if (ch.isalnum() and i not in keep) else ch) for i, ch in enumerate(value))


def mask_value(entity_type: str, value: str) -> str:
    if entity_type in IMAGE_ENTITIES:
        return IMAGE_ENTITIES[entity_type]
    if entity_type == "EMAIL":
        local, _, domain = value.partition("@")
        return (local[:1] + "X" * max(len(local) - 1, 3)) + "@" + domain
    if entity_type in KEEP_LAST_4:
        alnum = sum(ch.isalnum() for ch in value)
        return _x_out(value, keep_last=4 if alnum > 6 else 0)
    return _x_out(value)


def value_hash(value: str, secret: str) -> str:
    """Keyed hash so identical values can be correlated across documents without storing them."""
    norm = "".join(ch for ch in value.upper() if ch.isalnum())
    return hmac.new(secret.encode(), norm.encode(), hashlib.sha256).hexdigest()
