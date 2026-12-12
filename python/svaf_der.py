"""Frame-based diarization error rate (DER) with collar and overlap handling."""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

DEFAULT_FRAME_MS = 10
DEFAULT_COLLAR_MS = 250


def load_rttm(path: str | Path) -> list[dict]:
    turns = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) < 8 or fields[0] != "SPEAKER":
            continue
        turns.append({
            "speaker": fields[7],
            "t_start_ms": int(float(fields[3]) * 1000),
            "t_end_ms": int((float(fields[3]) + float(fields[4])) * 1000),
        })
    return sorted(turns, key=lambda turn: turn["t_start_ms"])


def _labels(turns, duration_ms, frame_ms, start_ms=0, end_ms=None):
    end_ms = duration_ms if end_ms is None else min(end_ms, duration_ms)
    count = max(0, math.ceil((end_ms - start_ms) / frame_ms))
    labels: list[set[str]] = [set() for _ in range(count)]
    for turn in turns:
        start = max(start_ms, turn["t_start_ms"])
        end = min(end_ms, turn["t_end_ms"])
        if end <= start:
            continue
        first = int((start - start_ms) // frame_ms)
        last = min(count, math.ceil((end - start_ms) / frame_ms))
        for index in range(first, last):
            labels[index].add(turn["speaker"])
    return labels


def _collar_mask(turns, count, frame_ms, collar_ms, start_ms):
    mask = [False] * count
    for turn in turns:
        for boundary in (turn["t_start_ms"], turn["t_end_ms"]):
            first = int((boundary - collar_ms - start_ms) // frame_ms)
            last = int((boundary + collar_ms - start_ms) // frame_ms) + 1
            for index in range(max(0, first), min(count, last)):
                mask[index] = True
    return mask


def _speaker_map(ref_frames, hyp_frames):
    pairs = Counter()
    for ref, hyp in zip(ref_frames, hyp_frames):
        if len(ref) == 1 and len(hyp) == 1:
            pairs[(next(iter(ref)), next(iter(hyp)))] += 1
    refs = sorted({ref for ref, _ in pairs})
    hyps = sorted({hyp for _, hyp in pairs})
    if not refs or not hyps:
        return {}
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    matrix = np.zeros((len(refs), len(hyps)), dtype=int)
    for (ref, hyp), count in pairs.items():
        matrix[refs.index(ref), hyps.index(hyp)] = count
    rows, cols = linear_sum_assignment(-matrix)
    return {hyps[col]: refs[row] for row, col in zip(rows, cols)}


def diarization_error_rate(
    reference: list[dict],
    hypothesis: list[dict],
    *,
    duration_ms: int,
    start_ms: int = 0,
    end_ms: int | None = None,
    frame_ms: int = DEFAULT_FRAME_MS,
    collar_ms: int = DEFAULT_COLLAR_MS,
    ignore_overlap: bool = True,
) -> dict:
    end_ms = duration_ms if end_ms is None else min(end_ms, duration_ms)
    ref_labels = _labels(reference, duration_ms, frame_ms, start_ms, end_ms)
    hyp_labels = _labels(hypothesis, duration_ms, frame_ms, start_ms, end_ms)
    count = len(ref_labels)
    collar = _collar_mask(
        [turn for turn in reference if turn["t_end_ms"] > start_ms and turn["t_start_ms"] < end_ms],
        count, frame_ms, collar_ms, start_ms,
    )
    mapping = _speaker_map(ref_labels, hyp_labels)

    miss = false_alarm = confusion = correct = 0
    ref_speech = 0
    ignored = 0
    for index in range(count):
        ref = ref_labels[index]
        hyp = hyp_labels[index]
        if collar[index]:
            ignored += 1
            continue
        if ignore_overlap and len(ref) > 1:
            ignored += 1
            continue
        if len(ref) == 1:
            ref_speech += 1
            if not hyp:
                miss += 1
            else:
                hyp_speaker = next(iter(hyp))
                if mapping.get(hyp_speaker) == next(iter(ref)):
                    correct += 1
                else:
                    confusion += 1
        elif hyp:
            false_alarm += 1

    total_error = miss + false_alarm + confusion
    return {
        "der": (total_error / ref_speech) if ref_speech else None,
        "miss": miss,
        "false_alarm": false_alarm,
        "confusion": confusion,
        "correct": correct,
        "ref_speech_frames": ref_speech,
        "ignored_frames": ignored,
        "frame_ms": frame_ms,
        "collar_ms": collar_ms,
        "ref_speech_s": round(ref_speech * frame_ms / 1000, 1),
        "ref_speakers": len({turn["speaker"] for turn in reference}),
        "hyp_speakers": len({turn["speaker"] for turn in hypothesis}),
        "mapping": mapping,
    }


def filter_turns(turns, start_ms: int, end_ms: int) -> list[dict]:
    result = []
    for turn in turns:
        start = max(start_ms, turn["t_start_ms"])
        end = min(end_ms, turn["t_end_ms"])
        if end > start:
            result.append({
                "speaker": turn["speaker"],
                "t_start_ms": start,
                "t_end_ms": end,
            })
    return result
