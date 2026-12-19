"""Deterministic digest for SVAF v4: probe, shots, signals, sheets, waveform.

Model-free and repeatable: every artifact is produced by ffprobe/ffmpeg and
OpenCV from the source file alone.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from time import perf_counter
from typing import Sequence

import cv2
import numpy as np

from svaf_asr import ExtractorUnavailable
from svaf_scan import Shot, iter_raw_frames, scan_shots
from svaf_store import SVAFStore

_BLACK_START = re.compile(r"black_start:\s*(-?[\d.]+)")
_BLACK_END = re.compile(r"black_end:\s*(-?[\d.]+)")
_FREEZE_START = re.compile(r"freeze_start:\s*(-?[\d.]+)")
_FREEZE_END = re.compile(r"freeze_end:\s*(-?[\d.]+)")
_CROP = re.compile(r"crop=(\d+):(\d+):(-?\d+):(-?\d+)")
_SILENCE_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*(-?[\d.]+)")
_EMPTY_SIGNALS = {
    "black": [],
    "freeze": [],
    "crop": None,
    "silence": [],
    "loudness_lufs": None,
}


def _empty_signals() -> dict:
    return {key: (list(value) if isinstance(value, list) else value)
            for key, value in _EMPTY_SIGNALS.items()}


def _to_float_ms(value: str) -> int:
    return int(round(float(value) * 1000))


def _to_int(value: object) -> int | None:
    if value in (None, "", "N/A"):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(str(value)))
        except (TypeError, ValueError):
            return None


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


def _stream_fps(stream: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        rate = _parse_rate(stream.get(key))
        if rate > 0:
            return rate
    return 0.0


def _stream_rotation(stream: dict) -> int:
    for side in stream.get("side_data_list") or []:
        if isinstance(side, dict) and side.get("rotation") is not None:
            try:
                return int(float(side["rotation"]))
            except (TypeError, ValueError):
                pass
    rotate = (stream.get("tags") or {}).get("rotate")
    if rotate is not None:
        try:
            return int(float(rotate))
        except (TypeError, ValueError):
            pass
    return 0


def probe_media(path: str | Path) -> dict:
    """Probe format, streams and chapters with ffprobe."""
    command = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", "-show_chapters", str(path),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"ffprobe failed: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or "").strip()[-300:]
        message = f"ffprobe failed (ffprobe {result.returncode})"
        if detail:
            message += f": {detail}"
        raise ExtractorUnavailable(message)
    try:
        data = json.loads(result.stdout or "{}")
    except ValueError as exc:
        raise ExtractorUnavailable(f"ffprobe returned invalid JSON: {exc}") from exc

    fmt = data.get("format") or {}
    streams = data.get("streams") or []

    duration_ms = 0
    raw_duration = fmt.get("duration")
    if raw_duration not in (None, "", "N/A"):
        try:
            duration_ms = int(round(float(raw_duration) * 1000))
        except (TypeError, ValueError):
            duration_ms = 0
    if duration_ms <= 0:
        stream_durations = []
        for stream in streams:
            try:
                stream_durations.append(float(stream.get("duration")))
            except (TypeError, ValueError):
                continue
        if stream_durations:
            duration_ms = int(round(max(stream_durations) * 1000))

    size_bytes = _to_int(fmt.get("size"))
    tags = {
        str(key): str(value)
        for key, value in (fmt.get("tags") or {}).items()
    }

    video: list[dict] = []
    audio: list[dict] = []
    for stream in streams:
        kind = stream.get("codec_type")
        if kind == "video":
            video.append({
                "codec": stream.get("codec_name") or "",
                "width": _to_int(stream.get("width")) or 0,
                "height": _to_int(stream.get("height")) or 0,
                "fps": _stream_fps(stream),
                "rotation": _stream_rotation(stream),
            })
        elif kind == "audio":
            audio.append({
                "codec": stream.get("codec_name") or "",
                "channels": _to_int(stream.get("channels")) or 0,
                "sample_rate": _to_int(stream.get("sample_rate")) or 0,
                "language": (stream.get("tags") or {}).get("language"),
            })

    chapters: list[dict] = []
    for chapter in data.get("chapters") or []:
        try:
            start_ms = int(round(float(chapter.get("start_time", 0)) * 1000))
        except (TypeError, ValueError):
            start_ms = 0
        try:
            end_ms = int(round(float(chapter.get("end_time", 0)) * 1000))
        except (TypeError, ValueError):
            end_ms = 0
        title = str((chapter.get("tags") or {}).get("title") or "")
        chapters.append({
            "t_start_ms": start_ms,
            "t_end_ms": end_ms,
            "title": title,
        })

    return {
        "duration_ms": duration_ms,
        "format_name": fmt.get("format_name") or "",
        "size_bytes": size_bytes,
        "video": video,
        "audio": audio,
        "chapters": chapters,
        "tags": tags,
    }


def keyframe_times(path: str | Path, *, limit: int = 2000) -> list[int]:
    """Return sorted keyframe timestamps in milliseconds (capped at limit)."""
    if limit <= 0:
        return []
    command = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-skip_frame", "nokey", "-show_entries", "frame=pts_time",
        "-of", "csv=p=0", str(path),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode != 0:
        return []
    times: set[int] = set()
    for line in (result.stdout or "").splitlines():
        value = line.strip().split(",")[0].strip()
        if not value or value in ("N/A", "nan"):
            continue
        try:
            ms = _to_float_ms(value)
        except ValueError:
            continue
        if ms >= 0:
            times.add(ms)
    return sorted(times)[:limit]


def _pair_times(starts: list[str], ends: list[str]) -> list[list[int]]:
    pairs: list[list[int]] = []
    for start_raw, end_raw in zip(starts, ends):
        try:
            start = _to_float_ms(start_raw)
            end = _to_float_ms(end_raw)
        except ValueError:
            continue
        if end > start:
            pairs.append([start, end])
    pairs.sort()
    return pairs


def parse_video_signals(stderr: str) -> dict:
    """Parse blackdetect/freezedetect/cropdetect output from ffmpeg stderr."""
    stderr = stderr or ""
    black = _pair_times(
        _BLACK_START.findall(stderr), _BLACK_END.findall(stderr)
    )
    freeze = _pair_times(
        _FREEZE_START.findall(stderr), _FREEZE_END.findall(stderr)
    )
    crop: list[int] | None = None
    matches = _CROP.findall(stderr)
    if matches:
        w, h, x, y = matches[-1]
        crop = [int(w), int(h), int(x), int(y)]
    return {"black": black, "freeze": freeze, "crop": crop}


def _parse_silences(stderr: str, duration_ms: int) -> list[list[int]]:
    starts = [_to_float_ms(v) for v in _SILENCE_START.findall(stderr)]
    ends = [_to_float_ms(v) for v in _SILENCE_END.findall(stderr)]
    pairs: list[list[int]] = []
    for index, start in enumerate(starts):
        if index < len(ends):
            end = ends[index]
        elif duration_ms > start:
            end = int(duration_ms)
        else:
            continue
        start = max(0, start)
        if duration_ms > 0:
            end = min(int(duration_ms), end)
        if end > start:
            pairs.append([start, end])
    return pairs


def _parse_loudness(stderr: str) -> float | None:
    marker = stderr.rfind("Integrated loudness:")
    if marker < 0:
        return None
    match = re.search(r"I:\s*(-?[\d.]+)", stderr[marker:])
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _run_ffmpeg(command: list[str], label: str) -> str:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"ffmpeg {label} failed: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or "").strip()[-300:]
        message = f"ffmpeg {label} failed (ffmpeg {result.returncode})"
        if detail:
            message += f": {detail}"
        raise ExtractorUnavailable(message)
    return result.stderr or ""


def detect_signals(path: str | Path, duration_ms: int) -> dict:
    """Detect black/freeze/crop/silence/loudness via ffmpeg filter passes."""
    video_stderr = _run_ffmpeg(
        [
            "ffmpeg", "-hide_banner", "-nostdin", "-i", str(path),
            "-an", "-vf",
            "blackdetect=d=0.2:pix_th=0.10,"
            "freezedetect=n=-60dB:d=0.5,"
            "cropdetect=limit=24:round=2:reset=0",
            "-f", "null", "-",
        ],
        "video signals",
    )
    parsed = parse_video_signals(video_stderr)
    signals = {
        "black": parsed["black"],
        "freeze": parsed["freeze"],
        "crop": parsed["crop"],
        "silence": [],
        "loudness_lufs": None,
    }
    if not probe_media(path)["audio"]:
        return signals
    audio_stderr = _run_ffmpeg(
        [
            "ffmpeg", "-hide_banner", "-nostdin", "-i", str(path),
            "-vn", "-af",
            "silencedetect=noise=-35dB:d=0.4,ebur128=peak=true",
            "-f", "null", "-",
        ],
        "audio signals",
    )
    signals["silence"] = _parse_silences(audio_stderr, duration_ms)
    signals["loudness_lufs"] = _parse_loudness(audio_stderr)
    return signals


def overview_times(
    shots: Sequence[Shot], duration_ms: int, *, max_tiles: int = 128
) -> list[int]:
    """Choose overview timestamps: shot midpoints, or evenly spaced capped."""
    duration_ms = int(duration_ms)
    if duration_ms <= 0 or max_tiles <= 0:
        return []
    if len(shots) <= max_tiles:
        raw = [(shot.start_ms + shot.end_ms) // 2 for shot in shots]
    else:
        raw = [int(index * duration_ms / max_tiles) for index in range(max_tiles)]
    return sorted({
        max(0, min(duration_ms - 1, int(value))) for value in raw
    })


def _format_label(t_ms: int) -> str:
    total_seconds = max(0, int(t_ms)) // 1000
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def _fit_tile(frame: np.ndarray, cell_w: int, cell_h: int) -> np.ndarray:
    height, width = frame.shape[:2]
    if width <= 0 or height <= 0:
        return np.full((cell_h, cell_w, 3), 16, dtype=np.uint8)
    scale = min(cell_w / width, cell_h / height)
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    resized = cv2.resize(frame, (new_w, new_h), interpolation=interpolation)
    tile = np.full((cell_h, cell_w, 3), 16, dtype=np.uint8)
    x = (cell_w - new_w) // 2
    y = (cell_h - new_h) // 2
    tile[y:y + new_h, x:x + new_w] = resized
    return tile


def _draw_label(tile: np.ndarray, label: str) -> None:
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.45
    thickness = 1
    (text_w, text_h), baseline = cv2.getTextSize(label, font, scale, thickness)
    cv2.rectangle(
        tile, (0, 0), (text_w + 8, text_h + baseline + 8), (20, 20, 20), -1
    )
    cv2.putText(
        tile, label, (4, text_h + 4), font, scale, (255, 255, 255),
        thickness, cv2.LINE_AA,
    )


def build_overview_sheet(
    source: str | Path,
    timestamps_ms: list[int],
    out_dir: str | Path,
    *,
    cols: int = 8,
    thumb_w: int = 192,
    max_pages: int = 2,
    name: str = "overview",
    return_samples: bool = False,
) -> list[str] | tuple[list[str], list[list[int]]]:
    """Compose timestamped contact sheet JPEGs, one per page.

    With ``return_samples=True`` returns ``(pages, samples_per_page)`` where
    each samples list holds only the timestamps actually rendered on that page.
    """
    output_dir = Path(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    cols = max(1, int(cols))
    max_pages = max(0, int(max_pages))
    cell_w = max(16, int(thumb_w))
    cell_h = max(9, int(round(cell_w * 9 / 16)))
    per_page = cols * cols
    if max_pages == 0 or not timestamps_ms:
        return ([], []) if return_samples else []

    times: list[int] = []
    seen: set[int] = set()
    for value in timestamps_ms:
        t_ms = int(value)
        if t_ms < 0 or t_ms in seen:
            continue
        seen.add(t_ms)
        times.append(t_ms)
        if len(times) >= per_page * max_pages:
            break

    pages: list[str] = []
    rendered_pages: list[list[int]] = []
    for offset in range(0, len(times), per_page):
        if len(pages) >= max_pages:
            break
        page_times = times[offset:offset + per_page]
        frames = {
            t_ms: frame
            for t_ms, frame in iter_raw_frames(
                source, page_times, long_edge=cell_w
            )
        }
        ordered = [(t_ms, frames[t_ms]) for t_ms in page_times if t_ms in frames]
        if not ordered:
            continue
        rows = (len(ordered) + cols - 1) // cols
        canvas = np.full((rows * cell_h, cols * cell_w, 3), 16, dtype=np.uint8)
        for index, (t_ms, frame) in enumerate(ordered):
            row, col = divmod(index, cols)
            tile = _fit_tile(frame, cell_w, cell_h)
            _draw_label(tile, _format_label(t_ms))
            canvas[
                row * cell_h:(row + 1) * cell_h,
                col * cell_w:(col + 1) * cell_w,
            ] = tile
        page_path = output_dir / f"{name}_{len(pages) + 1}.jpg"
        ok = cv2.imwrite(
            str(page_path), canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 85]
        )
        if not ok:
            raise ExtractorUnavailable(f"failed to write overview sheet: {page_path}")
        pages.append(str(page_path))
        rendered_pages.append([int(t_ms) for t_ms, _ in ordered])
    if return_samples:
        return pages, rendered_pages
    return pages


def build_waveform(
    source: str | Path,
    out_path: str | Path,
    *,
    width: int = 900,
    height: int = 160,
) -> str | None:
    """Render an audio waveform PNG, or None when there is no audio/failure."""
    output = Path(out_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-y", "-hide_banner", "-nostdin", "-i", str(source),
        "-filter_complex",
        f"showwavespic=s={int(width)}x{int(height)}:colors=white",
        "-frames:v", "1", str(output),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if (
        result.returncode != 0
        or not output.is_file()
        or output.stat().st_size == 0
    ):
        try:
            output.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    return str(output)


def _cached_digest(store: SVAFStore) -> dict | None:
    raw = store.meta.get("digest_json")
    if not raw:
        return None
    try:
        digest = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(digest, dict):
        return None
    artifacts = digest.get("artifacts")
    if not isinstance(artifacts, dict):
        return None
    sheets = artifacts.get("overview_sheets") or []
    if not isinstance(sheets, list):
        return None
    paths = list(sheets)
    waveform = artifacts.get("waveform")
    if waveform:
        paths.append(waveform)
    for path in paths:
        if not isinstance(path, str) or not Path(path).is_file():
            return None
    return digest


def make_digest(
    store: SVAFStore,
    source_path: str | Path,
    *,
    warnings: list[str] | None = None,
) -> dict:
    """Build (or return cached) deterministic digest and persist it in meta."""
    cached = _cached_digest(store)
    if cached is not None:
        return {**cached, "cached": True}

    started = perf_counter()
    probe = probe_media(source_path)
    duration_ms = int(probe.get("duration_ms") or 0)
    if duration_ms <= 0:
        media_duration = (store.media or {}).get("duration_ms")
        if media_duration:
            duration_ms = int(media_duration)

    try:
        shots = scan_shots(source_path, duration_ms, warnings=warnings)
    except Exception as exc:  # noqa: BLE001 - non-fatal tool failure
        if warnings is not None:
            warnings.append(f"shot scan failed: {exc}")
        shots = []

    try:
        keyframes = keyframe_times(source_path)
    except Exception as exc:  # noqa: BLE001 - non-fatal tool failure
        if warnings is not None:
            warnings.append(f"keyframe scan failed: {exc}")
        keyframes = []

    try:
        signals = detect_signals(source_path, duration_ms)
    except Exception as exc:  # noqa: BLE001 - non-fatal tool failure
        if warnings is not None:
            warnings.append(f"signal detection failed: {exc}")
        signals = _empty_signals()

    db_path = Path(store.db_path)
    artifact_dir = db_path.parent / f"{db_path.stem}.digest"
    timestamps = overview_times(shots, duration_ms)
    try:
        sheets = build_overview_sheet(
            source_path, timestamps, artifact_dir, name="overview"
        )
    except Exception as exc:  # noqa: BLE001 - non-fatal tool failure
        if warnings is not None:
            warnings.append(f"overview sheet failed: {exc}")
        sheets = []

    try:
        waveform = build_waveform(source_path, artifact_dir / "waveform.png")
    except Exception as exc:  # noqa: BLE001 - non-fatal tool failure
        if warnings is not None:
            warnings.append(f"waveform failed: {exc}")
        waveform = None

    cuts = max(0, len(shots) - 1)
    cuts_per_min = round(cuts * 60000 / duration_ms, 2) if duration_ms > 0 else 0.0
    dossier = {
        "version": 1,
        "duration_ms": duration_ms,
        "probe": probe,
        "shots": {
            "n": len(shots),
            "cuts_per_min": cuts_per_min,
            "items": [[shot.start_ms, shot.end_ms] for shot in shots],
        },
        "keyframes_ms": keyframes,
        "signals": signals,
        "text": {
            "subtitles": 0,
            "local_transcript": "not_run",
            "ocr_index": "not_run",
        },
        "artifacts": {
            "overview_sheets": sheets,
            "waveform": waveform,
        },
        "build_ms": int((perf_counter() - started) * 1000),
    }
    store.set_meta("digest_json", json.dumps(dossier, ensure_ascii=False))
    return {**dossier, "cached": False}
