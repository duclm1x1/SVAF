# SVAF Fast-Read Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the default SVAF ingest a fast "read" skeleton (shots + word ASR + subtitles + audio activity, ≤ 60 s for a 12-minute video) and move OCR/sound out of the critical path into a batched `deep` mode and an on-demand `svaf_perceive_window` tool, with one ffmpeg decode instead of per-frame processing.

**Architecture:** New `svaf_scan.py` scans cuts in one ffmpeg process and decodes audio (16 kHz + 32 kHz WAV + silencedetect) in one parallel process; `iter_raw_frames` streams candidate frames as numpy arrays for in-memory OCR. `ingest_v2(depth="read"|"deep")` runs shots, audio/ASR and subtitles in parallel threads; `deep` keeps the old eager layers using the scanner (batched PANNs, batched RapidOCR). `svaf_perceive.py` fills skipped text/audio gaps for a ≤ 60 s window on demand, tracks perceived windows in the run config, replaces only `skipped` coverage and clears stale zoom cache. Mock readers learn the loop through `svaf_read` hints and updated MCP instructions.

**Tech Stack:** Python 3.13, ffmpeg/ffprobe, RapidOCR, faster-whisper, PANNs Cnn14, SQLite (`SVAFStore`), Starlette/MCP (`mcp>=2,<3`), pytest.

**Spec:** `docs/superpowers/specs/2026-12-18-svaf-fast-read-design.md`

## Global Constraints

- Python 3.13 project `.venv` (`.venv\Scripts\python.exe -m pytest` on Windows); `ffmpeg` and `ffprobe` must be on `PATH` for ffmpeg tests (they skip otherwise); CPU-only torch/onnxruntime.
- No new dependencies, no new model downloads or model swaps (keep faster-whisper `tiny`, RapidOCR, PANNs Cnn14, SpeechBrain ECAPA). Tests must not need network.
- Existing observations/evidence/coverage schemas unchanged; coverage statuses stay `("missing","partial","complete","empty","skipped","error")`. Not-run layers are `skipped` with reasons `not run: on-demand layer (ocr)`, `not run: on-demand layer (diarization)`, and audio reason `sound events not run (on-demand)`.
- MCP tool names/flat-argument shape stay; add exactly one new tool `svaf_perceive_window`. New CLI subcommand `perceive`; `ingest-v2` gains `--deep`.
- Do not touch `SVAF - Github/`, the website, legacy root scripts, or `svaf_ingest_video` (v1 pipeline). `svaf_ocr_densify.py` and `svaf_motion.py` stay as they are.
- Commit style: the repo has no git identity configured; use `git -c user.name="SVAF" -c user.email="svaf@local" commit -m "..." -- <paths>` (stage only the listed files).

## Review Focus

- **No audio stream / silent video**: read depth must skip speech and audio cleanly (no crashed audio worker), and `svaf_perceive_window` with `sound` must report the failure and keep text results.
- **No-cut or failing scene scan**: `scan_shots` must fall back to `detect_shots`, producing a single full-length shot `[0, duration]` instead of raising or returning `[]`.
- **Timestamp at/past the video end and oversized windows**: `look` clamps to `[0, duration-1]`; perceive clamps the window to `[0, duration]` and rejects spans > 60 s (`window_ms > 30000`).
- **Odd frame dimensions / unknown fps**: raw frame scaling must always produce even width/height ≤ `long_edge`; unknown fps raises an explicit `ExtractorUnavailable` (and `look` falls back to per-frame extraction).
- **Subtitle-covered vs skipped text spans**: read depth splits a partially subtitled shot into `partial` (subtitle) + `skipped` (OCR not run) spans, and perceive must OCR only the `skipped` spans without touching subtitle observations or coverage.

---

### Task 1: Single-pass scanner (`svaf_scan.py`)

**Files:**
- Create: `python/svaf_scan.py`
- Modify: `python/svaf_extract.py` (move `Shot` dataclass here → import/re-export from `svaf_scan`)
- Test: `test/test_svaf_scan.py`

**Interfaces:**
- Consumes: `svaf_asr.ExtractorUnavailable`; `svaf_extract.Shot` (re-export after move).
- Produces:
  - `@dataclass(frozen=True) class Shot: start_ms: int; end_ms: int` (moved from `svaf_extract`; `svaf_extract` must still export `Shot`).
  - `@dataclass(frozen=True) class AudioBundle: wav16: str; wav32: str; silences: list[dict]; elapsed_ms: int`
  - `probe_fps(path: str | Path) -> float`
  - `scan_shots(path: str | Path, duration_ms: int, *, threshold: float = 0.30, warnings: list[str] | None = None) -> list[Shot]`
  - `_scene_cut_times(path: str | Path, threshold: float = 0.30) -> list[int]` (internal, monkeypatch point)
  - `build_activity_events(silences: list[dict], duration_ms: int) -> list[dict]`
  - `decode_audio(path: str | Path, *, workdir: str | Path, start_ms: int = 0, length_ms: int | None = None, need_16k: bool = True, need_32k: bool = True, detect_silence: bool = True, warnings: list[str] | None = None) -> AudioBundle`
  - `iter_raw_frames(path: str | Path, timestamps_ms: Sequence[int], *, long_edge: int = 1280, fps: float | None = None, width: int | None = None, height: int | None = None, start_ms: int | None = None, length_ms: int | None = None) -> Iterator[tuple[int, np.ndarray]]`

- [ ] **Step 1: Write the failing tests** in `test/test_svaf_scan.py`

```python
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
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_svaf_scan.py -q`
Expected: collection error / `ModuleNotFoundError: No module named 'svaf_scan'`.

- [ ] **Step 3: Implement `python/svaf_scan.py`** (and move `Shot`)

Implementation requirements:
- Move the `Shot` dataclass from `svaf_extract.py` to `svaf_scan.py`; in `svaf_extract.py` replace the class with `from svaf_scan import Shot  # noqa: F401` (re-export keeps `from svaf_extract import Shot` working).
- `probe_fps`: `ffprobe -v error -select_streams v:0 -show_entries stream=avg_frame_rate,r_frame_rate -of json <path>`; parse `"a/b"` fractions; return float or `0.0` on any failure.
- `_scene_cut_times`: run `ffmpeg -hide_banner -nostdin -i <path> -an -vf "select='gt(scene,<threshold>)',showinfo" -f null -`, capture stderr (text, errors="replace"), parse `pts_time:([0-9.]+)` → sorted unique ms; return `[]` when returncode != 0; log stderr tail via `print(..., file=sys.stderr)` only on failure.
- `scan_shots`: cuts = `_scene_cut_times(path, threshold)`; if empty → `warnings.append("scene scan produced no cuts; fallback to PySceneDetect")` and local import `from svaf_extract import detect_shots; return detect_shots(path, duration_ms, threshold=27.0, warnings=warnings)`. Otherwise build shots `[Shot(0, cuts[0]), Shot(cuts[0], cuts[1]), ..., Shot(cuts[-1], duration_ms)]`, drop cuts outside `(0, duration_ms)`, clamp `[0, duration_ms]`, drop non-positive spans. Never return `[]`: if still empty, return `[Shot(0, duration_ms)]`.
- `build_activity_events`: same algorithm as `svaf_extract.detect_audio_events` (lines 127–143): sorted silences, activity gaps between silences and before/after, clamped to `duration_ms`; only accepts `{"kind": "silence", "t_start_ms", "t_end_ms"}` dicts.
- `decode_audio`: `workdir = Path(workdir)`; output names `audio16.wav` / `audio32.wav`. Build one ffmpeg command: `ffmpeg -y -hide_banner -nostdin` + (`-ss <start_s>` `-t <len_s>` when `start_ms`/`length_ms` given, as input options before `-i`) + `-i <path>` + for 16k: `-vn -map 0:a:0 -ac 1 -ar 16000 -f wav <wav16>` + for 32k: `-map 0:a:0 -ac 1 -ar 32000` + (`-af silencedetect=noise=-35dB:d=0.4` when `detect_silence`, put on the last output only; if `need_32k=False` put it on the 16k output) + `-f wav <wav32>`. Capture stderr with `subprocess.run(..., capture_output=True, text=True, errors="replace", timeout=max(120, int(((length_ms or 3600_000)/1000)*2)))`. On `FileNotFoundError`/timeout/non-zero return → raise `ExtractorUnavailable(f"ffmpeg audio decode failed: ...")` (non-zero includes "no audio stream" text if helpful). Parse `silence_start`/`silence_end` pairs; append end = `start_ms + length_ms` (or `start_ms + decoded_duration` = last silence end absent → use length if known, else emit silence end at the end of audio parsed via `silence_end` only; if `ends` shorter than `starts` use `length_ms or 0` → skip unclosed); shift times by `start_ms`; build `silences` dicts `{"kind": "silence", "t_start_ms", "t_end_ms"}` clamped to `[start_ms, start_ms + length_ms]` when length known. Return `AudioBundle(wav16=str(wav16) if need_16k else "", wav32=str(wav32) if need_32k else "", silences=silences, elapsed_ms=int((perf_counter()-t0)*1000))`.
- `iter_raw_frames`: get `width`/`height` from args or `online_reader.get_video_info(str(path))`; get `fps` from arg or `probe_fps`; if `fps <= 0` or missing dimensions → raise `ExtractorUnavailable("could not determine video frame rate/size for raw frames")`. Scale: `s = min(1.0, long_edge / max(width, height))`; `out_w = max(2, int(round(width * s / 2)) * 2)`; `out_h = max(2, int(round(height * s / 2)) * 2)`. Frame indices: for each `(i, t_ms)` compute `n = max(0, round((t_ms - base) * fps / 1000))` where `base = start_ms or 0` only when `start_ms is not None` else `0`; dedupe by `n` (keep first requested `t_ms`), sort by `n`. Build select expression `eq(n,N0)+eq(n,N1)+...`. Command: `ffmpeg -hide_banner -nostdin -loglevel error` + (`-ss`, `-t` before `-i` when given) + `-i <path> -an -vf "select='<expr>',scale=<out_w>:<out_h>" -fps_mode passthrough -f rawvideo -pix_fmt bgr24 pipe:1`; `subprocess.Popen(..., stdout=PIPE, stderr=PIPE)`. Read exactly `out_w * out_h * 3` bytes per selected frame from `proc.stdout` in a helper `_read_exact(stream, n)`; yield `(t_ms, np.frombuffer(buf, dtype=np.uint8).reshape(out_h, out_w, 3).copy())`. `finally`: close stdout, `proc.kill()` if still running, `proc.wait(timeout=5)`; if fewer frames than selected, stop (yield what arrived).

- [ ] **Step 4: Run tests and verify they pass**

Run: `python -m pytest test/test_svaf_scan.py test/test_extract.py -q`
Expected: PASS (ffmpeg tests run when ffmpeg is on PATH).

- [ ] **Step 5: Commit**

```bash
git add python/svaf_scan.py python/svaf_extract.py test/test_svaf_scan.py
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(scan): single-pass scene/audio scan and raw frame iterator"
```

---

### Task 2: ASR from decoded WAV + batched PANNs

**Files:**
- Modify: `python/svaf_asr.py`, `python/svaf_sound.py`
- Test: `test/test_asr.py`, `test/test_sound.py`

**Interfaces:**
- Consumes: `AudioBundle.wav16` / `wav32` / `silences` from Task 1 (paths + list of silence dicts).
- Produces:
  - `svaf_asr.transcribe_words_from_wav(wav_path: str | Path, *, model_size: str | None = None, duration_ms: int | None = None, chunk_ms: int = DEFAULT_ASR_CHUNK_MS, overlap_ms: int = DEFAULT_ASR_OVERLAP_MS) -> list[dict]`
  - `svaf_asr.transcribe_words(..., wav_path: str | Path | None = None) -> list[dict]` (local mode + `wav_path` uses `transcribe_words_from_wav`; `mode="api"`/`"auto"` unchanged)
  - `svaf_asr.transcribe_words_local(..., wav_path: str | Path | None = None) -> list[dict]` (optional path; shares the model/chunk loop)
  - `svaf_sound.detect_sound_events(path, duration_ms, *, window_ms=DEFAULT_WINDOW_MS, hop_ms=DEFAULT_HOP_MS, threshold=DEFAULT_THRESHOLD, top_k=3, wav_path=None, silences=None, batch_size=32) -> list[dict]`

- [ ] **Step 1: Write the failing tests**

Append to `test/test_asr.py`:

```python
def _write_wav(path, seconds, rate=16000):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))


def test_transcribe_words_from_wav_chunks_without_ffmpeg(tmp_path, monkeypatch):
    import sys
    import types

    wav = tmp_path / "audio16.wav"
    _write_wav(wav, 9.0)
    calls = []

    class FakeWord:
        start, end, word, probability = 0.1, 0.2, "tiếng", 0.8

    class FakeSegment:
        words = [FakeWord()]

    class FakeInfo:
        language = "vi"

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, audio, **kwargs):
            calls.append(len(audio))
            return [FakeSegment()], FakeInfo()

    monkeypatch.setitem(sys.modules, "faster_whisper",
                        types.SimpleNamespace(WhisperModel=FakeModel))
    import svaf_asr
    monkeypatch.setattr(svaf_asr, "decode_wav",
                        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no ffmpeg")))

    words = svaf_asr.transcribe_words_from_wav(
        wav, duration_ms=9000, chunk_ms=3000, overlap_ms=0
    )

    assert [w["t_start_ms"] for w in words] == [100, 3100, 6100]
    assert len(calls) == 3
    assert all(abs(samples - 48_000) < 2_000 for samples in calls)


def test_transcribe_words_uses_given_wav(tmp_path, monkeypatch):
    import sys
    import types

    wav = tmp_path / "audio16.wav"
    _write_wav(wav, 1.0)
    seen = {}

    class FakeWord:
        start, end, word, probability = 0.1, 0.2, "ok", 0.9

    class FakeSegment:
        words = [FakeWord()]

    class FakeInfo:
        language = "en"

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, audio, **kwargs):
            return [FakeSegment()], FakeInfo()

    monkeypatch.setitem(sys.modules, "faster_whisper",
                        types.SimpleNamespace(WhisperModel=FakeModel))
    import svaf_asr

    def fake_from_wav(wav_path, **kwargs):
        seen["wav"] = str(wav_path)
        return []

    monkeypatch.setattr(svaf_asr, "transcribe_words_from_wav", fake_from_wav)
    words = svaf_asr.transcribe_words(
        tmp_path / "whatever.mp4", duration_ms=1000, wav_path=wav
    )
    assert words == []
    assert seen["wav"] == str(wav)
```

Append to `test/test_sound.py`:

```python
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
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_asr.py test/test_sound.py -q`
Expected: FAIL (`TypeError: transcribe_words_from_wav ...` / `unexpected keyword 'wav_path'`).

- [ ] **Step 3: Implement**

- `svaf_asr.py`:
  - Extract the existing local transcription body into `transcribe_words_local(..., wav_path: str | Path | None = None)`. When `wav_path` is given, read it with `wave.open` (16 kHz mono int16 → `np.frombuffer(...).astype(np.float32) / 32768.0`) and slice by chunk frames (`start = round(chunk.start_ms * 16)`, `end = start + round((chunk.length_ms or ...) * 16)`, pad zeros if the wav ends early) instead of calling `decode_wav`; otherwise behave exactly as today (decode per chunk). Keep the same `WhisperModel(size, device="cpu", compute_type="int8")` cache per call, `model.transcribe(audio, word_timestamps=True, vad_filter=True, beam_size=1)`, offset/clamp/dedupe logic.
  - Add `transcribe_words_from_wav(wav_path, *, model_size=None, duration_ms=None, chunk_ms=DEFAULT_ASR_CHUNK_MS, overlap_ms=DEFAULT_ASR_OVERLAP_MS) -> list[dict]` that delegates to `transcribe_words_local` with `wav_path=wav_path` and `duration_ms or probe_duration_ms(wav_path)`. Raise `ExtractorUnavailable("faster-whisper is not installed")` / `"faster-whisper failed: ..."` as today.
  - In `transcribe_words`: add `wav_path=None`; in local mode pass it down. When `mode in ("api","auto")` and config exists, the API path stays first (ignores `wav_path`).
- `svaf_sound.py`:
  - New kwargs `wav_path=None`, `silences=None`, `batch_size=32`. Use `wav_path` when given, else `_decode_32k(path)` (delete only the temp file we created).
  - Precompute window starts `range(0, max(1, len(audio)), hop)`; skip a window when `any(s["t_start_ms"] <= t_start and t_end <= s["t_end_ms"] for s in silences or [])`.
  - Process windows in slices of `batch_size`: build `chunks = [padded chunk for window]`, `chunks = np.stack(chunks)`, `clipwise, _ = model.inference(chunks)`, then per row do the existing top-k / threshold / candidate append (same `labels[int(index)]`, same `t_start`/`t_end` computation).
  - Keep the sort/merge block unchanged and the returned list shape identical.

- [ ] **Step 4: Run tests and verify they pass**

Run: `python -m pytest test/test_asr.py test/test_sound.py test/test_extract.py -q`
Expected: PASS (the real-panns test runs if the cached checkpoint exists; otherwise only marked skips).

- [ ] **Step 5: Commit**

```bash
git add python/svaf_asr.py python/svaf_sound.py test/test_asr.py test/test_sound.py
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(asr,sound): transcribe predecoded wav and batch PANNs windows"
```

---

### Task 3: In-memory OCR batch (`ocr_shots`)

**Files:**
- Modify: `python/svaf_extract.py`
- Test: `test/test_ocr_batch.py`

**Interfaces:**
- Consumes: `svaf_scan.iter_raw_frames`, `svaf_scan.probe_fps`, `svaf_pipeline._get_ocr_engine`, `svaf_pipeline._ocr_frame`.
- Produces (in `svaf_extract.py`):
  - `shot_sample_times(shot: Shot, frames: int) -> list[int]` — existing midpoint formula `shot.start_ms + round(width * (i + 1) / (frames + 1))`.
  - `@dataclass class OcrTaskResult: observations: list[dict]; error: str | None = None`
  - `ocr_shots(path: str | Path, tasks: list[tuple[Shot, int | Sequence[int]]], *, engine=None, fps: float | None = None, long_edge: int = 1280, workers: int = 1) -> list[OcrTaskResult]`
    - Task item second element: an `int` → `frames` count via `shot_sample_times(shot, n)`; a sequence → explicit timestamps (each clamped to `[shot.start_ms, shot.end_ms - 1]`).
    - `ocr_shot()` (old file-based per-shot helper) stays working and uses `shot_sample_times`; `svaf_ocr_densify.py` continues to call `ocr_shot`.

- [ ] **Step 1: Write the failing tests** in `test/test_ocr_batch.py`

```python
from types import SimpleNamespace

import numpy as np
import pytest

from svaf_extract import (
    ExtractorUnavailable,
    OcrTaskResult,
    Shot,
    ocr_shots,
    shot_sample_times,
)


def test_shot_sample_times_matches_midpoint_formula():
    assert shot_sample_times(Shot(0, 3000), 1) == [1500]
    assert shot_sample_times(Shot(0, 3000), 2) == [1000, 2000]


class _FakeEngine:
    def __init__(self, fail_on_call=None):
        self.calls = 0
        self.shapes = []
        self.fail_on_call = fail_on_call

    def __call__(self, image):
        self.calls += 1
        if self.fail_on_call == self.calls:
            raise RuntimeError("boom")
        assert isinstance(image, np.ndarray)
        self.shapes.append(image.shape)
        return SimpleNamespace(
            txts=("SCENE ONE",), scores=(0.99,), boxes=None
        )


def test_ocr_shots_runs_each_task_in_memory(sample_video):
    engine = ("rapidocr", _FakeEngine())
    results = ocr_shots(
        sample_video,
        [(Shot(0, 3000), 1), (Shot(3000, 6000), 2)],
        engine=engine,
    )
    assert [type(r) for r in results] == [OcrTaskResult, OcrTaskResult]
    assert all(r.error is None for r in results)
    assert [[o["t_ms"] for o in r.observations] for r in results] == [
        [1500], [4000, 5000]
    ]
    assert all(
        o["text"] == "SCENE ONE" and o["engine"] == "rapidocr"
        for r in results for o in r.observations
    )


def test_ocr_shots_accepts_explicit_timestamps_and_scales_even(sample_video):
    engine = ("rapidocr", _FakeEngine())
    results = ocr_shots(
        sample_video, [(Shot(0, 3000), [500, 2500])],
        engine=engine, long_edge=300,
    )
    assert [o["t_ms"] for o in results[0].observations] == [500, 2500]
    h, w, _ = engine[1].shapes[0]
    assert (w, h) == (300, 168)  # 640x360 scaled to long edge 300, even dims


def test_ocr_shots_records_per_task_error(sample_video):
    engine = ("rapidocr", _FakeEngine(fail_on_call=2))
    results = ocr_shots(
        sample_video,
        [(Shot(0, 3000), 1), (Shot(3000, 6000), 1)],
        engine=engine, workers=1,
    )
    assert results[0].error is None and results[0].observations
    assert results[1].error is not None and "boom" in results[1].error
    assert results[1].observations == []


def test_ocr_shots_requires_engine(monkeypatch, sample_video):
    import svaf_extract

    monkeypatch.setattr(svaf_extract, "_get_ocr_engine", lambda: None)
    with pytest.raises(ExtractorUnavailable, match="no OCR engine"):
        ocr_shots(sample_video, [(Shot(0, 3000), 1)])
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_ocr_batch.py -q`
Expected: collection error (`cannot import name 'OcrTaskResult'`).

- [ ] **Step 3: Implement in `python/svaf_extract.py`**

- `shot_sample_times(shot, frames)`; rewrite `ocr_shot` to iterate `shot_sample_times(shot, frames)` (behavior unchanged).
- Import at module top: `from svaf_pipeline import _get_ocr_engine` (bound as module attribute `_get_ocr_engine` so tests can patch `svaf_extract._get_ocr_engine`), and `from svaf_scan import Shot, iter_raw_frames, probe_fps` (local import inside `ocr_shots` is fine; expose `_get_ocr_engine` as module-level name).
- `ocr_shots`: resolve `engine = engine or _get_ocr_engine()`; if `None` raise `ExtractorUnavailable("no OCR engine (rapidocr/pytesseract)")`.
  - Build `tasks_times: list[list[int]]` using `shot_sample_times` or clamped explicit list (drop timestamps outside `[shot.start_ms, shot.end_ms)`); flatten to unique timestamps in source order, mapping `t_ms -> (task_index)`; tasks with no timestamps → `OcrTaskResult([], None)`.
  - If engine name != `"rapidocr"`: fall back to `ocr_shot(path, shot, frames=n, engine=engine)` per task (only when second element is int; explicit timestamps use the first timestamp formula not available → raise `ExtractorUnavailable("in-memory OCR needs rapidocr")`), wrapping exceptions into `OcrTaskResult([], str(exc))`; return.
  - Otherwise call `iter_raw_frames(path, all_times, long_edge=long_edge, fps=fps or probe_fps(path))`; for each `(t_ms, image)` call in `svaf_pipeline._ocr_frame`:
    - `workers <= 1`: sequential loop `try: obs = _ocr_frame(image, t_ms, engine, raise_on_error=True)` → append dicts `{"t_ms": o.t_ms, "text": o.text, "confidence": o.confidence, "engine": o.engine, "bbox": o.bbox}` to task results; `except Exception as exc: task error = str(exc)` (first error message kept; do not OCR remaining frames of that task).
    - `workers > 1`: `ThreadPoolExecutor(max_workers=workers)`; submit each `_ocr_frame(image, t_ms, engine, raise_on_error=True)`; results keyed by t_ms; exceptions recorded as the owning task's error. Keep it simple and correct; thread safety of RapidOCR is assumed.
  - If `iter_raw_frames` raises `ExtractorUnavailable`, propagate it (ingest marks the whole remaining OCR as failed).

- [ ] **Step 4: Run tests and verify they pass**

Run: `python -m pytest test/test_ocr_batch.py test/test_extract.py test/test_ocr.py test/test_ocr_densify.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add python/svaf_extract.py test/test_ocr_batch.py
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(ocr): batch in-memory OCR over raw frames"
```

---

### Task 4: Depth-aware `ingest_v2` (default `read`, fast `deep`)

**Files:**
- Modify: `python/svaf_ingest.py`, `test/test_ingest_v2.py`, `test/test_cli_ingest_v2.py`, `test/test_benchmark_real.py`
- Test: `test/test_read_depth.py` (new) + updated existing tests

**Interfaces:**
- Consumes: Task 1 (`scan_shots`, `decode_audio`, `build_activity_events`, `probe_fps`), Task 2 (`transcribe_words(..., wav_path=...)`, `detect_sound_events(..., wav_path=, silences=)`), Task 3 (`ocr_shots`, `OcrTaskResult`), existing `diarize_speakers`, `extract_subtitles`.
- Produces:
  - `ingest_v2(input_str, output_dir=None, *, profile="fast", depth="read", skip_vision=False, vision=False, vision_max_frames=20, asr_model=None, asr_mode=None, asr_overlap_ms=None, vision_api_key=None, vision_replay=None, sound=False) -> dict`
  - `depth` validated against `("read", "deep")` (ValueError otherwise).
  - Module-level names in `svaf_ingest` used by tests/monkeypatch: `scan_shots`, `decode_audio`, `build_activity_events`, `probe_fps`, `transcribe_words`, `ocr_shots`, `diarize_speakers`, `extract_subtitles` (all imported at module top or bound as attributes); `detect_sound_events` stays imported lazily from `svaf_sound` inside the branch.
  - Result adds `"depth": depth` and `"timings_ms": {"shots", "audio", "asr", "diarization", "subtitles", "ocr", "sound", "total"}` (ints, 0 when a layer did not run). All existing result keys remain.
  - Run config gains `"depth": depth` and `"perceived_windows": []`; `"sound"` records the effective bool (`bool(sound and depth == "deep")`).

- [ ] **Step 1: Write the failing tests** in `test/test_read_depth.py`

```python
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
    real_run, real_popen = subprocess.run, subprocess.Popen

    def counting_run(cmd, *a, **k):
        calls.append(str(cmd[0]))
        return real_run(cmd, *a, **k)

    def counting_popen(cmd, *a, **k):
        calls.append(str(cmd[0]))
        return real_popen(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", counting_run)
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
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_read_depth.py -q`
Expected: FAIL (`unexpected keyword argument 'depth'`).

- [ ] **Step 3: Implement `depth` in `python/svaf_ingest.py`**

- Imports at module top: `from svaf_scan import build_activity_events, decode_audio, probe_fps, scan_shots`; add `ocr_shots` and `OcrTaskResult` to the `svaf_extract` import list.
- `ingest_v2` signature adds `depth: str = "read"`; after `profile` validation: `if depth not in ("read", "deep"): raise ValueError(f"unknown depth: {depth}")`.
- Effective flags: `deep = depth == "deep"`; `effective_sound = bool(sound and deep)`; warnings when `sound` and not deep ("sound=True ignored in read depth; use depth='deep'"), when `vision and not skip_vision` and not deep ("vision=True ignored in read depth; use depth='deep'"). `vision_replay` still applied in both depths.
- Run config: add `"depth": depth`, `"sound": effective_sound`, `"perceived_windows": []`; keep `"profile"`, `"ocr_frames": _OCR_FRAMES[profile]`, etc.
- Create a temp workdir `tempfile.mkdtemp(prefix="svaf_scan_")` (cleanup in `finally` alongside existing cleanup).
- Parallel phase (`concurrent.futures.ThreadPoolExecutor(max_workers=3)`), timing each task with `time.perf_counter()`:
  1. **shots worker** = `scan_shots(src_path, duration, warnings=warnings)` then `fps = probe_fps(src_path)`; returns `(shots, fps)`.
  2. **audio worker** = if `not has_audio`: returns `{"bundle": None, "words": [], "turns": [], "speaker_status": "skipped", "speaker_reason": "no audio stream", ...}` and no ffmpeg call. Else `bundle = decode_audio(src_path, workdir=workdir, need_16k=True, need_32k=effective_sound, detect_silence=True, warnings=warnings)`; `words = transcribe_words(src_path, model_size=asr_model, duration_ms=duration, chunk_ms=chunk_ms, overlap_ms=overlap_ms, mode=asr_mode, wav_path=bundle.wav16)` (wrap ASR failures → `asr_status="skipped"`, warning, same as today); if `deep and profile == "max"` run `diarize_speakers(src_path, duration_ms=duration)` (wrap `ExtractorUnavailable` → skipped with reason, as today); else speaker skipped with reason `"diarization is enabled only in the max profile"` (deep) or `"not run: on-demand layer (diarization)"` (read). If `decode_audio` raises `ExtractorUnavailable` → audio error recorded and ASR skipped with warning; if `has_audio` is False, audio coverage is `skipped` (reason "no audio stream") exactly as today.
  3. **subtitles worker** = `extract_subtitles(src_path, duration_ms=duration, warnings=warnings, preferred_language=os.environ.get("SVAF_SUBTITLE_LANG"))` in try/except (append warning, `cues = []` on failure as today).
- Main thread writes in this order (single SQLite connection), waiting on futures lazily so OCR overlaps ASR:
  - `shots` → `_write_intervals` (wait on the shots future first).
  - **Text/subtitles** (wait on the subtitles future next; run OCR here while the audio/ASR future may still be running):
    - For each shot compute `shot_cues` (overlap with shot) as today; store in `cues_by_shot`.
    - Read depth: for every shot write `_write_subtitle_observations`; then split coverage with `_covered_ranges` / `_uncovered_ranges`: for each covered `(a, b)` call `store.add_coverage_segment(run_id=run, layer="text", t_start_ms=a, t_end_ms=b, status="partial", sampled_ms=b - a, observations_n=<number of shot_cues intersecting (a,b)>, extractor="subtitles", reason="subtitle text; OCR not run (on-demand)")`; for each uncovered `(a, b)` add `status="skipped", reason="not run: on-demand layer (ocr)"`. No OCR path is reachable in read depth.
    - Deep depth: keep the existing algorithm, replacing the per-shot `ocr_shot` loop with the batch: `remaining = [(shot, interval_id) for ... covered < 0.9 * span]`; build `tasks = [(shot, _OCR_FRAMES[profile]) for shot, _ in remaining]`; if tasks: call `results = ocr_shots(src_path, tasks, fps=fps)` inside try/except `ExtractorUnavailable` (on whole-call failure, mark every remaining shot with `_write_text_failure_coverage` and warning); otherwise for each `(shot, interval_id), res` zip: if `res.error` → warning + `_write_text_failure_coverage(... reason=res.error)`; else `ocr_count = _write_ocr_observations(store, run, interval_id, shot, shot_cues, res.observations)` + `_write_text_coverage(store, run, shot, cues=shot_cues, count=shot_subtitles + ocr_count, ocr_attempted=True, ocr_sampled_ms=min(shot.end_ms - shot.start_ms, _OCR_FRAMES[profile] * _FRAME_MS))`. Fully covered shots: unchanged subtitle observations + `_write_text_coverage(..., ocr_attempted=False, ocr_sampled_ms=0)`.
    - Note: subtitle observations are written once per shot in both depths (read: all shots; deep: unchanged).
  - **Speech** (now wait on the audio future): write words via existing word-observation block (same payload/confidence/extractor/evidence; speaker via `_overlap_speaker(turns, ...)`) and per-shot `speech` coverage (complete/empty or skipped, same as today). Write speaker turn observations + speaker coverage: deep as today; read → one whole-duration `skipped` segment, reason `not run: on-demand layer (diarization)`, extractor None, observations_n 0.
  - **Audio activity** (only when `has_audio` and bundle decoded): build `events = build_activity_events(bundle.silences, duration)`; write audio observations same fields as today (confidence 0.8 / heuristic / extractor `"ffmpeg-silencedetect"` / evidence `modality="audio"`). Sound events: only if `effective_sound`: `from svaf_sound import detect_sound_events; found = detect_sound_events(src_path, duration, threshold=0.2, top_k=5, wav_path=bundle.wav32, silences=bundle.silences)` (try/except → warning, sound_events=0); write observations exactly as today's block (lines 654-677). Audio coverage: `complete` if events else `empty`; observations_n = len(events)+sound_events; extractor `"ffmpeg-silencedetect+panns"` if sound_events else `"ffmpeg-silencedetect"`; reason in read = `"sound events not run (on-demand)"`, in deep = None. If audio decode failed → audio coverage `error` reason str(exc) (same as old audio failure branch). If `not has_audio` → audio skipped (existing else branch).
  - **Metadata/graph/objects/visual**: same as today. In read, `vision=True` was warned/ignored (visual coverage falls into the existing "skipped" else branch); `vision_replay` behaves as today.
- Timings: fill `timings_ms` dict from measured phases + `total`.
- Result: add `"depth": depth`, `"timings_ms": timings_ms` to the existing dict.
- Update existing tests to the new contract:
  - `test/test_ingest_v2.py`: add `depth="deep"` to every call that asserts OCR/audio-events/diarization/vision output; replace `monkeypatch.setattr(svaf_ingest, "ocr_shot", f)` with `monkeypatch.setattr(svaf_ingest, "ocr_shots", lambda _path, tasks, **_k: [OcrTaskResult(_ocr(None, shot, frames)) for shot, frames in tasks])` (for the fake-empty case return `[OcrTaskResult([]) for ...]`; for flaky/crash tests return per-task `OcrTaskResult` with `error="..."`/raise as the test needs); replace `detect_audio_events` monkeypatches with `monkeypatch.setattr(svaf_ingest, "decode_audio", lambda *_a, **_k: AudioBundle("", "", [{"kind": "silence", "t_start_ms": 3000, "t_end_ms": 6000}], 0))` (and the crossing-cut test's `[1000, 4000]`; the detector-failure test's `decode_audio` raises `ExtractorUnavailable("silencedetect crashed")`). `test_no_audio_stream_is_skipped_not_fabricated` and `test_subtitles_take_priority_over_ocr` can stay in read depth (drop the now-unused `ocr_shot` patches). `test_vision_*` tests pass `depth="deep"` except the one asserting no vision in read if desired.
  - `test/test_cli_ingest_v2.py`: pass `--deep` to the ingest-v2 invocations and patch `svaf_ingest.ocr_shots` with the `OcrTaskResult` fake.
  - `test/test_benchmark_real.py`: pass `depth="deep"` (keeps the eager benchmark intent).
  - `test/test_agent_vision.py`: unchanged (vision replay is applied in read depth too).

- [ ] **Step 4: Run tests and verify they pass**

Run: `python -m pytest test/test_read_depth.py test/test_ingest_v2.py test/test_cli_ingest_v2.py test/test_agent_vision.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add python/svaf_ingest.py test/test_read_depth.py test/test_ingest_v2.py test/test_cli_ingest_v2.py test/test_benchmark_real.py
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(ingest): default read skeleton with parallel scan, deep eager path"
```

---

### Task 5: `svaf_look` one-call frame extraction

**Files:**
- Modify: `python/svaf_look.py`
- Test: `test/test_look.py`

**Interfaces:**
- Consumes: `svaf_scan.iter_raw_frames`, `svaf_scan.probe_fps`, `online_reader.get_video_info`.
- Produces: same `look_frames(store, at, *, window_ms=3000, frames=4, max_width=1280, output_dir=None, question=None) -> dict` shape (`frames: [{"t_ms", "path"}]`).

- [ ] **Step 1: Add failing tests to `test/test_look.py`**

```python
def test_look_spawns_one_decoder(tmp_path, sample_video, monkeypatch):
    import svaf_look
    import svaf_scan

    store = _video_store(tmp_path, sample_video)
    calls = []
    real_popen = svaf_scan.subprocess.Popen

    def counting_popen(*args, **kwargs):
        calls.append(args[0] if args else kwargs.get("args"))
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(svaf_scan.subprocess, "Popen", counting_popen)
    monkeypatch.setattr(
        svaf_look.subprocess, "run",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("per-frame spawn")),
    )
    try:
        result = look_frames(
            store, "00:03", window_ms=1000, frames=3,
            output_dir=tmp_path / "look3",
        )
    finally:
        store.close()

    assert len(result["frames"]) == 3
    assert all(Path(f["path"]).is_file() for f in result["frames"])
    assert len(calls) == 1


def test_look_clamps_timestamp_at_video_end(tmp_path, sample_video):
    store = _video_store(tmp_path, sample_video)
    try:
        result = look_frames(
            store, "00:09", window_ms=0, frames=1,
            output_dir=tmp_path / "look_end",
        )
    finally:
        store.close()
    assert len(result["frames"]) == 1
    assert 0 <= result["frames"][0]["t_ms"] < 9000
    assert Path(result["frames"][0]["path"]).is_file()
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_look.py -q`
Expected: FAIL (`AssertionError: per-frame spawn` / `len(calls) == 3`).

- [ ] **Step 3: Implement in `python/svaf_look.py`**

- Probe `info = get_video_info(str(src))` for `width`/`height`; `fps = probe_fps(str(src))`.
- If `width` and `height` and `fps > 0`: map frames from `iter_raw_frames(str(src), timestamps, long_edge=max_width, fps=fps, width=width, height=height)` (one ffmpeg); encode each with `cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()` and write to `output_dir / f"look_{index:02d}_{t_ms}ms.jpg"` (index by the frame's position in `timestamps`). If a timestamp is missing from the iterator, fall back to the old single-frame ffmpeg command for that timestamp only.
- Keep the old per-frame command as `_extract_single_frame(src, t_ms, path, max_width)` used only in the fallback path (unknown fps/size, or missing frame). Return shape/timeout/error messages unchanged.

- [ ] **Step 4: Run tests and verify they pass**

Run: `python -m pytest test/test_look.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add python/svaf_look.py test/test_look.py
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "perf(look): extract requested frames in one ffmpeg decode"
```

---

### Task 6: Store helpers (coverage-span replace, run config, zoom cache)

**Files:**
- Modify: `python/svaf_store.py`
- Test: `test/test_store_helpers.py`

**Interfaces:**
- Produces on `SVAFStore`:
  - `coverage_spans(self, layer: str, start_ms: int | None = None, end_ms: int | None = None, run_id: int | None = None) -> list[dict]` — public thin wrapper around `_coverage_spans`.
  - `get_run_config(self, run_id: int | None = None) -> dict` — parsed `config_json` of the resolved run (`{}` when no run).
  - `update_run_config(self, run_id: int, config: dict) -> None` — replaces `config_json` (raises `StoreError` for unknown run).
  - `replace_coverage_spans(self, *, run_id: int, layer: str, t_start_ms: int, t_end_ms: int, segments: list[dict], only_statuses: tuple[str, ...] = ("skipped",)) -> None` — in one transaction: for every coverage row of `(media, run, layer)` overlapping `[t_start_ms, t_end_ms)` whose `status` is in `only_statuses`, delete it and re-insert its left remainder `[row.start, t_start_ms)` and right remainder `[t_end_ms, row.end)` when non-empty (same status/reason/extractor/observations_n, `sampled_ms = min(old_sampled, new_len)`); rows with other statuses are untouched; then insert `segments` (each must be inside `[t_start_ms, t_end_ms)` and pass `_validate_coverage`; defaults: `layer=layer`, `sampled_ms=0`, `observations_n=0`).
  - `clear_zoom_cache(self) -> None` — `DELETE FROM zoom_cache WHERE media_id = ?`.

- [ ] **Step 1: Write the failing tests** in `test/test_store_helpers.py`

```python
import pytest

from svaf_store import SVAFStore, StoreError


def _store(tmp_path):
    store = SVAFStore.create(tmp_path / "h.svaf", source_path="x.mp4", duration_ms=9000)
    run = store.create_run(profile="test", config={"depth": "read"})
    return store, run


def test_run_config_round_trip(tmp_path):
    store, run = _store(tmp_path)
    try:
        assert store.get_run_config() == {"depth": "read"}
        store.update_run_config(run, {"depth": "read", "perceived_windows": [
            {"start_ms": 0, "end_ms": 3000, "layers": ["sound"]}
        ]})
        assert store.get_run_config(run)["perceived_windows"][0]["end_ms"] == 3000
        with pytest.raises(StoreError):
            store.update_run_config(9999, {})
    finally:
        store.close()


def test_replace_coverage_splits_skipped_span(tmp_path):
    store, run = _store(tmp_path)
    try:
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=0, t_end_ms=9000,
            status="skipped", reason="not run: on-demand layer (ocr)",
        )
        store.replace_coverage_spans(
            run_id=run, layer="text", t_start_ms=2000, t_end_ms=4000,
            segments=[{
                "t_start_ms": 2000, "t_end_ms": 4000, "status": "partial",
                "sampled_ms": 66, "observations_n": 1, "extractor": "ocr",
                "reason": "sampled OCR",
            }],
        )
        spans = [(s["t_start_ms"], s["t_end_ms"], s["status"])
                 for s in store.coverage_spans("text")]
        assert spans == [
            (0, 2000, "skipped"),
            (2000, 4000, "partial"),
            (4000, 9000, "skipped"),
        ]
        summary = store.coverage_summary()["text"]
        assert summary["total_ms"] == 9000
        assert summary["skipped_ms"] == 7000
        assert summary["partial_sampled_ms"] == 66
    finally:
        store.close()


def test_replace_coverage_leaves_non_skipped_rows_untouched(tmp_path):
    store, run = _store(tmp_path)
    try:
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=0, t_end_ms=3000,
            status="partial", sampled_ms=3000, reason="subtitle text",
        )
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=3000, t_end_ms=9000,
            status="skipped", reason="not run: on-demand layer (ocr)",
        )
        store.replace_coverage_spans(
            run_id=run, layer="text", t_start_ms=2000, t_end_ms=5000,
            segments=[{
                "t_start_ms": 3000, "t_end_ms": 5000, "status": "partial",
                "sampled_ms": 66, "observations_n": 1, "extractor": "ocr",
            }],
        )
        rows = [(s["t_start_ms"], s["t_end_ms"], s["status"])
                for s in store._conn.execute(
                    "SELECT t_start_ms, t_end_ms, status FROM coverage_segments"
                    " WHERE layer='text' ORDER BY t_start_ms"
                ).fetchall()]
        assert (0, 3000, "partial") in rows
        assert (5000, 9000, "skipped") in rows
        assert store.coverage_summary()["text"]["total_ms"] == 9000
    finally:
        store.close()


def test_replace_coverage_validates_segments(tmp_path):
    store, run = _store(tmp_path)
    try:
        with pytest.raises(StoreError):
            store.replace_coverage_spans(
                run_id=run, layer="nope", t_start_ms=0, t_end_ms=1000,
                segments=[],
            )
        with pytest.raises(StoreError):
            store.replace_coverage_spans(
                run_id=run, layer="text", t_start_ms=0, t_end_ms=1000,
                segments=[{"t_start_ms": 0, "t_end_ms": 2000, "status": "partial"}],
            )
    finally:
        store.close()


def test_clear_zoom_cache(tmp_path):
    store, run = _store(tmp_path)
    try:
        with store._lock, store._conn:
            store._conn.execute(
                "INSERT INTO zoom_cache (cache_key, media_id, t_ms, mode,"
                " result_json, created_at) VALUES ('k', ?, 0, 'zoom', '{}', 'now')",
                (store.media_id,),
            )
        store.clear_zoom_cache()
        assert store._conn.execute("SELECT COUNT(*) AS n FROM zoom_cache").fetchone()["n"] == 0
    finally:
        store.close()
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_store_helpers.py -q`
Expected: FAIL (`AttributeError` / `no such table` if zoom_cache columns differ — check the schema in `svaf_store.py` lines ~274 first and adjust the INSERT column list to the real schema).

- [ ] **Step 3: Implement the five methods in `python/svaf_store.py`** following the Interfaces block; reuse `_validate_coverage`, wrap all writes in `with self._lock, self._conn:`.

- [ ] **Step 4: Run tests and verify they pass**

Run: `python -m pytest test/test_store_helpers.py test/test_store.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add python/svaf_store.py test/test_store_helpers.py
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(store): coverage span replacement, run config and zoom cache helpers"
```

---

### Task 7: Window perception (`svaf_perceive.py`), CLI `perceive`, MCP `svaf_perceive_window`

**Files:**
- Create: `python/svaf_perceive.py`
- Modify: `python/svaf_cli.py`, `python/svaf_mcp_server.py`, `test/test_mcp_server.py`
- Test: `test/test_perceive.py`, `test/test_perceive_mcp_cli.py` (or fold CLI/MCP into `test_perceive.py`)

**Interfaces:**
- Consumes: Task 1/2/3 (`decode_audio`, `ocr_shots`, `OcrTaskResult`, `detect_sound_events` with `wav_path`/`silences`), Task 6 (`coverage_spans`, `get_run_config`, `update_run_config`, `replace_coverage_spans`, `clear_zoom_cache`), `svaf_ingest._write_ocr_observations`, `svaf_ingest._FRAME_MS`, `svaf_answer.format_timestamp`/`parse_timestamp`.
- Produces:
  - `PERCEIVE_MAX_WINDOW_MS = 60_000`
  - `perceive_window(store, at: str | int, *, window_ms: int = 5000, layers: list[str] | None = None, frames: int = 2, run_id: int | None = None) -> dict`
    - `layers` default `["text", "sound"]`; allowed values `{"text", "sound"}`; `0 <= window_ms <= 30_000`; `1 <= frames <= 5` → `ValueError` otherwise.
    - Window `[max(0, at_ms - window_ms), min(duration, at_ms + window_ms)]`; `at_ms` clamped to `[0, duration]`; empty duration or `end <= start` → `ValueError`.
    - Result keys: `status="success"`, `at`, `at_ms`, `window={"start_ms", "end_ms"}`, `layers`, `ran={"text": bool, "sound": bool}`, `cached: bool` (`not ran["text"] and not ran["sound"]`), `observations` (observations with `modality in ("text","audio")` overlapping `[start, end)`, paginated via `store.observations(limit=1000, offset=...)`), `coverage={"text": {...}, "audio": {...}}` (from `store.coverage_in_range(start, end, layer=...)[layer]`), `perceived_windows`, `warnings: list[str]`.
  - CLI: subcommand `perceive <index> <at> [--window-ms 5000] [--layers text,sound] [--frames 2] [--run-id]` → `cmd_perceive(args)` opens `SVAFStore.open(args.index)`, emits the result dict as JSON (`_emit(result, args.pretty)`).
  - MCP: `svaf_perceive_window(svaf_path: str, at: str, window_ms: int = 5000 (Field ge=0, le=30_000), layers: Optional[str] = None, frames: int = 2 (ge=1, le=5)) -> str` returning `json.dumps(result)`; annotations read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False.

- [ ] **Step 1: Write the failing tests** in `test/test_perceive.py`

```python
import shutil
import wave

import pytest

import svaf_ingest
import svaf_perceive
import svaf_sound
from gen_synthetic import generate
from svaf_extract import OcrTaskResult
from svaf_perceive import perceive_window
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
```

Also update `test/test_mcp_server.py` in Step 3: add `"svaf_perceive_window"` to the expected names set and add:

```python
    assert set(by_name["svaf_perceive_window"].input_schema["properties"]) == {
        "svaf_path", "at", "window_ms", "layers", "frames",
    }
    assert set(by_name["svaf_ingest"].input_schema["properties"]) == {
        "input", "output_dir", "profile", "sound", "asr_mode",
        "vision_replay", "depth",
    }
```

(also add `"depth"` to `svaf_ingest_async` props once Task 8 adds it — do the `svaf_ingest`/`svaf_perceive_window` assertions here, the async one in Task 8).

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_perceive.py -q`
Expected: collection error (`No module named 'svaf_perceive'`).

- [ ] **Step 3: Implement `python/svaf_perceive.py`**

```python
"""On-demand perception for a time window: fill skipped text/sound layers."""
from __future__ import annotations

import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from online_reader import get_ffmpeg_input
from svaf_answer import format_timestamp, parse_timestamp
from svaf_extract import OcrTaskResult, Shot  # Shot re-exported from svaf_scan
from svaf_ingest import _FRAME_MS, _write_ocr_observations
from svaf_scan import AudioBundle, decode_audio, iter_raw_frames  # noqa: F401
from svaf_scan import probe_fps
from svaf_extract import ocr_shots  # module attribute: monkeypatch point

PERCEIVE_MAX_WINDOW_MS = 60_000
_ALLOWED_LAYERS = ("text", "sound")
```

(Top-level imports above are the monkeypatch points used by tests: `svaf_perceive.ocr_shots`, `svaf_perceive.decode_audio`, `svaf_perceive.probe_fps`; import `detect_sound_events` lazily inside the sound branch as `from svaf_sound import detect_sound_events`.)

Algorithm:
1. Validate `window_ms` (`0 <= window_ms <= PERCEIVE_MAX_WINDOW_MS // 2`), `frames` (1..5), `layers` (default list, all in `_ALLOWED_LAYERS`); dedupe preserving order.
2. `at_ms = parse_timestamp(at)`; `duration = int(store.media.get("duration_ms") or 0)`; if `duration <= 0`: `ValueError("index has no duration")`; `at_ms = max(0, min(at_ms, duration))`; `start = max(0, at_ms - window_ms)`; `end = min(duration, at_ms + window_ms)`; if `end <= start`: `ValueError("empty perception window")`.
3. `run = store._resolve_run_id(run_id)`; `config = store.get_run_config(run)`; `perceived = list(config.get("perceived_windows") or [])`; `source = str(store.media.get("path") or "")`; `src, is_temp = get_ffmpeg_input(source)` (cleanup if temp under `svaf_` dir, same pattern as `svaf_look`).
4. Resolve `shots = [Shot(int(i["start_ms"]), int(i["end_ms"])) for i in store.intervals(run_id=run)]` with id map from `store.intervals` rows (`interval["id"]`). If no shots raise `ValueError("index has no shot intervals")`.
5. **Text** (if `"text" in layers`):
   - Work items: for each shot intersecting `[start, end)`: clip `a = max(start, shot.start_ms)`, `b = min(end, shot.end_ms)`; spans = `store.coverage_spans("text", a, b, run_id=run)`; gaps = `[(s["t_start_ms"], s["t_end_ms"]) for s in spans if s["status"] == "skipped"]`. For each gap: compute `gap_times`: `n = max(1, frames)`, midpoints `a_g + round((b_g - a_g) * (i + 0.5) / n)` for i in range(n), dedupe while inside; if the gap is shorter than `n` ms, one sample at midpoint. Append `(shot, interval_id, gap_a, gap_b, gap_times)`.
   - If items: `timestamps = sorted({t for item in items for t in item[4]})`; `fps = probe_fps(src)`; call `results = ocr_shots(src, [(shot, times) for shot, _iid, _a, _b, times in items], fps=fps)` in try/except `ExtractorUnavailable` → on failure, for each item add coverage segment `status="error", reason=f"OCR failed: {exc}", extractor="ocr"` via `replace_coverage_spans` (only skipped) and warning; `ran_text` stays True (attempted) — or if no items, `ran_text = False`.
   - For each `(shot, interval_id, gap_a, gap_b, times), res` (when call succeeded): if `res.error`: `store.replace_coverage_spans(run_id=run, layer="text", t_start_ms=gap_a, t_end_ms=gap_b, segments=[{"t_start_ms": gap_a, "t_end_ms": gap_b, "status": "error", "reason": f"OCR failed: {res.error}", "extractor": "ocr"}])`; continue. Else `count = _write_ocr_observations(store, run, interval_id, shot, [], res.observations)`; `sampled = min(gap_b - gap_a, len(times) * _FRAME_MS)`; segments = `[{"t_start_ms": gap_a, "t_end_ms": gap_b, "status": "partial", "sampled_ms": sampled, "observations_n": count, "extractor": "ocr", "reason": "sampled OCR" if count else "sampled OCR, no text"}]`; `store.replace_coverage_spans(run_id=run, layer="text", t_start_ms=gap_a, t_end_ms=gap_b, segments=segments)`; append `{"start_ms": gap_a, "end_ms": gap_b, "layers": ["text"], "at": now}` to `perceived`.
   - `ran_text = bool(items)`.
6. **Sound** (if `"sound" in layers`):
   - If `config.get("sound") is True` → `ran_sound = False`.
   - `covered = merge([(w["start_ms"], w["end_ms"]) for w in perceived if "sound" in (w.get("layers") or [])], clipped to [start, end])`; `uncovered = subtract([(start, end)], covered)`; if none → `ran_sound = False`, else for each `(a, b)` in uncovered: temp dir; `bundle = decode_audio(src, workdir=tmp, start_ms=a, length_ms=b - a, need_16k=False, need_32k=True, detect_silence=True)`; `found = detect_sound_events(src, b - a, threshold=0.2, top_k=5, wav_path=bundle.wav32, silences=bundle.silences)`; shift each event's `t_start_ms`/`t_end_ms` by `+a` and clamp to `[a, b]`; write `sound_event` observations (fields as in `svaf_ingest` current sound block: `confidence=max(0,min(score,1))`, `confidence_kind="model_score"`, `extractor="panns"`, `extractor_version="1"`, `model="Cnn14_mAP=0.431"`, evidence `modality="audio"`, payload `{"label","score","provider":"panns"}`); append `{"start_ms": a, "end_ms": b, "layers": ["sound"], "at": now}` to `perceived`; on exception: `warnings.append(f"sound perception failed: {exc}")` and do not record that span (so it can be retried). `ran_sound` is True only when at least one uncovered span completed inference successfully (a failed decode/inference leaves `ran_sound` False); continue other spans if multiple.
7. If `perceived` changed → `config["perceived_windows"] = perceived; store.update_run_config(run, config)`.
8. If `ran_text or ran_sound`: `store.clear_zoom_cache()`.
9. Collect observations in `[start, end)` (pagination loop like `svaf_query.zoom`, filter `modality in ("text", "audio")` and overlap). Return the dict described in Interfaces (with `coverage` from `store.coverage_in_range(start, end, layer="text")["text"]` / `layer="audio"`).
10. Helpers `_merge_spans(ranges)` and `_subtract_spans(base, covered)` are private pure functions; keep them small and unit-testable if useful.

- [ ] **Step 4: Add CLI and MCP wiring**

- `svaf_cli.py`: add `cmd_perceive(args)` (open store, call `perceive_window(store, args.at, window_ms=args.window_ms, layers=[s.strip() for s in args.layers.split(",") if s.strip()], frames=args.frames, run_id=args.run_id)`, `_emit(result, args.pretty)`), and subparser `perceive` with `index`, `at`, `--window-ms` (int, default 5000), `--layers` (default "text,sound"), `--frames` (int, default 2), `--run-id` (int, default None), `set_defaults(func=cmd_perceive)`. Add a usage line at the top docstring.
- `svaf_mcp_server.py`: add the `svaf_perceive_window` tool exactly as in Interfaces, with description: "Fill not-run OCR/sound layers for a window (≤60 s) around a timestamp. Call after svaf_read when not_run lists text or sound; returns observations and coverage. Repeat calls on an already covered window are cached no-ops." Use `with _open_store(svaf_path) as store: result = perceive_window(store, at, window_ms=window_ms, layers=layers.split(",") if layers else None, frames=frames)`; return `json.dumps(result, ensure_ascii=False)`.
- Add MCP tool test: call `svaf_perceive_window` on a read-depth fixture index with monkeypatched `svaf_perceive.ocr_shots`/`decode_audio` (or simply assert schema + that a short-circuited call returns `cached` true on a deep-covered store); keep it fast.

- [ ] **Step 5: Run tests and verify they pass**

Run: `python -m pytest test/test_perceive.py test/test_mcp_server.py test/test_store_helpers.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add python/svaf_perceive.py python/svaf_cli.py python/svaf_mcp_server.py test/test_perceive.py test/test_mcp_server.py
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(perceive): on-demand window OCR/sound with gap-only coverage updates"
```

---

### Task 8: Reader surface, entry points, bench script and docs

**Files:**
- Modify: `python/svaf_context.py`, `python/svaf_cli.py`, `python/svaf_mcp_server.py`, `test/test_context.py`, `test/test_mcp_server.py`, `test/test_cli_ingest_v2.py` (read CLI test)
- Create: `python/svaf_bench_fastread.py`, `test/test_bench_fastread.py`, `docs/FAST-READ.md`, `docs/FAST-READ-BENCHMARK.md`

**Interfaces:**
- Consumes: Task 4 (`depth`, run config `depth`/`sound`/`perceived_windows`), Task 6 (`get_run_config`), Task 7 (`svaf_perceive_window`, `perceive`).
- Produces:
  - `svaf_context.build_context`: adds a `not_run` hint line when layers were not run.
  - CLI `ingest-v2 --deep` sets `depth="deep"` (default `"read"`).
  - MCP `svaf_ingest(..., depth: Literal["read","deep"] = "read")`, `svaf_ingest_async(..., depth = "read")` forwarded; `svaf_ingest_agent_vision` passes `depth="deep"` to `ingest_v2` (no new exposed arg).
  - `svaf_mcp_server.mcp.instructions` updated with the read loop.
  - `svaf_bench_fastread.make_long_fixture(directory: Path, *, source: Path, target_ms: int = 720_000) -> Path`, `run_bench(source: Path, *, output_dir: Path, include_deep: bool = True) -> dict`, CLI `python python/svaf_bench_fastread.py [--source PATH] [--output-dir DIR] [--fixture-ms 720000] [--skip-deep]`.

- [ ] **Step 1: Write the failing tests**

Append to `test/test_context.py`:

```python
def test_context_lists_not_run_layers_with_tools(tmp_path, monkeypatch):
    import shutil
    import pytest
    import svaf_ingest
    from gen_synthetic import generate
    from svaf_store import SVAFStore

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    generate(tmp_path, duration_ms=9000)  # synthetic has audio
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out"
    )
    store = SVAFStore.open(result["svaf_path"])
    try:
        content = build_context(store)["content"]
    finally:
        store.close()
    assert "not_run:" in content
    assert "svaf_look" in content and "svaf_perceive_window" in content
    assert "text" in content and "sound" in content and "speaker" in content


def test_context_without_depth_config_has_no_not_run_line(tmp_path):
    store = _store(tmp_path)
    from svaf_graph import build_graph

    build_graph(store)
    content = build_context(store)["content"]
    assert "not_run:" not in content
    store.close()
```

Append to `test/test_mcp_server.py` (update the expected names set to include `svaf_perceive_window` in Task 7, and):

```python
def test_mcp_instructions_describe_read_loop_and_ingest_depth():
    text = svaf_mcp_server.mcp.instructions or ""
    assert "svaf_read" in text and "svaf_look" in text
    assert "svaf_perceive_window" in text
    assert "depth" in text

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            return {t.name: t for t in (await client.list_tools()).tools}

    tools = _run(scenario())
    assert "depth" in tools["svaf_ingest"].input_schema["properties"]
    assert "depth" in tools["svaf_ingest_async"].input_schema["properties"]
    assert "svaf_perceive_window" in tools
```

Add to `test/test_cli_ingest_v2.py`:

```python
@needs_ffmpeg
def test_cli_ingest_v2_defaults_to_read_depth(
    tmp_path, monkeypatch, capsys, sample_video
):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    code = svaf_cli.main([
        "ingest-v2", str(sample_video), "--output-dir", str(tmp_path),
        "--skip-vision",
    ])
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["depth"] == "read"
```

Create `test/test_bench_fastread.py`:

```python
import shutil

import pytest

from svaf_bench_fastread import make_long_fixture, run_bench

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_make_long_fixture_reaches_target_duration(tmp_path, sample_video):
    out = make_long_fixture(tmp_path, source=sample_video, target_ms=18_000)
    from online_reader import get_video_info

    duration = get_video_info(str(out))["duration_ms"]
    assert 17_000 <= duration <= 19_500
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `python -m pytest test/test_context.py test/test_mcp_server.py test/test_cli_ingest_v2.py test/test_bench_fastread.py -q`
Expected: FAIL (`not_run:` missing; `depth` missing from schema; `No module named 'svaf_bench_fastread'`).

- [ ] **Step 3: Implement the reader surface and entry points**

- `svaf_context.build_context`: read `config = store.get_run_config()`; `duration = store.media.get("duration_ms") or 0`; compute `not_run` list:
  - `text`: if any `skipped` span for `"text"` exists (`store.coverage_summary()["text"]["skipped_ms"] > 0` or `coverage_spans("text")` has skipped) → `"text(ocr)"`.
  - `sound`: read depth records audio as `complete` with reason `sound events not run (on-demand)` while PANNs did not run, so derive it from config: include `"audio(sound)"` when `config.get("depth") == "read"` and `config.get("sound") is not True` and `config.get("has_audio", True)` and the union of `perceived_windows` spans with layer `"sound"` does not cover `[0, duration)`.
  - `speaker`: if `store.coverage_summary()["speaker"]["skipped_ms"] == duration > 0` (or ratio is None with skipped_ms) → `"speaker"`.
  - Only emit the line when `not_run` is non-empty; append after the coverage line: `"not_run: " + ", ".join(not_run) + " — use svaf_look (source pixels) or svaf_perceive_window (OCR+sound for a span) to fill gaps"`.
- `svaf_cli.py`: parser `ingest-v2` add `--deep` (`action="store_true"`, help "run eager OCR/sound/diarization layers (default: fast read skeleton)") and `cmd_ingest_v2` passes `depth="deep" if args.deep else "read"`; add the read-default test expectations.
- `svaf_mcp_server.py`:
  - `mcp.instructions` → `"SVAF turns video into a cited v2 evidence index. Call `svaf_ingest` (default depth='read') to build a fast skeleton index, then `svaf_read` for a compact context block. When the context lists `not_run` layers, use `svaf_look` to view actual source frames (multimodal) and `svaf_perceive_window` to extract OCR and sound for a 10-30 s span; use `svaf_ingest(depth='deep')` only when a full precomputed index is needed. Use `svaf_query_video`, `svaf_answer`, `svaf_zoom_video`, `svaf_verify_video` and `svaf_coverage` for follow-ups."`
  - `svaf_ingest`: add `depth: Annotated[Literal["read","deep"], Field(description="read builds the fast skeleton (default); deep runs eager OCR/sound/diarization.")] = "read"`, pass `depth=depth`; mention default read + follow-up tools in the description.
  - `svaf_ingest_async`: add `depth` param default `"read"` and forward in the kwargs dict.
  - `svaf_ingest_agent_vision`: pass `depth="deep"` in the `ingest_v2` call (not exposed as an argument; keeps existing schema test passing).
  - `svaf_read` description: mention that `not_run` lines name tools for deeper looks.
- `svaf_bench_fastread.py`:
  - `make_long_fixture(directory, *, source, target_ms=720_000)`: `source = Path(source).resolve()`; probe its duration with `online_reader.get_video_info`; `repeats = max(1, math.ceil(target_ms / max(1, source_ms)))`; write `concat.txt` with `file '<posix path>'\n` lines; run `ffmpeg -y -hide_banner -loglevel error -f concat -safe 0 -i concat.txt -c copy <directory>/long_<repeats>x.mp4`; return path (raise RuntimeError on failure).
  - `run_bench(source, *, output_dir, include_deep=True) -> dict`: wrap `subprocess.run`/`subprocess.Popen` with a counter for argv[0] ending in `ffmpeg`/`ffprobe` (restore in `finally`) around each measurement; measure: (a) `ingest_v2(source, out/read, depth="read")`, (b) `ingest_v2(source, out/deep, depth="deep")`, (c) if include_deep: `ingest_v2(source, out/deep_sound, depth="deep", sound=True)`, (d) `look_frames` 4 frames on the read index around the midpoint, (e) `perceive_window` on the read index at 30 s (first) and repeat. Each entry: `{"wall_ms": int, "launches": int, "result": {...small summary: depth, shots, words, timings_ms, coverage ratios...}}`. Return the dict; CLI prints JSON (`ensure_ascii=False, indent=2`).
- Docs:
  - `docs/FAST-READ.md`: explain read vs deep, `svaf_read` not_run hints, `svaf_look`/`svaf_perceive_window` usage, the DeepSeek V4.1 Flash MCP loop with a concrete tool-call sequence (ingest read → read → look at timestamp → perceive 10–30 s → cited answer), coverage semantics, and how to run deep.
  - `docs/FAST-READ-BENCHMARK.md`: protocol + a "Recorded run" section with the actual numbers from Step 5, plus the accuracy tier protocol (speech only; + look; + perceive). Create `test/fixtures/fastread_qa.json` with `"independent": false` seeded from `test/fixtures/vietnamese_qa.json` (5 items) and the demo loop transcript; state plainly that fresh human-authored Q/A is required before claiming 80–90%.

- [ ] **Step 4: Run tests and verify they pass**

Run: `python -m pytest test/test_context.py test/test_mcp_server.py test/test_cli_ingest_v2.py test/test_mcp_stdio.py test/test_bench_fastread.py -q`
Expected: PASS.

- [ ] **Step 5: Run the benchmark and record numbers**

Run: `python python/svaf_bench_fastread.py --output-dir <tmp dir>` (this generates a ~12-minute fixture by looping `test/fixtures/svaf_test.mp4` and runs read, deep, deep+sound, look, perceive first/repeat with the real local models; expect several minutes). Paste the JSON timings/launch counts into `docs/FAST-READ-BENCHMARK.md` and compare against the targets (read ≤ 60 s, deep+sound ≤ 2 min, deep ≤ 90 s, perceive 10 s window ≤ 5 s). If a model download is blocked offline, record the blocked step explicitly in the doc instead of inventing numbers.

Then walk the reader loop once on the read-depth fixture index (CLI equivalents of the MCP tools: `svaf_cli.py ingest-v2 <fixture>` → build_context via `read` → `svaf_cli.py look <index> 00:04` → `svaf_cli.py perceive <index> 00:04 --window-ms 3000` → answer from the returned facts) and paste the tool sequence + returned facts into `docs/FAST-READ.md` as the DeepSeek V4.1 Flash read-loop example.

- [ ] **Step 6: Commit**

```bash
git add python/svaf_context.py python/svaf_cli.py python/svaf_mcp_server.py python/svaf_bench_fastread.py test/test_context.py test/test_mcp_server.py test/test_cli_ingest_v2.py test/test_bench_fastread.py test/fixtures/fastread_qa.json docs/FAST-READ.md docs/FAST-READ-BENCHMARK.md
git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(read): not_run hints, depth wiring, fast-read bench and docs"
```

---

## Final verification (after all tasks)

- [ ] Run the full suite with ffmpeg on PATH: `python -m pytest -q` → all tests pass (existing 192 + new ones; model/ffmpeg-marked skips allowed only when the dependency is absent).
- [ ] `python -m compileall -q python` → exit 0.
- [ ] `git log --oneline -10` shows one commit per task above; `git status --short` is clean.
