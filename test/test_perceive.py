import json
import shutil

import pytest

import svaf_cli
import svaf_ingest
import svaf_perceive
import svaf_sound
from gen_synthetic import generate
from svaf_extract import OcrTaskResult
from svaf_perceive import _merge_spans, _subtract_spans, perceive_window
from svaf_scan import AudioBundle
from svaf_store import SVAFStore
from svaf_query import zoom

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def _read_store(tmp_path, monkeypatch, srt_text=None):
    path = tmp_path / "video.mp4"
    generate(tmp_path, duration_ms=9000)
    (tmp_path / "synthetic.mp4").rename(path)
    if srt_text is not None:
        (tmp_path / "video.srt").write_text(srt_text, encoding="utf-8")
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    result = svaf_ingest.ingest_v2(str(path), tmp_path / "out")
    return SVAFStore.open(result["svaf_path"])


def _fake_ocr(seen):
    def fake(_path, tasks, **_kwargs):
        seen.extend(t for _shot, times in tasks for t in (times if isinstance(times, list) else []))
        return [OcrTaskResult([{
            "t_ms": (times[0] if isinstance(times, list) else (shot.start_ms + shot.end_ms) // 2),
            "text": "OCR TEXT", "confidence": 0.9, "engine": "rapidocr", "bbox": None,
        }]) for shot, times in tasks]
    return fake


def test_span_helpers_merge_and_subtract():
    assert _merge_spans([(3000, 5000), (0, 2000), (1500, 2500)]) == [
        (0, 2500), (3000, 5000),
    ]
    assert _subtract_spans(
        [(0, 6000)], [(1000, 2000), (4000, 7000)]
    ) == [(0, 1000), (2000, 4000)]


@needs_ffmpeg
def test_perceive_fills_only_skipped_text_and_sound_then_short_circuits(
    tmp_path, monkeypatch
):
    store = _read_store(
        tmp_path, monkeypatch,
        srt_text="1\n00:00:00,000 --> 00:00:03,000\nXin chào\n",
    )
    seen = []
    monkeypatch.setattr(svaf_perceive, "ocr_shots", _fake_ocr(seen))
    monkeypatch.setattr(
        svaf_perceive, "decode_audio",
        lambda *_a, **_k: AudioBundle("", "w.wav", [], 1),
    )
    monkeypatch.setattr(
        svaf_perceive, "probe_fps", lambda *_a, **_k: 25.0,
    )
    monkeypatch.setattr(
        svaf_sound, "detect_sound_events",
        lambda *_a, **_k: [{
            "label": "Speech", "score": 0.8, "t_start_ms": 0, "t_end_ms": 1000
        }],
    )
    try:
        result = perceive_window(store, "00:04", window_ms=1500)
        assert result["window"] == {"start_ms": 2500, "end_ms": 5500}
        assert result["ran"] == {"text": True, "sound": True}
        assert result["cached"] is False
        assert seen and all(3000 <= t < 5500 for t in seen)
        sound_obs = [
            o for o in result["observations"] if o["kind"] == "sound_event"
        ]
        assert sound_obs and sound_obs[0]["t_start_ms"] == 2500
        kinds = {o["kind"] for o in result["observations"]}
        assert "subtitle" in kinds and "text_track" in kinds
        assert result["perceived_windows"]

        monkeypatch.setattr(
            svaf_perceive, "ocr_shots",
            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("re-OCR")),
        )
        monkeypatch.setattr(
            svaf_perceive, "decode_audio",
            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("re-decode")),
        )
        again = perceive_window(store, "00:04", window_ms=1500)
        assert again["ran"] == {"text": False, "sound": False}
        assert again["cached"] is True
        assert again["observations"]
    finally:
        store.close()


@needs_ffmpeg
def test_perceive_cached_call_does_not_resolve_source(tmp_path, monkeypatch):
    store = _read_store(
        tmp_path, monkeypatch,
        srt_text="1\n00:00:00,000 --> 00:00:03,000\nXin chào\n",
    )
    monkeypatch.setattr(svaf_perceive, "ocr_shots", _fake_ocr([]))
    monkeypatch.setattr(svaf_perceive, "probe_fps", lambda *_a, **_k: 25.0)
    monkeypatch.setattr(
        svaf_perceive, "decode_audio",
        lambda *_a, **_k: AudioBundle("", "w.wav", [], 1),
    )
    monkeypatch.setattr(svaf_sound, "detect_sound_events", lambda *_a, **_k: [])
    real_get = svaf_perceive.get_ffmpeg_input
    calls = []

    def tracking_get(source):
        calls.append(source)
        return real_get(source)

    try:
        monkeypatch.setattr(svaf_perceive, "get_ffmpeg_input", tracking_get)
        first = perceive_window(store, "00:04", window_ms=1500)
        assert first["cached"] is False
        assert len(calls) == 1

        monkeypatch.setattr(
            svaf_perceive, "get_ffmpeg_input",
            lambda *_a, **_k: (_ for _ in ()).throw(
                AssertionError("source resolved on cached call")
            ),
        )
        again = perceive_window(store, "00:04", window_ms=1500)
        assert again["ran"] == {"text": False, "sound": False}
        assert again["cached"] is True
    finally:
        store.close()


@needs_ffmpeg
def test_perceive_short_circuits_when_deep_covered(tmp_path, monkeypatch):
    store = _read_store(tmp_path, monkeypatch)
    try:
        run = store._resolve_run_id()
        config = store.get_run_config(run)
        config.update({"depth": "deep", "sound": True})
        store.update_run_config(run, config)
        for layer in ("text", "audio"):
            store.add_coverage_segment(
                run_id=run, layer=layer, t_start_ms=0, t_end_ms=9000,
                status="complete",
            )
        monkeypatch.setattr(
            svaf_perceive, "ocr_shots",
            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("OCR")),
        )
        monkeypatch.setattr(
            svaf_perceive, "decode_audio",
            lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("audio")),
        )
        result = perceive_window(store, "00:03", window_ms=2000)
        assert result["ran"] == {"text": False, "sound": False}
        assert result["cached"] is True
    finally:
        store.close()


@needs_ffmpeg
def test_perceive_clamps_window_and_validates(tmp_path, monkeypatch):
    store = _read_store(tmp_path, monkeypatch)
    try:
        with pytest.raises(ValueError):
            perceive_window(store, "00:03", window_ms=30_001)
        with pytest.raises(ValueError):
            perceive_window(store, "00:03", layers=["vision"])
        with pytest.raises(ValueError):
            perceive_window(store, "00:03", frames=0)
        with pytest.raises(ValueError):
            perceive_window(store, "00:03", frames=6)
        with pytest.raises(ValueError):
            perceive_window(store, "00:03", window_ms=-1)
        monkeypatch.setattr(svaf_perceive, "ocr_shots", _fake_ocr([]))
        monkeypatch.setattr(
            svaf_perceive, "decode_audio",
            lambda *_a, **_k: AudioBundle("", "w.wav", [], 1),
        )
        monkeypatch.setattr(svaf_sound, "detect_sound_events", lambda *_a, **_k: [])
        result = perceive_window(store, "00:09", window_ms=3000, layers=["text"])
        assert result["window"]["end_ms"] == 9000
        assert result["window"]["start_ms"] == 6000
    finally:
        store.close()


@needs_ffmpeg
def test_perceive_keeps_text_when_sound_fails(tmp_path, monkeypatch):
    store = _read_store(tmp_path, monkeypatch)
    try:
        monkeypatch.setattr(svaf_perceive, "ocr_shots", _fake_ocr([]))
        monkeypatch.setattr(
            svaf_perceive, "decode_audio",
            lambda *_a, **_k: (_ for _ in ()).throw(
                svaf_ingest.ExtractorUnavailable("no audio stream")
            ),
        )
        result = perceive_window(store, "00:03", window_ms=1000)
        assert result["ran"]["text"] is True
        assert result["ran"]["sound"] is False
        assert any("sound" in w for w in result["warnings"])
        assert result["observations"]
    finally:
        store.close()


@needs_ffmpeg
def test_perceive_invalidates_zoom_cache(tmp_path, monkeypatch):
    store = _read_store(
        tmp_path, monkeypatch,
        srt_text="1\n00:00:00,000 --> 00:00:03,000\nXin chào\n",
    )
    try:
        before = zoom(store, "00:04", window_ms=1500)
        assert before["cached"] is False
        monkeypatch.setattr(svaf_perceive, "ocr_shots", _fake_ocr([]))
        monkeypatch.setattr(svaf_perceive, "probe_fps", lambda *_a, **_k: 25.0)
        monkeypatch.setattr(
            svaf_perceive, "decode_audio",
            lambda *_a, **_k: AudioBundle("", "w.wav", [], 1),
        )
        monkeypatch.setattr(svaf_sound, "detect_sound_events", lambda *_a, **_k: [])
        perceive_window(store, "00:04", window_ms=1500)
        after = zoom(store, "00:04", window_ms=1500)
        assert after["cached"] is False
        assert any("OCR TEXT" in str(o.get("payload")) for o in after["observations"])
        assert zoom(store, "00:04", window_ms=1500)["cached"] is True
    finally:
        store.close()


@needs_ffmpeg
def test_cli_perceive_emits_json(tmp_path, monkeypatch, capsys):
    store = _read_store(
        tmp_path, monkeypatch,
        srt_text="1\n00:00:00,000 --> 00:00:03,000\nXin chào\n",
    )
    index = store.db_path
    store.close()
    monkeypatch.setattr(svaf_perceive, "ocr_shots", _fake_ocr([]))
    monkeypatch.setattr(svaf_perceive, "probe_fps", lambda *_a, **_k: 25.0)
    monkeypatch.setattr(
        svaf_perceive, "decode_audio",
        lambda *_a, **_k: AudioBundle("", "w.wav", [], 1),
    )
    monkeypatch.setattr(svaf_sound, "detect_sound_events", lambda *_a, **_k: [])

    code = svaf_cli.main([
        "perceive", str(index), "00:04", "--window-ms", "1500",
        "--layers", "text", "--frames", "2",
    ])
    captured = capsys.readouterr()

    assert code == 0
    result = json.loads(captured.out)
    assert result["status"] == "success"
    assert result["window"] == {"start_ms": 2500, "end_ms": 5500}
    assert result["ran"] == {"text": True, "sound": False}
