from app.pipeline.pii import PIIEngine, classify_document, mask_value
from app.pipeline.pii.checksums import aadhaar_valid, gstin_valid, luhn_valid, pan_valid, verhoeff_check_digit
from app.pipeline.types import OCRLine


def line(text: str, y: float, x: float = 100, h: float = 30) -> OCRLine:
    w = 18 * len(text)
    return OCRLine(text=text, confidence=0.99, quad=[[x, y], [x + w, y], [x + w, y + h], [x, y + h]])


def lines(*texts: str) -> list[OCRLine]:
    out = [line(t, 100 + 45 * i) for i, t in enumerate(texts)]
    for i, ln in enumerate(out):
        ln.line_index = i
    return out


def test_checksums():
    base = "52834719036"
    good = base + verhoeff_check_digit(base)
    assert aadhaar_valid(good)
    assert not aadhaar_valid(good[:-1] + str((int(good[-1]) + 1) % 10))
    assert not aadhaar_valid("123456789012")  # cannot start with 1
    assert pan_valid("ABCPV1234K") and not pan_valid("ABCXV1234K")
    assert gstin_valid("27AAPFU0939F1ZV") and not gstin_valid("27AAPFU0939F1ZA")
    assert luhn_valid("4111 1111 1111 1111") and not luhn_valid("4111 1111 1111 1112")


def test_masking_keeps_last_four():
    assert mask_value("AADHAAR", "5283 4719 0367") == "XXXX XXXX 0367"
    assert mask_value("PAN", "ABCPV1234K") == "XXXXXX234K"
    assert mask_value("EMAIL", "priya@example.com").endswith("@example.com")
    assert mask_value("PERSON_NAME", "Priya Verma") == "XXXXX XXXXX"


def test_aadhaar_card_entities():
    base = "52834719036"
    num = base + verhoeff_check_digit(base)
    ls = lines("GOVERNMENT OF INDIA", "Rahul Sharma", "DOB: 14/08/1992", "Gender: MALE",
               f"{num[:4]} {num[4:8]} {num[8:]}", "Aadhaar - Unique Identification Authority of India")
    doc_type, _ = classify_document("\n".join(x.text for x in ls))
    assert doc_type == "AADHAAR"
    ents = PIIEngine(use_presidio=False).analyze(ls, doc_type)
    types = {e.entity_type for e in ents}
    assert {"AADHAAR", "DATE_OF_BIRTH", "PERSON_NAME"} <= types
    aad = next(e for e in ents if e.entity_type == "AADHAAR")
    assert aad.validated and aad.masked_value.endswith(num[-4:]) and aad.masked_value.startswith("XXXX")
    assert aad.quad is not None
    # gender and the header are not sensitive
    assert not any("MALE" in e.value or "GOVERNMENT" in e.value for e in ents)


def test_contract_entities_and_no_false_positive_on_amounts():
    ls = lines("Name: Priya Verma", "PAN: ABCPV1234K", "Email: priya.verma@example.com", "Phone: 9123456780",
               "Total fee 2500.00 payable within 30 days", "GSTIN 27AAPFU0939F1ZV")
    ents = PIIEngine(use_presidio=False).analyze(ls, "LEGAL")
    found = {e.entity_type: e for e in ents}
    for t in ("PERSON_NAME", "PAN", "EMAIL", "PHONE", "GSTIN"):
        assert t in found, t
    assert not any(e.line_index == 4 for e in ents)
    # GSTIN contains a PAN-like substring: only the GSTIN must be reported on that line
    assert [e.entity_type for e in ents if e.line_index == 5] == ["GSTIN"]


def test_label_below_value():
    ls = lines("Name", "Anita Desai", "Father's Name", "Mohan Desai")
    ents = PIIEngine(use_presidio=False).analyze(ls, "PAN")
    assert ("PERSON_NAME", "Anita Desai") in {(e.entity_type, e.value) for e in ents}
    assert ("FATHER_NAME", "Mohan Desai") in {(e.entity_type, e.value) for e in ents}


def test_random_12_digit_number_without_context_is_ignored():
    ls = lines("Invoice reference 123456789012 dated today")
    assert PIIEngine(use_presidio=False).analyze(ls, "GENERAL") == []
