"""SVAF v2 ingest: shots, word ASR, OCR tracks, audio events, optional vision.

Profiles:
  fast     - shots + ASR + 1 OCR frame/shot
  balanced - plus audio events + 2 OCR frames/shot + vision when a key exists
  max      - plus diarization + 3 OCR frames/shot + vision when a key exists
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from online_reader import get_ffmpeg_input, get_video_info
from svaf_converter import DEFAULT_OUTPUT_DIR, _auto_output_name
from svaf_extract import (
    ExtractorUnavailable,
    Shot,
    detect_audio_events,
    detect_shots,
    diarize_words,
    ocr_shot,
    transcribe_words,
)
from svaf_store import EvidenceRef, SVAFStore, StoreError

PROFILES = ("fast", "balanced", "max")
_OCR_FRAMES = {"fast": 1, "balanced": 2, "max": 3}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_index_path(output_dir: Path, input_str: str) -> Path:
    name = _auto_output_name(input_str).removesuffix(".svaf.json")
    candidate = output_dir / f"{name}.svaf"
    if not candidate.exists():
        return candidate
    digest = hashlib.sha1(input_str.encode("utf-8")).hexdigest()[:8]
    return output_dir / f"{name}_{digest}.svaf"


def _interval_for(intervals: list[tuple[int, int, int]], t_ms: int) -> int:
    import bisect

    starts = [item[0] for item in intervals]
    i = max(0, min(bisect.bisect_right(starts, t_ms) - 1, len(intervals) - 1))
    return intervals[i][2]


def _overlap_speaker(turns: list[dict], start: int, end: int) -> str | None:
    best = None
    best_overlap = 0
    for turn in turns:
        overlap = min(end, turn["t_end_ms"]) - max(start, turn["t_start_ms"])
        if overlap > best_overlap:
            best_overlap = overlap
            best = turn["speaker"]
    return best


def ingest_v2(
    input_str: str,
    output_dir: str | Path | None = None,
    *,
    profile: str = "fast",
    skip_vision: bool = False,
    asr_model: str | None = None,
    vision_api_key: str | None = None,
) -> dict:
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile}")
    out_dir = Path(output_dir or DEFAULT_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    store = None
    src_path, is_temp = get_ffmpeg_input(input_str)
    try:
        info = get_video_info(src_path)
        duration = int(info.get("duration_ms") or 0)
        if duration <= 0:
            raise StoreError("could not determine video duration")
        source_sha = _sha256_file(Path(src_path)) if not str(src_path).startswith("http") else None
        db_path = _unique_index_path(out_dir, input_str)
        store = SVAFStore.create(
            db_path,
            source_path=input_str,
            duration_ms=duration,
            duration_source="probe",
            source_sha256=source_sha,
            fps=None,
            width=info.get("width"),
            height=info.get("height"),
        )
        run = store.create_run(
            profile=profile,
            config={
                "profile": profile,
                "skip_vision": skip_vision,
                "asr_model": asr_model,
                "ocr_frames": _OCR_FRAMES[profile],
            },
        )
        warnings: list[str] = []
        try:
            shots = detect_shots(src_path, duration)
        except Exception as exc:
            warnings.append(f"shot detection failed: {exc}")
            shots = [Shot(0, duration)]

        interval_ids: list[tuple[int, int, int]] = []
        for shot in shots:
            interval_ids.append(
                (shot.start_ms, shot.end_ms, store.add_interval(
                    shot.start_ms, shot.end_ms, run_id=run, kind="shot"
                ))
            )

        # ── ASR / diarization ────────────────────────────────────────────────
        words: list[dict] = []
        try:
            words = transcribe_words(src_path, model_size=asr_model)
            asr_status = "complete" if words else "empty"
        except ExtractorUnavailable as exc:
            warnings.append(str(exc))
            asr_status = "skipped"

        turns: list[dict] = []
        if profile == "max":
            try:
                turns = diarize_words(src_path)
            except ExtractorUnavailable as exc:
                warnings.append(str(exc))

        for word in words:
            start, end = word["t_start_ms"], word["t_end_ms"]
            speaker = _overlap_speaker(turns, start, end) if turns else None
            payload = {
                "text": word["text"],
                "language": word.get("language", "unknown"),
                "speaker": speaker,
            }
            store.add_observation(
                _interval_for(interval_ids, start),
                media_id=store.media_id, run_id=run,
                raw_t_start_ms=start, raw_t_end_ms=end,
                modality="speech", kind="word", payload=payload,
                confidence=max(0.0, min(float(word.get("confidence") or 0.5), 1.0)),
                confidence_kind="model_score",
                extractor="faster-whisper", extractor_version="1.2",
                model=asr_model or os.environ.get("SVAF_ASR_MODEL", "tiny"),
                time_precision="point" if start == end else "range",
                evidence=[EvidenceRef(modality="speech", t_start_ms=start, t_end_ms=end)],
            )

        # ── OCR tracks ───────────────────────────────────────────────────────
        ocr_skipped = False
        text_by_shot: dict[int, tuple[Shot, list[dict]]] = {}
        for shot, (_, _, interval_id) in zip(shots, interval_ids):
            try:
                observations = ocr_shot(
                    src_path, shot, frames=_OCR_FRAMES[profile]
                )
            except ExtractorUnavailable as exc:
                warnings.append(str(exc))
                ocr_skipped = True
                break
            text_by_shot[interval_id] = (shot, observations)

        if not ocr_skipped:
            for interval_id, (shot, observations) in text_by_shot.items():
                grouped: dict[str, list[dict]] = {}
                for obs in observations:
                    key = " ".join(str(obs["text"]).casefold().split())
                    grouped.setdefault(key, []).append(obs)
                text_count = 0
                for samples in grouped.values():
                    best = max(samples, key=lambda item: item.get("confidence") or 0.0)
                    text_count += 1
                    store.add_observation(
                        interval_id,
                        media_id=store.media_id, run_id=run,
                        raw_t_start_ms=shot.start_ms, raw_t_end_ms=shot.end_ms,
                        modality="text", kind="text_track",
                        payload={
                            "text": best["text"],
                            "engine": best.get("engine"),
                            "bbox": best.get("bbox"),
                            "samples": len(samples),
                        },
                        confidence=max(0.0, min(float(best.get("confidence") or 0.5), 1.0)),
                        confidence_kind="model_score",
                        extractor=str(best.get("engine") or "ocr"),
                        extractor_version="3",
                        evidence=[EvidenceRef(
                            modality="text", t_start_ms=best["t_ms"], t_end_ms=best["t_ms"],
                            bbox=best.get("bbox"), coord_space="pixel@1280",
                        )],
                    )
                store.add_coverage_segment(
                    run_id=run, layer="text", t_start_ms=shot.start_ms,
                    t_end_ms=shot.end_ms,
                    status="complete" if text_count else "empty",
                    observations_n=text_count,
                    extractor="ocr",
                )
        else:
            store.add_coverage_segment(
                run_id=run, layer="text", t_start_ms=0, t_end_ms=duration,
                status="skipped", reason="OCR unavailable",
            )

        # ── Audio events (balanced/max) ──────────────────────────────────────
        if profile in ("balanced", "max"):
            try:
                events = detect_audio_events(src_path, duration)
                for event in events:
                    store.add_observation(
                        _interval_for(interval_ids, event["t_start_ms"]),
                        media_id=store.media_id, run_id=run,
                        raw_t_start_ms=event["t_start_ms"], raw_t_end_ms=event["t_end_ms"],
                        modality="audio", kind=event["kind"], payload=event,
                        confidence=0.8, confidence_kind="heuristic",
                        extractor="ffmpeg-silencedetect", extractor_version="1",
                        evidence=[EvidenceRef(
                            modality="audio", t_start_ms=event["t_start_ms"],
                            t_end_ms=event["t_end_ms"],
                        )],
                    )
                store.add_coverage_segment(
                    run_id=run, layer="audio", t_start_ms=0, t_end_ms=duration,
                    status="complete" if events else "empty",
                    observations_n=len(events), extractor="ffmpeg-silencedetect",
                )
            except ExtractorUnavailable as exc:
                warnings.append(str(exc))
                store.add_coverage_segment(
                    run_id=run, layer="audio", t_start_ms=0, t_end_ms=duration,
                    status="skipped", reason=str(exc),
                )
        else:
            store.add_coverage_segment(
                run_id=run, layer="audio", t_start_ms=0, t_end_ms=duration,
                status="skipped", reason=f"profile {profile}",
            )

        # ── Coverage for speech / OCR / visual / metadata ────────────────────
        for shot, (_, _, interval_id) in zip(shots, interval_ids):
            store.add_coverage_segment(
                run_id=run, layer="speech", t_start_ms=shot.start_ms,
                t_end_ms=shot.end_ms,
                status=asr_status,
                observations_n=sum(
                    1 for word in words
                    if shot.start_ms <= word["t_start_ms"] < shot.end_ms
                ),
                reason=None if asr_status != "skipped" else "ASR unavailable",
            )
        store.add_coverage_segment(
            run_id=run, layer="metadata", t_start_ms=0, t_end_ms=duration,
            status="complete", observations_n=1, extractor="ffprobe",
        )
        store.add_coverage_segment(
            run_id=run, layer="graph", t_start_ms=0, t_end_ms=duration,
            status="skipped", reason="graph extraction is a later wave",
        )

        visual_status = "skipped"
        vision_key = vision_api_key or os.environ.get("SVAF_VISION_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
        if profile in ("balanced", "max") and not skip_vision and vision_key:
            try:
                from svaf_pipeline import run_vision_layer

                import asyncio

                analyses = asyncio.run(run_vision_layer(
                    src_path, [shot.start_ms for shot in shots], vision_key,
                    os.environ.get("SVAF_VISION_MODEL", "claude-haiku-4-5-20251001"),
                ))
                found = 0
                for analysis in analyses:
                    if not analysis.description:
                        continue
                    found += 1
                    store.add_observation(
                        _interval_for(interval_ids, analysis.t_ms),
                        media_id=store.media_id, run_id=run,
                        raw_t_start_ms=analysis.t_ms, raw_t_end_ms=analysis.t_ms,
                        modality="visual", kind="description",
                        payload={
                            "description": analysis.description,
                            "tags": analysis.tags,
                            "motion_intensity": analysis.motion_intensity,
                            "onscreen_text": analysis.onscreen_text,
                        },
                        confidence=0.6, confidence_kind="model_score",
                        extractor="vision", extractor_version="1",
                        time_precision="point",
                        evidence=[EvidenceRef(modality="visual", t_start_ms=analysis.t_ms,
                                              t_end_ms=analysis.t_ms)],
                    )
                visual_status = "complete" if found else "empty"
            except Exception as exc:
                warnings.append(f"vision failed: {exc}")
                visual_status = "error"
        if visual_status == "skipped":
            store.add_coverage_segment(
                run_id=run, layer="visual", t_start_ms=0, t_end_ms=duration,
                status="skipped", reason="vision disabled or no key",
            )
        else:
            for shot in shots:
                store.add_coverage_segment(
                    run_id=run, layer="visual", t_start_ms=shot.start_ms,
                    t_end_ms=shot.end_ms, status=visual_status,
                )

        store.finish_run(run, "ready")
        json_path = store.export_v1_json(db_path.with_suffix(".svaf.json"))
        result = {
            "status": "success",
            "profile": profile,
            "svaf_path": str(db_path),
            "json_path": str(json_path),
            "duration": duration,
            "shots": len(shots),
            "words": len(words),
            "counts": store.counts(),
            "coverage": store.coverage_summary(),
            "warnings": warnings,
        }
        store.close()
        store = None
        return result
    finally:
        if store is not None:
            store.close()
        if is_temp:
            import shutil

            shutil.rmtree(os.path.dirname(src_path), ignore_errors=True)
