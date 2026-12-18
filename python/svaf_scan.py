"""Single-pass ffmpeg scanner for the SVAF fast-read pipeline.

Scene cuts, audio decode/silence detection and raw frame sampling each use
one ffmpeg process instead of per-frame extraction.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Iterator, Sequence

import numpy as np

from svaf_asr import ExtractorUnavailable

_SILENCE_FILTER = "silencedetect=noise=-35dB:d=0.4"
# ffmpeg fails to initialize the select filter graph with too many eq(n,...)
# terms (161 terms failed with ENOMEM); keep each ffmpeg call bounded.
_RAW_FRAME_CHUNK = 32


@dataclass(frozen=True)
class Shot:
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class AudioBundle:
    wav16: str
    wav32: str
    silences: list[dict]
    elapsed_ms: int


# ── Shots ───────────────────────────────────────────────────────────────────


def _parse_rate(value: object) -> float:
    if not value:
        return 0.0
    text = str(value)
    try:
        if "/" in text:
            num, den = text.split("/", 1)
            den_f = float(den)
            if den_f == 0:
                return 0.0
            return float(num) / den_f
        return float(text)
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe_fps(path: str | Path) -> float:
    """Return the first video stream frame rate, or 0.0 when unknown."""
    command = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=avg_frame_rate,r_frame_rate",
        "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=60,
        )
        if result.returncode != 0:
            return 0.0
        streams = json.loads(result.stdout or "{}").get("streams") or []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return 0.0
    if not streams:
        return 0.0
    stream = streams[0]
    for key in ("avg_frame_rate", "r_frame_rate"):
        rate = _parse_rate(stream.get(key))
        if rate > 0:
            return rate
    return 0.0


def _scene_cut_times(path: str | Path, threshold: float = 0.30) -> list[int]:
    command = [
        "ffmpeg", "-hide_banner", "-nostdin", "-i", str(path),
        "-an", "-vf", f"select='gt(scene,{threshold})',showinfo",
        "-f", "null", "-",
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"[SVAF][scan] scene scan failed: {exc}", file=sys.stderr)
        return []
    if result.returncode != 0:
        print(
            f"[SVAF][scan] scene scan failed (ffmpeg {result.returncode}): "
            f"{result.stderr.strip()[-500:]}",
            file=sys.stderr,
        )
        return []
    times = {
        int(round(float(value) * 1000))
        for value in re.findall(r"pts_time:\s*([0-9.]+)", result.stderr)
    }
    return sorted(times)


def scan_shots(
    path: str | Path,
    duration_ms: int,
    *,
    threshold: float = 0.30,
    warnings: list[str] | None = None,
) -> list[Shot]:
    """Detect scene cuts in one ffmpeg pass; fall back to PySceneDetect."""
    cuts = _scene_cut_times(path, threshold)
    if not cuts:
        if warnings is not None:
            warnings.append(
                "scene scan produced no cuts; fallback to PySceneDetect"
            )
        from svaf_extract import detect_shots

        return detect_shots(
            path, duration_ms, threshold=27.0, warnings=warnings
        )
    boundaries = [0]
    for cut in sorted(set(cuts)):
        if 0 < cut < duration_ms:
            boundaries.append(cut)
    boundaries.append(duration_ms)
    shots: list[Shot] = []
    for start, end in zip(boundaries, boundaries[1:]):
        start = max(0, start)
        end = min(duration_ms, end)
        if end > start:
            shots.append(Shot(start, end))
    return shots or [Shot(0, duration_ms)]


# ── Audio ───────────────────────────────────────────────────────────────────


def build_activity_events(silences: list[dict], duration_ms: int) -> list[dict]:
    """Fill the gaps between silences with audio_activity events."""
    normalized: list[dict] = []
    for item in silences:
        if item.get("kind") != "silence":
            continue
        start = max(0, int(item["t_start_ms"]))
        end = min(duration_ms, int(item["t_end_ms"]))
        if end > start:
            normalized.append({
                "kind": "silence",
                "t_start_ms": start,
                "t_end_ms": end,
            })
    normalized.sort(key=lambda item: item["t_start_ms"])
    events = list(normalized)
    cursor = 0
    for silence in normalized:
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


def decode_audio(
    path: str | Path,
    *,
    workdir: str | Path,
    start_ms: int = 0,
    length_ms: int | None = None,
    need_16k: bool = True,
    need_32k: bool = True,
    detect_silence: bool = True,
    warnings: list[str] | None = None,
) -> AudioBundle:
    """Decode audio and detect silence in a single ffmpeg process."""
    t0 = perf_counter()
    workdir_path = Path(workdir)
    workdir_path.mkdir(parents=True, exist_ok=True)
    wav16 = workdir_path / "audio16.wav"
    wav32 = workdir_path / "audio32.wav"

    command = ["ffmpeg", "-y", "-hide_banner", "-nostdin"]
    if start_ms:
        command += ["-ss", str(start_ms / 1000)]
    if length_ms is not None:
        command += ["-t", str(length_ms / 1000)]
    command += ["-i", str(path)]

    silence_args = ["-af", _SILENCE_FILTER] if detect_silence else []
    outputs = 0
    if need_16k:
        command += ["-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000"]
        if detect_silence and not need_32k:
            command += silence_args
        command += ["-f", "wav", str(wav16)]
        outputs += 1
    if need_32k:
        command += ["-vn", "-map", "0:a:0", "-ac", "1", "-ar", "32000"]
        if detect_silence:
            command += silence_args
        command += ["-f", "wav", str(wav32)]
        outputs += 1
    if outputs == 0:
        if not detect_silence:
            return AudioBundle("", "", [], int((perf_counter() - t0) * 1000))
        command += ["-vn", "-map", "0:a:0", *silence_args, "-f", "null", "-"]

    timeout = max(120, int(((length_ms or 3600_000) / 1000) * 2))
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"ffmpeg audio decode failed: {exc}") from exc
    if result.returncode != 0:
        stderr = result.stderr or ""
        detail = f"ffmpeg audio decode failed (ffmpeg {result.returncode})"
        if (
            "matches no streams" in stderr
            or "does not contain any stream" in stderr
        ):
            detail += ": no audio stream"
        elif stderr.strip():
            detail += f": {stderr.strip()[-300:]}"
        raise ExtractorUnavailable(detail)

    starts = [
        int(float(v) * 1000)
        for v in re.findall(r"silence_start:\s*(-?[\d.]+)", result.stderr)
    ]
    ends = [
        int(float(v) * 1000)
        for v in re.findall(r"silence_end:\s*(-?[\d.]+)", result.stderr)
    ]
    silences: list[dict] = []
    for index, start in enumerate(starts):
        if index < len(ends):
            end = ends[index]
        elif length_ms is not None:
            end = length_ms
        else:
            continue
        abs_start = start_ms + start
        abs_end = start_ms + end
        if length_ms is not None:
            abs_start = max(start_ms, min(abs_start, start_ms + length_ms))
            abs_end = max(start_ms, min(abs_end, start_ms + length_ms))
        if abs_end > abs_start:
            silences.append({
                "kind": "silence",
                "t_start_ms": abs_start,
                "t_end_ms": abs_end,
            })
    return AudioBundle(
        wav16=str(wav16) if need_16k else "",
        wav32=str(wav32) if need_32k else "",
        silences=silences,
        elapsed_ms=int((perf_counter() - t0) * 1000),
    )


# ── Raw frames ──────────────────────────────────────────────────────────────


def _read_exact(stream, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def iter_raw_frames(
    path: str | Path,
    timestamps_ms: Sequence[int],
    *,
    long_edge: int = 1280,
    fps: float | None = None,
    width: int | None = None,
    height: int | None = None,
    start_ms: int | None = None,
    length_ms: int | None = None,
) -> Iterator[tuple[int, np.ndarray]]:
    """Stream selected frames as BGR numpy arrays from one ffmpeg process."""
    if width is None or height is None:
        from online_reader import get_video_info

        info = get_video_info(str(path))
        width = width or info.get("width")
        height = height or info.get("height")
    if fps is None:
        fps = probe_fps(path)
    if not fps or fps <= 0 or not width or not height:
        raise ExtractorUnavailable(
            "could not determine video frame rate/size for raw frames"
        )

    scale = min(1.0, long_edge / max(width, height))
    out_w = max(2, int(round(width * scale / 2)) * 2)
    out_h = max(2, int(round(height * scale / 2)) * 2)

    base = start_ms if start_ms is not None else 0
    selected: dict[int, int] = {}
    for t_ms in timestamps_ms:
        n = max(0, round((t_ms - base) * fps / 1000))
        if n not in selected:
            selected[n] = int(t_ms)
    if not selected:
        return
    ordered = sorted(selected.items())

    base_command = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]
    margin_frames = max(1, round(fps))  # decode from ~1 s before each chunk
    for offset in range(0, len(ordered), _RAW_FRAME_CHUNK):
        chunk = ordered[offset:offset + _RAW_FRAME_CHUNK]
        prefix = list(base_command)
        if start_ms is not None:
            prefix += ["-ss", str(start_ms / 1000)]
            if length_ms is not None:
                prefix += ["-t", str(length_ms / 1000)]
            entries = chunk
        else:
            # Frame-aligned input seek keeps eq(n,...) indices exact while
            # avoiding a full decode from 00:00 for every chunk.
            chunk_start_frame = max(0, chunk[0][0] - margin_frames)
            if chunk_start_frame > 0:
                prefix += ["-ss", f"{chunk_start_frame / fps:.6f}"]
            if length_ms is not None:
                remaining_s = length_ms / 1000 - chunk_start_frame / fps
                if remaining_s <= 0:
                    continue
                prefix += ["-t", f"{remaining_s:.6f}"]
            entries = [
                (n - chunk_start_frame, t_ms) for n, t_ms in chunk
            ]
        prefix += ["-i", str(path), "-an"]
        yield from _iter_raw_frame_chunk(prefix, entries, out_w, out_h)


def _iter_raw_frame_chunk(
    command_prefix: list[str],
    chunk: list[tuple[int, int]],
    out_w: int,
    out_h: int,
) -> Iterator[tuple[int, np.ndarray]]:
    expression = "+".join(f"eq(n,{n})" for n, _ in chunk)
    command = [
        *command_prefix,
        "-vf", f"select='{expression}',scale={out_w}:{out_h}",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24",
        "pipe:1",
    ]

    # Stderr goes to a temp file rather than an unread PIPE: a chatty ffmpeg
    # (decoder errors on damaged media) would otherwise block on a full pipe
    # while the generator blocks reading stdout. The file also lets us report
    # the ffmpeg diagnostics when no frame arrives.
    stderr_file = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=stderr_file
        )
    except Exception:
        stderr_file.close()
        raise
    yielded = 0
    stderr_tail = ""
    try:
        frame_bytes = out_w * out_h * 3
        for _n, t_ms in chunk:
            buf = _read_exact(proc.stdout, frame_bytes)
            if len(buf) < frame_bytes:
                break
            yield t_ms, np.frombuffer(buf, dtype=np.uint8).reshape(
                out_h, out_w, 3
            ).copy()
            yielded += 1
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        try:
            stderr_file.seek(0)
            stderr_tail = stderr_file.read().decode(
                "utf-8", errors="replace"
            ).strip()[-1000:]
        finally:
            stderr_file.close()
    if yielded == 0 and proc.returncode:
        detail = f"ffmpeg raw frame extraction failed (ffmpeg {proc.returncode})"
        if stderr_tail:
            detail += f": {stderr_tail}"
        raise ExtractorUnavailable(detail)
