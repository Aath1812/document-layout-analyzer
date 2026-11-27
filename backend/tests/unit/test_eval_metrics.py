"""TEST-018 (spec §21): mIoU / IoU / COCO AP verification against hand-computed values."""

from __future__ import annotations

import numpy as np
import pytest

from inference.app.dataset.publaynet import GroundTruth
from inference.app.eval.metrics import MIoUAccumulator, Prediction, coco_evaluate, iou, rasterize


def _gt(c, x0, y0, x1, y1):  # noqa: ANN001, ANN202
    return GroundTruth(c, [[x0, y0, x1, y0, x1, y1, x0, y1]], (x0, y0, x1, y1))


def _pred(c, x0, y0, x1, y1, s=0.9):  # noqa: ANN001, ANN202
    return Prediction(c, s, (x0, y0, x1, y1), [[x0, y0], [x1, y0], [x1, y1], [x0, y1]])


def test_iou_formula():
    a = np.zeros((10, 10), bool); a[0:10, 0:5] = True
    b = np.zeros((10, 10), bool); b[0:10, 0:10] = True
    assert iou(a, b) == pytest.approx(0.5)
    assert iou(a, a) == 1.0


def test_rasterize_fills_polygon():
    m = rasterize([np.array([[2, 2], [7, 2], [7, 7], [2, 7]], float)], 10, 10)
    assert m.sum() == 36  # inclusive pixel grid 2..7


def test_miou_is_mean_over_present_classes():
    acc = MIoUAccumulator()
    # text: perfect; title: prediction covers half the GT width -> IoU 0.5; other classes absent
    acc.add(100, 100, [_gt(0, 0, 0, 49, 49), _gt(1, 50, 50, 89, 99)],
            [_pred(0, 0, 0, 49, 49), _pred(1, 50, 50, 69, 99)], threshold=0.5)
    r = acc.result()
    assert r["perClassIoU"]["text"] == pytest.approx(1.0)
    assert r["perClassIoU"]["title"] == pytest.approx(0.5)
    assert r["perClassIoU"]["table"] is None
    assert r["mIoU"] == pytest.approx(0.75)


def test_miou_threshold_drops_low_scores():
    acc = MIoUAccumulator()
    acc.add(50, 50, [_gt(3, 0, 0, 49, 49)], [_pred(3, 0, 0, 49, 49, s=0.2)], threshold=0.35)
    assert acc.result()["perClassIoU"]["table"] == 0.0


def test_coco_ap_perfect_and_wrong_class():
    images = [{"id": 0, "width": 200, "height": 200, "file_name": "p0"}]
    gts = {0: [_gt(0, 10, 10, 100, 60), _gt(4, 20, 100, 180, 190)]}
    perfect = coco_evaluate(images, gts, {0: [_pred(0, 10, 10, 100, 60), _pred(4, 20, 100, 180, 190)]})
    assert perfect["segm"]["AP"] == pytest.approx(1.0, abs=1e-3)
    assert perfect["bbox"]["AP50"] == pytest.approx(1.0, abs=1e-3)
    wrong = coco_evaluate(images, gts, {0: [_pred(3, 10, 10, 100, 60), _pred(2, 20, 100, 180, 190)]})
    assert wrong["segm"]["AP"] == 0.0
