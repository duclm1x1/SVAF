import shutil
from pathlib import Path

import cv2
import pytest

from gen_synthetic import generate
import svaf_digest
from svaf_asr import ExtractorUnavailable
from svaf_scan import Shot
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def svaf_store_for(video: Path, tmp_path: Path) -> SVAFStore:
    return SVAFStore.create(
        tmp_path / f"{Path(video).stem}.svaf",
        source_path=str(video),
        duration_ms=9000,
    )


def test_parse_video_signals_extracts_black_freeze_crop():
    stderr = """
[blackdetect @ 0x1] black_start:1 black_end:2.5 black_duration:1.5
[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 4
[freezedetect @ 0x2] lavfi.freezedetect.freeze_end: 4.5
[freezedetect @ 0x2] lavfi.freezedetect.freeze_duration: 0.5
[cropdetect @ 0x3] crop=640:360:0:0
"""
    out = svaf_digest.parse_video_signals(stderr)
    assert out["black"] == [[1000, 2500]]
    assert out["freeze"] == [[4000, 4500]]
    assert out["crop"] == [640, 360, 0, 0]


def test_parse_video_signals_empty_stderr():
    assert svaf_digest.parse_video_signals("") == {
        "black": [], "freeze": [], "crop": None,
    }


def test_overview_times_midpoints_and_cap():
    shots = [Shot(0, 1000), Shot(1000, 4000)]
    assert svaf_digest.overview_times(shots, 4000) == [500, 2500]

    many = [Shot(i * 100, (i + 1) * 100) for i in range(300)]
    times = svaf_digest.overview_times(many, 30000, max_tiles=10)
    assert len(times) == 10
    assert times == sorted(set(times))
    assert all(0 <= t < 30000 for t in times)
    assert svaf_digest.overview_times([], 9000) == []


@needs_ffmpeg
def test_probe_media_missing_file_raises_extractor_unavailable(tmp_path):
    with pytest.raises(ExtractorUnavailable):
        svaf_digest.probe_media(tmp_path / "missing.mp4")


@needs_ffmpeg
def test_probe_and_digest_on_synthetic_and_silent(tmp_path, sample_video):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    audio_video = gen / "synthetic.mp4"
    probe = svaf_digest.probe_media(audio_video)
    assert probe["duration_ms"] == 9000 and probe["video"] and probe["audio"]
    # gen_synthetic.py renders at 320x180; the silent sample fixture is 640x360.
    assert probe["video"][0]["width"] == 320
    assert svaf_digest.probe_media(sample_video)["video"][0]["width"] == 640
    assert svaf_digest.probe_media(sample_video)["audio"] == []

    store = SVAFStore.create(
        tmp_path / "idx.svaf", source_path=str(audio_video), duration_ms=9000
    )
    try:
        d1 = svaf_digest.make_digest(store, audio_video)
        assert d1["cached"] is False and d1["shots"]["n"] >= 2
        assert d1["artifacts"]["waveform"] and Path(d1["artifacts"]["waveform"]).is_file()
        assert d1["artifacts"]["overview_sheets"]
        img = cv2.imread(d1["artifacts"]["overview_sheets"][0])
        assert img is not None and img.ndim == 3
        assert any(abs(s[0] - 3000) < 400 and abs(s[1] - 6000) < 400 for s in d1["signals"]["silence"])
        assert d1["signals"]["loudness_lufs"] is not None
        d2 = svaf_digest.make_digest(store, audio_video)
        assert d2["cached"] is True
        assert d2["artifacts"]["overview_sheets"] == d1["artifacts"]["overview_sheets"]
        silent_store = svaf_store_for(sample_video, tmp_path)
        try:
            silent = svaf_digest.make_digest(silent_store, sample_video)
            assert silent["artifacts"]["waveform"] is None
        finally:
            silent_store.close()
    finally:
        store.close()


@needs_ffmpeg
def test_make_digest_warns_and_continues_when_signals_fail(
    tmp_path, sample_video, monkeypatch
):
    store = svaf_store_for(sample_video, tmp_path)
    try:
        def boom(*_args, **_kwargs):
            raise RuntimeError("signals unavailable")

        monkeypatch.setattr(svaf_digest, "detect_signals", boom)
        warnings: list[str] = []
        digest = svaf_digest.make_digest(store, sample_video, warnings=warnings)
        assert digest["cached"] is False
        assert any("signals unavailable" in w for w in warnings)
        assert digest["signals"] == {
            "black": [], "freeze": [], "crop": None,
            "silence": [], "loudness_lufs": None,
        }
    finally:
        store.close()
