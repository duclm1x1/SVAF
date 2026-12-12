"""Motion-aware keyframe selection.

Fixed sampling (midpoint, 2/3 point) misses the moment a scene changes. This
pass extracts cheap low-resolution candidates, scores frame-to-frame change, and
keeps the strongest non-adjacent peaks inside each shot.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageChops


def _extract_candidates(
    video: str | Path, *, fps: float = 2.0, width: int = 160
) -> tuple[list[dict], Path]:
    directory = Path(tempfile.mkdtemp(prefix="svaf_motion_"))
    pattern = directory / "candidate_%06d.jpg"
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video),
            "-vf", f"fps={fps},scale={width}:-2",
            "-q:v", "5", str(pattern),
        ],
        capture_output=True, timeout=1800,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg candidate extraction failed: "
            f"{result.stderr[-300:].decode(errors='replace')}"
        )
    paths = sorted(directory.glob("candidate_*.jpg"))
    candidates = [
        {"t_ms": int(index * 1000 / fps), "path": str(path)}
        for index, path in enumerate(paths)
    ]
    return candidates, directory


def _change_scores(candidates: list[dict]) -> list[dict]:
    scored = []
    previous = None
    for item in candidates:
        image = Image.open(item["path"]).convert("L")
        if previous is not None:
            diff = ImageChops.difference(previous, image)
            score = sum(diff.getdata()) / (diff.width * diff.height)
            scored.append({
                "t_ms": (previous_t + item["t_ms"]) // 2,
                "score": float(score),
            })
        previous = image
        previous_t = item["t_ms"]
    return scored


def _pick_peaks(
    scored: list[dict], count: int, min_gap_ms: int
) -> list[dict]:
    picked = []
    for item in sorted(scored, key=lambda row: -row["score"]):
        if any(abs(item["t_ms"] - other["t_ms"]) < min_gap_ms for other in picked):
            continue
        picked.append(item)
        if len(picked) >= count:
            break
    return sorted(picked, key=lambda row: row["t_ms"])


def _extract_frame(video: str | Path, t_ms: int, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{t_ms / 1000:.3f}", "-i", str(video),
            "-frames:v", "1", "-vf", "scale=1280:-2", "-q:v", "3",
            str(output),
        ],
        capture_output=True, timeout=180,
    )
    if result.returncode != 0 or not output.is_file():
        raise RuntimeError(
            f"ffmpeg frame extraction failed at {t_ms}ms: "
            f"{result.stderr[-200:].decode(errors='replace')}"
        )


def select_motion_frames(
    video: str | Path,
    shots: list[tuple[int, int]],
    output_dir: str | Path,
    *,
    per_shot: int = 1,
    fps: float = 2.0,
) -> list[dict]:
    candidates, temp_dir = _extract_candidates(video, fps=fps)
    scored = _change_scores(candidates)
    output_dir = Path(output_dir)
    selected = []
    try:
        for shot_index, (start, end) in enumerate(shots):
            span = max(1, end - start)
            margin = max(100, span // 20)
            inside = [
                item for item in scored
                if start + margin <= item["t_ms"] <= end - margin
            ]
            peaks = _pick_peaks(
                inside, max(1, per_shot), max(250, span // 8)
            )
            for peak_index, peak in enumerate(peaks):
                path = (
                    output_dir
                    / f"motion_s{shot_index + 1:03d}_{peak_index + 1}_"
                      f"{peak['t_ms']}ms.jpg"
                )
                _extract_frame(video, peak["t_ms"], path)
                selected.append({
                    "t_ms": peak["t_ms"],
                    "shot_start_ms": start,
                    "shot_end_ms": end,
                    "score": peak["score"],
                    "path": str(path),
                })
    finally:
        import shutil

        shutil.rmtree(temp_dir, ignore_errors=True)
    return selected


def write_motion_manifest(
    video: str | Path,
    shots: list[tuple[int, int]],
    output_dir: str | Path,
    *,
    per_shot: int = 1,
    fps: float = 2.0,
) -> Path:
    video = Path(video).resolve()
    output_dir = Path(output_dir).resolve()
    frames = select_motion_frames(
        video, shots, output_dir, per_shot=per_shot, fps=fps
    )
    manifest = {
        "version": 1,
        "source": str(video),
        "per_shot": per_shot,
        "fps": fps,
        "frames": [
            {
                "frame_id": f"m{index:04d}",
                "t_ms": frame["t_ms"],
                "shot_start_ms": frame["shot_start_ms"],
                "shot_end_ms": frame["shot_end_ms"],
                "motion_score": frame["score"],
                "path": frame["path"],
            }
            for index, frame in enumerate(frames, start=1)
        ],
    }
    path = output_dir / f"{video.stem}.motion_manifest.json"
    path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def manifest_for_path(
    video: str | Path,
    output_dir: str | Path,
    *,
    per_shot: int = 1,
    fps: float = 2.0,
) -> Path:
    from svaf_extract import detect_shots
    from online_reader import get_video_info

    video = Path(video)
    info = get_video_info(str(video))
    duration = int(info.get("duration_ms") or 0)
    if duration <= 0:
        raise ValueError("could not determine video duration")
    shots = detect_shots(str(video), duration)
    return write_motion_manifest(
        video,
        [(shot.start_ms, shot.end_ms) for shot in shots],
        output_dir,
        per_shot=per_shot,
        fps=fps,
    )
