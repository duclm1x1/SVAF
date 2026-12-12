"""Agent-provided vision: manifest request and replay response.

SVAF cannot call the AI agent that is reading the video, so the agent fills the
vision layer through a small file contract:

1. ``vision-manifest`` extracts one frame per shot and writes a JSON request
   with timestamps, frame paths and the expected response schema.
2. The agent reads those frames with its own vision model and writes a reply
   (``frames`` with ``t_ms`` + ``description`` + tags).
3. ``ingest-v2 --vision-replay reply.json`` turns that reply into visual
   observations, evidence and coverage.

This is the same request/response shape an MCP tool would expose, but it works
with any agent that can read local files and images.
"""

from __future__ import annotations

import bisect
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

MANIFEST_VERSION = 1
DEFAULT_PROMPT = (
    "Describe each frame in 1-2 sentences. Read visible on-screen text "
    "exactly. List 3-5 content tags and estimate motion intensity 0.0-1.0. "
    "Reply as JSON: {\"frames\":[{\"t_ms\":0,\"description\":\"...\","
    "\"tags\":[\"...\"],\"onscreen_text\":[\"...\"],"
    "\"motion_intensity\":0.0}]}"
)


@dataclass
class VisionReplay:
    frames: list[dict] = field(default_factory=list)
    model: str | None = None
    source: str | None = None


def _frame_timestamps(
    shots: list[tuple[int, int]], frames_per_shot: int
) -> list[tuple[int, int, int]]:
    frames_per_shot = max(1, int(frames_per_shot))
    rows: list[tuple[int, int, int]] = []
    for start, end in shots:
        span = max(1, end - start)
        for index in range(frames_per_shot):
            t_ms = start + round(span * (index + 1) / (frames_per_shot + 1))
            rows.append((t_ms, start, end))
    return rows


def write_vision_manifest(
    media_path: str | Path,
    shots: list[tuple[int, int]],
    output_dir: str | Path,
    *,
    duration_ms: int,
    frames_per_shot: int = 1,
    width: int = 1280,
) -> Path:
    media_path = Path(media_path).resolve()
    output_dir = Path(output_dir).resolve()
    manifest_path = output_dir / f"{media_path.stem}.vision_manifest.json"
    frame_dir = output_dir / f"{media_path.stem}.vision_frames"
    frame_dir.mkdir(parents=True, exist_ok=True)

    frames = []
    for index, (t_ms, shot_start, shot_end) in enumerate(
        _frame_timestamps(shots, frames_per_shot), start=1
    ):
        frame_path = frame_dir / f"frame_{index:04d}_{t_ms}ms.jpg"
        result = subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{t_ms / 1000:.3f}", "-i", str(media_path),
                "-frames:v", "1", "-vf", f"scale={width}:-2",
                "-q:v", "3", str(frame_path),
            ],
            capture_output=True, timeout=120,
        )
        if result.returncode != 0 or not frame_path.is_file():
            raise RuntimeError(
                f"could not extract frame at {t_ms}ms: "
                f"{result.stderr[-200:].decode(errors='replace')}"
            )
        frames.append({
            "frame_id": f"f{index:04d}",
            "t_ms": int(t_ms),
            "shot_start_ms": int(shot_start),
            "shot_end_ms": int(shot_end),
            "path": str(frame_path),
        })

    manifest = {
        "version": MANIFEST_VERSION,
        "source": str(media_path),
        "duration_ms": int(duration_ms),
        "prompt": DEFAULT_PROMPT,
        "response_schema": {
            "frames": [{
                "t_ms": 0,
                "description": "string",
                "tags": ["string"],
                "onscreen_text": ["string"],
                "motion_intensity": 0.0,
            }],
            "model": "optional string",
        },
        "frames": frames,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return manifest_path


def _normalize_text(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def load_vision_replay(path: str | Path) -> VisionReplay:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read vision replay: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"vision replay is not valid JSON: {exc}") from exc

    if isinstance(data, list):
        raw_frames = data
        meta: dict = {}
    elif isinstance(data, dict):
        raw_frames = data.get("frames")
        meta = data
    else:
        raise ValueError("vision replay must be a list or an object with frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        raise ValueError("vision replay has no frames")

    frames = []
    for index, item in enumerate(raw_frames):
        if not isinstance(item, dict):
            raise ValueError(f"vision replay frame {index} is not an object")
        try:
            t_ms = int(item["t_ms"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"vision replay frame {index} needs t_ms") from exc
        description = str(item.get("description") or "").strip()
        if not description:
            raise ValueError(
                f"vision replay frame {index} needs a description"
            )
        try:
            motion = float(item.get("motion_intensity") or 0.0)
        except (TypeError, ValueError):
            motion = 0.0
        frames.append({
            "t_ms": max(0, t_ms),
            "description": description,
            "tags": _normalize_text(item.get("tags")),
            "onscreen_text": _normalize_text(item.get("onscreen_text")),
            "motion_intensity": max(0.0, min(1.0, motion)),
        })
    frames.sort(key=lambda frame: frame["t_ms"])
    return VisionReplay(
        frames=frames,
        model=str(meta.get("model") or "") or None,
        source=str(meta.get("source") or "") or None,
    )


def apply_vision_replay(
    store,
    replay_path: str | Path,
    *,
    run_id: int | None = None,
) -> dict:
    """Apply an agent replay to an existing store without re-ingesting."""
    from svaf_store import EvidenceRef

    replay = load_vision_replay(replay_path)
    resolved = store._resolve_run_id(run_id)
    if resolved is None:
        raise ValueError("store has no ready run")
    intervals = store.intervals(run_id=resolved)
    if not intervals:
        duration = int(store.media.get("duration_ms") or 0)
        intervals = [{"id": None, "start_ms": 0, "end_ms": duration}]
    with store._lock, store._conn:
        old_ids = [
            int(row["id"]) for row in store._conn.execute(
                "SELECT id FROM observations WHERE media_id = ? AND run_id = ?"
                " AND modality = 'visual' AND extractor = 'agent-vision'",
                (store.media_id, resolved),
            ).fetchall()
        ]
        for observation_id in old_ids:
            store._conn.execute(
                "DELETE FROM observation_evidence WHERE observation_id = ?",
                (observation_id,),
            )
            store._conn.execute(
                "DELETE FROM event_observations WHERE observation_id = ?",
                (observation_id,),
            )
            store._conn.execute(
                "DELETE FROM observations WHERE id = ?", (observation_id,)
            )
        store._conn.execute(
            "DELETE FROM coverage_segments WHERE run_id = ? AND layer = 'visual'",
            (resolved,),
        )
    starts = [item["start_ms"] for item in intervals]
    model = replay.model or "agent"
    by_interval: dict[int, list[dict]] = {}
    for frame in replay.frames:
        index = max(
            0,
            min(
                bisect.bisect_right(starts, frame["t_ms"]) - 1,
                len(intervals) - 1,
            ),
        )
        key = index
        by_interval.setdefault(key, []).append(frame)
    written = 0
    for index, interval in enumerate(intervals):
        frames = by_interval.get(index, [])
        interval_id = interval.get("id")
        if interval_id is not None:
            for frame in frames:
                written += 1
                store.add_observation(
                    interval_id,
                    media_id=store.media_id, run_id=resolved,
                    raw_t_start_ms=frame["t_ms"], raw_t_end_ms=frame["t_ms"],
                    modality="visual", kind="description",
                    payload={
                        "description": frame["description"],
                        "tags": frame["tags"],
                        "motion_intensity": frame["motion_intensity"],
                        "onscreen_text": frame["onscreen_text"],
                        "provider": "agent-replay",
                    },
                    confidence=0.6, confidence_kind="model_score",
                    extractor="agent-vision", extractor_version="1",
                    model=model, time_precision="point",
                    evidence=[EvidenceRef(
                        modality="visual", t_start_ms=frame["t_ms"],
                        t_end_ms=frame["t_ms"],
                    )],
                )
        store.add_coverage_segment(
            run_id=resolved, layer="visual",
            t_start_ms=interval["start_ms"], t_end_ms=interval["end_ms"],
            status="partial" if frames else "missing",
            sampled_ms=(
                min(interval["end_ms"] - interval["start_ms"],
                    len(frames) * 33)
                if frames else 0
            ),
            observations_n=len(frames),
            extractor="agent-vision" if frames else None,
            reason=None if frames else "no agent frame for interval",
        )
    store.index_search(resolved)
    return {
        "run_id": resolved,
        "frames_applied": written,
        "intervals": len(intervals),
        "coverage": store.coverage_summary()["visual"],
        "verification": store.verify_graph(),
    }
