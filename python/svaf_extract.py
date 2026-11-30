"""Phase 2 extractors for the v2 ingest pipeline.

The module is deliberately small and dependency-tolerant: missing optional
extractors raise ``ExtractorUnavailable`` so the orchestrator can record a
``skipped`` coverage layer instead of crashing.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


class ExtractorUnavailable(RuntimeError):
    """The optional extractor or its model is not installed/configured."""


@dataclass(frozen=True)
class Shot:
    start_ms: int
    end_ms: int


# ── Shots ───────────────────────────────────────────────────────────────────


def detect_shots(
    path: str | Path,
    duration_ms: int,
    *,
    threshold: float = 27.0,
    warnings: list[str] | None = None,
) -> list[Shot]:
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
    except Exception as exc:
        if warnings is not None:
            warnings.append(f"scene detector unavailable: {exc}")
        shots = []

    if not shots:
        try:
            from svaf_pipeline import _detect_scenes_sync

            timestamps = sorted(set(_detect_scenes_sync(str(path), duration_ms)))
            if warnings is not None:
                warnings.append("shot detection fell back to ffmpeg I-frame scan")
            shots = [
                Shot(t, timestamps[i + 1] if i + 1 < len(timestamps) else duration_ms)
                for i, t in enumerate(timestamps)
            ]
        except Exception as exc:
            if warnings is not None:
                warnings.append(f"shot fallback failed: {exc}")
            shots = []

    if not shots:
        if warnings is not None:
            warnings.append("shot detection produced no cuts; using one full shot")
        shots = [Shot(0, duration_ms)]
    shots[0] = Shot(0, shots[0].end_ms)
    shots[-1] = Shot(shots[-1].start_ms, duration_ms)
    return [
        Shot(max(0, s.start_ms), min(duration_ms, s.end_ms))
        for s in shots
        if min(duration_ms, s.end_ms) > max(0, s.start_ms)
    ]


# ── Audio events ────────────────────────────────────────────────────────────


def detect_audio_events(
    path: str | Path, duration_ms: int, *, has_audio: bool = True
) -> list[dict]:
    """Detect silence/activity with ffmpeg; no model or API is required."""
    if not has_audio:
        raise ExtractorUnavailable("no audio stream")
    command = [
        "ffmpeg", "-hide_banner", "-nostdin", "-i", str(path),
        "-vn", "-map", "0:a:0",
        "-af", "silencedetect=noise=-35dB:d=0.4",
        "-f", "null", "-",
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True,
            timeout=max(120, int(duration_ms / 1000 * 2)),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"audio event detection failed: {exc}") from exc
    if result.returncode != 0:
        raise ExtractorUnavailable(
            f"audio event detection failed (ffmpeg {result.returncode})"
        )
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


# ── Speech ──────────────────────────────────────────────────────────────────

DEFAULT_ASR_CHUNK_MS = 10 * 60 * 1000


def _probe_duration_ms(path: str | Path) -> int:
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return int(float(result.stdout.strip()) * 1000)
    except Exception:
        pass
    return 0


def _decode_wav(
    path: str | Path,
    out_name: str,
    *,
    start_ms: int = 0,
    length_ms: int | None = None,
) -> None:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
    ]
    if start_ms:
        cmd += ["-ss", f"{start_ms / 1000:.3f}"]
    cmd += ["-i", str(path)]
    if length_ms is not None:
        cmd += ["-t", f"{length_ms / 1000:.3f}"]
    cmd += [
        "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
        "-f", "wav", out_name,
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True,
            timeout=max(120, int((length_ms or 3600_000) / 1000 * 2)),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"ffmpeg audio decode failed: {exc}") from exc
    if result.returncode != 0:
        raise ExtractorUnavailable(
            "ffmpeg could not extract audio (no audio stream?)"
        )


def transcribe_words(
    path: str | Path,
    *,
    model_size: str | None = None,
    duration_ms: int | None = None,
    chunk_ms: int = DEFAULT_ASR_CHUNK_MS,
) -> list[dict]:
    """Word-level ASR via faster-whisper, chunked to bound memory and uploads.

    Audio is decoded through ffmpeg to 16 kHz mono WAV in ``chunk_ms`` slices;
    word times are offset back into source time before being returned. Each
    slice becomes a temporary WAV, so peak memory stays bounded for long files.
    """
    if os.environ.get("SVAF_ASR", "").lower() in ("off", "0", "false"):
        raise ExtractorUnavailable("ASR disabled by SVAF_ASR")
    try:
        from faster_whisper import WhisperModel
        import numpy as np
        import wave
    except Exception as exc:
        raise ExtractorUnavailable("faster-whisper is not installed") from exc

    size = model_size or os.environ.get("SVAF_ASR_MODEL", "tiny")
    total_ms = duration_ms or _probe_duration_ms(path)
    chunk_ms = max(1_000, int(chunk_ms))
    if total_ms > 0:
        slices: list[tuple[int, int | None]] = []
        offset = 0
        while offset < total_ms:
            length = min(chunk_ms, total_ms - offset)
            slices.append((offset, length))
            offset += length
    else:
        slices = [(0, None)]

    try:
        model = WhisperModel(size, device="cpu", compute_type="int8")
    except Exception as exc:
        raise ExtractorUnavailable(f"faster-whisper model failed: {exc}") from exc

    words: list[dict] = []
    language = "unknown"
    for offset_ms, length_ms in slices:
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_name = tmp.name
            _decode_wav(path, tmp_name, start_ms=offset_ms, length_ms=length_ms)
            with wave.open(tmp_name, "rb") as wav:
                frames = wav.readframes(wav.getnframes())
            audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
            segments, info = model.transcribe(
                audio, word_timestamps=True, vad_filter=True, beam_size=1
            )
            language = getattr(info, "language", language) or language
            limit = total_ms if total_ms > 0 else None
            for segment in segments:
                for word in segment.words or []:
                    text = str(word.word or "").strip()
                    if not text:
                        continue
                    start = offset_ms + max(0, int(word.start * 1000))
                    end = offset_ms + max(0, int(word.end * 1000))
                    if limit is not None:
                        start = min(start, limit)
                        end = min(max(start, end), limit)
                    words.append({
                        "t_start_ms": start,
                        "t_end_ms": end,
                        "text": text,
                        "confidence": float(
                            getattr(word, "probability", 0.0) or 0.0
                        ),
                        "language": language,
                    })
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
    return words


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


# ── Subtitles ───────────────────────────────────────────────────────────────

_SRT_FULL = re.compile(
    r"(\d+):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d+):(\d{2}):(\d{2})[,.](\d{3})"
)
_SRT_SHORT = re.compile(
    r"(\d{1,2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2})[,.](\d{3})"
)
_TAG = re.compile(r"<[^>]+>|\{[^}]*\}")


def _ms(h: str | None, m: str, s: str, ms: str) -> int:
    return (
        (int(h) * 3600 if h else 0) + int(m) * 60 + int(s)
    ) * 1000 + int(ms)


def parse_subtitle_text(text: str, *, source: str = "") -> list[dict]:
    """Parse SRT/WebVTT text into cues. Unknown markup is stripped, not kept."""
    cues: list[dict] = []
    lines = text.replace("\ufeff", "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        match = _SRT_FULL.search(line)
        if match:
            start = _ms(*match.group(1, 2, 3, 4))
            end = _ms(*match.group(5, 6, 7, 8))
            i += 1
        else:
            short = _SRT_SHORT.search(line)
            if not short:
                i += 1
                continue
            start = _ms(None, *short.group(1, 2, 3))
            end = _ms(None, *short.group(4, 5, 6))
            i += 1
        body: list[str] = []
        while i < len(lines) and lines[i].strip():
            body.append(_TAG.sub("", lines[i]).strip())
            i += 1
        text_value = " ".join(part for part in body if part).strip()
        if text_value and end > start:
            cues.append({
                "t_start_ms": start,
                "t_end_ms": end,
                "text": text_value,
                "source": source,
            })
    return cues


def _dedupe_cues(cues: list[dict]) -> list[dict]:
    kept: list[dict] = []
    by_text: dict[str, list[dict]] = {}
    for cue in sorted(cues, key=lambda c: (c["t_start_ms"], c["t_end_ms"])):
        norm = " ".join(cue["text"].casefold().split())
        if not norm:
            continue
        duplicate = False
        for existing in by_text.get(norm, []):
            overlap = min(cue["t_end_ms"], existing["t_end_ms"]) - max(
                cue["t_start_ms"], existing["t_start_ms"]
            )
            shorter = min(
                cue["t_end_ms"] - cue["t_start_ms"],
                existing["t_end_ms"] - existing["t_start_ms"],
            )
            if shorter > 0 and overlap / shorter >= 0.5:
                duplicate = True
                break
        if not duplicate:
            kept.append(cue)
            by_text.setdefault(norm, []).append(cue)
    return kept


def _subtitle_streams(path: str | Path) -> list[dict]:
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "s",
                "-show_entries", "stream=index,codec_name:stream_tags=language,title",
                "-of", "json", str(path),
            ],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"ffprobe failed: {exc}") from exc
    if result.returncode != 0:
        raise ExtractorUnavailable(f"ffprobe failed ({result.returncode})")
    try:
        return list(json.loads(result.stdout or "{}").get("streams") or [])
    except ValueError:
        return []


def _embedded_cues(path: str | Path, index: int) -> list[dict]:
    fd, tmp_name = tempfile.mkstemp(suffix=".srt")
    os.close(fd)
    try:
        try:
            result = subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
                    "-i", str(path), "-map", f"0:s:{index}", "-c:s", "srt",
                    "-f", "srt", tmp_name,
                ],
                capture_output=True, timeout=300,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ExtractorUnavailable(
                f"subtitle extraction failed: {exc}"
            ) from exc
        if result.returncode != 0:
            raise ExtractorUnavailable(
                f"subtitle stream {index} is not text-convertible"
            )
        return parse_subtitle_text(
            Path(tmp_name).read_text(encoding="utf-8", errors="replace")
        )
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def _sidecar_cues(
    path: str | Path, warnings: list[str] | None = None
) -> list[dict]:
    base = Path(path)
    cues: list[dict] = []
    for suffix in (".srt", ".vtt"):
        candidate = base.with_suffix(suffix)
        if candidate.is_file():
            cues.extend(parse_subtitle_text(
                candidate.read_text(encoding="utf-8", errors="replace"),
                source=f"sidecar:{candidate.name}",
            ))
    for suffix in (".ass", ".ssa"):
        candidate = base.with_suffix(suffix)
        if not candidate.is_file():
            continue
        fd, tmp_name = tempfile.mkstemp(suffix=".srt")
        os.close(fd)
        try:
            try:
                result = subprocess.run(
                    [
                        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-nostdin", "-i", str(candidate), "-f", "srt", tmp_name,
                    ],
                    capture_output=True, timeout=120,
                )
            except (OSError, subprocess.TimeoutExpired):
                if warnings is not None:
                    warnings.append(
                        f"subtitle sidecar {candidate.name} timed out"
                    )
                continue
            if result.returncode == 0:
                cues.extend(parse_subtitle_text(
                    Path(tmp_name).read_text(encoding="utf-8", errors="replace"),
                    source=f"sidecar:{candidate.name}",
                ))
            elif warnings is not None:
                warnings.append(
                    f"subtitle sidecar {candidate.name} could not be converted"
                )
        finally:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return cues


def extract_subtitles(
    path: str | Path,
    *,
    duration_ms: int,
    warnings: list[str] | None = None,
) -> list[dict]:
    """Read embedded text subtitle streams and sidecar files.

    Embedded streams come first, so they win dedupe against sidecars. Bitmap
    subtitle streams are reported as warnings and skipped.
    """
    cues: list[dict] = []
    try:
        streams = _subtitle_streams(path)
    except ExtractorUnavailable as exc:
        if warnings is not None:
            warnings.append(str(exc))
        streams = []
    for index, stream in enumerate(streams):
        tags = stream.get("tags") or {}
        label = tags.get("language") or tags.get("title") or f"s{index}"
        try:
            found = _embedded_cues(path, index)
        except ExtractorUnavailable as exc:
            if warnings is not None:
                warnings.append(str(exc))
            continue
        for cue in found:
            cue["source"] = f"embedded:{label}"
            cue["language"] = tags.get("language")
        cues.extend(found)
    cues.extend(_sidecar_cues(path, warnings))

    result = []
    for cue in _dedupe_cues(cues):
        start = max(0, min(int(cue["t_start_ms"]), duration_ms))
        end = max(0, min(int(cue["t_end_ms"]), duration_ms))
        if end <= start:
            continue
        cue["t_start_ms"] = start
        cue["t_end_ms"] = end
        result.append(cue)
    return result


# ── OCR ─────────────────────────────────────────────────────────────────────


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
    extracted = 0
    for t_ms in timestamps:
        frame_path = _extract_frame_file(str(path), t_ms, width=1280)
        if not frame_path:
            continue
        extracted += 1
        try:
            for obs in _ocr_frame(frame_path, t_ms, engine, raise_on_error=True):
                observations.append({
                    "t_ms": obs.t_ms,
                    "text": obs.text,
                    "confidence": obs.confidence,
                    "engine": obs.engine,
                    "bbox": obs.bbox,
                })
        except Exception as exc:
            raise ExtractorUnavailable(f"OCR failed: {exc}") from exc
        finally:
            try:
                os.unlink(frame_path)
            except OSError:
                pass
    if extracted == 0:
        raise ExtractorUnavailable("could not extract an OCR frame")
    return observations
