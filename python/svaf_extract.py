"""Phase 2 extractors for the v2 ingest pipeline.

The module is deliberately small and dependency-tolerant: missing optional
extractors raise ``ExtractorUnavailable`` so the orchestrator can record a
``skipped`` coverage layer instead of crashing.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


class ExtractorUnavailable(RuntimeError):
    """The optional extractor or its model is not installed/configured."""


@dataclass(frozen=True)
class Shot:
    start_ms: int
    end_ms: int


def detect_shots(path: str | Path, duration_ms: int, *, threshold: float = 27.0) -> list[Shot]:
    """Real shot detection via PySceneDetect, falling back to ffmpeg keyframes."""
    try:
        from scenedetect import SceneManager, open_video
        from scenedetect.detectors import ContentDetector

        video = open_video(str(path))
        manager = SceneManager()
        manager.add_detector(ContentDetector(threshold=threshold))
        manager.detect_scenes(video, show_progress=False)
        scenes = manager.get_scene_list()
        shots = [
            Shot(int(start.seconds * 1000), int(end.seconds * 1000))
            for start, end in scenes
        ]
    except Exception:
        shots = []

    if not shots:
        try:
            from svaf_pipeline import _detect_scenes_sync

            timestamps = sorted(set(_detect_scenes_sync(str(path), duration_ms)))
            shots = [
                Shot(t, timestamps[i + 1] if i + 1 < len(timestamps) else duration_ms)
                for i, t in enumerate(timestamps)
            ]
        except Exception:
            shots = []

    if not shots:
        shots = [Shot(0, duration_ms)]
    shots[0] = Shot(0, shots[0].end_ms)
    shots[-1] = Shot(shots[-1].start_ms, duration_ms)
    return [
        Shot(max(0, s.start_ms), min(duration_ms, s.end_ms))
        for s in shots
        if min(duration_ms, s.end_ms) > max(0, s.start_ms)
    ]


def detect_audio_events(path: str | Path, duration_ms: int) -> list[dict]:
    """Detect silence/activity with ffmpeg; no model or API is required."""
    ffmpeg = "ffmpeg"
    command = [
        ffmpeg, "-hide_banner", "-i", str(path),
        "-af", "silencedetect=noise=-35dB:d=0.4",
        "-f", "null", "-",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"audio event detection failed: {exc}") from exc
    stderr = result.stderr
    starts = [int(float(v) * 1000) for v in re.findall(r"silence_start:\s*([\d.]+)", stderr)]
    ends = [int(float(v) * 1000) for v in re.findall(r"silence_end:\s*([\d.]+)", stderr)]
    if len(ends) < len(starts):
        ends.append(duration_ms)
    silences = [
        {"kind": "silence", "t_start_ms": max(0, s), "t_end_ms": min(duration_ms, e)}
        for s, e in zip(starts, ends)
        if min(duration_ms, e) > max(0, s)
    ]
    events = list(silences)
    cursor = 0
    for silence in silences:
        if silence["t_start_ms"] > cursor:
            events.append({
                "kind": "audio_activity",
                "t_start_ms": cursor,
                "t_end_ms": silence["t_start_ms"],
            })
        cursor = max(cursor, silence["t_end_ms"])
    if cursor < duration_ms:
        events.append({
            "kind": "audio_activity",
            "t_start_ms": cursor,
            "t_end_ms": duration_ms,
        })
    return sorted(events, key=lambda item: item["t_start_ms"])


def transcribe_words(path: str | Path, *, model_size: str | None = None) -> list[dict]:
    """Word-level ASR via faster-whisper. May download the model on first use."""
    if os.environ.get("SVAF_ASR", "").lower() in ("off", "0", "false"):
        raise ExtractorUnavailable("ASR disabled by SVAF_ASR")
    try:
        from faster_whisper import WhisperModel
        import numpy as np
        import wave
        import tempfile
    except Exception as exc:
        raise ExtractorUnavailable("faster-whisper is not installed") from exc

    size = model_size or os.environ.get("SVAF_ASR_MODEL", "tiny")
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_name = tmp.name
        result = subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
                "-f", "wav", tmp_name,
            ],
            capture_output=True,
            timeout=300,
        )
        if result.returncode != 0:
            raise ExtractorUnavailable("ffmpeg could not extract audio")
        with wave.open(tmp_name, "rb") as wav:
            frames = wav.readframes(wav.getnframes())
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

        model = WhisperModel(size, device="cpu", compute_type="int8")
        segments, info = model.transcribe(
            audio, word_timestamps=True, vad_filter=True, beam_size=1
        )
        words = []
        for segment in segments:
            for word in segment.words or []:
                text = str(word.word or "").strip()
                if not text:
                    continue
                words.append({
                    "t_start_ms": max(0, int(word.start * 1000)),
                    "t_end_ms": max(0, int(word.end * 1000)),
                    "text": text,
                    "confidence": float(getattr(word, "probability", 0.0) or 0.0),
                    "language": getattr(info, "language", "unknown"),
                })
        return words
    except ExtractorUnavailable:
        raise
    except Exception as exc:
        raise ExtractorUnavailable(f"faster-whisper failed: {exc}") from exc
    finally:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def diarize_words(path: str | Path) -> list[dict]:
    """Optional speaker diarization. Returns [] when pyannote is unavailable."""
    try:
        from pyannote.audio import Pipeline
    except Exception as exc:
        raise ExtractorUnavailable("pyannote.audio is not installed") from exc
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN")
    if not token:
        raise ExtractorUnavailable("HF_TOKEN is required for pyannote")
    try:
        pipeline = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-community-1", token=token
        )
        diarization = pipeline(str(path))
        return [
            {
                "t_start_ms": int(turn.start * 1000),
                "t_end_ms": int(turn.end * 1000),
                "speaker": str(speaker),
            }
            for turn, _, speaker in diarization.itertracks(yield_label=True)
        ]
    except Exception as exc:
        raise ExtractorUnavailable(f"diarization failed: {exc}") from exc


def ocr_shot(
    path: str | Path, shot: Shot, *, frames: int = 1, engine=None
) -> list[dict]:
    """OCR one or more frames inside a shot; returns point observations."""
    try:
        from svaf_pipeline import _extract_frame_file, _get_ocr_engine, _ocr_frame
    except Exception as exc:
        raise ExtractorUnavailable(f"OCR pipeline unavailable: {exc}") from exc

    engine = engine or _get_ocr_engine()
    if engine is None:
        raise ExtractorUnavailable("no OCR engine (rapidocr/pytesseract)")

    frames = max(1, int(frames))
    width = max(1, shot.end_ms - shot.start_ms)
    timestamps = [shot.start_ms + round(width * (i + 1) / (frames + 1)) for i in range(frames)]
    observations = []
    for t_ms in timestamps:
        frame_path = _extract_frame_file(str(path), t_ms, width=1280)
        if not frame_path:
            continue
        try:
            for obs in _ocr_frame(frame_path, t_ms, engine):
                observations.append({
                    "t_ms": obs.t_ms,
                    "text": obs.text,
                    "confidence": obs.confidence,
                    "engine": obs.engine,
                    "bbox": obs.bbox,
                })
        finally:
            try:
                os.unlink(frame_path)
            except OSError:
                pass
    return observations
