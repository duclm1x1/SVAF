import json
import shutil
import types

import pytest

from gen_synthetic import generate
import svaf_ingest
from svaf_extract import ExtractorUnavailable, OcrTaskResult
from svaf_reader import SVAFReader
from svaf_scan import AudioBundle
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


def _ocr_shots(_path, tasks, **_kwargs):
    return [
        OcrTaskResult(_ocr(None, shot, frames)) for shot, frames in tasks
    ]


def _ocr_shots_empty(_path, tasks, **_kwargs):
    return [OcrTaskResult([]) for _shot, _frames in tasks]


def _audio_bundle(silences=None):
    return AudioBundle("", "", list(silences or []), 0)


@needs_ffmpeg
def test_fast_ingest_writes_store_and_v1_projection(
    tmp_path, monkeypatch, sample_video
):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path, profile="fast", depth="deep"
    )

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

    result = svaf_ingest.ingest_v2(str(sample_video), tmp_path, profile="balanced")

    audio = result["coverage"]["audio"]
    assert audio["ratio"] is None
    assert audio["skipped_ms"] == result["duration"]
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="audio") == []


@needs_ffmpeg
def test_asr_unavailable_marks_speech_skipped(tmp_path, monkeypatch, sample_video):
    generate(tmp_path, duration_ms=9000)

    def unavailable(*_a, **_k):
        raise ExtractorUnavailable("asr unavailable")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", unavailable)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path, profile="fast"
    )

    assert result["coverage"]["speech"]["ratio"] is None
    assert result["coverage"]["speaker"]["ratio"] is None
    assert any("asr" in warning for warning in result["warnings"])


@needs_ffmpeg
def test_balanced_profile_records_audio_events(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(
        svaf_ingest, "decode_audio",
        lambda *_a, **_k: _audio_bundle(
            [{"kind": "silence", "t_start_ms": 3000, "t_end_ms": 6000}]
        ),
    )

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="balanced",
        depth="deep",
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
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(
        svaf_ingest, "decode_audio",
        lambda *_a, **_k: _audio_bundle(
            [{"kind": "silence", "t_start_ms": 1000, "t_end_ms": 4000}]
        ),
    )

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="balanced",
        depth="deep",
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
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(
        svaf_ingest, "decode_audio",
        lambda *_a, **_k: _audio_bundle(
            [{"kind": "silence", "t_start_ms": 3000, "t_end_ms": 6000}]
        ),
    )
    from svaf_diarize import DiarizationResult

    monkeypatch.setattr(
        svaf_ingest, "diarize_speakers",
        lambda *_a, **_k: DiarizationResult(
            [{"t_start_ms": 0, "t_end_ms": 9000, "speaker": "SPEAKER_00"}],
            "speechbrain-ecapa",
            "speechbrain/spkrec-ecapa-voxceleb",
            1,
        ),
    )

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="max",
        depth="deep",
    )

    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="speech")[0]["payload"]["speaker"] == (
            "SPEAKER_00"
        )
        speaker_obs = store.observations(modality="speaker")
        assert len(speaker_obs) == 1
        assert speaker_obs[0]["kind"] == "turn"
        assert speaker_obs[0]["payload"]["speaker"] == "SPEAKER_00"
    assert result["speaker_extractor"] == "speechbrain-ecapa"
    assert result["speakers"] == 1
    assert result["speaker_turns"] == 1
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
    monkeypatch.setattr(svaf_ingest, "ocr_shots", must_not_run)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="fast",
        depth="deep",
    )

    assert result["subtitles"] == 2
    assert result["subtitle_observations"] == 4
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
    def flaky(_path, tasks, **_k):
        results = []
        for index, (shot, frames) in enumerate(tasks):
            if index == 0:
                results.append(OcrTaskResult(_ocr(None, shot, frames)))
            else:
                results.append(OcrTaskResult([], "OCR engine crashed"))
        return results

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", flaky)

    result = svaf_ingest.ingest_v2(
        str(sample_video), tmp_path, profile="fast", depth="deep"
    )

    text = result["coverage"]["text"]
    assert text["error_ms"] > 0
    assert text["partial_sampled_ms"] > 0
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="text")


@needs_ffmpeg
def test_ocr_failure_preserves_subtitle_cues(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    (tmp_path / "synthetic.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nLời thoại một\n",
        encoding="utf-8",
    )

    def crash(_path, tasks, **_k):
        return [OcrTaskResult([], "OCR engine crashed") for _ in tasks]

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", crash)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="fast",
        depth="deep",
    )

    assert result["subtitles"] == 1
    assert result["subtitle_observations"] == 1
    with SVAFStore.open(result["svaf_path"]) as store:
        text = store.observations(modality="text")
        assert [o["kind"] for o in text] == ["subtitle"]
        assert (text[0]["t_start_ms"], text[0]["t_end_ms"]) == (0, 1500)
    assert result["coverage"]["text"]["error_ms"] > 0


@needs_ffmpeg
def test_failure_removes_the_partial_index(tmp_path, monkeypatch, sample_video):
    def crash(*_a, **_k):
        raise RuntimeError("extractor bug, not an availability issue")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", crash)

    with pytest.raises(RuntimeError, match="extractor bug"):
        svaf_ingest.ingest_v2(
            str(sample_video), tmp_path, profile="fast", depth="deep"
        )

    assert list(tmp_path.glob("*.svaf")) == []
    assert list(tmp_path.glob("*.svaf.json")) == []
    assert list(tmp_path.glob("*.svaf-wal")) == []
    assert list(tmp_path.glob("*.svaf-shm")) == []


@needs_ffmpeg
def test_repeated_ingest_never_overwrites_or_stops(tmp_path, monkeypatch, sample_video):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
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


def _vision_stub(descriptions=None, calls=None):
    async def run(_path, timestamps, _key, _model):
        if calls is not None:
            calls.append(list(timestamps))
        return [
            types.SimpleNamespace(
                t_ms=t,
                description=(
                    descriptions[i] if descriptions is not None else "a frame"
                ),
                tags=[], motion_intensity=0.0, onscreen_text=None,
            )
            for i, t in enumerate(timestamps)
        ]

    return run


@needs_ffmpeg
def test_vision_requires_explicit_opt_in(tmp_path, monkeypatch, sample_video):
    import svaf_pipeline

    async def must_not_run(*_a, **_k):
        raise AssertionError("vision must stay off without --vision")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "present-but-unused")
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(svaf_pipeline, "run_vision_layer", must_not_run)

    result = svaf_ingest.ingest_v2(
        str(sample_video), tmp_path, profile="balanced", depth="deep"
    )

    assert result["coverage"]["visual"]["ratio"] is None


@needs_ffmpeg
def test_vision_fast_profile_never_calls(tmp_path, monkeypatch, sample_video):
    import svaf_pipeline

    async def must_not_run(*_a, **_k):
        raise AssertionError("fast profile has no vision layer")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(svaf_pipeline, "run_vision_layer", must_not_run)

    result = svaf_ingest.ingest_v2(
        str(sample_video), tmp_path, profile="fast", vision=True, depth="deep"
    )

    assert result["coverage"]["visual"]["ratio"] is None


@needs_ffmpeg
def test_vision_cap_marks_unlooked_shots_missing(tmp_path, monkeypatch):
    import svaf_pipeline

    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(svaf_pipeline, "run_vision_layer", _vision_stub())

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out",
        profile="balanced", vision=True, vision_max_frames=1,
        vision_api_key="test-key", depth="deep",
    )

    visual = result["coverage"]["visual"]
    assert visual["missing_ms"] == 6000
    assert 0 < visual["partial_credit_ms"] < 100
    with SVAFStore.open(result["svaf_path"]) as store:
        assert len(store.observations(modality="visual")) == 1


@needs_ffmpeg
def test_vision_provider_failure_is_error_not_empty(tmp_path, monkeypatch):
    import svaf_pipeline

    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(
        svaf_pipeline, "run_vision_layer",
        _vision_stub(descriptions=["", "", ""]),
    )

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out",
        profile="balanced", vision=True, vision_api_key="test-key", depth="deep",
    )

    assert result["coverage"]["visual"]["error_ms"] == 9000
    assert any("no descriptions" in w for w in result["warnings"])
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="visual") == []


@needs_ffmpeg
def test_ocr_sampling_that_finds_nothing_is_partial(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots_empty)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="fast",
        depth="deep",
    )

    text = result["coverage"]["text"]
    assert text["empty_ms"] == 0
    assert text["partial_sampled_ms"] > 0
    assert 0 < text["ratio"] < 1


@needs_ffmpeg
def test_audio_detector_failure_is_error_not_skipped(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)

    def crash(*_a, **_k):
        raise ExtractorUnavailable("silencedetect crashed")

    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(svaf_ingest, "decode_audio", crash)

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", profile="balanced",
        depth="deep",
    )

    audio = result["coverage"]["audio"]
    assert audio["error_ms"] == 9000
    assert audio["ratio"] == 0.0
    with SVAFStore.open(result["svaf_path"]) as store:
        gaps = store.coverage_gaps("audio")["gaps"]
        assert gaps and gaps[0]["status"] == "error"


@needs_ffmpeg
def test_sound_flag_records_sound_events(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(svaf_ingest, "ocr_shots", _ocr_shots)
    monkeypatch.setattr(
        svaf_ingest, "decode_audio",
        lambda *_a, **_k: _audio_bundle(
            [{"kind": "silence", "t_start_ms": 3000, "t_end_ms": 6000}]
        ),
    )
    import svaf_sound

    monkeypatch.setattr(
        svaf_sound, "detect_sound_events",
        lambda *_a, **_k: [{
            "label": "Gunshot, gunfire", "score": 0.9,
            "t_start_ms": 1000, "t_end_ms": 2000,
        }],
    )

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out",
        profile="balanced", sound=True, depth="deep",
    )

    with SVAFStore.open(result["svaf_path"]) as store:
        events = [
            item for item in store.observations(modality="audio")
            if item["kind"] == "sound_event"
        ]
        assert len(events) == 1
        assert events[0]["payload"]["label"] == "Gunshot, gunfire"
    assert result["coverage"]["audio"]["observations_n"] >= 1
