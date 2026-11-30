import sqlite3
from pathlib import Path

import pytest

from svaf_store import SCHEMA_VERSION, SVAFStore, StoreError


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
