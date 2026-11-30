import shutil

import pytest

from gen_synthetic import generate
from svaf_extract import (
    ExtractorUnavailable,
    Shot,
    detect_audio_events,
    detect_shots,
    diarize_words,
    ocr_shot,
    transcribe_words,
)

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_detect_shots_finds_synthetic_cuts(tmp_path):
    generate(tmp_path, duration_ms=9000)
    shots = detect_shots(tmp_path / "synthetic.mp4", 9000)

    assert [shot.start_ms for shot in shots] == [0, 3000, 6000]
    assert [shot.end_ms for shot in shots] == [3000, 6000, 9000]


@needs_ffmpeg
def test_detect_audio_events_finds_tone_silence(tmp_path):
    generate(tmp_path, duration_ms=9000)
    events = detect_audio_events(tmp_path / "synthetic.mp4", 9000)

    silences = [e for e in events if e["kind"] == "silence"]
    assert any(
        abs(e["t_start_ms"] - 3000) < 250 and abs(e["t_end_ms"] - 6000) < 250
        for e in silences
    )
    assert any(e["kind"] == "audio_activity" for e in events)


@needs_ffmpeg
def test_ocr_shot_returns_observations(tmp_path):
    generate(tmp_path, duration_ms=9000)
    observations = ocr_shot(
        tmp_path / "synthetic.mp4", Shot(0, 3000), frames=1
    )
    assert observations
    assert all(o["text"] for o in observations)


def test_missing_asr_is_explicit(monkeypatch):
    monkeypatch.setenv("SVAF_ASR", "off")
    with pytest.raises(ExtractorUnavailable):
        transcribe_words("whatever.mp4")


def test_missing_diarization_is_explicit(monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGINGFACE_TOKEN", raising=False)
    with pytest.raises(ExtractorUnavailable):
        diarize_words("whatever.mp4")
