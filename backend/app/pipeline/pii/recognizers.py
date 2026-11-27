"""Pattern recognizers for Indian government IDs and common PII, with checksum + context scoring.

Scoring model (per hit):
  * validator passes            -> `validated_score` (e.g. Aadhaar Verhoeff checksum)
  * validator fails             -> kept only if context words are nearby, at `base_score`
                                   (OCR often corrupts one digit; over-redaction beats a leak)
  * no validator                -> `base_score` (+ `context_boost` when context words are nearby)
  * `require_context`           -> dropped unless context words are nearby or the document type matches
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from app.pipeline.pii.checksums import aadhaar_valid, gstin_valid, luhn_valid, pan_valid, verhoeff_valid


@dataclass(frozen=True)
class PatternRecognizer:
    entity: str
    pattern: re.Pattern[str]
    base_score: float
    validator: Callable[[str], bool] | None = None
    validated_score: float = 0.95
    context: tuple[str, ...] = ()
    context_boost: float = 0.25
    require_context: bool = False
    doc_types: frozenset[str] = field(default_factory=frozenset)
    group: int = 0  # regex group holding the value


def _rx(p: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(p, flags)


RECOGNIZERS: list[PatternRecognizer] = [
    PatternRecognizer(
        "AADHAAR",
        _rx(r"(?<![\dA-Za-z])([2-9]\d{3}[ \-]?\d{4}[ \-]?\d{4})(?![\dA-Za-z])"),
        base_score=0.6,
        validator=aadhaar_valid,
        validated_score=0.97,
        context=("aadhaar", "aadhar", "uidai", "unique identification", "आधार", "enrolment", "enrollment", "vid"),
        doc_types=frozenset({"AADHAAR"}),
        group=1,
    ),
    PatternRecognizer(
        "AADHAAR_VID",
        _rx(r"(?<!\d)(\d{4}[ \-]?\d{4}[ \-]?\d{4}[ \-]?\d{4})(?!\d)"),
        base_score=0.55,
        validator=lambda v: verhoeff_valid(v),
        validated_score=0.9,
        context=("vid", "virtual id"),
        require_context=True,
        doc_types=frozenset({"AADHAAR"}),
        group=1,
    ),
    PatternRecognizer(
        "GSTIN",
        _rx(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b"),
        base_score=0.7,
        validator=gstin_valid,
        validated_score=0.97,
        context=("gstin", "gst", "tax"),
        group=1,
    ),
    PatternRecognizer(
        "PAN",
        _rx(r"\b([A-Z]{3}[ABCFGHLJPTK][A-Z]\s?\d{4}\s?[A-Z])\b"),
        base_score=0.75,
        validator=pan_valid,
        validated_score=0.95,
        context=("permanent account", "pan", "income tax", "आयकर", "स्थायी लेखा"),
        group=1,
    ),
    PatternRecognizer(
        "PASSPORT",
        _rx(r"\b([A-PR-WYa-pr-wy][1-9]\d\s?\d{4}[1-9])\b"),
        base_score=0.45,
        context=("passport", "पासपोर्ट", "republic of india", "file no"),
        require_context=True,
        doc_types=frozenset({"PASSPORT"}),
        context_boost=0.45,
        group=1,
    ),
    PatternRecognizer(
        "VOTER_ID",
        _rx(r"\b([A-Z]{3}\d{7})\b"),
        base_score=0.5,
        context=("election", "elector", "epic", "voter", "निर्वाचन"),
        require_context=True,
        doc_types=frozenset({"VOTER_ID"}),
        context_boost=0.4,
        group=1,
    ),
    PatternRecognizer(
        "DRIVING_LICENSE",
        _rx(r"\b([A-Z]{2}[ \-]?\d{2}[ \-]?(?:19|20)\d{2}[ \-]?\d{7}|[A-Z]{2}\d{2}[ \-]?\d{11})\b"),
        base_score=0.6,
        context=("driving", "licence", "license", "dl no", "transport"),
        context_boost=0.3,
        group=1,
    ),
    PatternRecognizer(
        "CREDIT_CARD",
        _rx(r"(?<!\d)((?:\d[ \-]?){12,18}\d)(?!\d)"),
        base_score=0.0,
        validator=luhn_valid,
        validated_score=0.9,
        context=("card", "visa", "mastercard", "rupay", "credit", "debit"),
        group=1,
    ),
    PatternRecognizer(
        "IFSC",
        _rx(r"\b([A-Z]{4}0[A-Z0-9]{6})\b"),
        base_score=0.55,
        context=("ifsc", "bank", "branch"),
        context_boost=0.35,
        require_context=True,
        group=1,
    ),
    PatternRecognizer(
        "BANK_ACCOUNT",
        _rx(r"(?<!\d)(\d{9,18})(?!\d)"),
        base_score=0.4,
        context=("account no", "a/c", "acct", "account number", "bank account", "खाता"),
        context_boost=0.45,
        require_context=True,
        group=1,
    ),
    PatternRecognizer(
        "PHONE",
        _rx(r"(?<![\d+])((?:\+91[ \-]?|0091[ \-]?|0)?[6-9]\d{4}[ \-]?\d{5})(?!\d)"),
        base_score=0.7,
        context=("mobile", "phone", "mob", "tel", "contact", "मोबाइल"),
        context_boost=0.2,
        group=1,
    ),
    PatternRecognizer(
        "EMAIL",
        _rx(r"\b([A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\b"),
        base_score=0.95,
        group=1,
    ),
    PatternRecognizer(
        "DATE_OF_BIRTH",
        _rx(r"(?<!\d)((?:0?[1-9]|[12]\d|3[01])[\-/.](?:0?[1-9]|1[0-2])[\-/.](?:19|20)\d{2})(?!\d)"),
        base_score=0.35,
        context=("dob", "birth", "जन्म", "d.o.b", "born"),
        context_boost=0.55,
        require_context=True,
        doc_types=frozenset({"AADHAAR", "PAN", "PASSPORT", "VOTER_ID", "DRIVING_LICENSE"}),
        group=1,
    ),
    PatternRecognizer(
        "DATE_OF_BIRTH",
        _rx(r"(?:year of birth|yob|जन्म वर्ष)\s*[:/\-]?\s*((?:19|20)\d{2})", re.IGNORECASE),
        base_score=0.85,
        group=1,
    ),
    PatternRecognizer(
        "PIN_CODE",
        _rx(r"(?<!\d)([1-9]\d{2}\s?\d{3})(?!\d)"),
        base_score=0.3,
        context=("pin", "pincode", "postal", "address", "पता", "dist", "state"),
        context_boost=0.4,
        require_context=True,
        doc_types=frozenset({"AADHAAR", "VOTER_ID", "DRIVING_LICENSE"}),
        group=1,
    ),
    PatternRecognizer(
        "IP_ADDRESS",
        _rx(r"\b((?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d))\b"),
        base_score=0.6,
        group=1,
    ),
    PatternRecognizer(  # passport machine-readable zone lines
        "MRZ",
        _rx(r"^([A-Z0-9<]{30,44})$"),
        base_score=0.0,
        validator=lambda v: v.count("<") >= 3,
        validated_score=0.95,
        group=1,
    ),
]

# Label -> value rules for fields that have no fixed format (names, addresses).
LABEL_RULES: list[tuple[str, re.Pattern[str], int]] = [
    (
        "FATHER_NAME",
        _rx(
            r"^\s*(?:father'?s?\s*name|पिता\s*का\s*नाम(?:\s*/\s*father'?s?\s*name)?|"
            r"s/o|d/o|w/o|c/o|son of|daughter of|wife of|husband'?s?\s*name)\s*[:\-.]?\s*(.*)$",
            re.IGNORECASE,
        ),
        2,
    ),
    (
        "PERSON_NAME",
        _rx(
            r"^\s*(?:नाम\s*/\s*)?(?:full\s*)?name(?:\s*of\s*(?:the\s*)?(?:holder|applicant|card\s*holder))?"
            r"(?:\s*/\s*नाम)?\s*[:\-.]?\s*(.*)$",
            re.IGNORECASE,
        ),
        1,
    ),
    ("PERSON_NAME", _rx(r"^\s*(?:नाम)\s*[:\-.]?\s*(.*)$"), 1),
    (
        "PERSON_NAME",
        _rx(r"^\s*(?:holder'?s?\s*name|applicant'?s?\s*name|signatory)\s*[:\-.]?\s*(.*)$", re.IGNORECASE),
        1,
    ),
    (
        "ADDRESS",
        _rx(r"^\s*(?:address|पता|permanent address|residential address|addr)\s*[:\-.]?\s*(.*)$", re.IGNORECASE),
        4,
    ),
    (
        "DATE_OF_BIRTH",
        _rx(
            r"^\s*(?:dob|d\.o\.b\.?|date of birth|जन्म\s*तिथि(?:\s*/\s*dob)?|birth date)\s*[:\-.]?\s*(.*)$",
            re.IGNORECASE,
        ),
        1,
    ),
]

NAME_STOPWORDS = {
    "government",
    "india",
    "income",
    "tax",
    "department",
    "republic",
    "unique",
    "identification",
    "authority",
    "male",
    "female",
    "dob",
    "address",
    "signature",
    "permanent",
    "account",
    "number",
    "card",
    "election",
    "commission",
    "of",
    "the",
    "भारत",
    "सरकार",
}


def looks_like_name(text: str) -> bool:
    t = text.strip()
    if not t or len(t) > 60 or any(ch.isdigit() for ch in t):
        return False
    words = re.findall(r"[^\W\d_]+", t)
    if not 1 <= len(words) <= 5:
        return False
    return not any(w.lower() in NAME_STOPWORDS for w in words)
