from types import SimpleNamespace

import numpy as np
import pytest

from svaf_extract import (
    ExtractorUnavailable,
    OcrTaskResult,
    Shot,
    ocr_shots,
    shot_sample_times,
)


def test_shot_sample_times_matches_midpoint_formula():
    assert shot_sample_times(Shot(0, 3000), 1) == [1500]
    assert shot_sample_times(Shot(0, 3000), 2) == [1000, 2000]


class _FakeEngine:
    def __init__(self, fail_on_call=None):
        self.calls = 0
        self.shapes = []
        self.fail_on_call = fail_on_call

    def __call__(self, image):
        self.calls += 1
        if self.fail_on_call == self.calls:
            raise RuntimeError("boom")
        assert isinstance(image, np.ndarray)
        self.shapes.append(image.shape)
        return SimpleNamespace(
            txts=("SCENE ONE",), scores=(0.99,), boxes=None
        )


def test_ocr_shots_runs_each_task_in_memory(sample_video):
    engine = ("rapidocr", _FakeEngine())
    results = ocr_shots(
        sample_video,
        [(Shot(0, 3000), 1), (Shot(3000, 6000), 2)],
        engine=engine,
    )
    assert [type(r) for r in results] == [OcrTaskResult, OcrTaskResult]
    assert all(r.error is None for r in results)
    assert [[o["t_ms"] for o in r.observations] for r in results] == [
        [1500], [4000, 5000]
    ]
    assert all(
        o["text"] == "SCENE ONE" and o["engine"] == "rapidocr"
        for r in results for o in r.observations
    )


def test_ocr_shots_accepts_explicit_timestamps_and_scales_even(sample_video):
    engine = ("rapidocr", _FakeEngine())
    results = ocr_shots(
        sample_video, [(Shot(0, 3000), [500, 2500])],
        engine=engine, long_edge=300,
    )
    assert [o["t_ms"] for o in results[0].observations] == [500, 2500]
    h, w, _ = engine[1].shapes[0]
    assert (w, h) == (300, 168)  # 640x360 scaled to long edge 300, even dims


def test_ocr_shots_records_per_task_error(sample_video):
    engine = ("rapidocr", _FakeEngine(fail_on_call=2))
    results = ocr_shots(
        sample_video,
        [(Shot(0, 3000), 1), (Shot(3000, 6000), 1)],
        engine=engine, workers=1,
    )
    assert results[0].error is None and results[0].observations
    assert results[1].error is not None and "boom" in results[1].error
    assert results[1].observations == []


def test_ocr_shots_requires_engine(monkeypatch, sample_video):
    import svaf_extract

    monkeypatch.setattr(svaf_extract, "_get_ocr_engine", lambda: None)
    with pytest.raises(ExtractorUnavailable, match="no OCR engine"):
        ocr_shots(sample_video, [(Shot(0, 3000), 1)])
