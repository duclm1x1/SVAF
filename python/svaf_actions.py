"""Temporal action tracks built from scene observations.

Actions are lexical tracks over each shot, grounded in the visual, OCR and
speech observations that mention them. They are a lightweight temporal layer:
cheap, deterministic, evidence-linked, and honest about being heuristic.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from svaf_answer import format_timestamp

ACTION_LEXICON: dict[str, tuple[str, ...]] = {
    "walk": ("walk", "walks", "walking", "stroll"),
    "run": ("run", "runs", "running", "sprint", "sprints", "sprinting"),
    "drive": ("drive", "drives", "driving", "park", "parks", "parking"),
    "shoot": ("shoot", "shoots", "shooting", "fire", "fires", "firing", "gunfire"),
    "aim": ("aim", "aims", "aiming", "pistol drawn"),
    "open": ("open", "opens", "opening", "unlock", "unlocks"),
    "close": ("close", "closes", "closing", "shut"),
    "sit": ("sit", "sits", "sitting", "seated"),
    "kneel": ("kneel", "kneels", "kneeling", "crouch", "crouching"),
    "lie": ("lie", "lies", "lying", "prone", "down on the floor"),
    "stand": ("stand", "stands", "standing"),
    "talk": ("talk", "talks", "talking", "speak", "speaks", "speaking", "briefing"),
    "launch": ("launch", "launches", "launching", "liftoff", "ignite", "ignition"),
    "land": ("land", "lands", "landing", "touchdown", "descend", "descending"),
    "dock": ("dock", "docks", "docking", "undock", "undocks", "undocking"),
    "splashdown": ("splashdown", "splash", "parachute", "parachutes"),
    "reentry": ("reentry", "heat shield", "re-entry"),
    "escape": ("escape", "escapes", "escaping", "flee", "flees", "getaway"),
    "chase": ("chase", "chases", "chasing", "pursuit"),
    "fight": ("fight", "fights", "fighting", "brawl", "struggle"),
    "loot": ("loot", "loots", "looting", "grab", "grabs", "steal", "steals"),
    "threaten": ("threaten", "threatens", "threatening", "hold at gunpoint"),
    "carry": ("carry", "carries", "carrying", "holding a bag", "duffel bag"),
    "smoke": ("smoke", "smokes", "smoking", "cigar", "cigarette"),
    "read": ("read", "reads", "reading", "checklist", "letter"),
    "type": ("type", "types", "typing", "keyboard"),
    "drink": ("drink", "drinks", "drinking", "coffee", "mug"),
}

_COMPILED = {
    action: tuple(
        re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE)
        for term in terms
    )
    for action, terms in ACTION_LEXICON.items()
}


def detect_actions(text: str, *, min_actions: int = 1) -> list[str]:
    found = [
        action for action, patterns in _COMPILED.items()
        if any(pattern.search(text) for pattern in patterns)
    ]
    return found if len(found) >= min_actions else found


def _source_text(observations: list[dict]) -> tuple[str, list[dict]]:
    parts = []
    sources = []
    for item in observations:
        payload = item.get("payload") or {}
        value = " ".join(str(v) for v in (
            payload.get("description"),
            payload.get("text"),
            " ".join(payload.get("onscreen_text") or []),
            payload.get("label"),
        ) if v).strip()
        if not value:
            continue
        parts.append(value)
        sources.append(item)
    return " ".join(parts), sources


def build_action_tracks(store, *, run_id: int | None = None) -> dict:
    """Rebuild action-track observations for every interval in the run."""
    from svaf_store import EvidenceRef

    resolved = store._resolve_run_id(run_id)
    intervals = store.intervals(run_id=resolved)
    if not intervals:
        raise ValueError("store has no intervals")

    with store._lock, store._conn:
        old_ids = [
            int(row["id"]) for row in store._conn.execute(
                "SELECT id FROM observations WHERE media_id = ? AND run_id = ?"
                " AND kind = 'action_track'",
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

    observations = []
    offset = 0
    while True:
        page = store.observations(limit=1000, offset=offset)
        observations.extend(page)
        if len(page) < 1000:
            break
        offset += len(page)

    written = 0
    actions_seen: set[str] = set()
    for interval in intervals:
        start, end = int(interval["start_ms"]), int(interval["end_ms"])
        inside = [
            item for item in observations
            if item["t_start_ms"] < end and item["t_end_ms"] > start
            and item["kind"] != "action_track"
        ]
        text, sources = _source_text(inside)
        actions = detect_actions(text)
        if not actions:
            continue
        motion_values = [
            float((item.get("payload") or {}).get("motion_intensity"))
            for item in inside
            if isinstance((item.get("payload") or {}).get("motion_intensity"), (int, float))
        ]
        motion = max(motion_values) if motion_values else 0.0
        evidence = [
            EvidenceRef(
                modality=item["modality"],
                t_start_ms=item["t_start_ms"],
                t_end_ms=max(item["t_end_ms"], item["t_start_ms"] + 1),
            )
            for item in sources[:5]
        ]
        if not evidence:
            continue
        store.add_observation(
            interval.get("id"),
            media_id=store.media_id, run_id=resolved,
            raw_t_start_ms=start, raw_t_end_ms=end,
            modality="objects", kind="action_track",
            payload={
                "actions": actions,
                "motion": round(motion, 3),
                "source_modalities": sorted({
                    item["modality"] for item in sources
                }),
            },
            confidence=0.55, confidence_kind="heuristic",
            extractor="action-lexicon", extractor_version="1",
            time_precision="range",
            evidence=evidence,
        )
        written += 1
        actions_seen.update(actions)
    store.index_search(resolved)
    return {
        "run_id": resolved,
        "intervals": len(intervals),
        "action_tracks": written,
        "actions": sorted(actions_seen),
    }


def _merge_spans(rows: list[dict], gap_ms: int = 500) -> list[dict]:
    spans: list[dict] = []
    for row in sorted(rows, key=lambda item: item["t_start_ms"]):
        for action in row["actions"]:
            last = next((
                span for span in reversed(spans)
                if span["action"] == action
                and row["t_start_ms"] <= span["t_end_ms"] + gap_ms
            ), None)
            if last is None:
                spans.append({
                    "action": action,
                    "t_start_ms": row["t_start_ms"],
                    "t_end_ms": row["t_end_ms"],
                    "max_motion": row["motion"],
                    "intervals": 1,
                    "confidence": row["confidence"],
                })
            else:
                last["t_end_ms"] = max(last["t_end_ms"], row["t_end_ms"])
                last["max_motion"] = max(last["max_motion"], row["motion"])
                last["intervals"] += 1
    return sorted(spans, key=lambda item: (item["t_start_ms"], item["action"]))


def query_tracks(
    store,
    *,
    action: str | None = None,
    min_motion: float = 0.0,
    start_ms: int | None = None,
    end_ms: int | None = None,
    run_id: int | None = None,
) -> dict:
    """Return merged action spans, optionally filtered by action/time/motion."""
    resolved = store._resolve_run_id(run_id)
    rows = []
    offset = 0
    while True:
        page = store.observations(limit=1000, offset=offset)
        for item in page:
            if item["kind"] != "action_track" or item.get("run_id") != resolved:
                continue
            payload = item.get("payload") or {}
            if start_ms is not None and item["t_end_ms"] <= start_ms:
                continue
            if end_ms is not None and item["t_start_ms"] >= end_ms:
                continue
            if float(payload.get("motion") or 0) < min_motion:
                continue
            actions = list(payload.get("actions") or [])
            if action:
                needle = action.casefold()
                actions = [a for a in actions if needle in a.casefold()]
            if not actions:
                continue
            rows.append({
                "t_start_ms": item["t_start_ms"],
                "t_end_ms": item["t_end_ms"],
                "actions": actions,
                "motion": float(payload.get("motion") or 0),
                "confidence": float(item.get("confidence") or 0.55),
                "observation_id": item["id"],
            })
        if len(page) < 1000:
            break
        offset += len(page)
    spans = _merge_spans(rows)
    for span in spans:
        span["at"] = format_timestamp(span["t_start_ms"])
    return {
        "run_id": resolved,
        "action_filter": action,
        "count": len(spans),
        "tracks": spans,
    }
