import shutil
import subprocess

import pytest

import svaf_ingest
from gen_synthetic import generate
from svaf_ingest import ingest_v2
from svaf_scan import AudioBundle
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def _word():
    return {"t_start_ms": 1000, "t_end_ms": 1500, "text": "xin chào",
            "confidence": 0.9, "language": "vi"}


@needs_ffmpeg
def test_read_depth_is_default_and_skips_heavy_layers(
    tmp_path, monkeypatch
):
    generate(tmp_path, duration_ms=9000)  # synthetic has audio
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(
        svaf_ingest, "ocr_shots",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("OCR must not run")),
    )
    import svaf_sound
    monkeypatch.setattr(
        svaf_sound, "detect_sound_events",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("PANNs must not run")),
    )

    result = ingest_v2(str(tmp_path / "synthetic.mp4"), tmp_path / "out")

    assert result["depth"] == "read"
    assert result["coverage"]["text"]["skipped_ms"] == 9000
    assert result["coverage"]["speaker"]["skipped_ms"] == 9000
    assert result["coverage"]["visual"]["ratio"] is None
    assert result["coverage"]["speech"]["ratio"] > 0
    assert result["coverage"]["audio"]["ratio"] == 1.0
    with SVAFStore.open(result["svaf_path"]) as store:
        config = store._conn.execute(
            "SELECT config_json FROM runs ORDER BY id DESC LIMIT 1"
        ).fetchone()["config_json"]
        assert '"depth": "read"' in config and "perceived_windows" in config
        audio = store.observations(modality="audio", limit=100)
        assert audio and all(o["kind"] in ("silence", "audio_activity") for o in audio)
    assert result["timings_ms"]["total"] > 0
    assert set(("shots", "asr", "subtitles")) <= set(result["timings_ms"])


@needs_ffmpeg
def test_read_depth_without_audio_stream(tmp_path, monkeypatch, sample_video):
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(sample_video),
         "-an", "-c:v", "copy", str(silent)],
        check=True,
    )
    result = ingest_v2(str(silent), tmp_path / "out")
    assert result["coverage"]["audio"]["skipped_ms"] == result["duration"]
    assert result["coverage"]["speech"]["ratio"] is None


@needs_ffmpeg
def test_read_depth_ignores_sound_and_vision_with_warning(
    tmp_path, monkeypatch
):
    generate(tmp_path, duration_ms=9000)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    result = ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out", depth="read",
        sound=True, vision=True, vision_api_key="test-key",
    )
    assert any("sound" in w and "read" in w for w in result["warnings"])
    assert any("vision" in w and "read" in w for w in result["warnings"])
    assert result["coverage"]["visual"]["ratio"] is None
    with SVAFStore.open(result["svaf_path"]) as store:
        config = store.get_run_config()
        assert config["sound"] is False
        assert config["vision"] is False
        assert config["vision_provider"] == "off"


@needs_ffmpeg
def test_read_depth_splits_text_coverage_for_partial_subtitles(
    tmp_path, monkeypatch
):
    generate(tmp_path, duration_ms=9000)
    (tmp_path / "synthetic.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nLời thoại một\n", encoding="utf-8"
    )
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])

    result = ingest_v2(str(tmp_path / "synthetic.mp4"), tmp_path / "out")

    text = result["coverage"]["text"]
    assert text["skipped_ms"] == 7500
    assert text["partial_sampled_ms"] == 1500
    with SVAFStore.open(result["svaf_path"]) as store:
        kinds = {o["kind"] for o in store.observations(modality="text")}
        assert kinds == {"subtitle"}


@needs_ffmpeg
def test_ffmpeg_launches_do_not_grow_with_duration(tmp_path, monkeypatch):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    calls = []
    real_popen = subprocess.Popen

    def counting_popen(cmd, *a, **k):
        calls.append(str(cmd[0]))
        return real_popen(cmd, *a, **k)

    # subprocess.run/call delegate to Popen, so wrapping Popen counts every
    # ffmpeg/ffprobe process exactly once (wrapping both run and Popen counts
    # each process twice).
    monkeypatch.setattr(subprocess, "Popen", counting_popen)

    suffixes = ("ffmpeg", "ffmpeg.exe", "ffprobe", "ffprobe.exe")
    generate(tmp_path / "a", duration_ms=9000)
    calls.clear()
    ingest_v2(str(tmp_path / "a" / "synthetic.mp4"), tmp_path / "out_a")
    short = [c for c in calls if c.endswith(suffixes)]
    calls.clear()
    generate(tmp_path / "b", duration_ms=18000)
    calls.clear()
    ingest_v2(str(tmp_path / "b" / "synthetic.mp4"), tmp_path / "out_b")
    long = [c for c in calls if c.endswith(suffixes)]

    assert len(long) == len(short)
    assert len(long) <= 4  # probe + video scan + audio decode + subtitle probe


@needs_ffmpeg
def test_deep_depth_runs_eager_layers_with_timings(
    tmp_path, monkeypatch
):
    from svaf_extract import OcrTaskResult

    generate(tmp_path, duration_ms=9000)  # synthetic has audio
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [_word()])
    monkeypatch.setattr(
        svaf_ingest, "decode_audio",
        lambda *_a, **_k: AudioBundle("w16.wav", "w32.wav", [], 1),
    )
    monkeypatch.setattr(
        svaf_ingest, "ocr_shots",
        lambda _path, tasks, **_k: [
            OcrTaskResult([{
                "t_ms": shot.start_ms + 100, "text": "OCR", "confidence": 0.9,
                "engine": "fake", "bbox": None,
            }]) for shot, _frames in tasks
        ],
    )
    import svaf_sound
    monkeypatch.setattr(
        svaf_sound, "detect_sound_events",
        lambda *_a, **_k: [{
            "label": "Speech", "score": 0.8, "t_start_ms": 1000, "t_end_ms": 2000,
        }],
    )

    result = ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out",
        profile="balanced", depth="deep", sound=True,
    )

    assert result["depth"] == "deep"
    with SVAFStore.open(result["svaf_path"]) as store:
        assert store.observations(modality="text")
        assert any(
            o["kind"] == "sound_event" for o in store.observations(modality="audio")
        )
    assert result["timings_ms"]["ocr"] >= 0
    assert result["timings_ms"]["sound"] >= 0


def test_ingest_rejects_unknown_depth(tmp_path):
    with pytest.raises(ValueError, match="depth"):
        ingest_v2("whatever.mp4", tmp_path, depth="turbo")
