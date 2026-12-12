"""Agent/LLM-assisted graph enrichment through a replay contract.

The deterministic graph remains the base layer. An agent can request a manifest
of observations/evidence, then submit extra entities, relations and claims.
Every accepted relation/claim must name an observation, from which SVAF takes
the existing evidence id; uncited items are rejected rather than stored.
"""

from __future__ import annotations

import json
from pathlib import Path

from svaf_store import SVAFStore


def _text(observation: dict) -> str:
    payload = observation.get("payload") or {}
    return " ".join(str(value) for value in (
        payload.get("text"), payload.get("description"),
        " ".join(payload.get("onscreen_text") or []),
    ) if value)


def build_enrichment_manifest(
    store: SVAFStore, *, run_id: int | None = None, limit: int = 200
) -> dict:
    resolved = store._resolve_run_id(run_id)
    observations = []
    for observation in store.observations(limit=1000):
        if observation["run_id"] != resolved:
            continue
        evidence = store.evidence_for(observation["id"])
        observations.append({
            "observation_id": observation["id"],
            "evidence_id": evidence[0]["id"] if evidence else None,
            "modality": observation["modality"],
            "kind": observation["kind"],
            "t_start_ms": observation["t_start_ms"],
            "t_end_ms": observation["t_end_ms"],
            "text": _text(observation),
        })
        if len(observations) >= limit:
            break
    return {
        "run_id": resolved,
        "duration_ms": store.media.get("duration_ms"),
        "entities": store.entities(),
        "observations": observations,
        "response_schema": {
            "entities": [{"kind": "name", "name": "...", "aliases": []}],
            "relations": [{
                "subject": {"kind": "person", "name": "SPEAKER_00"},
                "predicate": "mentions",
                "object": {"kind": "name", "name": "..."},
                "observation_id": 0,
                "event_id": None,
            }],
            "claims": [{
                "text": "...",
                "t_start_ms": 0,
                "t_end_ms": 0,
                "observation_id": 0,
                "subject": None,
                "predicate": None,
                "object": None,
            }],
        },
    }


def _entity_id(store: SVAFStore, item: dict | None) -> int | None:
    if not item:
        return None
    return store.add_entity(
        str(item.get("kind") or "name"),
        str(item.get("name") or ""),
        aliases=item.get("aliases"),
    )


def apply_enrichment(
    store: SVAFStore, payload: dict, *, run_id: int | None = None
) -> dict:
    resolved = store._resolve_run_id(run_id or payload.get("run_id"))
    if resolved is None:
        raise ValueError("store has no ready run")
    observations = {
        item["id"]: item for item in store.observations(limit=1000)
    }
    before_entities = {entity["id"] for entity in store.entities()}
    relations = 0
    claims = 0
    event_ids = {event["id"] for event in store.events(run_id=resolved)}
    for item in payload.get("relations") or []:
        observation_id = item.get("observation_id")
        observation = observations.get(int(observation_id)) if observation_id else None
        if observation is None:
            continue
        evidence = store.evidence_for(observation["id"])
        if not evidence:
            continue
        subject_id = _entity_id(store, item.get("subject"))
        object_id = _entity_id(store, item.get("object"))
        if subject_id is None or object_id is None:
            continue
        event_id = item.get("event_id")
        if event_id is not None and int(event_id) not in event_ids:
            event_id = None
        store.add_relation(
            subject_id=subject_id,
            predicate=str(item.get("predicate") or "related_to"),
            object_id=object_id,
            event_id=int(event_id) if event_id is not None else None,
            t_start_ms=observation["t_start_ms"],
            t_end_ms=max(observation["t_end_ms"], observation["t_start_ms"] + 1),
            confidence=float(item.get("confidence") or 0.6),
            evidence_id=evidence[0]["id"],
        )
        relations += 1
    for item in payload.get("claims") or []:
        observation_id = item.get("observation_id")
        observation = observations.get(int(observation_id)) if observation_id else None
        if observation is None:
            continue
        evidence = store.evidence_for(observation["id"])
        text = str(item.get("text") or "").strip()
        if not text or not evidence:
            continue
        start = int(item.get("t_start_ms") or observation["t_start_ms"])
        end = int(item.get("t_end_ms") or observation["t_end_ms"])
        if end <= start:
            end = start + 1
        store.add_claim(
            text=text, t_start_ms=start, t_end_ms=end,
            confidence=float(item.get("confidence") or 0.6),
            confidence_kind="heuristic",
            evidence=[(evidence[0]["id"], "supports")],
            run_id=resolved,
            subject_id=_entity_id(store, item.get("subject")),
            predicate=item.get("predicate"),
            object_id=_entity_id(store, item.get("object")),
        )
        claims += 1
    store.index_search(resolved)
    return {
        "run_id": resolved,
        "entities_added": len(
            {entity["id"] for entity in store.entities()} - before_entities
        ),
        "relations_added": relations,
        "claims_added": claims,
        "verification": store.verify_graph(),
    }


def enrich_from_files(
    index: str | Path, manifest_path: str | Path | None = None
) -> dict:
    store = SVAFStore.open(Path(index))
    try:
        if manifest_path is None:
            return build_enrichment_manifest(store)
        payload = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        return apply_enrichment(store, payload)
    finally:
        store.close()
