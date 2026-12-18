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


import wave

import numpy as np


def _write_wav32(path, seconds, rate=32000, value=0):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(int(value).to_bytes(2, "little", signed=True) * int(seconds * rate))


class _FakePanns:
    def __init__(self):
        self.batches = []

    def inference(self, batch):
        self.batches.append(len(batch))
        scores = np.zeros((len(batch), 527), dtype="float32")
        for i, row in enumerate(batch):
            if float(np.abs(row).mean()) > 0.01:
                scores[i, 1] = 0.9
        return scores, np.zeros((len(batch), 2048), dtype="float32")


@pytest.mark.skipif(
    importlib.util.find_spec("panns_inference") is None,
    reason="panns not installed",
)
def test_batched_sound_matches_sequential_and_skips_silence(tmp_path, monkeypatch):
    import svaf_sound

    wav = tmp_path / "a.wav"
    _write_wav32(wav, 4.0, value=1000)
    fake = _FakePanns()
    monkeypatch.setattr(svaf_sound, "_load_model", lambda: fake)

    seq = svaf_sound.detect_sound_events(
        "x.mp4", 4000, wav_path=wav, threshold=0.5, top_k=1, batch_size=1
    )
    assert len(fake.batches) > 1 and max(fake.batches) == 1

    fake.batches = []
    batched = svaf_sound.detect_sound_events(
        "x.mp4", 4000, wav_path=wav, threshold=0.5, top_k=1, batch_size=32
    )
    assert max(fake.batches) > 1 and max(fake.batches) <= 32
    assert [(e["label"], e["t_start_ms"], e["t_end_ms"]) for e in batched] == [
        (e["label"], e["t_start_ms"], e["t_end_ms"]) for e in seq
    ]
    assert all(abs(a["score"] - b["score"]) < 1e-3 for a, b in zip(batched, seq))

    fake.batches = []
    silent = svaf_sound.detect_sound_events(
        "x.mp4", 4000, wav_path=wav, threshold=0.5, top_k=1,
        silences=[{"kind": "silence", "t_start_ms": 0, "t_end_ms": 4000}],
    )
    assert silent == [] and fake.batches == []
