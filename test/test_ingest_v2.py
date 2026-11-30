import json
import shutil

import pytest

import svaf_ingest
from svaf_extract import ExtractorUnavailable
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def _word():
    return {
        "t_start_ms": 1000,
        "t_end_ms": 1500,
        "text": "xin chào",
        "confidence": 0.9,
        "language": "vi",
    }


def _ocr(_path, shot, frames=1):
    return [{
        "t_ms": shot.start_ms + 100,
        "text": "Tổng quan đảo",
        "confidence": 0.9,
        "engine": "fakeocr",
        "bbox": [[0, 0], [10, 0], [10, 10], [0, 10]],
    }]


@needs_ffmpeg
def test_fast_ingest_writes_store_and_projection(tmp_path, monkeypatch, sample_video):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)

    result = svaf_ingest.ingest_v2(
        str(sample_video), tmp_path, profile="fast"
    )

    assert result["status"] == "success"
    assert result["profile"] == "fast"
    assert result["words"] == 1
    assert result["shots"] == 3
    assert (tmp_path / "svaf_test.svaf").exists()
    assert (tmp_path / "svaf_test.svaf.json").exists()
    assert result["coverage"]["speech"]["ratio"] + 1e-9 >= 0.0
    assert result["coverage"]["audio"]["ratio"] is None
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.counts()["intervals"] == 3
        speech = store.observations(modality="speech")
        assert speech and speech[0]["payload"]["text"] == "xin chào"
        text = store.observations(modality="text")
        assert text and text[0]["kind"] == "text_track"
        assert store.media["sha256"]
        store.verify()


@needs_ffmpeg
def test_asr_unavailable_marks_speech_skipped(tmp_path, monkeypatch, sample_video):
    def unavailable(*_a, **_k):
        raise ExtractorUnavailable("asr unavailable")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", unavailable)
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="fast")

    assert result["status"] == "success"
    assert result["coverage"]["speech"]["eligible_ms"] == 0
    assert any("asr" in warning for warning in result["warnings"])


@needs_ffmpeg
def test_balanced_profile_records_audio_events(tmp_path, monkeypatch, sample_video):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)
    monkeypatch.setattr(
        svaf_ingest,
        "detect_audio_events",
        lambda *_a, **_k: [
            {"kind": "silence", "t_start_ms": 3000, "t_end_ms": 6000},
            {"kind": "audio_activity", "t_start_ms": 0, "t_end_ms": 3000},
        ],
    )

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="balanced")

    assert result["coverage"]["audio"]["ratio"] == 1.0
    with SVAFStore.open(result["svaf_path"]) as store:
        assert len(store.observations(modality="audio")) == 2


@needs_ffmpeg
def test_max_profile_assigns_speaker(tmp_path, monkeypatch, sample_video):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)
    monkeypatch.setattr(
        svaf_ingest,
        "detect_audio_events",
        lambda *_a, **_k: [{"kind": "audio_activity", "t_start_ms": 0, "t_end_ms": 9000}],
    )
    monkeypatch.setattr(
        svaf_ingest,
        "diarize_words",
        lambda *_a, **_k: [{"t_start_ms": 0, "t_end_ms": 9000, "speaker": "SPEAKER_00"}],
    )

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="max")

    with SVAFStore.open(result["svaf_path"]) as store:
        speech = store.observations(modality="speech")
        assert speech[0]["payload"]["speaker"] == "SPEAKER_00"
