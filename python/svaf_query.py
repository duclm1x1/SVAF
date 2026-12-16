"""Hybrid retrieval, cited query planner, zoom cache and claim verification."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from svaf_answer import ANSWER_LAYERS, answer_at, parse_timestamp
from svaf_store import SVAFStore

_STOPWORDS = {
    "the", "a", "an", "what", "when", "where", "who", "why", "how",
    "is", "are", "was", "were", "does", "do", "did", "at", "in", "on",
    "of", "to", "for", "and", "or", "this", "that", "video", "show",
    "there", "which", "whose", "about", "shown", "screen", "visible",
    "kind", "many", "much", "playing", "play", "audible", "hear",
    "sound", "sounds",
}


def _time_in_question(question: str) -> int | None:
    match = re.search(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b", question)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3) or 0)
    return ((hour * 60 + minute) * 60 + second) * 1000


def _terms(question: str) -> str:
    words = [
        word for word in re.findall(r"[^\W_]+", question.casefold())
        if word not in _STOPWORDS and len(word) > 1
    ]
    return " ".join(words)


def _fts_query(question: str) -> str:
    words = _terms(question).split()
    parts = []
    for word in words:
        variants = {word}
        if word.endswith("s") and len(word) > 3:
            variants.add(word[:-1])
        parts.append("(" + " OR ".join(sorted(variants)) + ")")
    return " AND ".join(parts)


def _ensure_index(store: SVAFStore, run_id: int | None = None) -> int:
    from svaf_vector import enabled, index_vectors

    resolved = store._resolve_run_id(run_id)
    if store.meta.get("search_index_run_id") != str(resolved):
        store.index_search(resolved)
    if enabled() and store.meta.get("vector_index_run_id") != str(resolved):
        index_vectors(store, resolved)
    return 0


def _obs_citation(store: SVAFStore, observation_id: int) -> list[dict]:
    observation = store.observation(observation_id)
    if observation is None:
        return []
    return [
        {
            "evidence_id": item["id"],
            "observation_id": observation_id,
            "modality": item.get("modality"),
            "t_start_ms": item.get("t_start_ms"),
            "t_end_ms": item.get("t_end_ms"),
        }
        for item in store.evidence_for(observation_id)
    ]


def _hit_citation(store: SVAFStore, hit: dict) -> list[dict]:
    kind = hit["kind"]
    if kind == "observation":
        return _obs_citation(store, hit["ref_id"])
    if kind == "claim":
        claim = next(
            (item for item in store.claims() if item["id"] == hit["ref_id"]),
            None,
        )
        if not claim:
            return []
        result = []
        for evidence in claim["evidence"]:
            row = store.evidence(evidence["evidence_id"])
            if row:
                result.append({
                    "evidence_id": row["id"],
                    "observation_id": None,
                    "modality": row.get("modality"),
                    "t_start_ms": row.get("t_start_ms"),
                    "t_end_ms": row.get("t_end_ms"),
                    "claim_id": claim["id"],
                })
        return result
    if kind == "event":
        event = next(
            (item for item in store.events() if item["id"] == hit["ref_id"]),
            None,
        )
        if not event:
            return []
        result = []
        for observation_id in event["observation_ids"]:
            result.extend(_obs_citation(store, observation_id))
            if len(result) >= 5:
                break
        return result
    if kind == "summary":
        summary = next(
            (item for item in store.summaries() if item["id"] == hit["ref_id"]),
            None,
        )
        if not summary:
            return []
        return [
            {
                "evidence_id": evidence_id,
                "observation_id": None,
                "modality": None,
                "t_start_ms": summary["t_start_ms"],
                "t_end_ms": summary["t_end_ms"],
                "summary_id": summary["id"],
            }
            for evidence_id in summary["evidence"][:10]
            if store.evidence(evidence_id)
        ]
    return []


def retrieve(
    store: SVAFStore,
    question: str,
    *,
    top_k: int = 10,
    at_ms: int | None = None,
    window_ms: int = 5_000,
) -> list[dict]:
    _ensure_index(store)
    terms = _terms(question)
    lexical = store.search(
        _fts_query(question) or terms,
        limit=max(top_k * 3, 10),
        raw=True,
        start_ms=(
            max(0, at_ms - window_ms) if at_ms is not None else None
        ),
        end_ms=(at_ms + window_ms if at_ms is not None else None),
    ) if terms else []
    from svaf_vector import enabled, search_vectors

    vector = (
        search_vectors(store, question, limit=max(top_k * 3, 10))
        if enabled() else []
    )
    fused: dict[tuple[str, int], dict] = {}
    fts_weight = float(os.environ.get("SVAF_RRF_FTS", "1.0"))
    vector_weight = float(os.environ.get("SVAF_RRF_VECTOR", "1.0"))
    for rank, hit in enumerate(lexical):
        key = (hit["kind"], hit["ref_id"])
        fused[key] = {
            **hit,
            "score": fts_weight / (60 + rank + 1),
            "source": "fts",
        }
    for rank, hit in enumerate(vector):
        key = (hit["kind"], hit["ref_id"])
        if key in fused:
            fused[key]["score"] += vector_weight / (60 + rank + 1)
            fused[key]["source"] = "hybrid"
        else:
            fused[key] = {
                **hit,
                "score": vector_weight / (60 + rank + 1),
                "source": "vector",
            }
    hits = sorted(fused.values(), key=lambda item: -item["score"])
    retrieved = []
    seen = set()
    for hit in hits:
        if (hit["kind"], hit["ref_id"]) in seen:
            continue
        if at_ms is not None and not (
            hit["t_end_ms"] >= at_ms - window_ms
            and hit["t_start_ms"] <= at_ms + window_ms
        ):
            continue
        citations = _hit_citation(store, hit)
        if not citations:
            continue
        seen.add((hit["kind"], hit["ref_id"]))
        retrieved.append({**hit, "citations": citations})
        if len(retrieved) >= top_k:
            break
    return retrieved


def query(
    store: SVAFStore,
    question: str,
    *,
    at: str | int | None = None,
    window_ms: int = 5_000,
    top_k: int = 10,
) -> dict:
    at_ms = parse_timestamp(at) if at is not None else _time_in_question(question)
    from svaf_multilingual import expand_question

    retrieval_question = expand_question(question)
    retrieved = retrieve(
        store, retrieval_question, top_k=top_k, at_ms=at_ms, window_ms=window_ms
    )
    claims = []
    seen_text = set()
    answer = None
    if at_ms is not None:
        answer = answer_at(
            store.db_path, at_ms, window_ms=window_ms, question=question
        )
        for claim in answer["claims"]:
            citations = []
            for observation_id in claim.get("observation_ids", []):
                citations.extend(_obs_citation(store, observation_id))
            if not citations:
                continue
            text = claim["text"]
            if text in seen_text:
                continue
            seen_text.add(text)
            claims.append({
                "text": text,
                "kind": claim["kind"],
                "t_start_ms": claim["t_start_ms"],
                "t_end_ms": claim["t_end_ms"],
                "citations": citations,
            })
    for hit in retrieved:
        if len(claims) >= top_k:
            break
        if (
            at_ms is not None and answer is not None
            and answer["status"] == "unknown" and answer["gaps"]
        ):
            break
        text = hit["text"].strip()
        if not text or text in seen_text:
            continue
        seen_text.add(text)
        claims.append({
            "text": text,
            "kind": hit["kind"],
            "t_start_ms": hit["t_start_ms"],
            "t_end_ms": hit["t_end_ms"],
            "citations": hit["citations"],
        })
    claims = [claim for claim in claims if claim["citations"]]
    coverage = (
        answer["coverage"] if answer is not None else {
            "layers": {
                layer: store.coverage_in_range(
                    0, int(store.media.get("duration_ms") or 0), layer=layer
                )[layer]
                for layer in ANSWER_LAYERS
            },
            "gaps": [],
        }
    )
    ratios = [
        value["ratio"] for value in coverage["layers"].values()
        if value.get("ratio") is not None
    ]
    if not claims:
        status = "unknown"
    elif ratios and min(ratios) >= 0.999:
        status = "answered"
    else:
        status = "partial"
    return {
        "status": status,
        "question": question,
        "at_ms": at_ms,
        "window_ms": window_ms,
        "answer": " ".join(claim["text"] for claim in claims) or "unknown",
        "claims": claims,
        "retrieved": retrieved,
        "coverage": coverage,
        "gaps": coverage.get("gaps", []),
    }


def verify_claim(store: SVAFStore, claim: dict) -> dict:
    citations = claim.get("citations") or claim.get("evidence") or []
    if not citations:
        return {"status": "unknown", "checked": 0, "reason": "no citations"}
    checked = 0
    for citation in citations:
        evidence_id = (
            citation.get("evidence_id") if isinstance(citation, dict)
            else citation
        )
        row = store.evidence(evidence_id)
        if row is None:
            continue
        start = citation.get("t_start_ms") if isinstance(citation, dict) else None
        end = citation.get("t_end_ms") if isinstance(citation, dict) else None
        if start is not None and end is not None and claim.get("t_start_ms") is not None:
            if end < claim["t_start_ms"] or start > claim.get("t_end_ms", end):
                continue
        checked += 1
    if checked:
        return {"status": "supported", "checked": checked, "citations": citations}
    return {"status": "unknown", "checked": 0, "reason": "no matching evidence"}


def zoom(
    store: SVAFStore,
    at: str | int,
    *,
    window_ms: int = 5_000,
    layers: list[str] | None = None,
    max_items: int = 50,
) -> dict:
    at_ms = parse_timestamp(at)
    layers = layers or ["speech", "text", "visual", "audio"]
    key = hashlib.sha256(json.dumps({
        "media": store.media_id,
        "run": store._resolve_run_id(),
        "at": at_ms, "window": window_ms, "layers": layers,
        "max": max_items,
    }, sort_keys=True).encode("utf-8")).hexdigest()
    with store._lock:
        cached = store._conn.execute(
            "SELECT result_json FROM zoom_cache WHERE cache_key = ?", (key,)
        ).fetchone()
    if cached:
        result = json.loads(cached["result_json"])
        result["cached"] = True
        return result
    start = max(0, at_ms - window_ms)
    end = at_ms + window_ms
    observations = []
    offset = 0
    while len(observations) < max_items:
        page = store.observations(limit=1000, offset=offset)
        observations.extend([
            item for item in page
            if item["modality"] in layers
            and item["t_start_ms"] < end and item["t_end_ms"] > start
        ])
        if len(page) < 1000:
            break
        offset += len(page)
    observations = observations[:max_items]
    result = {
        "at_ms": at_ms,
        "window_ms": window_ms,
        "layers": layers,
        "observations": observations,
        "claims": [
            claim for claim in store.claims()
            if claim["t_start_ms"] < end and claim["t_end_ms"] > start
        ][:max_items],
        "coverage": {
            layer: store.coverage_in_range(start, end, layer=layer)[layer]
            for layer in ANSWER_LAYERS
        },
        "cached": False,
    }
    with store._lock, store._conn:
        store._conn.execute(
            "INSERT OR REPLACE INTO zoom_cache"
            " (cache_key, media_id, t_ms, mode, result_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (key, store.media_id, at_ms, "zoom",
             json.dumps(result, ensure_ascii=False),
             datetime.now(timezone.utc).isoformat()),
        )
    return result


def clip(
    store: SVAFStore,
    t_start: str | int,
    t_end: str | int,
    output: str | Path,
) -> dict:
    """Cut a source clip for a timestamp range using ffmpeg."""
    import os
    import subprocess
    import tempfile

    from online_reader import get_ffmpeg_input

    start_ms = parse_timestamp(t_start)
    end_ms = parse_timestamp(t_end)
    duration = int(store.media.get("duration_ms") or 0)
    if end_ms <= start_ms:
        raise ValueError("clip end must be after start")
    if duration and end_ms > duration:
        raise ValueError("clip end is outside the video")
    source, is_temp = get_ffmpeg_input(store.media["path"])
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        command = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{start_ms / 1000:.3f}", "-i", source,
            "-t", f"{(end_ms - start_ms) / 1000:.3f}",
            "-c", "copy", "-avoid_negative_ts", "make_zero", str(output),
        ]
        result = subprocess.run(command, capture_output=True, timeout=300)
        if result.returncode != 0:
            command = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{start_ms / 1000:.3f}", "-i", source,
                "-t", f"{(end_ms - start_ms) / 1000:.3f}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", str(output),
            ]
            result = subprocess.run(command, capture_output=True, timeout=600)
        if result.returncode != 0:
            raise RuntimeError(
                f"ffmpeg clip failed: {result.stderr[-300:].decode(errors='replace')}"
            )
        return {
            "status": "success",
            "output": str(output),
            "t_start_ms": start_ms,
            "t_end_ms": end_ms,
            "duration_ms": end_ms - start_ms,
            "bytes": os.path.getsize(output) if output.is_file() else 0,
        }
    finally:
        if is_temp:
            parent = os.path.dirname(source)
            if os.path.basename(parent).startswith("svaf_"):
                import shutil
                shutil.rmtree(parent, ignore_errors=True)


def chapters(store: SVAFStore) -> list[dict]:
    result = []
    for event in store.events():
        claims = [
            claim["text"] for claim in store.claims()
            if claim["t_start_ms"] < event["t_end_ms"]
            and claim["t_end_ms"] > event["t_start_ms"]
        ][:5]
        result.append({
            "t_start_ms": event["t_start_ms"],
            "t_end_ms": event["t_end_ms"],
            "title": (event.get("summary") or f"Event {event['id']}")[:120],
            "claims": claims,
        })
    return result


def query_path(index: str | Path, question: str, **kwargs) -> dict:
    store = SVAFStore.open(Path(index))
    try:
        return query(store, question, **kwargs)
    finally:
        store.close()
