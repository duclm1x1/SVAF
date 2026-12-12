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

import cv2
import numpy as np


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
    """Dense optical-flow magnitude between consecutive candidates.

    Flow ignores fades and static pause/map screens, which mean pixel
    difference scores highly.
    """
    scored = []
    previous = None
    previous_t = 0
    for item in candidates:
        image = cv2.imread(item["path"], cv2.IMREAD_GRAYSCALE)
        if image is None:
            continue
        if previous is not None:
            flow = cv2.calcOpticalFlowFarneback(
                previous, image, None,
                0.5, 3, 15, 3, 5, 1.2, 0,
            )
            magnitude = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
            scored.append({
                "t_ms": (previous_t + item["t_ms"]) // 2,
                "score": float(magnitude.mean()),
            })
        previous = image
        previous_t = item["t_ms"]
    return scored


def _pick_peaks(
    scored: list[dict], count: int, min_gap_ms: int
) -> list[dict]:
    return _rank_peaks(scored, min_gap_ms)[:count]


def _rank_peaks(scored: list[dict], min_gap_ms: int) -> list[dict]:
    picked = []
    for item in sorted(scored, key=lambda row: -row["score"]):
        if any(abs(item["t_ms"] - other["t_ms"]) < min_gap_ms for other in picked):
            continue
        picked.append(item)
    return picked


_UI_MARKERS = (
    "SET DESTINATION",
    "2D VIEW",
    "INVITE LUCIA",
    "PROGRESS",
    "BRIEF",
    "REGISTER",
    "MAP",
)


def _is_ui_frame(path: Path) -> bool:
    """Skip full-screen map/pause menus selected by HUD animation."""
    try:
        from svaf_pipeline import _get_ocr_engine, _ocr_frame

        engine = _get_ocr_engine()
        if engine is None:
            return False
        text = " ".join(
            item.text.upper() for item in _ocr_frame(str(path), 0, engine)
        )
    except Exception:
        return False
    return any(marker in text for marker in _UI_MARKERS)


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
    min_score: float = 0.05,
    skip_ui: bool = True,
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
                and item["score"] >= min_score
            ]
            ranked = _rank_peaks(inside, max(250, span // 8))
            accepted = 0
            for peak in ranked:
                path = (
                    output_dir
                    / f"motion_s{shot_index + 1:03d}_{accepted + 1}_"
                      f"{peak['t_ms']}ms.jpg"
                )
                _extract_frame(video, peak["t_ms"], path)
                if skip_ui and _is_ui_frame(path):
                    path.unlink(missing_ok=True)
                    continue
                selected.append({
                    "t_ms": peak["t_ms"],
                    "shot_start_ms": start,
                    "shot_end_ms": end,
                    "score": peak["score"],
                    "path": str(path),
                })
                accepted += 1
                if accepted >= max(1, per_shot):
                    break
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
    min_score: float = 0.05,
    skip_ui: bool = True,
) -> Path:
    video = Path(video).resolve()
    output_dir = Path(output_dir).resolve()
    frames = select_motion_frames(
        video, shots, output_dir,
        per_shot=per_shot, fps=fps, min_score=min_score, skip_ui=skip_ui,
    )
    manifest = {
        "version": 1,
        "source": str(video),
        "per_shot": per_shot,
        "fps": fps,
        "min_score": min_score,
        "skip_ui": skip_ui,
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
    min_score: float = 0.05,
    skip_ui: bool = True,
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
        min_score=min_score,
        skip_ui=skip_ui,
    )
