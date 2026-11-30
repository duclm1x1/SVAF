"""v1 ``.svaf.json`` ↔ v2 store bridge.

Imported v1 documents are preserved verbatim in ``meta.v1_document_json`` for
exact export. The store mapping is intentionally conservative: v1 fields are
recorded as ``partial`` coverage because v1 sampling density is unknown.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from svaf_store import EvidenceRef, SVAFStore, StoreError


def _norm(text: str) -> str:
    return " ".join(str(text).casefold().split())


def _as_int(value, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {field}: {value!r}") from exc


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
    confidence: float = 0.5,
    confidence_kind: str = "heuristic",
    params: dict | None = None,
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
        confidence=confidence,
        confidence_kind=confidence_kind,
        extractor="v1-import",
        extractor_version="1.1",
        time_precision="point" if t_start == t_end else "range",
        params=params,
        evidence=[evidence] if evidence else None,
    )


def import_v1(json_path: Path, db_path: Path) -> SVAFStore:
    """Import a v1 document atomically: temp DB, then os.replace."""
    json_path = Path(json_path)
    db_path = Path(db_path)
    doc = json.loads(json_path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("v1 document must be a JSON object")
    if db_path.exists():
        raise StoreError(f"store already exists: {db_path}")

    temp_path = db_path.with_name(f".{db_path.name}.{os.getpid()}.tmp")
    if temp_path.exists():
        temp_path.unlink()
    store: SVAFStore | None = None
    try:
        store = _import_into(doc, json_path, temp_path)
        store.close()
        store = None
        os.replace(temp_path, db_path)
    except Exception:
        if store is not None:
            store.close()
        temp_path.unlink(missing_ok=True)
        raise
    return SVAFStore.open(db_path)


def _import_into(doc: dict, json_path: Path, db_path: Path) -> SVAFStore:
    source = doc.get("source") if isinstance(doc.get("source"), dict) else {}
    raw_duration = source.get("duration_ms")
    duration = (
        int(raw_duration)
        if isinstance(raw_duration, (int, float)) and raw_duration > 0
        else None
    )
    source_input = str(source.get("input") or json_path.name)

    events = doc.get("events") if isinstance(doc.get("events"), list) else []
    # Validate all times before creating the store.
    parsed_events = []
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            raise ValueError(f"event {index} is not an object")
        raw_start = _as_int(event.get("t_start", 0), f"event {index}.t_start")
        raw_end = _as_int(event.get("t_end", raw_start), f"event {index}.t_end")
        parsed_events.append((index, event, raw_start, raw_end))

    store = SVAFStore.create(
        db_path,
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

    for index, event, raw_start, raw_end in parsed_events:
        start = max(0, raw_start)
        end = raw_end
        if duration is not None and start >= duration:
            warnings.append(f"event {index}: start beyond duration; clamped to end")
            start = max(0, duration - 1)
            end = duration
        if end <= start:
            warnings.append(f"event {index}: zero/negative length; stored as 1 ms")
            end = start + 1
        if duration is not None and end > duration:
            warnings.append(f"event {index}: end beyond duration; clamped")
            end = duration
            if end <= start:
                end = start + 1

        kind = str(event.get("type") or "scene")
        level = 1 if (kind == "delta" or raw_end <= raw_start) else 0
        try:
            interval = store.add_interval(
                start, end, run_id=run, kind=kind, level=level
            )
        except StoreError:
            warnings.append(
                f"event {index}: overlaps a level-{level} interval; stored at level 1"
            )
            interval = store.add_interval(
                start, end, run_id=run, kind=kind, level=1, allow_overlap=True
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

        text_count = 0
        seen_text: set[str] = set()
        points = [
            item for item in (text.get("observations") or [])
            if isinstance(item, dict) and str(item.get("text") or "").strip()
        ]
        point_norms = {_norm(item["text"]) for item in points}
        if text.get("onscreen"):
            onscreen = str(text["onscreen"]).strip()
            if onscreen and _norm(onscreen) not in point_norms:
                seen_text.add(_norm(onscreen))
                text_count += 1
                _add_observation(
                    store, run, interval, modality="text", kind="onscreen",
                    payload={"text": onscreen}, t_start=start, t_end=end,
                    evidence=EvidenceRef(modality="text", t_start_ms=start, t_end_ms=end),
                )
        for observation in points:
            value = str(observation.get("text") or "").strip()
            if not value or _norm(value) in seen_text:
                continue
            seen_text.add(_norm(value))
            text_count += 1
            t_ms = _as_int(observation.get("t_ms", start), "text.observations.t_ms")
            if t_ms < start or t_ms > end:
                warnings.append(f"event {index}: OCR point {t_ms} clamped to interval")
            raw_conf = observation.get("confidence")
            try:
                conf = float(raw_conf) if raw_conf is not None else 0.5
            except (TypeError, ValueError):
                conf = 0.5
            conf = max(0.0, min(conf, 1.0))
            _add_observation(
                store, run, interval, modality="text", kind="ocr",
                payload={
                    "text": value,
                    "confidence": raw_conf,
                    "engine": observation.get("engine"),
                    "bbox": observation.get("bbox"),
                },
                t_start=t_ms, t_end=t_ms,
                confidence=conf,
                evidence=EvidenceRef(
                    modality="text", t_start_ms=t_ms, t_end_ms=t_ms,
                    bbox=observation.get("bbox"),
                ),
            )
        for value in visual.get("onscreen_text") or []:
            value = str(value).strip()
            if value and _norm(value) not in seen_text:
                seen_text.add(_norm(value))
                text_count += 1
                _add_observation(
                    store, run, interval, modality="text", kind="vision_text",
                    payload={"text": value}, t_start=start, t_end=end,
                    evidence=EvidenceRef(modality="visual", t_start_ms=start, t_end_ms=end),
                )

        description = str(visual.get("description") or "").strip()
        tags = visual.get("tags") or []
        motion = visual.get("motion_intensity")
        if description or tags or motion is not None:
            _add_observation(
                store, run, interval, modality="visual", kind="description",
                payload={
                    "description": description,
                    "tags": tags,
                    "motion_intensity": motion,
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

        # v1 has no sampling proof: field presence is partial, never complete.
        coverage = {
            "speech": ("partial", 1) if transcript else ("missing", 0),
            "text": ("partial", text_count) if text_count else ("missing", 0),
            "visual": ("partial", 1) if (description or tags or motion is not None) else ("missing", 0),
            "metadata": ("complete", 1),
        }
        for layer, (status, observations_n) in coverage.items():
            store.add_coverage_segment(
                run_id=run, layer=layer, t_start_ms=start, t_end_ms=end,
                status=status, sampled_ms=0, observations_n=observations_n,
                reason=(
                    "v1 import: field present, sampling unknown"
                    if status == "partial"
                    else "v1 import: field absent"
                    if status == "missing"
                    else "v1 import: metadata present"
                ),
            )

    store.finish_run(run, "ready")
    store.set_meta("v1_import_warnings", json.dumps(warnings, ensure_ascii=False))
    return store


def _write_atomic(path: Path, text: str) -> None:
    import tempfile

    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    os.close(fd)
    try:
        Path(tmp_name).write_text(text, encoding="utf-8")
        os.replace(tmp_name, path)
    finally:
        try:
            Path(tmp_name).unlink()
        except OSError:
            pass


def export_v1_json(store: SVAFStore, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = store.meta.get("v1_document_json")
    if raw:
        doc = json.loads(raw)
        _write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=2))
        return path

    media = store.media
    counts = store.counts()
    with store._lock:
        run = store._conn.execute(
            "SELECT id FROM runs WHERE status = 'ready' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        run_id = int(run["id"]) if run else None
        rows = store._conn.execute(
            "SELECT * FROM intervals WHERE media_id = ? AND level = 0 "
            "AND (? IS NULL OR run_id = ?) "
            "ORDER BY start_ms, end_ms, id",
            (store.media_id, run_id, run_id),
        ).fetchall()
        omitted = store._conn.execute(
            "SELECT COUNT(*) FROM intervals WHERE media_id = ? AND level > 0 "
            "AND (? IS NULL OR run_id = ?)",
            (store.media_id, run_id, run_id),
        ).fetchone()[0]
    events = []
    text_observations = 0
    for row in rows:
        observations = [
            item for item in store.observations(row["id"], limit=1000)
            if run_id is None or item["run_id"] == run_id
        ]
        audio = " ".join(
            str(o["payload"].get("text") or "")
            for o in observations if o["modality"] == "speech"
        ).strip()
        text_values = [
            str(o["payload"].get("text") or "")
            for o in observations if o["modality"] == "text"
        ]
        text_observations += len(text_values)
        onscreen = " | ".join(text_values).strip()
        visual_obs = next(
            (o for o in observations if o["modality"] == "visual"), None
        )
        event = {
            "t_start": row["start_ms"],
            "t_end": row["end_ms"],
            "type": "scene" if row["kind"] == "shot" else row["kind"],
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
            "text_observations": text_observations,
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
            "run_id": run_id,
            "omitted_intervals": int(omitted),
            "note": "v2 stores tracks/words not representable in v1",
        },
    }
    _write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=2))
    return path
