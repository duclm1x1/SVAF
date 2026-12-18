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
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from svaf_asr import (  # re-exported for the ingest API and tests
    DEFAULT_ASR_CHUNK_MS,
    DEFAULT_ASR_OVERLAP_MS,
    ExtractorUnavailable,
    plan_asr_chunks,
    transcribe_words,
)
from svaf_pipeline import _get_ocr_engine, _ocr_frame
from svaf_scan import Shot, iter_raw_frames, probe_fps  # noqa: F401  Shot re-exported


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

def diarize_words(path: str | Path) -> list[dict]:
    """Backward-compatible speaker turns (auto backend)."""
    from svaf_diarize import diarize_speakers

    return diarize_speakers(path).turns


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
    by_text: dict[tuple[str, str | None], list[dict]] = {}
    for cue in sorted(cues, key=lambda c: (c["t_start_ms"], c["t_end_ms"])):
        norm = " ".join(cue["text"].casefold().split())
        if not norm:
            continue
        key = (norm, cue.get("language"))
        duplicate = False
        for existing in by_text.get(key, []):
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
            by_text.setdefault(key, []).append(cue)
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


def _sidecar_language(candidate: Path, base: Path) -> str | None:
    if candidate.stem == base.stem:
        return None
    middle = candidate.stem[len(base.stem) + 1:]
    token = middle.split(".")[0] if middle else ""
    if re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?", token):
        return token
    return None


def _sidecar_candidates(base: Path) -> list[Path]:
    candidates = [
        base.with_suffix(suffix) for suffix in (".srt", ".vtt", ".ass", ".ssa")
    ]
    for suffix in (".srt", ".vtt", ".ass", ".ssa"):
        candidates.extend(sorted(base.parent.glob(f"{base.stem}.*{suffix}")))
    seen: set[str] = set()
    unique: list[Path] = []
    for candidate in candidates:
        key = str(candidate).casefold()
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def _sidecar_cues(
    path: str | Path, warnings: list[str] | None = None
) -> list[dict]:
    base = Path(path)
    cues: list[dict] = []
    for candidate in _sidecar_candidates(base):
        if not candidate.is_file():
            continue
        language = _sidecar_language(candidate, base)
        if candidate.suffix.casefold() in (".srt", ".vtt"):
            found = parse_subtitle_text(
                candidate.read_text(encoding="utf-8", errors="replace"),
                source=f"sidecar:{candidate.name}",
            )
            for cue in found:
                cue["language"] = language
            cues.extend(found)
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
                found = parse_subtitle_text(
                    Path(tmp_name).read_text(encoding="utf-8", errors="replace"),
                    source=f"sidecar:{candidate.name}",
                )
                for cue in found:
                    cue["language"] = language
                cues.extend(found)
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
    preferred_language: str | None = None,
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

    languages = sorted({
        str(cue["language"]).casefold()
        for cue in result if cue.get("language")
    })
    wanted = preferred_language or os.environ.get("SVAF_SUBTITLE_LANG")
    if wanted:
        chosen = [
            cue for cue in result
            if str(cue.get("language") or "").casefold().startswith(
                wanted.casefold()
            )
        ]
        if not chosen and warnings is not None:
            warnings.append(
                f"no subtitle cues in requested language {wanted!r}"
            )
        return chosen
    if len(languages) > 1:
        chosen_language = "vi" if "vi" in languages else languages[0]
        if warnings is not None:
            warnings.append(
                "multiple subtitle languages "
                f"{languages}; using {chosen_language!r}"
            )
        return [
            cue for cue in result
            if str(cue.get("language") or "").casefold() == chosen_language
        ]
    return result


# ── OCR ─────────────────────────────────────────────────────────────────────


def shot_sample_times(shot: Shot, frames: int) -> list[int]:
    """Evenly spaced midpoint timestamps inside a shot."""
    frames = max(1, int(frames))
    width = max(1, shot.end_ms - shot.start_ms)
    return [shot.start_ms + round(width * (i + 1) / (frames + 1)) for i in range(frames)]


@dataclass
class OcrTaskResult:
    observations: list[dict]
    error: str | None = None


def _ocr_shot_task(path: str | Path, shot: Shot, frames: int, engine) -> OcrTaskResult:
    try:
        return OcrTaskResult(ocr_shot(path, shot, frames=frames, engine=engine))
    except Exception as exc:
        return OcrTaskResult([], str(exc))


def ocr_shots(
    path: str | Path,
    tasks: list[tuple[Shot, int | Sequence[int]]],
    *,
    engine=None,
    fps: float | None = None,
    long_edge: int = 1280,
    workers: int = 1,
) -> list[OcrTaskResult]:
    """OCR sampled frames of many shots from a single in-memory ffmpeg decode."""
    engine = engine or _get_ocr_engine()
    if engine is None:
        raise ExtractorUnavailable("no OCR engine (rapidocr/pytesseract)")

    if engine[0] != "rapidocr":
        if any(not isinstance(spec, int) for _, spec in tasks):
            raise ExtractorUnavailable("in-memory OCR needs rapidocr")
        return [_ocr_shot_task(path, shot, spec, engine) for shot, spec in tasks]

    results = [OcrTaskResult([]) for _ in tasks]
    owners: dict[int, list[int]] = {}
    for index, (shot, spec) in enumerate(tasks):
        if isinstance(spec, int):
            times = shot_sample_times(shot, spec)
        elif shot.end_ms > shot.start_ms:
            times = [min(max(int(t), shot.start_ms), shot.end_ms - 1) for t in spec]
        else:
            times = []
        for t_ms in times:
            owned = owners.setdefault(t_ms, [])
            if index not in owned:
                owned.append(index)
    if not owners:
        return results

    def failed(t_ms: int) -> bool:
        return all(results[i].error is not None for i in owners[t_ms])

    def record_error(t_ms: int, exc: Exception) -> None:
        for index in owners[t_ms]:
            if results[index].error is None:
                results[index].error = str(exc)

    def record_observations(t_ms: int, observations) -> None:
        for index in owners[t_ms]:
            results[index].observations.extend(
                {
                    "t_ms": obs.t_ms,
                    "text": obs.text,
                    "confidence": obs.confidence,
                    "engine": obs.engine,
                    "bbox": obs.bbox,
                }
                for obs in observations
            )

    frames = iter_raw_frames(
        path, sorted(owners), long_edge=long_edge, fps=fps or probe_fps(path)
    )
    if workers <= 1:
        for t_ms, image in frames:
            if failed(t_ms):
                continue
            try:
                observations = _ocr_frame(image, t_ms, engine, raise_on_error=True)
            except Exception as exc:
                record_error(t_ms, exc)
            else:
                record_observations(t_ms, observations)
        return results

    inflight: deque[tuple[int, object]] = deque()

    def settle(t_ms: int, future) -> None:
        try:
            observations = future.result()
        except Exception as exc:
            record_error(t_ms, exc)
        else:
            record_observations(t_ms, observations)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for t_ms, image in frames:
            if failed(t_ms):
                continue
            inflight.append((t_ms, pool.submit(
                _ocr_frame, image, t_ms, engine, raise_on_error=True
            )))
            if len(inflight) >= workers * 2:
                settle(*inflight.popleft())
        while inflight:
            settle(*inflight.popleft())
    return results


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

    observations = []
    extracted = 0
    for t_ms in shot_sample_times(shot, frames):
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
