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
