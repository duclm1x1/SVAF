"""SVAF v2 ingest: shots, word ASR, subtitle/OCR text, audio, optional vision.

Profiles:
  fast     - shots + word ASR + subtitles/OCR (1 frame per shot)
  balanced - plus audio events + 2 OCR frames per shot
  max      - plus optional pyannote diarization + 3 OCR frames per shot
Vision is opt-in (``vision=True``) and capped by ``vision_max_frames``.

Every layer writes observations, evidence and segment coverage. Missing
optional extractors produce ``skipped`` coverage with a reason, never a crash
or a fabricated ``complete``.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from online_reader import get_ffmpeg_input, get_video_info
from svaf_converter import DEFAULT_OUTPUT_DIR, _auto_output_name
from svaf_extract import (
    DEFAULT_ASR_CHUNK_MS,
    ExtractorUnavailable,
    Shot,
    detect_audio_events,
    detect_shots,
    diarize_words,
    extract_subtitles,
    ocr_shot,
    transcribe_words,
)
from svaf_store import EvidenceRef, SVAFStore, StoreError

PROFILES = ("fast", "balanced", "max")
_OCR_FRAMES = {"fast": 1, "balanced": 2, "max": 3}
_FRAME_MS = 33


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_index_path(output_dir: Path, input_str: str) -> Path:
    name = _auto_output_name(input_str).removesuffix(".svaf.json")
    for i in range(1, 1000):
        suffix = "" if i == 1 else f"_{i}"
        candidate = output_dir / f"{name}{suffix}.svaf"
        projection = candidate.with_suffix(".svaf.json")
        if not candidate.exists() and not projection.exists():
            return candidate
    raise StoreError(f"too many existing indexes for {name}")


def _confidence(value: object) -> float:
    if value is None:
        return 0.5
    return max(0.0, min(float(value), 1.0))


def _interval_for(starts: list[int], intervals: list[tuple[int, int, int]], t_ms: int) -> int:
    import bisect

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


def _covered_ms(cues: list[dict], start: int, end: int) -> int:
    spans = []
    for cue in cues:
        a = max(start, cue["t_start_ms"])
        b = min(end, cue["t_end_ms"])
        if b > a:
            spans.append((a, b))
    spans.sort()
    total = 0
    cursor = start
    for a, b in spans:
        a = max(a, cursor)
        if b > a:
            total += b - a
            cursor = b
    return total


def _write_intervals(store: SVAFStore, run: int, shots: list[Shot]) -> tuple[list[int], list[tuple[int, int, int]]]:
    starts: list[int] = []
    intervals: list[tuple[int, int, int]] = []
    for shot in shots:
        interval_id = store.add_interval(
            shot.start_ms, shot.end_ms, run_id=run, kind="shot"
        )
        starts.append(shot.start_ms)
        intervals.append((shot.start_ms, shot.end_ms, interval_id))
    return starts, intervals


def _ingest_speech(
    store: SVAFStore,
    run: int,
    src_path: str,
    interval_ids: list[tuple[int, int, int]],
    *,
    profile: str,
    asr_model: str | None,
    warnings: list[str],
) -> tuple[list[dict], str, str, str | None]:
    words: list[dict] = []
    try:
        words = transcribe_words(
            src_path,
            model_size=asr_model,
            chunk_ms=int(os.environ.get("SVAF_ASR_CHUNK_MS", DEFAULT_ASR_CHUNK_MS)),
        )
        status = "complete" if words else "empty"
    except ExtractorUnavailable as exc:
        warnings.append(str(exc))
        words = []
        status = "skipped"

    turns: list[dict] = []
    if profile == "max":
        try:
            turns = diarize_words(src_path)
            speaker_status = "complete" if turns else "empty"
            speaker_reason = None if turns else "no speaker turns found"
        except ExtractorUnavailable as exc:
            warnings.append(str(exc))
            speaker_status = "skipped"
            speaker_reason = str(exc)
    else:
        speaker_status = "skipped"
        speaker_reason = "diarization is enabled only in the max profile"

    starts = [item[0] for item in interval_ids]
    for word in words:
        start, end = word["t_start_ms"], word["t_end_ms"]
        store.add_observation(
            _interval_for(starts, interval_ids, start),
            media_id=store.media_id, run_id=run,
            raw_t_start_ms=start, raw_t_end_ms=end,
            modality="speech", kind="word",
            payload={
                "text": word["text"],
                "language": word.get("language", "unknown"),
                "speaker": _overlap_speaker(turns, start, end) if turns else None,
            },
            confidence=_confidence(word.get("confidence")),
            confidence_kind="model_score",
            extractor="faster-whisper", extractor_version="1.2",
            model=asr_model or os.environ.get("SVAF_ASR_MODEL", "tiny"),
            time_precision="point" if start == end else "range",
            evidence=[EvidenceRef(modality="speech", t_start_ms=start, t_end_ms=end)],
        )
    return words, status, speaker_status, speaker_reason


def _write_text_observations(
    store: SVAFStore,
    run: int,
    interval_id: int,
    shot: Shot,
    *,
    cues: list[dict],
    ocr: list[dict],
    ocr_sampled_ms: int,
    ocr_attempted: bool,
) -> None:
    count = 0
    for cue in cues:
        cue_start = max(shot.start_ms, cue["t_start_ms"])
        cue_end = min(shot.end_ms, cue["t_end_ms"])
        if cue_end <= cue_start:
            continue
        count += 1
        store.add_observation(
            interval_id,
            media_id=store.media_id, run_id=run,
            raw_t_start_ms=cue_start, raw_t_end_ms=cue_end,
            modality="text", kind="subtitle",
            payload={
                "text": cue["text"],
                "source": cue.get("source"),
                "language": cue.get("language"),
                "cue_t_start_ms": cue["t_start_ms"],
                "cue_t_end_ms": cue["t_end_ms"],
            },
            confidence=1.0, confidence_kind="heuristic",
            extractor="subtitles", extractor_version="1",
            evidence=[EvidenceRef(
                modality="text", t_start_ms=cue_start,
                t_end_ms=cue_end,
            )],
        )

    subtitle_texts = {
        " ".join(cue["text"].casefold().split()) for cue in cues
    }
    grouped: dict[str, list[dict]] = {}
    for item in ocr:
        key = " ".join(str(item["text"]).casefold().split())
        if not key or key in subtitle_texts:
            continue
        grouped.setdefault(key, []).append(item)

    for samples in grouped.values():
        best = max(samples, key=lambda item: item.get("confidence") or 0.0)
        sample_times = sorted(item["t_ms"] for item in samples)
        count += 1
        store.add_observation(
            interval_id,
            media_id=store.media_id, run_id=run,
            raw_t_start_ms=sample_times[0],
            raw_t_end_ms=min(sample_times[-1] + _FRAME_MS, shot.end_ms),
            modality="text", kind="text_track",
            payload={
                "text": best["text"],
                "engine": best.get("engine"),
                "bbox": best.get("bbox"),
                "samples": len(samples),
            },
            confidence=_confidence(best.get("confidence")),
            confidence_kind="model_score",
            extractor=str(best.get("engine") or "ocr"),
            extractor_version="3",
            time_precision="range",
            evidence=[EvidenceRef(
                modality="text", t_start_ms=best["t_ms"], t_end_ms=best["t_ms"],
                bbox=best.get("bbox"), coord_space="pixel@1280",
            )],
        )

    span = shot.end_ms - shot.start_ms
    subtitle_ms = _covered_ms(cues, shot.start_ms, shot.end_ms)
    if count:
        sampled = min(span, subtitle_ms + ocr_sampled_ms)
        status = "partial"
        reason = "subtitles + sampled OCR" if ocr_attempted else "subtitle text"
    else:
        sampled = 0
        status = "empty"
        reason = "sampled, no text" if ocr_attempted else "no subtitle text"
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=shot.start_ms,
        t_end_ms=shot.end_ms, status=status, sampled_ms=sampled,
        observations_n=count,
        extractor=(
            "subtitles" if cues and not ocr_attempted
            else ("subtitles+ocr" if cues else "ocr")
        ),
        reason=reason,
    )


def ingest_v2(
    input_str: str,
    output_dir: str | Path | None = None,
    *,
    profile: str = "fast",
    skip_vision: bool = False,
    vision: bool = False,
    vision_max_frames: int = 20,
    asr_model: str | None = None,
    vision_api_key: str | None = None,
) -> dict:
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile}")
    out_dir = Path(output_dir or DEFAULT_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    store = None
    run = None
    db_path: Path | None = None
    ready = False
    warnings: list[str] = []
    src_path, is_temp = get_ffmpeg_input(input_str)
    try:
        info = get_video_info(src_path)
        duration = int(info.get("duration_ms") or 0)
        if duration <= 0:
            raise StoreError("could not determine video duration")
        has_audio = bool(info.get("has_audio"))
        source_sha = (
            _sha256_file(Path(src_path))
            if not str(src_path).startswith("http")
            else None
        )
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
                "vision": vision and not skip_vision,
                "vision_max_frames": vision_max_frames,
                "asr_model": asr_model,
                "asr_chunk_ms": int(
                    os.environ.get("SVAF_ASR_CHUNK_MS", "600000")
                ),
                "ocr_frames": _OCR_FRAMES[profile],
                "has_audio": has_audio,
            },
        )

        try:
            shots = detect_shots(src_path, duration, warnings=warnings)
        except Exception as exc:
            warnings.append(f"shot detection failed: {exc}")
            shots = [Shot(0, duration)]
        starts, interval_ids = _write_intervals(store, run, shots)

        # ── Speech + speakers ────────────────────────────────────────────
        words, asr_status, speaker_status, speaker_reason = _ingest_speech(
            store, run, src_path, interval_ids,
            profile=profile, asr_model=asr_model, warnings=warnings,
        )
        for shot, (_, _, _) in zip(shots, interval_ids):
            n_words = sum(
                1 for word in words
                if shot.start_ms <= word["t_start_ms"] < shot.end_ms
            )
            store.add_coverage_segment(
                run_id=run, layer="speech", t_start_ms=shot.start_ms,
                t_end_ms=shot.end_ms,
                status=(
                    asr_status if asr_status == "skipped"
                    else ("complete" if n_words else "empty")
                ),
                observations_n=n_words,
                extractor=None if asr_status == "skipped" else "faster-whisper",
                reason=None if asr_status != "skipped" else "ASR unavailable",
            )
        store.add_coverage_segment(
            run_id=run, layer="speaker", t_start_ms=0, t_end_ms=duration,
            status=speaker_status, reason=speaker_reason,
            extractor=None if speaker_status == "skipped" else "pyannote",
        )

        # ── Text: subtitles first, OCR only for uncovered shots ──────────
        cues = extract_subtitles(
            src_path, duration_ms=duration, warnings=warnings
        )
        cues_by_shot: dict[int, list[dict]] = {}
        remaining: list[tuple[Shot, int]] = []
        for shot, (_, _, interval_id) in zip(shots, interval_ids):
            shot_cues = [
                cue for cue in cues
                if cue["t_start_ms"] < shot.end_ms
                and cue["t_end_ms"] > shot.start_ms
            ]
            cues_by_shot[interval_id] = shot_cues
            covered = _covered_ms(shot_cues, shot.start_ms, shot.end_ms)
            if covered < (shot.end_ms - shot.start_ms) * 0.9:
                remaining.append((shot, interval_id))

        ocr_failed = 0
        for shot, interval_id in remaining:
            try:
                ocr = ocr_shot(src_path, shot, frames=_OCR_FRAMES[profile])
            except ExtractorUnavailable as exc:
                warnings.append(str(exc))
                ocr_failed += 1
                store.add_coverage_segment(
                    run_id=run, layer="text", t_start_ms=shot.start_ms,
                    t_end_ms=shot.end_ms, status="skipped",
                    reason=f"OCR unavailable: {exc}",
                )
                continue
            _write_text_observations(
                store, run, interval_id, shot,
                cues=cues_by_shot[interval_id],
                ocr=ocr,
                ocr_sampled_ms=min(
                    shot.end_ms - shot.start_ms,
                    _OCR_FRAMES[profile] * _FRAME_MS,
                ),
                ocr_attempted=True,
            )
        for shot, (_, _, interval_id) in zip(shots, interval_ids):
            if (shot, interval_id) in remaining:
                continue
            _write_text_observations(
                store, run, interval_id, shot,
                cues=cues_by_shot[interval_id],
                ocr=[], ocr_sampled_ms=0, ocr_attempted=False,
            )

        # ── Audio events (balanced/max) ──────────────────────────────────
        if profile in ("balanced", "max") and has_audio:
            try:
                events = detect_audio_events(
                    src_path, duration, has_audio=has_audio
                )
                for event in events:
                    store.add_observation(
                        None,
                        media_id=store.media_id, run_id=run,
                        raw_t_start_ms=event["t_start_ms"],
                        raw_t_end_ms=event["t_end_ms"],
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
                    observations_n=len(events),
                    extractor="ffmpeg-silencedetect",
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
                status="skipped",
                reason="no audio stream" if not has_audio else f"profile {profile}",
            )

        # ── Metadata / graph / objects ───────────────────────────────────
        store.add_coverage_segment(
            run_id=run, layer="metadata", t_start_ms=0, t_end_ms=duration,
            status="complete", observations_n=1, extractor="ffprobe",
        )
        store.add_coverage_segment(
            run_id=run, layer="graph", t_start_ms=0, t_end_ms=duration,
            status="skipped", reason="graph extraction is a later wave",
        )
        store.add_coverage_segment(
            run_id=run, layer="objects", t_start_ms=0, t_end_ms=duration,
            status="skipped", reason="object/face tracking is a later wave",
        )

        # ── Optional vision (opt-in, capped) ─────────────────────────────
        vision_key = (
            vision_api_key
            or os.environ.get("SVAF_VISION_API_KEY")
            or os.environ.get("ANTHROPIC_API_KEY", "")
        )
        if (
            profile in ("balanced", "max")
            and vision and not skip_vision and vision_key
            and vision_max_frames > 0
        ):
            try:
                from svaf_pipeline import run_vision_layer

                import asyncio

                capped = shots[:vision_max_frames]
                analyses = asyncio.run(run_vision_layer(
                    src_path, [shot.start_ms for shot in capped], vision_key,
                    os.environ.get("SVAF_VISION_MODEL", "claude-haiku-4-5-20251001"),
                ))
                by_t = {analysis.t_ms: analysis for analysis in analyses}
                found = sum(1 for analysis in analyses if analysis.description)
                if found == 0:
                    warnings.append(
                        "vision produced no descriptions (provider failure or empty frames)"
                    )
                for shot, (_, _, interval_id) in zip(shots, interval_ids):
                    analysis = by_t.get(shot.start_ms)
                    if found == 0:
                        status, reason = "error", "vision returned no descriptions"
                    elif analysis is not None and analysis.description:
                        status, reason = "complete", None
                        store.add_observation(
                            interval_id,
                            media_id=store.media_id, run_id=run,
                            raw_t_start_ms=analysis.t_ms,
                            raw_t_end_ms=analysis.t_ms,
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
                            evidence=[EvidenceRef(
                                modality="visual", t_start_ms=analysis.t_ms,
                                t_end_ms=analysis.t_ms,
                            )],
                        )
                    elif analysis is not None:
                        status, reason = "empty", "vision sampled, no description"
                    else:
                        status = "skipped"
                        reason = f"vision frame cap {vision_max_frames}"
                    store.add_coverage_segment(
                        run_id=run, layer="visual", t_start_ms=shot.start_ms,
                        t_end_ms=shot.end_ms, status=status,
                        sampled_ms=min(shot.end_ms - shot.start_ms, _FRAME_MS),
                        reason=reason,
                    )
            except Exception as exc:
                warnings.append(f"vision failed: {exc}")
                for shot in shots:
                    store.add_coverage_segment(
                        run_id=run, layer="visual", t_start_ms=shot.start_ms,
                        t_end_ms=shot.end_ms, status="error",
                        reason="vision provider failure",
                    )
        else:
            store.add_coverage_segment(
                run_id=run, layer="visual", t_start_ms=0, t_end_ms=duration,
                status="skipped",
                reason="vision disabled, no key, or no budget",
            )

        store.finish_run(run, "ready")
        ready = True

        json_path = None
        try:
            json_path = store.export_v1_json(db_path.with_suffix(".svaf.json"))
        except Exception as exc:
            warnings.append(f"v1 projection export failed: {exc}")
            try:
                db_path.with_suffix(".svaf.json").unlink()
            except OSError:
                pass
        result = {
            "status": "success",
            "profile": profile,
            "svaf_path": str(db_path),
            "json_path": str(json_path) if json_path else None,
            "duration": duration,
            "shots": len(shots),
            "words": len(words),
            "subtitles": len(cues),
            "ocr_failures": ocr_failed,
            "counts": store.counts(),
            "coverage": store.coverage_summary(),
            "warnings": warnings,
        }
        store.close()
        store = None
        return result
    except BaseException:
        if store is not None:
            if run is not None and not ready:
                try:
                    store.finish_run(run, "failed")
                except Exception:
                    pass
            store.close()
            store = None
        if db_path is not None and not ready:
            for path in (
                db_path,
                Path(f"{db_path}-wal"),
                Path(f"{db_path}-shm"),
                db_path.with_suffix(".svaf.json"),
            ):
                try:
                    path.unlink()
                except OSError:
                    pass
        raise
    finally:
        if store is not None:
            store.close()
        if is_temp:
            import shutil

            parent = os.path.dirname(src_path)
            if os.path.basename(parent).startswith("svaf_"):
                shutil.rmtree(parent, ignore_errors=True)
