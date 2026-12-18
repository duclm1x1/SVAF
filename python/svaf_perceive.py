"""On-demand perception for a time window: fill skipped text/sound layers."""
from __future__ import annotations

import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from online_reader import get_ffmpeg_input
from svaf_answer import format_timestamp, parse_timestamp
from svaf_extract import ExtractorUnavailable, Shot, ocr_shots
from svaf_ingest import _FRAME_MS, _write_ocr_observations
from svaf_scan import decode_audio, probe_fps
from svaf_store import EvidenceRef

PERCEIVE_MAX_WINDOW_MS = 60_000
_ALLOWED_LAYERS = ("text", "sound")


def _merge_spans(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _subtract_spans(
    base: list[tuple[int, int]], covered: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    covered = _merge_spans(covered)
    result: list[tuple[int, int]] = []
    for start, end in _merge_spans(base):
        cursor = start
        for c_start, c_end in covered:
            if c_end <= cursor:
                continue
            if c_start >= end:
                break
            if c_start > cursor:
                result.append((cursor, min(c_start, end)))
            cursor = max(cursor, c_end)
            if cursor >= end:
                break
        if cursor < end:
            result.append((cursor, end))
    return result


def _clip_silences(
    silences: list[dict], start_ms: int, length_ms: int
) -> list[dict]:
    clipped: list[dict] = []
    for item in silences:
        if item.get("kind") != "silence":
            continue
        start = max(0, int(item["t_start_ms"]) - start_ms)
        end = min(length_ms, int(item["t_end_ms"]) - start_ms)
        if end > start:
            clipped.append({
                "kind": "silence", "t_start_ms": start, "t_end_ms": end,
            })
    return clipped


def _gap_times(start: int, end: int, frames: int) -> list[int]:
    n = max(1, int(frames))
    length = end - start
    if length < n:
        t = start + round(length * 0.5)
        return [t] if start <= t < end else []
    times: list[int] = []
    for i in range(n):
        t = start + round(length * (i + 0.5) / n)
        if start <= t < end and (not times or t != times[-1]):
            times.append(t)
    return times


def perceive_window(
    store,
    at: str | int,
    *,
    window_ms: int = 5000,
    layers: list[str] | None = None,
    frames: int = 2,
    run_id: int | None = None,
) -> dict:
    if not 0 <= window_ms <= PERCEIVE_MAX_WINDOW_MS // 2:
        raise ValueError(
            f"window_ms must be between 0 and {PERCEIVE_MAX_WINDOW_MS // 2}"
        )
    if not 1 <= frames <= 5:
        raise ValueError("frames must be between 1 and 5")
    requested = list(layers) if layers is not None else ["text", "sound"]
    selected: list[str] = []
    for name in requested:
        if name not in _ALLOWED_LAYERS:
            raise ValueError(f"unknown perceive layer: {name}")
        if name not in selected:
            selected.append(name)

    at_ms = parse_timestamp(at)
    duration = int(store.media.get("duration_ms") or 0)
    if duration <= 0:
        raise ValueError("index has no duration")
    at_ms = max(0, min(at_ms, duration))
    start = max(0, at_ms - window_ms)
    end = min(duration, at_ms + window_ms)
    if end <= start:
        raise ValueError("empty perception window")

    run = store._resolve_run_id(run_id)
    config = store.get_run_config(run)
    original_perceived = config.get("perceived_windows") or []
    perceived = list(original_perceived)
    source = str(store.media.get("path") or "")
    shot_rows = store.intervals(run_id=run)
    if not shot_rows:
        raise ValueError("index has no shot intervals")
    shots = [
        (Shot(int(row["start_ms"]), int(row["end_ms"])), int(row["id"]))
        for row in shot_rows
    ]

    warnings: list[str] = []
    now = datetime.now(timezone.utc).isoformat()
    ran_sound = False

    # Plan work from the store before resolving the source: a cached call
    # must not download social URLs or launch any extractor.
    items: list[tuple[Shot, int, int, int, list[int]]] = []
    if "text" in selected:
        for shot, interval_id in shots:
            a = max(start, shot.start_ms)
            b = min(end, shot.end_ms)
            if b <= a:
                continue
            spans = store.coverage_spans("text", a, b, run_id=run)
            gaps = [
                (int(span["t_start_ms"]), int(span["t_end_ms"]))
                for span in spans
                if span["status"] == "skipped"
            ]
            for gap_a, gap_b in gaps:
                if gap_b <= gap_a:
                    continue
                times = _gap_times(gap_a, gap_b, frames)
                if times:
                    items.append((shot, interval_id, gap_a, gap_b, times))
    sound_spans: list[tuple[int, int]] = []
    has_audio = config.get("has_audio") is not False
    if (
        "sound" in selected
        and config.get("sound") is not True
        and has_audio
    ):
        covered = _merge_spans([
            (max(start, int(window["start_ms"])),
             min(end, int(window["end_ms"])))
            for window in perceived
            if "sound" in (window.get("layers") or [])
        ])
        sound_spans = _subtract_spans([(start, end)], covered)
    ran_text = bool(items)
    attempted_text = bool(items)
    attempted_sound = bool(sound_spans)

    if items or sound_spans:
        src, is_temp = get_ffmpeg_input(source)
        try:
            if items:
                fps = probe_fps(src)
                try:
                    results = ocr_shots(
                        src,
                        [(shot, times) for shot, _iid, _a, _b, times in items],
                        fps=fps,
                    )
                except ExtractorUnavailable as exc:
                    warnings.append(f"OCR perception failed: {exc}")
                    for _shot, _iid, gap_a, gap_b, _times in items:
                        store.replace_coverage_spans(
                            run_id=run, layer="text",
                            t_start_ms=gap_a, t_end_ms=gap_b,
                            segments=[{
                                "t_start_ms": gap_a, "t_end_ms": gap_b,
                                "status": "error",
                                "reason": f"OCR failed: {exc}",
                                "extractor": "ocr",
                            }],
                        )
                else:
                    for (shot, interval_id, gap_a, gap_b, times), res in zip(
                        items, results
                    ):
                        if res.error:
                            warnings.append(f"OCR failed: {res.error}")
                            store.replace_coverage_spans(
                                run_id=run, layer="text",
                                t_start_ms=gap_a, t_end_ms=gap_b,
                                segments=[{
                                    "t_start_ms": gap_a, "t_end_ms": gap_b,
                                    "status": "error",
                                    "reason": f"OCR failed: {res.error}",
                                    "extractor": "ocr",
                                }],
                            )
                            continue
                        count = _write_ocr_observations(
                            store, run, interval_id, shot, [], res.observations
                        )
                        sampled = min(gap_b - gap_a, len(times) * _FRAME_MS)
                        store.replace_coverage_spans(
                            run_id=run, layer="text",
                            t_start_ms=gap_a, t_end_ms=gap_b,
                            segments=[{
                                "t_start_ms": gap_a, "t_end_ms": gap_b,
                                "status": "partial",
                                "sampled_ms": sampled,
                                "observations_n": count,
                                "extractor": "ocr",
                                "reason": (
                                    "sampled OCR" if count
                                    else "sampled OCR, no text"
                                ),
                            }],
                        )
                        perceived.append({
                            "start_ms": gap_a, "end_ms": gap_b,
                            "layers": ["text"], "at": now,
                        })

            for a, b in sound_spans:
                workdir = tempfile.mkdtemp(prefix="svaf_perceive_")
                try:
                    bundle = decode_audio(
                        src, workdir=workdir, start_ms=a, length_ms=b - a,
                        need_16k=False, need_32k=True, detect_silence=True,
                    )
                    from svaf_sound import detect_sound_events

                    found = detect_sound_events(
                        src, b - a, threshold=0.2, top_k=5,
                        wav_path=bundle.wav32,
                        silences=_clip_silences(bundle.silences, a, b - a),
                    )
                    for event in found:
                        t_start = max(a, min(b, a + int(event["t_start_ms"])))
                        t_end = max(a, min(b, a + int(event["t_end_ms"])))
                        if t_end <= t_start:
                            continue
                        store.add_observation(
                            None,
                            media_id=store.media_id, run_id=run,
                            raw_t_start_ms=t_start, raw_t_end_ms=t_end,
                            modality="audio", kind="sound_event",
                            payload={
                                "label": event["label"],
                                "score": event["score"],
                                "provider": "panns",
                            },
                            confidence=max(0.0, min(float(event["score"]), 1.0)),
                            confidence_kind="model_score",
                            extractor="panns", extractor_version="1",
                            model="Cnn14_mAP=0.431",
                            evidence=[EvidenceRef(
                                modality="audio", t_start_ms=t_start,
                                t_end_ms=t_end,
                            )],
                        )
                except Exception as exc:
                    warnings.append(f"sound perception failed: {exc}")
                    continue
                finally:
                    shutil.rmtree(workdir, ignore_errors=True)
                ran_sound = True
                perceived.append({
                    "start_ms": a, "end_ms": b,
                    "layers": ["sound"], "at": now,
                })
        finally:
            if is_temp:
                parent = Path(src).parent
                if parent.name.startswith("svaf_"):
                    shutil.rmtree(parent, ignore_errors=True)

    if perceived != original_perceived:
        config["perceived_windows"] = perceived
        store.update_run_config(run, config)
    if ran_text or ran_sound:
        store.index_search(run)
        store.clear_zoom_cache()

    observations = []
    offset = 0
    while True:
        page = store.observations(limit=1000, offset=offset)
        observations.extend(
            item for item in page
            if item.get("run_id") == run
            and item["modality"] in ("text", "audio")
            and item["t_start_ms"] < end and item["t_end_ms"] > start
        )
        if len(page) < 1000:
            break
        offset += len(page)

    coverage = {
        layer: store.coverage_in_range(
            start, end, layer=layer, run_id=run
        )[layer]
        for layer in ("text", "audio")
    }
    return {
        "status": "success",
        "at": format_timestamp(at_ms),
        "at_ms": at_ms,
        "window": {"start_ms": start, "end_ms": end},
        "layers": selected,
        "ran": {"text": ran_text, "sound": ran_sound},
        "cached": not attempted_text and not attempted_sound,
        "observations": observations,
        "coverage": coverage,
        "perceived_windows": perceived,
        "warnings": warnings,
    }
