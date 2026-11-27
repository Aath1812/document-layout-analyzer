"""Spec §9.1 interfaces, §1.5 structured output (table cell mapping, figures) and LayoutLM tokens."""

from __future__ import annotations

import cv2
import numpy as np

from app.pipeline.interfaces import (
    CLASS_MAPPING,
    LayoutSegmentationModel,
    OCRExtractor,
    PaddleOCRExtractor,
    RegionPrediction,
    YOLOv8SegmentationModel,
)
from app.pipeline.structure import layoutlm_tokens, page_structure, table_cells
from app.pipeline.types import BoundingBox, LayoutRegion


def _line(text, x0, y0, x1, y1, region="r1", idx=0):  # noqa: ANN001, ANN202
    return {"regionId": region, "lineIndex": idx, "text": text, "quad": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


def test_class_mapping_matches_spec():  # spec §10.3
    assert CLASS_MAPPING == {0: "text", 1: "title", 2: "list", 3: "table", 4: "figure"}


def test_table_cell_mapping_grid():
    lines = [
        _line("Name", 10, 10, 60, 25), _line("Qty", 200, 10, 230, 25), _line("Price", 400, 11, 450, 26),
        _line("Pen", 10, 40, 40, 55), _line("2", 205, 41, 215, 56), _line("10.00", 400, 40, 450, 55),
    ]
    t = table_cells(lines)
    assert (t["rows"], t["cols"]) == (2, 3)
    assert t["grid"] == [["Name", "Qty", "Price"], ["Pen", "2", "10.00"]]
    assert {(c["row"], c["col"]) for c in t["cells"]} == {(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)}


def test_page_structure_per_class_and_layoutlm_tokens():
    page = {
        "dimensions": {"width": 1000, "height": 2000},
        "regions": [
            {"id": "t", "readingOrder": 0, "className": "title", "confidence": 0.9, "text": None,
             "bbox": {"xMin": 0, "yMin": 0, "xMax": 500, "yMax": 50}},
            {"id": "p", "readingOrder": 1, "className": "text", "confidence": 0.9, "text": None,
             "bbox": {"xMin": 0, "yMin": 60, "xMax": 500, "yMax": 400}},
            {"id": "f", "readingOrder": 2, "className": "figure", "confidence": 0.8, "text": None,
             "bbox": {"xMin": 0, "yMin": 500, "xMax": 500, "yMax": 1000}},
        ],
        "lines": [
            _line("Master Services Agreement", 10, 10, 400, 40, "t"),
            _line("first line", 10, 70, 200, 90, "p", 0), _line("same paragraph", 10, 92, 200, 112, "p", 1),
            _line("new paragraph", 10, 200, 200, 220, "p", 2),
        ],
    }
    nodes = page_structure(page, "/crop/{region_id}")
    assert nodes[0] == nodes[0] | {"type": "title", "text": "Master Services Agreement"}
    assert nodes[1]["paragraphs"] == ["first line same paragraph", "new paragraph"]
    assert nodes[2]["asset"]["url"] == "/crop/f" and nodes[2]["metadata"]["areaRatio"] == 0.125
    toks = layoutlm_tokens(page)
    assert [t["text"] for t in toks[:3]] == ["Master", "Services", "Agreement"]
    assert all(0 <= v <= 1000 for t in toks for v in t["bbox"]) and toks[0]["layoutClass"] == "title"
    assert toks[0]["bbox"][1] == 5  # y 10 px of 2000 -> 5 on the 0-1000 grid


class _StubEngine:
    version = "stub@0"

    def predict(self, image, conf):  # noqa: ANN001, ANN201
        return [LayoutRegion(class_name="table", confidence=0.91, bbox=BoundingBox(10, 20, 60, 80),
                             polygon=[[10, 20], [60, 20], [60, 80], [10, 80]], sources={}, reading_order=0)]


def test_layout_segmentation_model_contract():  # spec §9.1 LayoutSegmentationModel / RegionPrediction
    m = YOLOv8SegmentationModel()
    assert isinstance(m, LayoutSegmentationModel)
    m.engine = _StubEngine()
    preds = m.predict_page(np.full((100, 120, 3), 255, np.uint8))
    p = preds[0]
    assert isinstance(p, RegionPrediction) and (p.class_id, p.class_name) == (3, "table")
    assert p.mask_matrix.shape == (100, 120) and p.mask_matrix.dtype == bool
    assert p.mask_matrix[50, 30] and not p.mask_matrix[5, 5] and p.bbox.width == 50


def test_ocr_extractor_on_isolated_region():  # spec §9.1 OCRExtractor.extract_text
    img = np.full((80, 420, 3), 255, np.uint8)
    cv2.putText(img, "INVOICE 2026", (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 0, 0), 3)
    ocr = PaddleOCRExtractor()
    assert isinstance(ocr, OCRExtractor)
    text = ocr.extract_text(img).replace(" ", "").upper()
    assert "INVOICE" in text and "2026" in text
    assert ocr.extract_text(np.zeros((0, 0, 3), np.uint8)) == ""


def test_region_ocr_fragments_rejoined_for_sensitive_detection():
    """Regression: tight region crops split '5283 4719 0367' into 3 boxes, which hid the Aadhaar from the
    checksum recogniser. Same-row fragments at word spacing are merged; table-column gaps are not."""
    from app.pipeline.ocr import merge_row_fragments
    from app.pipeline.pii import PIIEngine
    from app.pipeline.types import OCRLine

    def frag(t, x0, x1, y0=100, y1=130, r=1):  # noqa: ANN001, ANN202
        return OCRLine(text=t, confidence=0.95, quad=[[x0, y0], [x1, y0], [x1, y1], [x0, y1]], region_index=r)

    merged = merge_row_fragments([frag("4719", 470, 560), frag("5283", 360, 450), frag("0367", 580, 670)])
    assert [m.text for m in merged] == ["5283 4719 0367"] and len(merged[0].words) == 3
    assert merged[0].bbox.as_list() == [360, 100, 670, 130]
    found = PIIEngine().analyze(merged, "AADHAAR")
    assert any(m.entity_type == "AADHAAR" for m in found)
    # far-apart cells (gap 8x line height) and different regions stay separate
    apart = merge_row_fragments([frag("Qty", 10, 60), frag("Price", 300, 380), frag("x", 62, 70, r=2)])
    assert sorted(m.text for m in apart) == ["Price", "Qty", "x"]
