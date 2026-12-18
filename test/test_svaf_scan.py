import io
import math
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from gen_synthetic import generate
import svaf_scan
from svaf_scan import (
    AudioBundle,
    Shot,
    build_activity_events,
    decode_audio,
    iter_raw_frames,
    probe_fps,
    scan_shots,
)
from svaf_asr import ExtractorUnavailable

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_scan_shots_matches_known_cuts_on_fixture(sample_video):
    shots = scan_shots(sample_video, 9000)
    assert [(s.start_ms, s.end_ms) for s in shots] == [
        (0, 3000), (3000, 6000), (6000, 9000)
    ]


@needs_ffmpeg
def test_scan_shots_single_shot_when_no_cuts(tmp_path):
    video = tmp_path / "solid.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
         "-i", "color=c=blue:s=160x90:d=2", "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    shots = scan_shots(video, 2000)
    assert [(s.start_ms, s.end_ms) for s in shots] == [(0, 2000)]


@needs_ffmpeg
def test_scan_shots_falls_back_when_scene_scan_fails(monkeypatch, sample_video):
    warnings = []
    monkeypatch.setattr(svaf_scan, "_scene_cut_times", lambda *_a, **_k: [])
    shots = scan_shots(sample_video, 9000, warnings=warnings)
    assert [(s.start_ms, s.end_ms) for s in shots] == [
        (0, 3000), (3000, 6000), (6000, 9000)
    ]
    assert any("fallback" in w for w in warnings)


@needs_ffmpeg
def test_probe_fps_returns_fixture_rate(sample_video):
    assert probe_fps(sample_video) == pytest.approx(25.0)


@needs_ffmpeg
def test_decode_audio_writes_wavs_and_parses_silence(tmp_path):
    generate(tmp_path, duration_ms=9000)
    bundle = decode_audio(tmp_path / "synthetic.mp4", workdir=tmp_path)

    assert isinstance(bundle, AudioBundle)
    with wave.open(bundle.wav16, "rb") as w:
        assert (w.getframerate(), w.getnchannels()) == (16000, 1)
    with wave.open(bundle.wav32, "rb") as w:
        assert (w.getframerate(), w.getnchannels()) == (32000, 1)
    assert any(
        2500 <= s["t_start_ms"] <= 3500 and 5500 <= s["t_end_ms"] <= 6500
        for s in bundle.silences
    )


@needs_ffmpeg
def test_decode_audio_without_audio_raises(tmp_path, sample_video):
    silent = tmp_path / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(sample_video),
         "-an", "-c:v", "copy", str(silent)],
        check=True,
    )
    with pytest.raises(ExtractorUnavailable):
        decode_audio(silent, workdir=tmp_path)


def test_build_activity_events_fills_gaps():
    events = build_activity_events(
        [{"kind": "silence", "t_start_ms": 3000, "t_end_ms": 6000}], 9000
    )
    assert [(e["kind"], e["t_start_ms"], e["t_end_ms"]) for e in events] == [
        ("audio_activity", 0, 3000),
        ("silence", 3000, 6000),
        ("audio_activity", 6000, 9000),
    ]


@needs_ffmpeg
def test_iter_raw_frames_extracts_requested_timestamps(sample_video):
    frames = list(iter_raw_frames(sample_video, [500, 4500, 7000]))
    assert [t for t, _ in frames] == [500, 4500, 7000]
    assert all(img.dtype == np.uint8 and img.shape[2] == 3 for _, img in frames)
    assert all(img.shape[1] % 2 == 0 and img.shape[0] % 2 == 0 for _, img in frames)


@needs_ffmpeg
def test_iter_raw_frames_window_seek(tmp_path):
    generate(tmp_path, duration_ms=9000)
    video = tmp_path / "synthetic.mp4"
    frames = list(iter_raw_frames(
        video, [3500, 6500], start_ms=3000, length_ms=5000
    ))
    assert [t for t, _ in frames] == [3500, 6500]
    assert all(img.shape[1] <= 1280 for _, img in frames)


def test_iter_raw_frames_unknown_fps_raises(sample_video, monkeypatch):
    monkeypatch.setattr(svaf_scan, "probe_fps", lambda *_a, **_k: 0.0)
    with pytest.raises(ExtractorUnavailable):
        next(iter_raw_frames(sample_video, [0]))


@needs_ffmpeg
def test_iter_raw_frames_handles_many_timestamps(tmp_path):
    # gen_synthetic.py renders at 10 fps; 21 s gives 210 distinct frames.
    generate(tmp_path, duration_ms=21000)
    timestamps = [i * 100 for i in range(200)]
    frames = list(iter_raw_frames(tmp_path / "synthetic.mp4", timestamps))
    assert [t for t, _ in frames] == timestamps
    assert all(img.ndim == 3 and img.dtype == np.uint8 for _, img in frames)


@needs_ffmpeg
def test_iter_raw_frames_chunks_ffmpeg_invocations(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=21000)
    real_popen = svaf_scan.subprocess.Popen
    calls = []

    def counting_popen(*args, **kwargs):
        calls.append(args[0] if args else kwargs.get("args"))
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(svaf_scan.subprocess, "Popen", counting_popen)
    timestamps = [i * 100 for i in range(200)]
    frames = list(iter_raw_frames(
        tmp_path / "synthetic.mp4", timestamps, fps=10.0, width=320, height=180
    ))
    assert [t for t, _ in frames] == timestamps
    assert len(calls) == math.ceil(200 / svaf_scan._RAW_FRAME_CHUNK)
    assert all("-ss" in command for command in calls[1:])


@needs_ffmpeg
def test_iter_raw_frames_chunk_seek_matches_full_decode(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    video = tmp_path / "synthetic.mp4"
    timestamps = [i * 100 for i in range(90)]
    real_popen = svaf_scan.subprocess.Popen
    calls = []

    def counting_popen(*args, **kwargs):
        calls.append(args[0] if args else kwargs.get("args"))
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(svaf_scan.subprocess, "Popen", counting_popen)
    seeked = list(iter_raw_frames(
        video, timestamps, fps=10.0, width=320, height=180
    ))
    assert len(calls) == 3
    assert all("-ss" in command for command in calls[1:])

    monkeypatch.setattr(svaf_scan.subprocess, "Popen", real_popen)
    full = list(iter_raw_frames(
        video, timestamps, fps=10.0, width=320, height=180, start_ms=0
    ))
    assert [t for t, _ in seeked] == timestamps
    assert [t for t, _ in full] == timestamps
    assert all(
        np.array_equal(left, right)
        for (_, left), (_, right) in zip(seeked, full)
    )


def test_decode_audio_parses_negative_silence_start(tmp_path, monkeypatch):
    class FakeResult:
        returncode = 0
        stderr = "silence_start: -0.023\nsilence_end: 1.000\n"

    monkeypatch.setattr(
        svaf_scan.subprocess, "run",
        lambda *_a, **_k: FakeResult(),
    )
    bundle = decode_audio(
        tmp_path / "x.mp4", workdir=tmp_path / "w", length_ms=2000
    )
    assert bundle.silences == [
        {"kind": "silence", "t_start_ms": 0, "t_end_ms": 1000}
    ]


def test_iter_raw_frames_failure_reports_stderr_without_pipe(monkeypatch):
    captured = {}

    class FakeProc:
        def __init__(self, command, stdout=None, stderr=None, **kwargs):
            captured["stderr"] = stderr
            self.stdout = io.BytesIO(b"")
            self.stderr = None
            self.returncode = 1
            if hasattr(stderr, "write"):
                stderr.write(b"Error opening input: Invalid data found\n")
                stderr.flush()

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            return self.returncode

        def kill(self):
            self.returncode = -9

    monkeypatch.setattr(svaf_scan.subprocess, "Popen", FakeProc)
    with pytest.raises(ExtractorUnavailable, match="Invalid data found"):
        list(iter_raw_frames(
            "broken.mp4", [0], fps=25.0, width=160, height=90
        ))
    assert captured["stderr"] is not subprocess.PIPE
