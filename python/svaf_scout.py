"""SVAF v4 scout coordination: segment planning, external claim/finish/status.

External helpers claim and finish only ``mode="external"`` scout jobs. Done
finishes are coerced to ``partial`` unless every planned layer is fully
covered across the segment span; budgets are enforced by the protocol layer
and the store's atomic usage accounting.
"""

from __future__ import annotations

from svaf_digest import make_digest
from svaf_protocol import (
    ProtocolError,
    _coverage_duration,
    _load_digest,
    _open_store,
    coverage_view,
    map_index,
)
from svaf_store import SVAFStore, StoreError

DEFAULT_JOB_BUDGET = {
    "rounds": 40,
    "media_items": 64,
    "audio_ms": 120000,
    "tokens": 200000,
    "seconds": 900,
    "cost_usd": None,
}
DEFAULT_SEGMENT_BUDGET = {
    "rounds": 12,
    "media_items": 8,
    "audio_ms": 30000,
    "tokens": 50000,
    "seconds": 180,
    "cost_usd": None,
}
DEFAULT_GRANULARITY = {
    "visual": "shots@1",
    "audio": "continuous",
    "text": "shots@1",
}

_LAYERS = ("visual", "audio", "text")
_MODES = ("external", "runner")
_PRESETS = ("brief", "rich")
_FINISH_STATUSES = ("done", "partial", "failed")
_PROGRESS_KEYS = ("queued", "claimed", "done", "partial", "failed")


def plan_segments(
    shots: list[tuple[int, int]],
    duration_ms: int,
    *,
    min_ms: int = 60_000,
    max_ms: int = 120_000,
) -> list[tuple[int, int]]:
    """Plan contiguous scout segments covering ``[0, duration_ms)``."""
    duration = max(0, int(duration_ms))
    if duration <= 0:
        return []
    min_ms = int(min_ms)
    max_ms = int(max_ms)
    if min_ms <= 0 or max_ms <= 0:
        raise ProtocolError("invalid", "min_ms and max_ms must be positive")

    clipped: list[tuple[int, int]] = []
    for item in shots or []:
        try:
            start, end = int(item[0]), int(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        start = max(0, start)
        end = min(duration, end)
        if end > start:
            clipped.append((start, end))

    if not clipped:
        return [
            (i * 60_000, min(duration, (i + 1) * 60_000))
            for i in range((duration + 59_999) // 60_000)
        ]

    clipped.sort()
    clipped[0] = (0, clipped[0][1])
    clipped[-1] = (clipped[-1][0], duration)

    segments: list[tuple[int, int]] = []
    cur_start: int | None = None
    cur_end = 0
    for start, end in clipped:
        if cur_start is None:
            cur_start, cur_end = start, end
        elif end - cur_start > max_ms:
            segments.append((cur_start, cur_end))
            cur_start, cur_end = start, end
        else:
            cur_end = end
        if cur_end - cur_start >= min_ms:
            segments.append((cur_start, cur_end))
            cur_start = None
    if cur_start is not None:
        segments.append((cur_start, duration))
    return segments


def _load_or_make_digest(store: SVAFStore) -> dict:
    digest = _load_digest(store)
    if digest:
        return digest
    media_path = str((store.media or {}).get("path") or "")
    if not media_path:
        return {}
    return make_digest(store, media_path)


def _normalize_budget(budget: object) -> dict:
    if budget is None:
        budget = {}
    if not isinstance(budget, dict):
        raise ProtocolError("invalid", "budget must be an object")
    job_part = budget.get("job") or {}
    seg_part = budget.get("segment") or {}
    if not isinstance(job_part, dict) or not isinstance(seg_part, dict):
        raise ProtocolError("invalid", "budget.job and budget.segment must be objects")
    return {
        "job": {**DEFAULT_JOB_BUDGET, **job_part},
        "segment": {**DEFAULT_SEGMENT_BUDGET, **seg_part},
    }


def _plan_spans(
    segments: object, digest: dict, duration: int
) -> list[tuple[int, int]]:
    if duration <= 0:
        raise ProtocolError("invalid", "media has no duration")
    if segments == "all":
        items = ((digest.get("shots") or {}).get("items")) or []
        pairs: list[tuple[int, int]] = []
        for item in items:
            try:
                start, end = int(item[0]), int(item[1])
            except (TypeError, ValueError, IndexError):
                continue
            pairs.append((start, end))
        return plan_segments(pairs, duration)
    if not isinstance(segments, (list, tuple)) or not segments:
        raise ProtocolError(
            "invalid", "segments must be 'all' or a non-empty list of spans"
        )
    spans: list[tuple[int, int]] = []
    for item in segments:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ProtocolError("invalid", f"invalid segment span: {item!r}")
        raw_start, raw_end = item
        if (
            isinstance(raw_start, bool)
            or isinstance(raw_end, bool)
            or not isinstance(raw_start, int)
            or not isinstance(raw_end, int)
        ):
            raise ProtocolError("invalid", f"invalid segment span: {item!r}")
        if not (0 <= raw_start < raw_end <= duration):
            raise ProtocolError(
                "invalid",
                f"segment span {raw_start}-{raw_end} outside [0, {duration}]",
            )
        spans.append((raw_start, raw_end))
    return spans


def start_job(
    index: str,
    *,
    mode: str = "external",
    preset: str = "brief",
    layers: list[str] | None = None,
    granularity: dict | None = None,
    segments: str | list[tuple[int, int]] = "all",
    budget: dict | None = None,
) -> dict:
    """Create a persistent scout job and its planned segments."""
    if mode not in _MODES:
        raise ProtocolError("invalid", f"invalid scout mode: {mode}")
    if preset not in _PRESETS:
        raise ProtocolError("invalid", f"invalid scout preset: {preset}")
    if granularity is not None and not isinstance(granularity, dict):
        raise ProtocolError("invalid", "granularity must be an object")
    normalized_budget = _normalize_budget(budget)

    store = _open_store(index)
    try:
        digest = _load_or_make_digest(store)
        duration = _coverage_duration(store)
        probe = digest.get("probe") or {}
        has_audio = bool(probe.get("audio"))

        if layers is None:
            planned = ["visual"] + (["audio"] if has_audio else [])
        else:
            if not isinstance(layers, (list, tuple)) or not layers:
                raise ProtocolError("invalid", "layers must be a non-empty list")
            planned = [str(layer) for layer in layers]
            for layer in planned:
                if layer not in _LAYERS:
                    raise ProtocolError("invalid", f"unsupported layer: {layer}")
            if len(set(planned)) != len(planned):
                raise ProtocolError("invalid", "duplicate layers")
            if "audio" in planned and not has_audio:
                raise ProtocolError(
                    "invalid", "audio layer requested for a video without audio"
                )

        merged_granularity = {**DEFAULT_GRANULARITY, **(granularity or {})}
        planned_granularity = {
            layer: merged_granularity[layer]
            for layer in planned
            if layer in merged_granularity
        }
        spans = _plan_spans(segments, digest, duration)

        shots_info = digest.get("shots") or {}
        items = shots_info.get("items") or []
        shots_n = shots_info.get("n")
        shots_n = int(shots_n) if shots_n is not None else len(items)
        plan = {
            "preset": preset,
            "layers": planned,
            "granularity": planned_granularity,
            "shots": shots_n,
        }
        try:
            job_id = store.scout_create_job(
                mode=mode,
                preset=preset,
                layers=planned,
                granularity=planned_granularity,
                plan=plan,
                budget=normalized_budget,
            )
            created = store.scout_add_segments(job_id, spans)
        except StoreError as exc:
            raise ProtocolError("invalid", str(exc)) from exc
    finally:
        store.close()

    return {
        "status": "success",
        "job_id": job_id,
        "mode": mode,
        "preset": preset,
        "layers": planned,
        "granularity": planned_granularity,
        "budget": normalized_budget,
        "segments": [
            {
                "segment_id": seg["segment_id"],
                "t_start_ms": seg["t_start_ms"],
                "t_end_ms": seg["t_end_ms"],
            }
            for seg in created
        ],
    }


def claim_segment(
    index: str,
    job_id: str,
    *,
    worker_id: str,
    perceiver: str = "unknown",
    skill_version: str | None = None,
    lease_ms: int = 120_000,
) -> dict | None:
    """Claim the next external segment and build its focus map."""
    store = _open_store(index)
    try:
        try:
            claim = store.scout_claim_segment(
                job_id,
                worker_id=worker_id,
                mode="external",
                lease_ms=lease_ms,
                perceiver=perceiver,
                skill_version=skill_version,
            )
        except StoreError as exc:
            raise ProtocolError("not_found", str(exc)) from exc
    finally:
        store.close()
    if claim is None:
        return None
    segment = claim["segment"]
    segment_map = map_index(
        index,
        run_id=claim["run_id"],
        focus=(int(segment["t_start_ms"]), int(segment["t_end_ms"])),
        preset=claim["preset"],
        token_budget=1500,
    )
    return {
        "job_id": claim["job_id"],
        "mode": "external",
        "preset": claim["preset"],
        "layers": claim["layers"],
        "granularity": claim["granularity"],
        "budget": claim["budget"],
        "segment": segment,
        "run_id": claim["run_id"],
        "segment_map": segment_map,
    }


def _segment_incomplete_layers(
    store: SVAFStore, job: dict, start: int, end: int
) -> list[str]:
    coverage = coverage_view(store)
    bad: list[str] = []
    for layer in job["layers"]:
        gaps = (coverage.get(layer) or {}).get("gaps") or []
        if any(int(gap[1]) > start and int(gap[0]) < end for gap in gaps):
            bad.append(layer)
    return bad


def finish_segment(
    index: str,
    job_id: str,
    segment_id: str,
    *,
    status: str = "done",
    summary: dict | None = None,
) -> dict:
    """Finish one segment, coercing ``done`` to ``partial`` on coverage gaps."""
    if status not in _FINISH_STATUSES:
        raise ProtocolError("invalid", f"invalid scout segment status: {status}")
    if summary is not None and not isinstance(summary, dict):
        raise ProtocolError("invalid", "summary must be an object")

    store = _open_store(index)
    try:
        try:
            job = store.scout_get_job(job_id)
        except StoreError as exc:
            raise ProtocolError("not_found", str(exc)) from exc
        segment = next(
            (
                seg for seg in job["segments"]
                if seg["segment_id"] == segment_id
            ),
            None,
        )
        if segment is None:
            raise ProtocolError(
                "not_found", f"unknown scout segment: {segment_id}"
            )

        final_status = status
        final_summary = summary
        coerced = False
        if status == "done":
            bad = _segment_incomplete_layers(
                store,
                job,
                int(segment["t_start_ms"]),
                int(segment["t_end_ms"]),
            )
            if bad:
                coerced = True
                final_status = "partial"
                final_summary = {
                    **(summary or {}),
                    "reason": f"planned layers incomplete: {', '.join(bad)}",
                }

        try:
            updated = store.scout_finish_segment(
                job_id, segment_id, status=final_status, summary=final_summary
            )
        except StoreError as exc:
            raise ProtocolError("not_found", str(exc)) from exc

        statuses = [seg["status"] for seg in updated["segments"]]
        if not any(st in ("queued", "claimed") for st in statuses):
            job_state = "done" if all(st == "done" for st in statuses) else "partial"
            store.scout_update_job(job_id, status=job_state, finished=True)
            updated = store.scout_get_job(job_id)

        updated_segment = next(
            seg for seg in updated["segments"] if seg["segment_id"] == segment_id
        )
    finally:
        store.close()

    reason = final_summary.get("reason") if coerced else None
    return {
        "job_id": job_id,
        "segment_id": segment_id,
        "status": final_status,
        "coerced": coerced,
        "reason": reason,
        "segment": updated_segment,
        "job_status": updated["status"],
    }


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def job_status(index: str, job_id: str) -> dict:
    """Return job, its segments, progress counts and per-layer coverage ratios."""
    store = _open_store(index)
    try:
        try:
            job = store.scout_get_job(job_id)
        except StoreError as exc:
            raise ProtocolError("not_found", str(exc)) from exc
        overall = coverage_view(store)
    finally:
        store.close()

    segments = job["segments"]
    progress = {key: 0 for key in _PROGRESS_KEYS}
    for seg in segments:
        state = seg["status"]
        if state in progress:
            progress[state] += 1

    spans = _merge_intervals([
        (int(seg["t_start_ms"]), int(seg["t_end_ms"])) for seg in segments
    ])
    total_ms = sum(end - start for start, end in spans)
    coverage: dict[str, dict] = {}
    for layer in job["layers"]:
        gaps = (overall.get(layer) or {}).get("gaps") or []
        gap_ms = 0
        for gap_start, gap_end in gaps:
            gap_start, gap_end = int(gap_start), int(gap_end)
            for start, end in spans:
                overlap = min(end, gap_end) - max(start, gap_start)
                if overlap > 0:
                    gap_ms += overlap
        ratio = (total_ms - gap_ms) / total_ms if total_ms > 0 else 0.0
        coverage[layer] = {
            "complete_ratio": float(max(0.0, min(1.0, ratio))),
        }
    return {
        "job": job,
        "segments": segments,
        "progress": progress,
        "coverage": coverage,
    }
