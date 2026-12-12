"""Deterministic cross-modal fusion: events, entities, relations, claims,
and micro/meso/macro summaries.

No LLM is required. The pass is intentionally conservative: every relation
and claim is created only with an existing evidence row, and entity names are
canonicalized before the UNIQUE(kind, name_norm) insert.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from svaf_store import SVAFStore

_WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100, "thousand": 1000,
}
_STOPWORDS = {
    "the", "a", "an", "this", "that", "these", "those", "we", "they",
    "he", "she", "it", "i", "you", "on", "at", "in", "of", "and", "or",
    "but", "for", "to", "from", "with", "as", "by", "is", "are", "was",
}
_MONEY = re.compile(
    r"(?:\$|₫|usd|vnd)\s?\d[\d.,]*|\d[\d.,]*\s?(?:usd|vnd|₫|dollars?)",
    re.IGNORECASE,
)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_CLOCK = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
_DATE_WORD = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"january|february|march|april|may|june|july|august|september|"
    r"october|november|december)\b",
    re.IGNORECASE,
)


def _parse_word_number(tokens: list[str]) -> int | None:
    total = 0
    current = 0
    for token in tokens:
        value = _WORD_NUMBERS.get(token)
        if value is None:
            return None
        if value == 100:
            current = max(1, current) * 100
        elif value == 1000:
            total += max(1, current) * 1000
            current = 0
        else:
            current += value
    if any(token not in _WORD_NUMBERS for token in tokens):
        return None
    return total + current


def canonicalize_text(value: str) -> str:
    text = unicodedata.normalize("NFC", str(value)).casefold().strip()
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    words = text.split()
    output: list[str] = []
    index = 0
    while index < len(words):
        matched = None
        for length in range(min(4, len(words) - index), 0, -1):
            phrase = words[index:index + length]
            number = _parse_word_number(phrase)
            if number is not None:
                matched = (str(number), length)
                break
        if matched:
            output.append(matched[0])
            index += matched[1]
        else:
            output.append(words[index])
            index += 1
    return re.sub(r"\s+", " ", " ".join(output)).strip()


def _display_entities(text: str) -> list[dict]:
    found: list[dict] = []
    for match in _MONEY.finditer(text):
        raw = match.group(0)
        digits = re.sub(r"[^\d]", "", raw)
        if digits:
            found.append({
                "kind": "money",
                "name": digits,
                "aliases": [raw],
            })
    for regex, kind in ((_YEAR, "date"), (_CLOCK, "date"), (_DATE_WORD, "date")):
        for match in regex.finditer(text):
            found.append({"kind": kind, "name": match.group(0)})
    tokens = re.findall(r"[^\W_][\w'’.-]*", text, re.UNICODE)
    phrase: list[str] = []
    for token in tokens + [""]:
        clean = token.strip(".,;:!?()[]\"'")
        if clean and clean[0].isupper() and clean.casefold() not in _STOPWORDS:
            phrase.append(clean)
            continue
        if phrase:
            if len(phrase) >= 2 or (len(phrase) == 1 and len(phrase[0]) > 2):
                found.append({"kind": "name", "name": " ".join(phrase)})
            phrase = []
    unique: dict[tuple[str, str], dict] = {}
    for item in found:
        key = (item["kind"], SVAFStore.canonical_name(item["name"]))
        unique.setdefault(key, item)
    return list(unique.values())


def _text_of(observation: dict) -> str:
    payload = observation.get("payload") or {}
    values = [
        payload.get("text"),
        payload.get("description"),
        " ".join(payload.get("onscreen_text") or []),
    ]
    return " ".join(str(value) for value in values if value).strip()


def _all_observations(store: SVAFStore) -> list[dict]:
    result: list[dict] = []
    offset = 0
    while True:
        page = store.observations(limit=1000, offset=offset)
        result.extend(page)
        if len(page) < 1000:
            return result
        offset += len(page)


def _evidence_id(store: SVAFStore, observation_id: int) -> str | None:
    evidence = store.evidence_for(observation_id)
    return evidence[0]["id"] if evidence else None


def _timestamp(t_ms: int) -> str:
    seconds = max(0, int(t_ms) // 1000)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _event_claims(store, run_id, event_id, observations, speaker_entity):
    claims = []
    speech = [item for item in observations if item["modality"] == "speech"]
    visual = [item for item in observations if item["modality"] == "visual"]
    text = [item for item in observations if item["modality"] == "text"]
    if speech:
        quote = " ".join(
            str(item["payload"].get("text") or "") for item in speech
        ).strip()
        evidence = [
            evidence for evidence in (
                _evidence_id(store, item["id"]) for item in speech[:8]
            ) if evidence
        ]
        speaker = next(
            (item["payload"].get("speaker") for item in speech
             if item["payload"].get("speaker")),
            None,
        )
        if quote and evidence:
            claims.append(store.add_claim(
                text=(f"Speaker {speaker} said: \"{quote}\"" if speaker
                      else f"Said: \"{quote}\""),
                t_start_ms=min(item["t_start_ms"] for item in speech),
                t_end_ms=max(item["t_end_ms"] for item in speech),
                confidence=0.7, confidence_kind="heuristic",
                evidence=[(item, "supports") for item in evidence],
                run_id=run_id,
                subject_id=speaker_entity,
                predicate="said",
            ))
    if visual:
        item = visual[0]
        description = str(item["payload"].get("description") or "").strip()
        evidence = _evidence_id(store, item["id"])
        if description and evidence:
            claims.append(store.add_claim(
                text=f"On screen: {description}",
                t_start_ms=item["t_start_ms"], t_end_ms=item["t_end_ms"],
                confidence=float(item.get("confidence") or 0.6),
                confidence_kind="heuristic",
                evidence=[(evidence, "supports")],
                run_id=run_id, predicate="shows",
            ))
    for item in text[:3]:
        value = str(item["payload"].get("text") or "").strip()
        evidence = _evidence_id(store, item["id"])
        if value and evidence:
            claims.append(store.add_claim(
                text=f"On-screen text: {value}",
                t_start_ms=item["t_start_ms"], t_end_ms=item["t_end_ms"],
                confidence=float(item.get("confidence") or 0.6),
                confidence_kind="heuristic",
                evidence=[(evidence, "supports")],
                run_id=run_id, predicate="displays",
            ))
    return claims


def build_graph(
    store: SVAFStore,
    *,
    run_id: int | None = None,
    summary_limit: int = 20,
) -> dict:
    resolved = store._resolve_run_id(run_id)
    if resolved is None:
        raise ValueError("store has no ready run")
    store.clear_graph(resolved)
    observations = _all_observations(store)
    duration = int(store.media.get("duration_ms") or 0)
    intervals = store.intervals(run_id=resolved)
    if not intervals:
        intervals = [{
            "id": None, "start_ms": 0, "end_ms": duration,
        }]
    events = 0
    claims = 0
    relations = 0
    micro = []
    for interval in intervals:
        start, end = interval["start_ms"], interval["end_ms"]
        inside = [
            item for item in observations
            if item["t_start_ms"] < end and item["t_end_ms"] > start
        ]
        if not inside:
            continue
        speech = [item for item in inside if item["modality"] == "speech"]
        visual = [item for item in inside if item["modality"] == "visual"]
        text = [item for item in inside if item["modality"] == "text"]
        parts = []
        if speech:
            parts.append(" ".join(
                str(item["payload"].get("text") or "") for item in speech
            ).strip())
        if visual:
            parts.append(str(visual[0]["payload"].get("description") or ""))
        if text:
            parts.append(str(text[0]["payload"].get("text") or ""))
        summary = " | ".join(part for part in parts if part)[:500]
        event_id = store.add_event(
            run_id=resolved, t_start_ms=start, t_end_ms=end, kind="scene",
            summary=summary or None,
            confidence=sum(float(item.get("confidence") or 0.6)
                           for item in inside) / len(inside),
            observation_ids=[item["id"] for item in inside],
        )
        events += 1
        speakers = sorted({
            str(item["payload"]["speaker"])
            for item in speech if item["payload"].get("speaker")
        })
        speaker_entity = (
            store.add_entity("person", speakers[0]) if speakers else None
        )
        entities = []
        for item in inside:
            for entity in _display_entities(_text_of(item)):
                entity_id = store.add_entity(
                    entity["kind"], entity["name"],
                    aliases=entity.get("aliases"),
                )
                entities.append((entity_id, item))
        subject_id = speaker_entity
        if subject_id is None and entities:
            subject_id = store.add_entity("source", "media")
        seen_entities: set[int] = set()
        for entity_id, item in entities:
            if entity_id == subject_id or entity_id in seen_entities:
                continue
            evidence = _evidence_id(store, item["id"])
            if not evidence:
                continue
            seen_entities.add(entity_id)
            store.add_relation(
                subject_id=subject_id, predicate="mentions", object_id=entity_id,
                event_id=event_id, t_start_ms=item["t_start_ms"],
                t_end_ms=max(item["t_end_ms"], item["t_start_ms"] + 1),
                confidence=0.6, evidence_id=evidence,
            )
            relations += 1
        claims += len(_event_claims(
            store, resolved, event_id, inside, speaker_entity
        ))
        evidence_ids = [
            evidence for evidence in (
                _evidence_id(store, item["id"]) for item in inside[:12]
            ) if evidence
        ]
        micro.append({
            "t_start_ms": start, "t_end_ms": end,
            "text": f"[{_timestamp(start)}] {summary[:300]}",
            "evidence": evidence_ids,
        })

    for item in micro[:summary_limit]:
        store.add_summary(
            level="micro", t_start_ms=item["t_start_ms"],
            t_end_ms=item["t_end_ms"], text=item["text"],
            source="heuristic-fusion", run_id=resolved,
            evidence=item["evidence"],
        )
    buckets: dict[int, list[dict]] = {}
    for item in micro:
        buckets.setdefault(item["t_start_ms"] // 60_000, []).append(item)
    for _, group in sorted(buckets.items()):
        store.add_summary(
            level="meso", t_start_ms=group[0]["t_start_ms"],
            t_end_ms=group[-1]["t_end_ms"],
            text=f"[{_timestamp(group[0]['t_start_ms'])}] " + " ".join(
                item["text"] for item in group
            )[:1000],
            source="heuristic-fusion", run_id=resolved,
            evidence=[evidence for item in group for evidence in item["evidence"]][:50],
        )
    store.add_summary(
        level="macro", t_start_ms=0, t_end_ms=duration,
        text=(
            f"Video with {events} events, {len(store.entities())} entities, "
            f"{len(store.relations())} relations, {claims} claims. "
            + " ".join(item["text"] for item in micro[:10])
        )[:2000],
        source="heuristic-fusion", run_id=resolved,
        evidence=[evidence for item in micro for evidence in item["evidence"]][:50],
    )
    return {
        "run_id": resolved,
        "events": events,
        "entities": len(store.entities()),
        "relations": relations,
        "claims": claims,
        "summaries": len(store.summaries()),
        "verification": store.verify_graph(),
    }


def query_graph(store: SVAFStore, at_ms: int, *, window_ms: int = 5_000) -> dict:
    start = max(0, at_ms - window_ms)
    end = at_ms + window_ms
    events = [
        event for event in store.events()
        if event["t_start_ms"] < end and event["t_end_ms"] > start
    ]
    claims = [
        claim for claim in store.claims()
        if claim["t_start_ms"] < end and claim["t_end_ms"] > start
    ]
    relations = [
        relation for relation in store.relations()
        if relation["t_start_ms"] < end and relation["t_end_ms"] > start
    ]
    entities = {
        entity["id"]: entity for entity in store.entities()
        if entity["id"] in {
            relation["subject_id"] for relation in relations
        } | {
            relation["object_id"] for relation in relations
        }
    }
    return {
        "at_ms": at_ms,
        "window_ms": window_ms,
        "events": events,
        "claims": claims,
        "relations": relations,
        "entities": list(entities.values()),
    }


def build_graph_for_path(
    index: str | Path, *, run_id: int | None = None
) -> dict:
    path = Path(index)
    if path.suffix != ".svaf":
        raise ValueError("graph build requires a .svaf store")
    store = SVAFStore.open(path)
    try:
        return build_graph(store, run_id=run_id)
    finally:
        store.close()
