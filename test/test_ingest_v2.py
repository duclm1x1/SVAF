import json
import shutil

import pytest

from gen_synthetic import generate
import svaf_ingest
from svaf_extract import ExtractorUnavailable
from svaf_reader import SVAFReader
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


def _silence_events(*_a, **_k):
    return [
        {"kind": "audio_activity", "t_start_ms": 0, "t_end_ms": 3000},
        {"kind": "silence", "t_start_ms": 3000, "t_end_ms": 6000},
        {"kind": "audio_activity", "t_start_ms": 6000, "t_end_ms": 9000},
    ]


@needs_ffmpeg
def test_fast_ingest_writes_store_and_v1_projection(
    tmp_path, monkeypatch, sample_video
):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="fast")

    assert result["status"] == "success"
    assert result["words"] == 1
    assert result["shots"] >= 2
    assert result["json_path"]
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.counts()["intervals"] == result["shots"]
        speech = store.observations(modality="speech")
        assert speech and speech[0]["payload"]["text"] == "xin chào"
        assert store.observations(modality="text")[0]["kind"] == "text_track"
        assert store.media["sha256"]
        store.verify()

    # Regression: the v1 projection must be readable by the v1 reader.
    reader = SVAFReader(result["json_path"])
    assert len(reader.scenes()) == result["shots"]


@needs_ffmpeg
def test_no_audio_stream_is_skipped_not_fabricated(
    tmp_path, monkeypatch, sample_video
):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="balanced")

    audio = result["coverage"]["audio"]
    assert audio["ratio"] is None
    assert audio["skipped_ms"] == result["duration"]
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="audio") == []


@needs_ffmpeg
def test_asr_unavailable_marks_speech_skipped(tmp_path, monkeypatch, sample_video):
    def unavailable(*_a, **_k):
        raise ExtractorUnavailable("asr unavailable")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", unavailable)
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="fast")

    assert result["coverage"]["speech"]["ratio"] is None
    assert result["coverage"]["speaker"]["ratio"] is None
    assert any("asr" in warning for warning in result["warnings"])


@needs_ffmpeg
def test_balanced_profile_records_audio_events(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)
    monkeypatch.setattr(svaf_ingest, "detect_audio_events", _silence_events)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="balanced"
    )

    assert result["coverage"]["audio"]["ratio"] == 1.0
    with SVAFStore.open(result["svaf_path"]) as store:
        audio = store.observations(modality="audio")
        assert len(audio) == 3
        # Audio is not shot-scoped: the stored span equals the payload span.
        assert all(o["t_start_ms"] == o["payload"]["t_start_ms"] for o in audio)


@needs_ffmpeg
def test_audio_event_crossing_a_cut_is_not_truncated(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)
    monkeypatch.setattr(
        svaf_ingest, "detect_audio_events",
        lambda *_a, **_k: [
            {"kind": "silence", "t_start_ms": 1000, "t_end_ms": 4000},
            {"kind": "audio_activity", "t_start_ms": 0, "t_end_ms": 1000},
            {"kind": "audio_activity", "t_start_ms": 4000, "t_end_ms": 9000},
        ],
    )

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="balanced"
    )

    with SVAFStore.open(result["svaf_path"]) as store:
        silence = next(
            o for o in store.observations(modality="audio")
            if o["kind"] == "silence"
        )
        assert (silence["t_start_ms"], silence["t_end_ms"]) == (1000, 4000)
        assert (silence["payload"]["t_start_ms"], silence["payload"]["t_end_ms"]) == (
            1000, 4000
        )


@needs_ffmpeg
def test_max_profile_assigns_speaker(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)
    monkeypatch.setattr(svaf_ingest, "detect_audio_events", _silence_events)
    monkeypatch.setattr(
        svaf_ingest, "diarize_words",
        lambda *_a, **_k: [
            {"t_start_ms": 0, "t_end_ms": 9000, "speaker": "SPEAKER_00"}
        ],
    )

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="max"
    )

    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="speech")[0]["payload"]["speaker"] == (
            "SPEAKER_00"
        )
    assert result["coverage"]["speaker"]["ratio"] == 1.0


@needs_ffmpeg
def test_subtitles_take_priority_over_ocr(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    (tmp_path / "synthetic.srt").write_text(
        "1\n00:00:00,000 --> 00:00:04,500\nLời thoại một\n\n"
        "2\n00:00:04,500 --> 00:00:09,000\nLời thoại hai\n",
        encoding="utf-8",
    )

    def must_not_run(*_a, **_k):
        raise AssertionError("OCR must not run for subtitle-covered shots")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", must_not_run)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="fast"
    )

    assert result["subtitles"] == 2
    with SVAFStore.open(result["svaf_path"]) as store:
        text = store.observations(modality="text")
        assert {o["kind"] for o in text} == {"subtitle"}
        assert {o["payload"]["text"] for o in text} == {
            "Lời thoại một", "Lời thoại hai"
        }
        spans: dict[str, int] = {}
        for obs in text:
            spans[obs["payload"]["text"]] = (
                spans.get(obs["payload"]["text"], 0)
                + obs["t_end_ms"] - obs["t_start_ms"]
            )
        assert spans == {"Lời thoại một": 4500, "Lời thoại hai": 4500}


@needs_ffmpeg
def test_ocr_failure_keeps_earlier_shots_and_marks_the_rest(
    tmp_path, monkeypatch, sample_video
):
    calls = {"n": 0}

    def flaky(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            return _ocr(*_a, **_k)
        raise ExtractorUnavailable("OCR engine crashed")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", flaky)

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="fast")

    assert result["coverage"]["text"]["skipped_ms"] > 0
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="text")


@needs_ffmpeg
def test_failure_removes_the_partial_index(tmp_path, monkeypatch, sample_video):
    def crash(*_a, **_k):
        raise RuntimeError("extractor bug, not an availability issue")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", crash)

    with pytest.raises(RuntimeError, match="extractor bug"):
        svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="fast")

    assert list(tmp_path.glob("*.svaf")) == []
    assert list(tmp_path.glob("*.svaf.json")) == []
    assert list(tmp_path.glob("*.svaf-wal")) == []


@needs_ffmpeg
def test_repeated_ingest_never_overwrites_or_stops(tmp_path, monkeypatch, sample_video):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shot", _ocr)
    existing = tmp_path / "svaf_test.svaf.json"
    existing.write_text('{"source": {"input": "kept"}}', encoding="utf-8")

    paths = [
        svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="fast")["svaf_path"]
        for _ in range(3)
    ]

    assert len(set(paths)) == 3
    assert json.loads(existing.read_text(encoding="utf-8")) == {
        "source": {"input": "kept"}
    }
    for path in paths:
        with SVAFStore.open(path) as store:
            store.verify()
