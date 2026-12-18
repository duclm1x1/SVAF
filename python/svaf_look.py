"""On-demand source-frame inspection: `svaf_look`.

`svaf_read` gives a text evidence bundle. `svaf_look` opens the actual pixels at
a timestamp so a multimodal model can verify claims instead of trusting a
caption. Frames can be returned as local paths (CLI) or MCP image content.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import cv2

from online_reader import get_ffmpeg_input
from svaf_answer import answer_at, format_timestamp, parse_timestamp
from svaf_asr import ExtractorUnavailable
from svaf_scan import iter_raw_frames, probe_fps


def _frame_timestamps(
    at_ms: int, window_ms: int, frames: int, last_ms: int
) -> list[int]:
    frames = max(1, int(frames))
    last_ms = max(0, last_ms)
    if frames == 1 or window_ms <= 0:
        return [max(0, min(at_ms, last_ms))]
    start = max(0, at_ms - window_ms)
    end = min(last_ms + 1, at_ms + window_ms)
    span = max(1, end - start)
    timestamps = []
    for index in range(frames):
        t_ms = start + round(span * (index + 0.5) / frames)
        t_ms = max(0, min(t_ms, last_ms))
        if not timestamps or t_ms != timestamps[-1]:
            timestamps.append(t_ms)
    return timestamps


def _probe_video(src: str) -> tuple[int, int, float]:
    capture = cv2.VideoCapture(src)
    try:
        return (
            int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            float(capture.get(cv2.CAP_PROP_FPS) or 0.0),
        )
    finally:
        capture.release()


def _decode_frames(
    src: str,
    timestamps: list[int],
    paths: list[Path],
    width: int,
    height: int,
    fps: float,
    max_width: int,
) -> set[int]:
    """Decode all requested frames in one ffmpeg pass; return written timestamps."""
    if not (width and height and fps > 0):
        return set()
    path_by_t = dict(zip(timestamps, paths))
    written: set[int] = set()
    try:
        for t_ms, image in iter_raw_frames(
            src, timestamps, long_edge=max_width, fps=fps,
            width=width, height=height,
        ):
            path = path_by_t.get(t_ms)
            if path is None:
                continue
            ok, encoded = cv2.imencode(
                ".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85]
            )
            if ok:
                path.write_bytes(encoded.tobytes())
                written.add(t_ms)
    except ExtractorUnavailable:
        pass
    return written


def _extract_single_frame(src, t_ms: int, path: Path, max_width: int) -> None:
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{t_ms / 1000:.3f}", "-i", str(src),
            "-frames:v", "1", "-vf", f"scale={max_width}:-2",
            "-q:v", "3", str(path),
        ],
        capture_output=True, timeout=180,
    )
    if result.returncode != 0 or not path.is_file():
        raise RuntimeError(
            f"ffmpeg look failed at {t_ms}ms: "
            f"{result.stderr[-200:].decode(errors='replace')}"
        )


def look_frames(
    store,
    at: str | int,
    *,
    window_ms: int = 3000,
    frames: int = 4,
    max_width: int = 1280,
    output_dir: str | Path | None = None,
    question: str | None = None,
) -> dict:
    """Extract source frames around ``at`` plus the claims they should verify."""
    at_ms = parse_timestamp(at)
    duration = int(store.media.get("duration_ms") or 0)
    if duration > 0:
        at_ms = max(0, min(at_ms, duration - 1))
    source = str(store.media.get("path") or "")
    if not source:
        raise ValueError("index has no source media path")
    if output_dir is None:
        output_dir = Path(tempfile.mkdtemp(prefix="svaf_look_"))
        cleanup = True
    else:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        cleanup = False

    src, is_temp = get_ffmpeg_input(source)
    extracted = []
    try:
        width, height, fps = _probe_video(str(src))
        if fps <= 0:
            fps = probe_fps(str(src))
        base_ms = duration or at_ms + window_ms
        last_ms = base_ms - 1
        if fps > 0:
            last_ms = base_ms - max(1, round(1000 / fps))
        timestamps = _frame_timestamps(at_ms, window_ms, frames, last_ms)
        paths = [
            output_dir / f"look_{index:02d}_{t_ms}ms.jpg"
            for index, t_ms in enumerate(timestamps)
        ]
        written = _decode_frames(
            str(src), timestamps, paths, width, height, fps, max_width
        )
        for t_ms, path in zip(timestamps, paths):
            if t_ms not in written:
                _extract_single_frame(src, t_ms, path, max_width)
            extracted.append({"t_ms": t_ms, "path": str(path)})
    finally:
        if is_temp:
            parent = Path(src).parent
            if parent.name.startswith("svaf_"):
                import shutil

                shutil.rmtree(parent, ignore_errors=True)

    answer = answer_at(
        store.db_path, at_ms, window_ms=max(1, window_ms), question=question
    )
    return {
        "at_ms": at_ms,
        "at": format_timestamp(at_ms),
        "window_ms": window_ms,
        "frames": extracted,
        "claims": answer.get("claims", []),
        "coverage": answer.get("coverage", {}),
        "gaps": answer.get("gaps", []),
        "cleanup": cleanup,
    }
