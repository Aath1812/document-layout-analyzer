"""Checksum validators used to turn regex hits into high-confidence identifiers."""

from __future__ import annotations

import re

# --- Verhoeff (Aadhaar / VID) -------------------------------------------------------------------
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def verhoeff_valid(number: str) -> bool:
    num = digits_only(number)
    if not num:
        return False
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_check_digit(number: str) -> str:
    """Compute the digit that makes `number + digit` Verhoeff-valid (used for synthetic test data)."""
    c = 0
    for i, ch in enumerate(reversed(digits_only(number))):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return str(_INV[c])


def aadhaar_valid(number: str) -> bool:
    num = digits_only(number)
    # 12 digits, first digit 2-9, Verhoeff checksum, and not an obviously fake repeated number
    return len(num) == 12 and num[0] not in "01" and len(set(num)) > 2 and verhoeff_valid(num)


# --- Luhn (payment cards) ------------------------------------------------------------------------
def luhn_valid(number: str) -> bool:
    num = digits_only(number)
    if not 13 <= len(num) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(num)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# --- PAN -----------------------------------------------------------------------------------------
_PAN_RE = re.compile(r"^[A-Z]{3}[ABCFGHLJPTK][A-Z][0-9]{4}[A-Z]$")


def pan_valid(value: str) -> bool:
    """Structural validation: 4th char encodes holder type (P=person, C=company, ...)."""
    return bool(_PAN_RE.match(value.replace(" ", "").upper()))


# --- GSTIN (mod-36 check character) --------------------------------------------------------------
_GST_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_valid(value: str) -> bool:
    v = value.replace(" ", "").upper()
    if len(v) != 15 or not re.match(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$", v):
        return False
    total = 0
    for i, ch in enumerate(v[:14]):
        val = _GST_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += val // 36 + val % 36
    return _GST_CHARS[(36 - total % 36) % 36] == v[14]
