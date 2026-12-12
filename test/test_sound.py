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
