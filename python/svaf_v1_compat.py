"""v1 ``.svaf.json`` ↔ v2 store bridge.

The v1 document is preserved verbatim in ``meta.v1_document_json`` so an
imported file can be exported byte-for-byte (parsed-JSON equality). Stores
created directly in v2 are exported as a lossy level-0 projection.
"""

from __future__ import annotations

import json
from pathlib import Path

from svaf_store import EvidenceRef, SVAFStore


def _norm(text: str) -> str:
    return " ".join(str(text).casefold().split())


def _add_observation(
    store: SVAFStore,
    run_id: int,
    interval_id: int,
    *,
    modality: str,
    kind: str,
    payload: dict,
    t_start: int,
    t_end: int,
    evidence: EvidenceRef | None = None,
) -> int:
    return store.add_observation(
        interval_id,
        media_id=store.media_id,
        run_id=run_id,
        raw_t_start_ms=t_start,
        raw_t_end_ms=t_end,
        modality=modality,
        kind=kind,
        payload=payload,
        confidence=0.5,
        confidence_kind="heuristic",
        extractor="v1-import",
        extractor_version="1.1",
        time_precision="point" if t_start == t_end else "range",
        evidence=[evidence] if evidence else None,
    )


def import_v1(json_path: Path, db_path: Path) -> SVAFStore:
    json_path = Path(json_path)
    doc = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("v1 document must be a JSON object")

    source = doc.get("source") if isinstance(doc.get("source"), dict) else {}
    raw_duration = source.get("duration_ms")
    duration = int(raw_duration) if isinstance(raw_duration, (int, float)) and raw_duration > 0 else None
    source_input = str(source.get("input") or json_path.name)

    store = SVAFStore.create(
        Path(db_path),
        source_path=source_input,
        duration_ms=duration,
        duration_source="container" if duration else "unknown",
        width=source.get("width"),
        height=source.get("height"),
        source_sha256=None,
    )
    store.set_meta("v1_document_json", json.dumps(doc, ensure_ascii=False))
    store.set_meta("v1_created_at", str(doc.get("created_at") or ""))
    store.set_meta("v1_svaf_version", str(doc.get("svaf_version") or "1.1"))
    store.set_meta("v1_manifest_json", json.dumps(doc.get("manifest") or {}, ensure_ascii=False))
    store.set_meta("v1_source_json", json.dumps(source, ensure_ascii=False))

    run = store.create_run(profile="v1-import", config={"source": str(json_path)})
    warnings: list[str] = []
    events = doc.get("events") if isinstance(doc.get("events"), list) else []

    for index, event in enumerate(events):
        if not isinstance(event, dict):
            warnings.append(f"event {index}: not an object; skipped")
            continue
        raw_start = int(event.get("t_start") or 0)
        raw_end = int(event.get("t_end") or raw_start)
        start = max(0, raw_start)
        end = raw_end
        if end <= start:
            warnings.append(f"event {index}: zero/negative length; stored as 1 ms")
            end = start + 1
        if duration is not None and end > duration:
            warnings.append(f"event {index}: end beyond duration; clamped")
            end = duration
            if end <= start:
                end = start + 1

        kind = str(event.get("type") or "scene")
        interval = store.add_interval(
            start, end, run_id=run, kind=kind, allow_overlap=True
        )
        store.set_meta(f"v1_event_{interval}", json.dumps(event, ensure_ascii=False))

        audio = event.get("audio") if isinstance(event.get("audio"), dict) else {}
        text = event.get("text") if isinstance(event.get("text"), dict) else {}
        visual = event.get("visual") if isinstance(event.get("visual"), dict) else {}
        transcript = str(audio.get("transcript") or "").strip()
        if transcript:
            _add_observation(
                store, run, interval, modality="speech", kind="transcript",
                payload={"text": transcript}, t_start=start, t_end=end,
                evidence=EvidenceRef(modality="speech", t_start_ms=start, t_end_ms=end),
            )

        seen_text: set[str] = set()
        if text.get("onscreen"):
            onscreen = str(text["onscreen"]).strip()
            if onscreen:
                seen_text.add(_norm(onscreen))
                _add_observation(
                    store, run, interval, modality="text", kind="onscreen",
                    payload={"text": onscreen}, t_start=start, t_end=end,
                    evidence=EvidenceRef(modality="text", t_start_ms=start, t_end_ms=end),
                )
        for observation in text.get("observations") or []:
            if not isinstance(observation, dict):
                continue
            value = str(observation.get("text") or "").strip()
            if not value:
                continue
            seen_text.add(_norm(value))
            t_ms = int(observation.get("t_ms") or start)
            _add_observation(
                store, run, interval, modality="text", kind="ocr",
                payload={
                    "text": value,
                    "confidence": observation.get("confidence"),
                    "engine": observation.get("engine"),
                    "bbox": observation.get("bbox"),
                },
                t_start=max(start, min(t_ms, end)),
                t_end=max(start, min(t_ms, end)),
                evidence=EvidenceRef(
                    modality="text", t_start_ms=t_ms, t_end_ms=t_ms,
                    bbox=observation.get("bbox"),
                ),
            )
        for value in visual.get("onscreen_text") or []:
            value = str(value).strip()
            if value and _norm(value) not in seen_text:
                seen_text.add(_norm(value))
                _add_observation(
                    store, run, interval, modality="text", kind="vision_text",
                    payload={"text": value}, t_start=start, t_end=end,
                    evidence=EvidenceRef(modality="visual", t_start_ms=start, t_end_ms=end),
                )

        description = str(visual.get("description") or "").strip()
        tags = visual.get("tags") or []
        if description or tags:
            _add_observation(
                store, run, interval, modality="visual", kind="description",
                payload={
                    "description": description,
                    "tags": tags,
                    "motion_intensity": visual.get("motion_intensity"),
                },
                t_start=start, t_end=end,
                evidence=EvidenceRef(modality="visual", t_start_ms=start, t_end_ms=end),
            )

        if kind == "delta" or event.get("delta"):
            _add_observation(
                store, run, interval, modality="metadata", kind="delta",
                payload={"delta": event.get("delta")}, t_start=start, t_end=end,
                evidence=EvidenceRef(modality="metadata", t_start_ms=start, t_end_ms=end),
            )

        coverage = {
            "speech": "complete" if transcript else "missing",
            "text": "complete" if seen_text else "missing",
            "visual": "complete" if (description or tags) else "missing",
            "metadata": "complete",
        }
        for layer, status in coverage.items():
            store.add_coverage_segment(
                run_id=run, layer=layer, t_start_ms=start, t_end_ms=end,
                status=status,
                observations_n=1 if status == "complete" else 0,
                reason="v1 import: field present" if status == "complete" else "v1 import: field absent",
            )

    store.finish_run(run, "ready")
    store.set_meta("v1_import_warnings", json.dumps(warnings, ensure_ascii=False))
    return store


def export_v1_json(store: SVAFStore, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = store.meta.get("v1_document_json")
    if raw:
        doc = json.loads(raw)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    media = store.media
    counts = store.counts()
    events = []
    with store._lock:
        rows = store._conn.execute(
            "SELECT * FROM intervals WHERE media_id = ? AND level = 0 "
            "ORDER BY start_ms, end_ms, id",
            (store.media_id,),
        ).fetchall()
    for row in rows:
        observations = store.observations(row["id"], limit=1000)
        audio = " ".join(
            str(o["payload"].get("text") or "")
            for o in observations if o["modality"] == "speech"
        ).strip()
        onscreen = " | ".join(
            str(o["payload"].get("text") or "")
            for o in observations if o["modality"] == "text"
        ).strip()
        visual_obs = next(
            (o for o in observations if o["modality"] == "visual"), None
        )
        event = {
            "t_start": row["start_ms"],
            "t_end": row["end_ms"],
            "type": row["kind"],
        }
        if audio:
            event["audio"] = {"transcript": audio}
        if onscreen:
            event["text"] = {"onscreen": onscreen}
        if visual_obs:
            payload = visual_obs["payload"]
            event["visual"] = {
                "description": payload.get("description", ""),
                "tags": payload.get("tags", []),
                "motion_intensity": payload.get("motion_intensity"),
            }
        events.append(event)

    doc = {
        "svaf_version": store.meta.get("v1_svaf_version") or "1.1",
        "created_at": store.meta.get("v1_created_at") or store.meta.get("created_at"),
        "source": {
            "type": "local",
            "input": media.get("path"),
            "duration_ms": media.get("duration_ms"),
            "width": media.get("width"),
            "height": media.get("height"),
        },
        "manifest": {
            "total_events": len(events),
            "scenes": sum(1 for e in events if e["type"] == "scene"),
            "deltas": sum(1 for e in events if e["type"] == "delta"),
            "has_speech": any("audio" in e for e in events),
            "has_visual_descriptions": any("visual" in e for e in events),
            "has_onscreen_text": any("text" in e for e in events),
            "text_engine": None,
            "text_observations": sum(1 for e in events if "text" in e),
            "language_detected": "unknown",
            "vision_model": None,
        },
        "index": [
            {"t": e["t_start"], "type": e["type"], "offset": i}
            for i, e in enumerate(events)
        ],
        "events": events,
        "x_svaf_v2": {
            "lossy": True,
            "counts": counts,
            "note": "v2 stores tracks/words not representable in v1",
        },
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
