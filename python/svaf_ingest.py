"""SVAF v2 ingest: shots, word ASR, subtitle/OCR text, audio, optional vision.

Depths:
  read - fast skeleton: shots, word ASR, subtitles, audio activity (default)
  deep - eager layers: OCR for uncovered shots, PANNs sound, diarization (max)
Profiles (deep only): fast, balanced, max control OCR frames and diarization.
Vision is opt-in (``vision=True``) and capped by ``vision_max_frames``;
agent replays are applied in both depths.

Every layer writes observations, evidence and segment coverage. Missing
optional extractors produce ``skipped`` coverage with a reason, never a crash
or a fabricated ``complete``.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from online_reader import get_ffmpeg_input, get_video_info
from svaf_agent_vision import load_vision_replay
from svaf_converter import DEFAULT_OUTPUT_DIR, _auto_output_name
from svaf_diarize import diarize_speakers
from svaf_extract import (
    DEFAULT_ASR_CHUNK_MS,
    DEFAULT_ASR_OVERLAP_MS,
    ExtractorUnavailable,
    OcrTaskResult,
    Shot,
    extract_subtitles,
    ocr_shot,  # re-exported for callers/tests that patch the per-shot helper
    ocr_shots,
    transcribe_words,
)
from svaf_scan import (
    build_activity_events,
    decode_audio,
    probe_fps,
    scan_shots,
)
from svaf_store import EvidenceRef, SVAFStore, StoreError

PROFILES = ("fast", "balanced", "max")
DEPTHS = ("read", "deep")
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


def _covered_ranges(cues: list[dict], start: int, end: int) -> list[tuple[int, int]]:
    spans = []
    for cue in cues:
        a = max(start, cue["t_start_ms"])
        b = min(end, cue["t_end_ms"])
        if b > a:
            spans.append((a, b))
    spans.sort()
    merged: list[tuple[int, int]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _covered_ms(cues: list[dict], start: int, end: int) -> int:
    return sum(b - a for a, b in _covered_ranges(cues, start, end))


def _uncovered_ranges(
    cues: list[dict], start: int, end: int
) -> list[tuple[int, int]]:
    gaps: list[tuple[int, int]] = []
    cursor = start
    for a, b in _covered_ranges(cues, start, end):
        if a > cursor:
            gaps.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < end:
        gaps.append((cursor, end))
    return gaps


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


def _asr_chunk_ms(warnings: list[str]) -> int:
    raw = os.environ.get("SVAF_ASR_CHUNK_MS")
    if not raw:
        return DEFAULT_ASR_CHUNK_MS
    try:
        value = int(raw)
        if value <= 0:
            raise ValueError
        return value
    except ValueError:
        warnings.append(
            f"invalid SVAF_ASR_CHUNK_MS={raw!r}; using {DEFAULT_ASR_CHUNK_MS}"
        )
        return DEFAULT_ASR_CHUNK_MS


def _asr_overlap_ms(warnings: list[str]) -> int:
    raw = os.environ.get("SVAF_ASR_OVERLAP_MS")
    if not raw:
        return DEFAULT_ASR_OVERLAP_MS
    try:
        value = int(raw)
        if value < 0:
            raise ValueError
        return value
    except ValueError:
        warnings.append(
            f"invalid SVAF_ASR_OVERLAP_MS={raw!r}; using {DEFAULT_ASR_OVERLAP_MS}"
        )
        return DEFAULT_ASR_OVERLAP_MS


def _write_subtitle_observations(
    store: SVAFStore,
    run: int,
    interval_id: int,
    shot: Shot,
    cues: list[dict],
) -> int:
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
    return count


def _write_ocr_observations(
    store: SVAFStore,
    run: int,
    interval_id: int,
    shot: Shot,
    cues: list[dict],
    ocr: list[dict],
) -> int:
    subtitle_texts = {
        " ".join(cue["text"].casefold().split()) for cue in cues
    }
    grouped: dict[str, list[dict]] = {}
    for item in ocr:
        key = " ".join(str(item["text"]).casefold().split())
        if not key or key in subtitle_texts:
            continue
        grouped.setdefault(key, []).append(item)

    count = 0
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
    return count


def _write_text_coverage(
    store: SVAFStore,
    run: int,
    shot: Shot,
    *,
    cues: list[dict],
    count: int,
    ocr_attempted: bool,
    ocr_sampled_ms: int,
) -> None:
    span = shot.end_ms - shot.start_ms
    subtitle_ms = _covered_ms(cues, shot.start_ms, shot.end_ms)
    if count or ocr_attempted:
        status = "partial"
        sampled = min(
            span, subtitle_ms + (ocr_sampled_ms if ocr_attempted else 0)
        )
        if not ocr_attempted:
            reason = "subtitle text"
        elif cues:
            reason = "subtitle text + sampled OCR"
        elif count:
            reason = "sampled OCR"
        else:
            reason = "sampled OCR, no text"
    else:
        status = "empty"
        sampled = 0
        reason = "no text source"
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


def _write_text_failure_coverage(
    store: SVAFStore,
    run: int,
    shot: Shot,
    cues: list[dict],
    *,
    reason: str,
) -> None:
    """Keep subtitle-covered spans honest when OCR fails for a shot."""
    covered = _covered_ranges(cues, shot.start_ms, shot.end_ms)
    for start, end in covered:
        pieces = sum(
            1 for cue in cues
            if cue["t_start_ms"] < end and cue["t_end_ms"] > start
        )
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=start, t_end_ms=end,
            status="partial", sampled_ms=end - start,
            observations_n=pieces,
            extractor="subtitles", reason="subtitle text; OCR failed",
        )
    gaps = _uncovered_ranges(cues, shot.start_ms, shot.end_ms)
    for start, end in gaps:
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=start, t_end_ms=end,
            status="error", reason=f"OCR failed: {reason}",
        )
    if not covered and not gaps:
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=shot.start_ms,
            t_end_ms=shot.end_ms, status="error",
            reason=f"OCR failed: {reason}",
        )


def ingest_v2(
    input_str: str,
    output_dir: str | Path | None = None,
    *,
    profile: str = "fast",
    depth: str = "read",
    skip_vision: bool = False,
    vision: bool = False,
    vision_max_frames: int = 20,
    asr_model: str | None = None,
    asr_mode: str | None = None,
    asr_overlap_ms: int | None = None,
    vision_api_key: str | None = None,
    vision_replay: str | Path | None = None,
    sound: bool = False,
) -> dict:
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile}")
    if depth not in DEPTHS:
        raise ValueError(f"unknown depth: {depth}")
    deep = depth == "deep"
    effective_sound = bool(sound and deep)
    effective_vision = bool(vision and not skip_vision and deep)
    warnings: list[str] = []
    if sound and not deep:
        warnings.append("sound=True ignored in read depth; use depth='deep'")
    if vision and not skip_vision and not deep:
        warnings.append("vision=True ignored in read depth; use depth='deep'")
    from svaf_env import load_env

    load_env()
    out_dir = Path(output_dir or DEFAULT_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)

    store = None
    run = None
    db_path: Path | None = None
    created = False
    ready = False
    workdir: str | None = None
    timings_ms = {
        "shots": 0, "audio": 0, "asr": 0, "diarization": 0,
        "subtitles": 0, "ocr": 0, "sound": 0, "total": 0,
    }
    total_started = time.perf_counter()
    src_path, is_temp = get_ffmpeg_input(input_str)
    try:
        info = get_video_info(src_path)
        duration = int(info.get("duration_ms") or 0)
        if duration <= 0:
            raise StoreError("could not determine video duration")
        has_audio = bool(info.get("has_audio"))
        chunk_ms = _asr_chunk_ms(warnings)
        overlap_ms = (
            _asr_overlap_ms(warnings) if asr_overlap_ms is None else asr_overlap_ms
        )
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
        created = True
        run = store.create_run(
            profile=profile,
            config={
                "profile": profile,
                "depth": depth,
                "skip_vision": skip_vision,
                "vision": effective_vision,
                "vision_max_frames": vision_max_frames,
                "vision_provider": (
                    "agent-replay" if vision_replay
                    else ("api" if effective_vision else "off")
                ),
                "vision_replay": str(vision_replay) if vision_replay else None,
                "asr_model": asr_model or os.environ.get("SVAF_ASR_MODEL", "tiny"),
                "asr_mode": asr_mode or os.environ.get("SVAF_ASR", "local"),
                "asr_chunk_ms": chunk_ms,
                "asr_overlap_ms": overlap_ms,
                "ocr_frames": _OCR_FRAMES[profile],
                "has_audio": has_audio,
                "diarizer": os.environ.get("SVAF_DIARIZER", "auto"),
                "sound": effective_sound,
                "vision_key_present": bool(
                    vision_api_key
                    or os.environ.get("SVAF_VISION_API_KEY")
                    or os.environ.get("ANTHROPIC_API_KEY")
                ),
                "perceived_windows": [],
            },
        )
        workdir = tempfile.mkdtemp(prefix="svaf_scan_")

        def shots_worker() -> dict:
            started = time.perf_counter()
            try:
                found = scan_shots(
                    src_path, duration, threshold=0.2, warnings=warnings
                )
            except Exception as exc:
                warnings.append(f"shot detection failed: {exc}")
                found = [Shot(0, duration)]
            return {
                "shots": found,
                # Read depth must not spend an extra ffprobe on fps; deep OCR
                # needs it for raw-frame sampling.
                "fps": probe_fps(src_path) if deep else None,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }

        def audio_worker() -> dict:
            outcome = {
                "bundle": None,
                "words": [],
                "turns": [],
                "asr_status": "skipped",
                "speaker_status": "skipped",
                "speaker_reason": "not run: on-demand layer (diarization)",
                "speaker_extractor": None,
                "speaker_model": None,
                "speakers": 0,
                "decode_error": None,
                "audio_ms": 0,
                "asr_ms": 0,
                "diarization_ms": 0,
            }
            if not has_audio:
                warnings.append("ASR skipped: no audio stream")
                outcome["speaker_reason"] = "no audio stream"
                return outcome

            started = time.perf_counter()
            bundle = None
            try:
                bundle = decode_audio(
                    src_path, workdir=workdir, need_16k=True,
                    need_32k=effective_sound, detect_silence=True,
                    warnings=warnings,
                )
            except ExtractorUnavailable as exc:
                warnings.append(str(exc))
                outcome["decode_error"] = str(exc)
            outcome["audio_ms"] = int((time.perf_counter() - started) * 1000)
            outcome["bundle"] = bundle

            if bundle is not None:
                started = time.perf_counter()
                try:
                    words = transcribe_words(
                        src_path,
                        model_size=asr_model,
                        duration_ms=duration,
                        chunk_ms=chunk_ms,
                        overlap_ms=overlap_ms,
                        mode=asr_mode,
                        wav_path=bundle.wav16,
                    )
                except ExtractorUnavailable as exc:
                    warnings.append(str(exc))
                    words = []
                    asr_status = "skipped"
                else:
                    asr_status = "complete" if words else "empty"
                outcome["words"] = words
                outcome["asr_status"] = asr_status
                outcome["asr_ms"] = int((time.perf_counter() - started) * 1000)

            if deep and profile == "max":
                started = time.perf_counter()
                try:
                    diarization = diarize_speakers(
                        src_path, duration_ms=duration
                    )
                except ExtractorUnavailable as exc:
                    warnings.append(str(exc))
                    outcome["speaker_reason"] = str(exc)
                else:
                    turns = diarization.turns
                    outcome["turns"] = turns
                    outcome["speaker_extractor"] = diarization.extractor
                    outcome["speaker_model"] = diarization.model
                    outcome["speakers"] = diarization.speakers
                    outcome["speaker_status"] = (
                        "complete" if turns else "empty"
                    )
                    outcome["speaker_reason"] = (
                        None if turns else "no speaker turns found"
                    )
                outcome["diarization_ms"] = int(
                    (time.perf_counter() - started) * 1000
                )
            elif deep:
                outcome["speaker_reason"] = (
                    "diarization is enabled only in the max profile"
                )
            return outcome

        def subtitles_worker() -> dict:
            started = time.perf_counter()
            try:
                found = extract_subtitles(
                    src_path, duration_ms=duration, warnings=warnings,
                    preferred_language=os.environ.get("SVAF_SUBTITLE_LANG"),
                )
            except Exception as exc:  # a hung/broken subtitle read must not kill the run
                warnings.append(f"subtitle extraction failed: {exc}")
                found = []
            return {
                "cues": found,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
            }

        with ThreadPoolExecutor(max_workers=3) as pool:
            shots_future = pool.submit(shots_worker)
            audio_future = pool.submit(audio_worker)
            subtitles_future = pool.submit(subtitles_worker)

            shots_out = shots_future.result()
            shots = shots_out["shots"]
            fps = shots_out["fps"]
            timings_ms["shots"] = shots_out["elapsed_ms"]
            starts, interval_ids = _write_intervals(store, run, shots)

            # ── Text: subtitles first; OCR only in deep for uncovered shots ──
            subs_out = subtitles_future.result()
            cues = subs_out["cues"]
            timings_ms["subtitles"] = subs_out["elapsed_ms"]
            cues_by_shot: dict[int, list[dict]] = {}
            remaining: list[tuple[Shot, int]] = []
            for shot, (_, _, interval_id) in zip(shots, interval_ids):
                shot_cues = [
                    cue for cue in cues
                    if cue["t_start_ms"] < shot.end_ms
                    and cue["t_end_ms"] > shot.start_ms
                ]
                cues_by_shot[interval_id] = shot_cues
                if not deep:
                    continue
                covered = _covered_ms(shot_cues, shot.start_ms, shot.end_ms)
                if covered < (shot.end_ms - shot.start_ms) * 0.9:
                    remaining.append((shot, interval_id))

            subtitle_observations = 0
            ocr_failed = 0
            if not deep:
                for shot, (_, _, interval_id) in zip(shots, interval_ids):
                    shot_cues = cues_by_shot[interval_id]
                    subtitle_observations += _write_subtitle_observations(
                        store, run, interval_id, shot, shot_cues
                    )
                    for start, end in _covered_ranges(
                        shot_cues, shot.start_ms, shot.end_ms
                    ):
                        pieces = sum(
                            1 for cue in shot_cues
                            if cue["t_start_ms"] < end
                            and cue["t_end_ms"] > start
                        )
                        store.add_coverage_segment(
                            run_id=run, layer="text", t_start_ms=start,
                            t_end_ms=end, status="partial",
                            sampled_ms=end - start, observations_n=pieces,
                            extractor="subtitles",
                            reason="subtitle text; OCR not run (on-demand)",
                        )
                    for start, end in _uncovered_ranges(
                        shot_cues, shot.start_ms, shot.end_ms
                    ):
                        store.add_coverage_segment(
                            run_id=run, layer="text", t_start_ms=start,
                            t_end_ms=end, status="skipped",
                            reason="not run: on-demand layer (ocr)",
                        )
            else:
                ocr_started = time.perf_counter()
                shot_subtitles: dict[int, int] = {}
                for shot, interval_id in remaining:
                    count = _write_subtitle_observations(
                        store, run, interval_id, shot, cues_by_shot[interval_id]
                    )
                    shot_subtitles[interval_id] = count
                    subtitle_observations += count
                if remaining:
                    tasks = [
                        (shot, _OCR_FRAMES[profile]) for shot, _ in remaining
                    ]
                    try:
                        results = ocr_shots(src_path, tasks, fps=fps)
                    except ExtractorUnavailable as exc:
                        warnings.append(str(exc))
                        ocr_failed += len(remaining)
                        for shot, interval_id in remaining:
                            _write_text_failure_coverage(
                                store, run, shot, cues_by_shot[interval_id],
                                reason=str(exc),
                            )
                    else:
                        for (shot, interval_id), res in zip(remaining, results):
                            shot_cues = cues_by_shot[interval_id]
                            if res.error:
                                warnings.append(res.error)
                                ocr_failed += 1
                                _write_text_failure_coverage(
                                    store, run, shot, shot_cues,
                                    reason=res.error,
                                )
                                continue
                            ocr_count = _write_ocr_observations(
                                store, run, interval_id, shot, shot_cues,
                                res.observations,
                            )
                            _write_text_coverage(
                                store, run, shot,
                                cues=shot_cues,
                                count=(
                                    shot_subtitles.get(interval_id, 0)
                                    + ocr_count
                                ),
                                ocr_attempted=True,
                                ocr_sampled_ms=min(
                                    shot.end_ms - shot.start_ms,
                                    _OCR_FRAMES[profile] * _FRAME_MS,
                                ),
                            )
                timings_ms["ocr"] = int(
                    (time.perf_counter() - ocr_started) * 1000
                )
                remaining_ids = {
                    interval_id for _, interval_id in remaining
                }
                for shot, (_, _, interval_id) in zip(shots, interval_ids):
                    if interval_id in remaining_ids:
                        continue
                    shot_cues = cues_by_shot[interval_id]
                    count = _write_subtitle_observations(
                        store, run, interval_id, shot, shot_cues
                    )
                    subtitle_observations += count
                    _write_text_coverage(
                        store, run, shot, cues=shot_cues, count=count,
                        ocr_attempted=False, ocr_sampled_ms=0,
                    )

            # ── Speech + speakers (wait on audio/ASR worker) ─────────────
            audio_out = audio_future.result()
            timings_ms["audio"] = audio_out["audio_ms"]
            timings_ms["asr"] = audio_out["asr_ms"]
            timings_ms["diarization"] = audio_out["diarization_ms"]
            words = audio_out["words"]
            turns = audio_out["turns"]
            asr_status = audio_out["asr_status"]
            speaker_status = audio_out["speaker_status"]
            speaker_reason = audio_out["speaker_reason"]
            speaker_extractor = audio_out["speaker_extractor"]
            speaker_model = audio_out["speaker_model"]
            speakers = audio_out["speakers"]
            bundle = audio_out["bundle"]
            speaker_turns = len(turns)

            for turn in turns:
                store.add_observation(
                    None,
                    media_id=store.media_id, run_id=run,
                    raw_t_start_ms=turn["t_start_ms"],
                    raw_t_end_ms=turn["t_end_ms"],
                    modality="speaker", kind="turn",
                    payload={"speaker": turn["speaker"]},
                    confidence=0.7,
                    confidence_kind=(
                        "model_score" if speaker_extractor == "pyannote"
                        else "heuristic"
                    ),
                    extractor=speaker_extractor or "diarization",
                    extractor_version="1",
                    model=speaker_model,
                    time_precision="range",
                    evidence=[EvidenceRef(
                        modality="speaker", t_start_ms=turn["t_start_ms"],
                        t_end_ms=turn["t_end_ms"],
                    )],
                )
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
                        "speaker": (
                            _overlap_speaker(turns, start, end)
                            if turns else None
                        ),
                    },
                    confidence=_confidence(word.get("confidence")),
                    confidence_kind="model_score",
                    extractor="faster-whisper", extractor_version="1.2",
                    model=asr_model or os.environ.get("SVAF_ASR_MODEL", "tiny"),
                    time_precision="point" if start == end else "range",
                    evidence=[EvidenceRef(
                        modality="speech", t_start_ms=start, t_end_ms=end
                    )],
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
                    extractor=(
                        None if asr_status == "skipped" else "faster-whisper"
                    ),
                    reason=(
                        None if asr_status != "skipped"
                        else (
                            "no audio stream" if not has_audio
                            else "ASR unavailable"
                        )
                    ),
                )
            if deep:
                store.add_coverage_segment(
                    run_id=run, layer="speaker", t_start_ms=0,
                    t_end_ms=duration, status=speaker_status,
                    reason=speaker_reason,
                    observations_n=speaker_turns,
                    extractor=(
                        None if speaker_status == "skipped"
                        else speaker_extractor
                    ),
                )
            else:
                store.add_coverage_segment(
                    run_id=run, layer="speaker", t_start_ms=0,
                    t_end_ms=duration, status="skipped",
                    reason="not run: on-demand layer (diarization)",
                    observations_n=0, extractor=None,
                )

            # ── Audio activity (+ optional PANNs in deep) ────────────────
            if has_audio and bundle is not None:
                events = build_activity_events(bundle.silences, duration)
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
                sound_events = 0
                if effective_sound:
                    sound_started = time.perf_counter()
                    try:
                        from svaf_sound import detect_sound_events

                        found = detect_sound_events(
                            src_path, duration, threshold=0.2, top_k=5,
                            wav_path=bundle.wav32, silences=bundle.silences,
                        )
                        for sound_event in found:
                            store.add_observation(
                                None,
                                media_id=store.media_id, run_id=run,
                                raw_t_start_ms=sound_event["t_start_ms"],
                                raw_t_end_ms=sound_event["t_end_ms"],
                                modality="audio", kind="sound_event",
                                payload={
                                    "label": sound_event["label"],
                                    "score": sound_event["score"],
                                    "provider": "panns",
                                },
                                confidence=max(
                                    0.0, min(float(sound_event["score"]), 1.0)
                                ),
                                confidence_kind="model_score",
                                extractor="panns", extractor_version="1",
                                model="Cnn14_mAP=0.431",
                                evidence=[EvidenceRef(
                                    modality="audio",
                                    t_start_ms=sound_event["t_start_ms"],
                                    t_end_ms=sound_event["t_end_ms"],
                                )],
                            )
                        sound_events = len(found)
                    except Exception as exc:
                        warnings.append(f"sound events failed: {exc}")
                    timings_ms["sound"] = int(
                        (time.perf_counter() - sound_started) * 1000
                    )
                store.add_coverage_segment(
                    run_id=run, layer="audio", t_start_ms=0, t_end_ms=duration,
                    status="complete" if events else "empty",
                    observations_n=len(events) + sound_events,
                    extractor=(
                        "ffmpeg-silencedetect+panns" if sound_events
                        else "ffmpeg-silencedetect"
                    ),
                    reason=(
                        None if deep else "sound events not run (on-demand)"
                    ),
                )
            elif has_audio:
                store.add_coverage_segment(
                    run_id=run, layer="audio", t_start_ms=0, t_end_ms=duration,
                    status="error",
                    reason=(
                        audio_out["decode_error"] or "audio decode failed"
                    ),
                )
            else:
                store.add_coverage_segment(
                    run_id=run, layer="audio", t_start_ms=0, t_end_ms=duration,
                    status="skipped", reason="no audio stream",
                )

            # ── Metadata / graph / objects ───────────────────────────────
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

            # ── Vision: agent replay first, then optional API (deep only) ──
            vision_frames = 0
            vision_provider = "off"
            vision_key = (
                vision_api_key
                or os.environ.get("SVAF_VISION_API_KEY")
                or os.environ.get("ANTHROPIC_API_KEY", "")
            )
            if vision_replay:
                try:
                    replay = load_vision_replay(vision_replay)
                except ValueError as exc:
                    raise StoreError(str(exc)) from exc
                vision_provider = "agent-replay"
                model = replay.model or os.environ.get("SVAF_AGENT_MODEL", "agent")
                by_interval: dict[int, list[dict]] = {}
                outside = 0
                for frame in replay.frames:
                    if frame["t_ms"] >= duration:
                        outside += 1
                        continue
                    interval_id = _interval_for(
                        starts, interval_ids, frame["t_ms"]
                    )
                    by_interval.setdefault(interval_id, []).append(frame)
                if outside:
                    warnings.append(
                        f"{outside} vision replay frame(s) fell outside the video"
                    )
                for shot, (_, _, interval_id) in zip(shots, interval_ids):
                    shot_frames = by_interval.get(interval_id, [])
                    if not shot_frames:
                        status, reason = "missing", "no agent frame for shot"
                    else:
                        status = "partial"
                        reason = f"{len(shot_frames)} agent frame(s)"
                        for frame in shot_frames:
                            vision_frames += 1
                            store.add_observation(
                                interval_id,
                                media_id=store.media_id, run_id=run,
                                raw_t_start_ms=frame["t_ms"],
                                raw_t_end_ms=frame["t_ms"],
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
                                model=model,
                                time_precision="point",
                                evidence=[EvidenceRef(
                                    modality="visual", t_start_ms=frame["t_ms"],
                                    t_end_ms=frame["t_ms"],
                                )],
                            )
                    store.add_coverage_segment(
                        run_id=run, layer="visual", t_start_ms=shot.start_ms,
                        t_end_ms=shot.end_ms, status=status,
                        sampled_ms=(
                            min(
                                shot.end_ms - shot.start_ms,
                                len(shot_frames) * _FRAME_MS,
                            )
                            if status == "partial" else 0
                        ),
                        observations_n=len(shot_frames),
                        extractor="agent-vision",
                        reason=reason,
                    )
                if vision_frames == 0:
                    warnings.append(
                        "vision replay matched no frames inside the video"
                    )
            elif (
                deep
                and profile in ("balanced", "max")
                and vision and not skip_vision and vision_key
                and vision_max_frames > 0
            ):
                vision_provider = "api"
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
                            status, reason = "partial", "1 frame sampled"
                            vision_frames += 1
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
                            status, reason = "partial", "vision sampled, no description"
                        else:
                            status = "missing"
                            reason = f"vision frame cap {vision_max_frames}"
                        store.add_coverage_segment(
                            run_id=run, layer="visual", t_start_ms=shot.start_ms,
                            t_end_ms=shot.end_ms, status=status,
                            sampled_ms=(
                                min(shot.end_ms - shot.start_ms, _FRAME_MS)
                                if status == "partial" else 0
                            ),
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
        timings_ms["total"] = int((time.perf_counter() - total_started) * 1000)
        result = {
            "status": "success",
            "profile": profile,
            "depth": depth,
            "svaf_path": str(db_path),
            "json_path": str(json_path) if json_path else None,
            "duration": duration,
            "shots": len(shots),
            "words": len(words),
            "subtitles": len(cues),
            "subtitle_observations": subtitle_observations,
            "ocr_failures": ocr_failed,
            "vision_provider": vision_provider,
            "vision_frames": vision_frames,
            "speaker_extractor": speaker_extractor,
            "speaker_model": speaker_model,
            "speakers": speakers,
            "speaker_turns": speaker_turns,
            "projection": "ok" if json_path else "failed",
            "counts": store.counts(),
            "coverage": store.coverage_summary(),
            "warnings": list(dict.fromkeys(warnings)),
            "timings_ms": timings_ms,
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
        if db_path is not None and created and not ready:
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
        if workdir:
            shutil.rmtree(workdir, ignore_errors=True)
        if is_temp:
            parent = os.path.dirname(src_path)
            if os.path.basename(parent).startswith("svaf_"):
                shutil.rmtree(parent, ignore_errors=True)
