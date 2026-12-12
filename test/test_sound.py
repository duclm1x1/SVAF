import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from svaf_sound import detect_sound_events

FIXTURE = Path(__file__).parent / "fixtures" / "two_speakers.wav"

needs_sound = pytest.mark.skipif(
    shutil.which("ffmpeg") is None
    or importlib.util.find_spec("panns_inference") is None,
    reason="ffmpeg/panns not installed",
)


@needs_sound
def test_detect_speech_sound_event():
    events = detect_sound_events(
        FIXTURE, 19200, threshold=0.3, top_k=5
    )

    assert events
    assert any("Speech" in event["label"] for event in events)
    assert all(event["t_end_ms"] > event["t_start_ms"] for event in events)


def test_sound_benchmark_fixture_has_ten_questions():
    data = json.loads(
        (Path(__file__).parent / "fixtures" / "sound_qa_10.json")
        .read_text(encoding="utf-8")
    )

    assert len(data) == 10
    assert all(item["at"] and item["expected"] for item in data)


def test_esc50_manifest_is_ten_distinct_categories():
    from svaf_sound_esc50 import CLIPS

    categories = [category for category, _, _ in CLIPS]

    assert len(CLIPS) == 10
    assert len(set(categories)) == 10
    assert all(expected for _, _, expected in CLIPS)


def test_esc50_scorer_matches_labels(monkeypatch, tmp_path):
    import svaf_sound_esc50

    monkeypatch.setattr(
        svaf_sound_esc50, "_download", lambda filename, directory: directory / filename
    )
    monkeypatch.setattr(
        svaf_sound_esc50,
        "detect_sound_events",
        lambda path, duration, **_kwargs: [
            {"label": "Siren", "score": 0.9, "t_start_ms": 0, "t_end_ms": 1000}
        ],
    )

    result = svaf_sound_esc50.run(tmp_path)

    assert result["count"] == 10
    assert result["accuracy"] == 0.1
