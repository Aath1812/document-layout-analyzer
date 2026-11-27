import numpy as np

from app.pipeline.layout.base import assign_reading_order, class_aware_nms
from app.pipeline.redaction import redact
from app.pipeline.render import images_to_pdf, render_pages, sniff_media_type
from app.pipeline.types import BoundingBox, LayoutRegion, PIIMatch


def R(cls, conf, x0, y0, x1, y1, src="a"):  # noqa: ANN001, ANN201, N802
    return LayoutRegion(cls, conf, BoundingBox(x0, y0, x1, y1), sources={src: {"class": cls, "confidence": conf}})


def test_sniff_rejects_spoofed_extension():
    assert sniff_media_type(b"#!/bin/sh\nrm -rf /\n") is None  # TEST-002: shell script renamed .pdf
    assert sniff_media_type(b"%PDF-1.7\n...").media_type == "application/pdf"
    assert sniff_media_type(b"\x89PNG\r\n\x1a\n....").media_type == "image/png"


def test_pdf_roundtrip_render():
    img = np.full((400, 300, 3), 255, np.uint8)
    pdf = images_to_pdf([img, img], dpi=100)
    pages = render_pages(pdf, "application/pdf", dpi=100)
    assert len(pages) == 2 and pages[0].shape[2] == 3


def test_reading_order_two_columns():
    W = 1000
    regs = [R("text", .9, 520, 200, 950, 400), R("title", .9, 50, 50, 950, 120), R("text", .9, 50, 200, 480, 400),
            R("text", .9, 50, 420, 480, 600), R("text", .9, 520, 420, 950, 600)]
    ordered = assign_reading_order(regs, W)
    xs = [(r.class_name, r.bbox.x_min, r.bbox.y_min) for r in ordered]
    assert xs[0][0] == "title"
    assert [x[1] for x in xs[1:3]] == [50, 50] and [x[1] for x in xs[3:]] == [520, 520]


def test_nms_removes_duplicates():
    regs = [R("text", .9, 0, 0, 100, 100), R("text", .8, 2, 2, 101, 99), R("table", .7, 300, 300, 400, 400)]
    assert len(class_aware_nms(regs)) == 2


def test_class_gain_rescales_raw_scores_before_nms():
    """Weak-class fix: the `list` score is boosted on the raw head output, so argmax/NMS can pick list."""
    import torch

    from app.pipeline.layout.yolo import YoloLayoutEngine

    raw = torch.zeros(1, 4 + 5 + 32, 3)
    raw[0, 4] = torch.tensor([0.6, 0.6, 0.9])  # text
    raw[0, 6] = torch.tensor([0.4, 0.2, 0.7])  # list

    class Predictor:
        @staticmethod
        def inference(im):  # noqa: ANN001, ANN205
            return [(raw, None), {}]

    eng = YoloLayoutEngine.__new__(YoloLayoutEngine)
    eng.model = type("M", (), {"predictor": Predictor()})()
    eng._gain_rows, eng._gain_installed = [(6, 2.0)], False
    eng._install_gain()
    out = eng.model.predictor.inference(None)[0][0]
    assert torch.allclose(out[0, 6], torch.tensor([0.8, 0.4, 1.0]))  # scaled, clamped at 1
    assert torch.allclose(out[0, 4], torch.tensor([0.6, 0.6, 0.9]))  # other classes untouched
    assert out[0, 4:9, 0].argmax().item() == 2  # anchor 0 is now labelled list


def test_redaction_changes_only_target_area():
    img = np.full((200, 400, 3), 255, np.uint8)
    img[50:80, 50:350] = 0
    ent = PIIMatch("AADHAAR", "x", 0, 1, .9, "t", quad=[[40, 40], [360, 40], [360, 90], [40, 90]], masked_value="XXXX 1234")
    for style in ("fill", "blur", "pixelate", "masked_text"):
        out = redact(img, [ent], style)  # type: ignore[arg-type]
        assert not np.array_equal(out[40:90, 40:360], img[40:90, 40:360])
        assert np.array_equal(out[120:, :], img[120:, :])
