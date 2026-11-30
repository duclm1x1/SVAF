import json
import sqlite3
from pathlib import Path

import pytest

from svaf_store import EvidenceRef, SCHEMA_VERSION, SVAFStore, StoreError


def test_create_open_and_user_version(tmp_path):
    db = tmp_path / "episode.svaf"
    with SVAFStore.create(
        db,
        source_path="video.mp4",
        duration_ms=9000,
        source_sha256="a" * 64,
    ) as store:
        assert store.schema_version == SCHEMA_VERSION == 2
        assert int(store.meta["duration_ms"]) == 9000
        assert store.meta["source_path"] == "video.mp4"
        assert store.media_id == 1
        assert store.verify() is True

    with SVAFStore.open(db) as store:
        assert store.meta["source_path"] == "video.mp4"
        assert store.media["duration_ms"] == 9000
        assert store.media["duration_source"] == "unknown"


def test_unknown_duration_is_allowed(tmp_path):
    db = tmp_path / "unknown.svaf"
    with SVAFStore.create(
        db, source_path="video.mp4", duration_ms=None, duration_source="unknown"
    ) as store:
        assert store.media["duration_ms"] is None
        assert store.meta["duration_ms"] == ""


def test_future_schema_is_rejected(tmp_path):
    db = tmp_path / "future.svaf"
    with SVAFStore.create(db, source_path="v.mp4", duration_ms=1):
        pass
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(StoreError, match="schema"):
        SVAFStore.open(db)


def test_corrupt_file_is_rejected(tmp_path):
    db = tmp_path / "corrupt.svaf"
    db.write_bytes(b"not a sqlite database")
    with pytest.raises(StoreError):
        SVAFStore.open(db)


def test_close_is_idempotent(tmp_path):
    db = tmp_path / "close.svaf"
    store = SVAFStore.create(db, source_path="v.mp4", duration_ms=1)
    store.close()
    store.close()


def test_pack_produces_standalone_file(tmp_path):
    db = tmp_path / "source.svaf"
    dest = tmp_path / "packed.svaf"
    with SVAFStore.create(db, source_path="v.mp4", duration_ms=9000) as store:
        store.pack(dest)
    with SVAFStore.open(dest) as store:
        assert store.media["duration_ms"] == 9000

def _store_with_run(tmp_path):
    store = SVAFStore.create(tmp_path / "x.svaf", source_path="v.mp4", duration_ms=9000)
    run = store.create_run(profile="fast", config={})
    return store, run


def test_interval_and_observation_with_evidence(tmp_path):
    store, run = _store_with_run(tmp_path)
    a = store.add_interval(0, 4000, run_id=run, kind="scene")
    b = store.add_interval(4000, 9000, run_id=run, parent_id=a, kind="scene")

    obs = store.add_observation(
        b, media_id=store.media_id, run_id=run,
        raw_t_start_ms=4200, raw_t_end_ms=5000,
        modality="speech", kind="word", payload={"text": "hello"},
        confidence=0.9, confidence_kind="model_score",
        extractor="faster-whisper", extractor_version="1.2.1",
        evidence=[EvidenceRef(modality="speech", t_start_ms=4200, t_end_ms=5000)],
    )

    assert store.observations(b)[0]["payload"] == {"text": "hello"}
    assert store.evidence_for(obs)[0]["modality"] == "speech"
    store.close()


def test_boundary_crossing_word_is_clamped_and_raw_preserved(tmp_path):
    store, run = _store_with_run(tmp_path)
    interval = store.add_interval(753000, 755000, run_id=run)

    obs = store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=752800, raw_t_end_ms=755200,
        modality="speech", kind="word", payload={"text": "xin chào"},
        confidence=0.8, confidence_kind="model_score",
        extractor="asr", extractor_version="1",
    )
    row = store.observations(interval)[0]

    assert row["id"] == obs
    assert row["t_start_ms"] == 753000
    assert row["t_end_ms"] == 755000
    assert row["raw_t_start_ms"] == 752800
    assert row["raw_t_end_ms"] == 755200
    assert row["text_norm"] == "xin chao"
    store.close()


def test_point_observation_is_allowed(tmp_path):
    store, run = _store_with_run(tmp_path)
    interval = store.add_interval(0, 4000, run_id=run)
    store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=1000, raw_t_end_ms=1000,
        modality="text", kind="ocr", payload={"text": "SCENE ONE"},
        confidence=0.99, confidence_kind="model_score",
        extractor="rapidocr", extractor_version="3",
        time_precision="point",
    )
    assert store.observations(interval)[0]["time_precision"] == "point"
    store.close()


def test_observation_outside_interval_is_quarantined(tmp_path):
    store, run = _store_with_run(tmp_path)
    interval = store.add_interval(0, 4000, run_id=run)
    obs = store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=5000, raw_t_end_ms=6000,
        modality="speech", kind="word", payload={"text": "outside"},
        confidence=0.5, confidence_kind="heuristic",
        extractor="asr", extractor_version="1",
    )
    row = store.observations(interval)[0]
    assert row["id"] == obs
    assert row["status"] == "quarantined"
    assert row["raw_t_start_ms"] == 5000
    store.close()


def test_overlapping_interval_is_rejected(tmp_path):
    store, run = _store_with_run(tmp_path)
    store.add_interval(0, 4000, run_id=run)
    with pytest.raises(StoreError, match="overlaps"):
        store.add_interval(3000, 5000, run_id=run)
    store.close()


def test_invalid_confidence_is_rejected(tmp_path):
    store, run = _store_with_run(tmp_path)
    interval = store.add_interval(0, 4000, run_id=run)
    with pytest.raises(StoreError, match="confidence"):
        store.add_observation(
            interval, media_id=store.media_id, run_id=run,
            raw_t_start_ms=0, raw_t_end_ms=1000,
            modality="speech", kind="word", payload={"text": "x"},
            confidence=1.5, confidence_kind="model_score",
            extractor="asr", extractor_version="1",
        )
    store.close()

def test_two_runs_are_isolated(tmp_path):
    store = SVAFStore.create(tmp_path / "runs.svaf", source_path="v.mp4", duration_ms=9000)
    run1 = store.create_run(profile="fast", config={})
    interval1 = store.add_interval(0, 9000, run_id=run1)
    store.add_coverage_segment(
        run_id=run1, layer="text", t_start_ms=0, t_end_ms=9000, status="complete"
    )
    store.finish_run(run1, "ready")

    run2 = store.create_run(profile="fast", config={})
    store.add_interval(0, 9000, run_id=run2)  # same interval is legal in a new run
    store.add_coverage_segment(
        run_id=run2, layer="text", t_start_ms=0, t_end_ms=9000, status="missing"
    )
    store.finish_run(run2, "ready")

    assert store.coverage_summary(run_id=run1)["text"]["ratio"] == 1.0
    assert store.coverage_summary(run_id=run2)["text"]["ratio"] == 0.0
    assert store.coverage_summary()["text"]["ratio"] == 0.0  # latest ready run
    assert store.timeline(0, 9000)["total_intervals"] == 1
    assert store.timeline(0, 9000, run_id=run1)["total_intervals"] == 1
    assert interval1 != store.timeline(0, 9000)["intervals"][0]["id"]
    out = tmp_path / "runs.v1.json"
    store.export_v1_json(out)
    assert len(json.loads(out.read_text(encoding="utf-8"))["events"]) == 1
    store.close()


def test_boundary_slop_clamps_near_word_and_quarantines_far(tmp_path):
    store = SVAFStore.create(tmp_path / "slop.svaf", source_path="v.mp4", duration_ms=9000)
    run = store.create_run(profile="fast", config={})
    interval = store.add_interval(1000, 2000, run_id=run)

    near = store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=800, raw_t_end_ms=900,
        modality="speech", kind="word", payload={"text": "near"},
        confidence=0.8, confidence_kind="model_score",
        extractor="asr", extractor_version="1",
    )
    far = store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=600, raw_t_end_ms=700,
        modality="speech", kind="word", payload={"text": "far"},
        confidence=0.8, confidence_kind="model_score",
        extractor="asr", extractor_version="1",
    )

    near_row = next(o for o in store.observations(interval) if o["id"] == near)
    far_row = next(o for o in store.observations(interval) if o["id"] == far)
    assert near_row["status"] == "active"
    assert near_row["t_start_ms"] == near_row["t_end_ms"] == 1000
    assert near_row["time_precision"] == "point"
    assert near_row["raw_t_start_ms"] == 800
    assert far_row["status"] == "quarantined"
    assert far_row["t_start_ms"] == far_row["t_end_ms"] == 1000
    assert far_row["time_precision"] == "point"
    store.close()


def test_evidence_distinguishes_frame_geometry_and_params(tmp_path):
    store = SVAFStore.create(tmp_path / "ev.svaf", source_path="v.mp4", duration_ms=9000)
    run = store.create_run(profile="fast", config={})
    interval = store.add_interval(0, 9000, run_id=run)
    a = store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=1000, raw_t_end_ms=1000,
        modality="text", kind="ocr", payload={"text": "A"},
        confidence=0.9, confidence_kind="model_score",
        extractor="ocr", extractor_version="1", time_precision="point",
        evidence=[EvidenceRef(modality="text", t_start_ms=1000, t_end_ms=1000,
                               frame_w=1280, frame_h=720, params={"box": 1})],
    )
    b = store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=1000, raw_t_end_ms=1000,
        modality="text", kind="ocr", payload={"text": "B"},
        confidence=0.9, confidence_kind="model_score",
        extractor="ocr", extractor_version="1", time_precision="point",
        evidence=[EvidenceRef(modality="text", t_start_ms=1000, t_end_ms=1000,
                               frame_w=640, frame_h=360, params={"box": 2})],
    )
    assert len(store.evidence_for(a)) == 1
    assert len(store.evidence_for(b)) == 1
    assert store.evidence_for(a)[0]["id"] != store.evidence_for(b)[0]["id"]
    store.close()

def test_failed_open_releases_file(tmp_path):
    db = tmp_path / "future.svaf"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("PRAGMA user_version=99")
    conn.execute("CREATE TABLE media (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

    with pytest.raises(StoreError):
        SVAFStore.open(db)
    db.unlink()  # must not be locked or mutated into WAL by the failed open


def test_partial_schema_is_rejected(tmp_path):
    db = tmp_path / "partial.svaf"
    with SVAFStore.create(db, source_path="v.mp4", duration_ms=9000):
        pass
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TABLE coverage_segments")
    with pytest.raises(StoreError, match="coverage_segments"):
        SVAFStore.open(db)

def test_timeline_truncation_and_point_at_start(tmp_path):
    store = SVAFStore.create(tmp_path / "timeline.svaf", source_path="v.mp4", duration_ms=9000)
    run = store.create_run(profile="fast", config={})
    intervals = []
    for i in range(150):
        start = i * 50
        intervals.append(store.add_interval(start, start + 50, run_id=run))
    store.add_observation(
        intervals[100], media_id=store.media_id, run_id=run,
        raw_t_start_ms=5000, raw_t_end_ms=5000,
        modality="text", kind="ocr", payload={"text": "AT 5000"},
        confidence=0.9, confidence_kind="model_score",
        extractor="ocr", extractor_version="1", time_precision="point",
    )

    page = store.timeline(0, 9000, limit=50)
    assert page["truncated"] is True
    assert page["total_intervals"] == 150
    assert page["next_cursor"] == "50"
    assert any(
        o["t_start_ms"] == 5000 and o["t_end_ms"] == 5000
        for o in page["observations"]
    )
    store.close()
