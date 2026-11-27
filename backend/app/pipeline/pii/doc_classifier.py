"""Keyword/structure based document-type classification, used to choose the redaction policy."""

from __future__ import annotations

import re

_RULES: dict[str, list[tuple[str, float]]] = {
    "AADHAAR": [
        ("aadhaar", 3),
        ("aadhar", 3),
        ("uidai", 3),
        ("unique identification authority", 4),
        ("आधार", 3),
        ("mera aadhaar", 3),
        ("enrolment no", 2),
        ("vid", 1),
        ("government of india", 1),
        ("भारत सरकार", 1),
    ],
    "PAN": [("permanent account number", 5), ("income tax department", 4), ("आयकर विभाग", 4), ("pan", 1)],
    "PASSPORT": [("passport", 4), ("republic of india", 2), ("पासपोर्ट", 4), ("place of issue", 1), ("p<ind", 5)],
    "VOTER_ID": [("election commission", 5), ("elector", 3), ("epic", 2), ("निर्वाचन", 4)],
    "DRIVING_LICENSE": [
        ("driving licence", 5),
        ("driving license", 5),
        ("transport", 1),
        ("dl no", 3),
        ("valid till", 1),
    ],
    "LEGAL": [
        ("agreement", 2),
        ("hereinafter", 3),
        ("whereas", 2),
        ("party", 1),
        ("parties", 2),
        ("clause", 2),
        ("indemnif", 2),
        ("jurisdiction", 2),
        ("affidavit", 3),
        ("hereby", 1),
        ("witness", 1),
        ("terms and conditions", 2),
        ("court", 2),
        ("plaintiff", 3),
        ("defendant", 3),
        ("notary", 2),
    ],
    "FINANCIAL": [
        ("invoice", 3),
        ("bank statement", 4),
        ("ifsc", 2),
        ("account number", 2),
        ("gstin", 3),
        ("balance", 1),
        ("amount", 1),
    ],
}

ID_DOCUMENTS = {"AADHAAR", "PAN", "PASSPORT", "VOTER_ID", "DRIVING_LICENSE"}


def classify_document(text: str) -> tuple[str, float]:
    """Return (doc_type, confidence 0-1). Falls back to GENERAL."""
    t = text.lower()
    scores: dict[str, float] = {}
    for doc_type, rules in _RULES.items():
        s = 0.0
        for kw, w in rules:
            if len(kw) <= 4:
                if re.search(rf"\b{re.escape(kw)}\b", t):
                    s += w
            elif kw in t:
                s += w
        scores[doc_type] = s
    # structural hints
    if re.search(r"(?<!\d)[2-9]\d{3}\s\d{4}\s\d{4}(?!\d)", text):
        scores["AADHAAR"] += 2
    if re.search(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b", text):
        scores["PAN"] += 2
    if text.count("<<") >= 2:
        scores["PASSPORT"] += 3
    best = max(scores, key=scores.get)  # type: ignore[arg-type]
    if scores[best] < 3:
        return "GENERAL", 0.5
    total = sum(v for v in scores.values() if v > 0)
    return best, round(min(0.99, scores[best] / total if total else 0.5), 3)
