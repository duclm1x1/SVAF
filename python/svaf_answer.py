"""Deterministic extractive answer at a timestamp (the “12:35” proof).

No LLM: the answer is assembled from stored observations, each claim carries
the exact stored text, observation id, evidence and the coverage ratio for the
requested window. If nothing is stored, or the window is a coverage gap, the
answer is ``unknown`` and the gap is reported.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from svaf_store import SVAFStore

DEFAULT_WINDOW_MS = 5_000
_TIME = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?$")


def parse_timestamp(value: str | int | float) -> int:
    """Parse ``12:35``, ``00:12:35.250``, ``755000`` or seconds to ms."""
    if isinstance(value, (int, float)):
        return max(0, int(value))
    text = str(value).strip()
    if not text:
        raise ValueError("empty timestamp")
    match = _TIME.match(text)
    if match:
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2))
        seconds = int(match.group(3))
        millis = int((match.group(4) or "0").ljust(3, "0"))
        return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis
    if text.isdigit():
        return int(text)
    if text.endswith("s") and text[:-1].replace(".", "", 1).isdigit():
        return int(float(text[:-1]) * 1000)
    raise ValueError(f"cannot parse timestamp: {value!r}")


def format_timestamp(t_ms: int) -> str:
    t_ms = max(0, int(t_ms))
    hours, rem = divmod(t_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


def _open_store(index: str | Path) -> tuple[SVAFStore, Path | None]:
    path = Path(index)
    cleanup = None
    if path.suffix == ".svaf":
        return SVAFStore.open(path), None
    if path.name.endswith(".svaf.json"):
        sibling = path.with_suffix("").with_suffix(".svaf")
        if sibling.is_file():
            return SVAFStore.open(sibling), None
        from svaf_v1_compat import import_v1

        fd, tmp_name = tempfile.mkstemp(suffix=".svaf")
        os.close(fd)
        cleanup = Path(tmp_name)
        store = import_v1(path, cleanup)
        return store, cleanup
    raise ValueError(f"unsupported index (expected .svaf or .svaf.json): {path}")


def _all_observations(store: SVAFStore, modality: str) -> list[dict]:
    result: list[dict] = []
    offset = 0
    while True:
        page = store.observations(modality=modality, limit=1000, offset=offset)
        result.extend(page)
        if len(page) < 1000:
            return result
        offset += len(page)


def _evidence(store: SVAFStore, observation_id: int) -> list[dict]:
    return [
        {
            "evidence_id": item["id"],
            "modality": item.get("modality"),
            "t_start_ms": item.get("t_start_ms"),
            "t_end_ms": item.get("t_end_ms"),
            "bbox": item.get("bbox"),
        }
        for item in store.evidence_for(observation_id)
    ]


def _overlaps(item: dict, start: int, end: int) -> bool:
    return item["t_start_ms"] < end and item["t_end_ms"] > start


def _speech_claim(store: SVAFStore, words: list[dict], at: int):
    if not words:
        return None
    words = sorted(words, key=lambda item: (item["t_start_ms"], item["id"]))
    groups: list[list[dict]] = []
    for word in words:
        if groups and word["t_start_ms"] - groups[-1][-1]["t_end_ms"] <= 1_200:
            groups[-1].append(word)
        else:
            groups.append([word])
    group = min(
        groups,
        key=lambda items: min(
            abs(items[0]["t_start_ms"] - at), abs(items[-1]["t_end_ms"] - at)
        ),
    )
    text = " ".join(str(item["payload"].get("text") or "") for item in group).strip()
    if not text:
        return None
    anchor = min(group, key=lambda item: abs(item["t_start_ms"] - at))
    return {
        "kind": "speech",
        "text": text,
        "t_start_ms": group[0]["t_start_ms"],
        "t_end_ms": group[-1]["t_end_ms"],
        "observation_id": anchor["id"],
        "observation_ids": [item["id"] for item in group],
        "speaker": anchor["payload"].get("speaker"),
        "evidence": _evidence(store, anchor["id"]),
    }


def _visual_claims(store, observations, at, limit=3):
    """Nearest distinct visual descriptions inside the window."""
    ordered = sorted(
        observations,
        key=lambda obs: (
            abs(obs["t_start_ms"] - at),
            -len(str(obs["payload"].get("description") or "")),
        ),
    )
    claims = []
    seen = set()
    for item in ordered:
        text = str(item["payload"].get("description") or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        claims.append({
            "kind": "visual",
            "text": text,
            "t_start_ms": item["t_start_ms"],
            "t_end_ms": item["t_end_ms"],
            "observation_id": item["id"],
            "observation_ids": [item["id"]],
            "evidence": _evidence(store, item["id"]),
        })
        if len(claims) >= limit:
            break
    return claims


def _text_claims(store, observations, at, limit=24):
    """Nearest distinct OCR lines inside the window."""
    ordered = sorted(
        observations,
        key=lambda obs: (
            abs(obs["t_start_ms"] - at),
            -len(str(obs["payload"].get("text") or "")),
        ),
    )
    claims = []
    seen = set()
    for item in ordered:
        text = str(item["payload"].get("text") or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        claims.append({
            "kind": "text",
            "text": text,
            "t_start_ms": item["t_start_ms"],
            "t_end_ms": item["t_end_ms"],
            "observation_id": item["id"],
            "observation_ids": [item["id"]],
            "evidence": _evidence(store, item["id"]),
        })
        if len(claims) >= limit:
            break
    return claims


_SOUND_EXCLUDE = {
    "speech",
    "speech synthesizer",
    "male speech, man speaking",
    "narration, monologue",
}


def _sound_claims(store, observations, at, limit=5):
    """Nearest distinct non-speech AudioSet labels inside the window."""
    ordered = sorted(
        observations, key=lambda obs: abs(obs["t_start_ms"] - at)
    )
    claims = []
    seen = set()
    for item in ordered:
        label = str(item["payload"].get("label") or "").strip()
        key = label.casefold()
        if (
            not label or key in seen
            or key in _SOUND_EXCLUDE or "speech" in key
        ):
            continue
        seen.add(key)
        claims.append({
            "kind": "audio",
            "text": label,
            "t_start_ms": item["t_start_ms"],
            "t_end_ms": item["t_end_ms"],
            "observation_id": item["id"],
            "observation_ids": [item["id"]],
            "evidence": _evidence(store, item["id"]),
        })
        if len(claims) >= limit:
            break
    return claims


ANSWER_LAYERS = ("speech", "text", "visual")


def _coverage(store: SVAFStore, start: int, end: int) -> dict:
    ranges = {}
    gaps = []
    for layer in ANSWER_LAYERS:
        ranges.update(store.coverage_in_range(start, end, layer=layer))
        for gap in store.coverage_gaps(layer)["gaps"]:
            if gap["t_end_ms"] > start and gap["t_start_ms"] < end:
                gaps.append(gap)
    return {"layers": ranges, "gaps": gaps}


def answer_at(
    index: str | Path,
    at: str | int | float,
    *,
    window_ms: int = DEFAULT_WINDOW_MS,
    question: str | None = None,
) -> dict:
    at_ms = parse_timestamp(at)
    window_ms = max(0, int(window_ms))
    start = max(0, at_ms - window_ms)
    end = at_ms + window_ms
    store, cleanup = _open_store(index)
    try:
        duration = int(store.media.get("duration_ms") or 0)
        if duration:
            end = min(end, duration)
        speech = [
            item for item in _all_observations(store, "speech")
            if _overlaps(item, start, end)
        ]
        visual = [
            item for item in _all_observations(store, "visual")
            if _overlaps(item, start, end)
        ]
        text = [
            item for item in _all_observations(store, "text")
            if _overlaps(item, start, end)
        ]
        audio = [
            item for item in _all_observations(store, "audio")
            if item["kind"] == "sound_event"
            and _overlaps(item, start, end)
        ]
        claims = []
        speech_claim = _speech_claim(store, speech, at_ms)
        if speech_claim:
            claims.append(speech_claim)
        claims.extend(_visual_claims(store, visual, at_ms))
        claims.extend(_text_claims(store, text, at_ms))
        claims.extend(_sound_claims(store, audio, at_ms))

        coverage = _coverage(store, start, end)
        relevant_layers = {
            claim["kind"] for claim in claims
        }
        ratios = [
            coverage["layers"][layer]["ratio"]
            for layer in relevant_layers
            if layer in coverage["layers"]
            and coverage["layers"][layer]["ratio"] is not None
        ]
        if not claims:
            status = "unknown"
            answer = "unknown"
        else:
            parts = []
            for claim in claims:
                if claim["kind"] == "speech":
                    parts.append(
                        f'At {format_timestamp(at_ms)}, the speaker says: '
                        f'"{claim["text"]}"'
                    )
                elif claim["kind"] == "visual":
                    parts.append(f'On screen: "{claim["text"]}"')
                elif claim["kind"] == "text":
                    parts.append(f'On-screen text: "{claim["text"]}"')
                elif claim["kind"] == "audio":
                    parts.append(f'Sound: "{claim["text"]}"')
            answer = " ".join(parts)
            status = "answered" if ratios and min(ratios) >= 0.999 else "partial"

        return {
            "status": status,
            "at_ms": at_ms,
            "at": format_timestamp(at_ms),
            "window_ms": window_ms,
            "question": question,
            "answer": answer,
            "claims": claims,
            "coverage": coverage,
            "gaps": coverage["gaps"],
        }
    finally:
        store.close()
        if cleanup is not None:
            for path in (cleanup, Path(f"{cleanup}-wal"), Path(f"{cleanup}-shm")):
                try:
                    path.unlink()
                except OSError:
                    pass
