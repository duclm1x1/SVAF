import sys
from types import SimpleNamespace

import pytest

import svaf_pipeline


class _Boxes:
    def __init__(self, values):
        self._values = values

    def tolist(self):
        return self._values


class _FakeRapidOCR:
    def __init__(self, result):
        self._result = result

    def __call__(self, _path):
        return self._result


def test_ocr_frame_reads_rapidocr3_output():
    result = SimpleNamespace(
        txts=("SCENE ONE", "low"),
        scores=(0.99, 0.1),
        boxes=_Boxes([[[0, 0], [10, 0], [10, 10], [0, 10]], [[0, 0], [1, 0], [1, 1], [0, 1]]]),
    )

    observations = svaf_pipeline._ocr_frame("frame.jpg", 1000, ("rapidocr", _FakeRapidOCR(result)))

    assert len(observations) == 1
    assert observations[0].text == "SCENE ONE"
    assert observations[0].confidence == pytest.approx(0.99)
    assert observations[0].engine == "rapidocr"
    assert observations[0].bbox == [[0, 0], [10, 0], [10, 10], [0, 10]]


def test_ocr_frame_handles_no_text():
    assert svaf_pipeline._ocr_frame("frame.jpg", 0, ("rapidocr", _FakeRapidOCR(None))) == []
    empty = SimpleNamespace(txts=None, scores=None, boxes=None)
    assert svaf_pipeline._ocr_frame("frame.jpg", 0, ("rapidocr", _FakeRapidOCR(empty))) == []


def test_get_ocr_engine_prefers_rapidocr(monkeypatch):
    svaf_pipeline._OCR_ENGINE_CACHE = None
    fake = SimpleNamespace(RapidOCR=lambda: "engine")
    monkeypatch.setitem(sys.modules, "rapidocr", fake)
    try:
        assert svaf_pipeline._get_ocr_engine() == ("rapidocr", "engine")
    finally:
        svaf_pipeline._OCR_ENGINE_CACHE = None

def test_ocr_frame_survives_malformed_result():
    class _BadBoxes:
        def tolist(self):
            raise AttributeError("bad boxes")

    result = SimpleNamespace(txts=("SCENE",), scores=(0.9,), boxes=_BadBoxes())

    assert svaf_pipeline._ocr_frame("frame.jpg", 0, ("rapidocr", _FakeRapidOCR(result))) == []
