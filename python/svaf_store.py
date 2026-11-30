"""SVAF v2 SQLite store: schema, lifecycle, runs, observations, coverage.

The store is the v2 full-context index. It is intentionally stdlib-only:
sqlite3, json, hashlib, datetime, threading.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 2


class StoreError(RuntimeError):
    """Raised when a store cannot be created, opened or verified."""


SCHEMA_SQL = """
CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE media (
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL,
  sha256 TEXT,
  duration_ms INTEGER,
  duration_source TEXT NOT NULL,
  source_status TEXT NOT NULL,
  fps REAL,
  width INTEGER,
  height INTEGER,
  streams_json TEXT
);

CREATE TABLE runs (
  id INTEGER PRIMARY KEY,
  status TEXT NOT NULL,
  profile TEXT NOT NULL,
  config_json TEXT NOT NULL,
  model_versions_json TEXT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  cost_usd REAL,
  error TEXT
);
CREATE INDEX idx_runs_status ON runs(status);

CREATE TABLE intervals (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER REFERENCES runs(id),
  parent_id INTEGER REFERENCES intervals(id),
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  kind TEXT NOT NULL,
  level INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_intervals_time ON intervals(media_id, level, start_ms, end_ms);

CREATE TABLE observations (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER NOT NULL REFERENCES runs(id),
  interval_id INTEGER REFERENCES intervals(id),
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  raw_t_start_ms INTEGER NOT NULL,
  raw_t_end_ms INTEGER NOT NULL,
  modality TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  text_norm TEXT,
  confidence REAL NOT NULL,
  confidence_kind TEXT NOT NULL,
  calibration_id TEXT,
  extractor TEXT NOT NULL,
  extractor_version TEXT NOT NULL,
  model TEXT,
  model_hash TEXT,
  prompt_hash TEXT,
  params_json TEXT,
  time_precision TEXT NOT NULL,
  boundary_slop_ms INTEGER NOT NULL DEFAULT 250,
  status TEXT NOT NULL DEFAULT 'active',
  supersedes_id INTEGER REFERENCES observations(id)
);
CREATE INDEX idx_obs_interval ON observations(interval_id);
CREATE INDEX idx_obs_time ON observations(media_id, t_start_ms, t_end_ms);
CREATE INDEX idx_obs_modality ON observations(media_id, modality, kind);
CREATE INDEX idx_obs_run ON observations(run_id);

CREATE TABLE evidence (
  id TEXT PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER REFERENCES runs(id),
  modality TEXT NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  frame_ms INTEGER,
  frame_pts INTEGER,
  frame_sha256 TEXT,
  frame_w INTEGER,
  frame_h INTEGER,
  coord_space TEXT,
  bbox_json TEXT,
  track_id TEXT,
  source_sha256 TEXT,
  params_json TEXT
);

CREATE TABLE observation_evidence (
  observation_id INTEGER NOT NULL REFERENCES observations(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  stance TEXT NOT NULL DEFAULT 'support',
  PRIMARY KEY (observation_id, evidence_id)
);

CREATE TABLE coverage_segments (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER NOT NULL REFERENCES runs(id),
  layer TEXT NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  status TEXT NOT NULL,
  reason TEXT,
  extractor TEXT,
  sampled_ms INTEGER NOT NULL DEFAULT 0,
  observations_n INTEGER NOT NULL DEFAULT 0,
  confidence REAL,
  confidence_kind TEXT
);
CREATE INDEX idx_coverage_time ON coverage_segments(media_id, layer, t_start_ms, t_end_ms);
CREATE INDEX idx_coverage_status ON coverage_segments(media_id, layer, status);

CREATE TABLE tracks (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER NOT NULL REFERENCES runs(id),
  kind TEXT NOT NULL,
  label TEXT,
  confidence REAL NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  attributes_json TEXT
);

CREATE TABLE track_points (
  track_id INTEGER NOT NULL REFERENCES tracks(id),
  t_ms INTEGER NOT NULL,
  bbox_json TEXT,
  frame_sha256 TEXT,
  confidence REAL,
  PRIMARY KEY (track_id, t_ms)
);

CREATE TABLE entities (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  name_norm TEXT NOT NULL,
  aliases_json TEXT,
  UNIQUE (kind, name_norm)
);

CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER NOT NULL REFERENCES runs(id),
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  kind TEXT NOT NULL,
  summary TEXT,
  confidence REAL NOT NULL
);

CREATE TABLE event_observations (
  event_id INTEGER NOT NULL REFERENCES events(id),
  observation_id INTEGER NOT NULL REFERENCES observations(id),
  PRIMARY KEY (event_id, observation_id)
);

CREATE TABLE relations (
  id INTEGER PRIMARY KEY,
  subject_id INTEGER NOT NULL REFERENCES entities(id),
  predicate TEXT NOT NULL,
  object_id INTEGER NOT NULL REFERENCES entities(id),
  event_id INTEGER REFERENCES events(id),
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  confidence REAL NOT NULL,
  evidence_id TEXT REFERENCES evidence(id)
);

CREATE TABLE claims (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER REFERENCES runs(id),
  text TEXT NOT NULL,
  subject_id INTEGER REFERENCES entities(id),
  predicate TEXT,
  object_id INTEGER REFERENCES entities(id),
  polarity TEXT NOT NULL DEFAULT 'positive',
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  confidence REAL NOT NULL,
  confidence_kind TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  supersedes_id INTEGER REFERENCES claims(id)
);

CREATE TABLE claim_evidence (
  claim_id INTEGER NOT NULL REFERENCES claims(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  stance TEXT NOT NULL,
  PRIMARY KEY (claim_id, evidence_id)
);

CREATE TABLE summaries (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER REFERENCES runs(id),
  level TEXT NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  text TEXT NOT NULL,
  source TEXT NOT NULL,
  evidence_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE zoom_cache (
  cache_key TEXT PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  t_ms INTEGER NOT NULL,
  mode TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


class SVAFStore:
    def __init__(self, db_path: Path, conn: sqlite3.Connection):
        self.db_path = Path(db_path)
        self._conn = conn
        self._lock = threading.RLock()

    @classmethod
    def create(
        cls,
        db_path: Path,
        *,
        source_path: str,
        duration_ms: int | None,
        duration_source: str = "unknown",
        source_sha256: str | None = None,
        fps: float | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> "SVAFStore":
        db_path = Path(db_path)
        if db_path.exists():
            raise StoreError(f"store already exists: {db_path}")
        db_path.parent.mkdir(parents=True, exist_ok=True)

        conn = _connect(db_path)
        try:
            conn.executescript(SCHEMA_SQL)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            created_at = _utc_now()
            svaf_id = hashlib.sha256(
                f"{source_path}|{duration_ms}|{created_at}".encode("utf-8")
            ).hexdigest()[:16]
            conn.execute(
                """
                INSERT INTO media
                  (id, path, sha256, duration_ms, duration_source, source_status,
                   fps, width, height, streams_json)
                VALUES (1, ?, ?, ?, ?, 'available', ?, ?, ?, NULL)
                """,
                (source_path, source_sha256, duration_ms, duration_source, fps, width, height),
            )
            meta = {
                "schema_version": str(SCHEMA_VERSION),
                "svaf_id": svaf_id,
                "created_at": created_at,
                "source_path": source_path,
                "source_sha256": source_sha256 or "",
                "duration_ms": "" if duration_ms is None else str(duration_ms),
                "duration_source": duration_source,
            }
            conn.executemany(
                "INSERT INTO meta(key, value) VALUES (?, ?)",
                list(meta.items()),
            )
            conn.commit()
            return cls(db_path, conn)
        except Exception:
            conn.close()
            raise

    @classmethod
    def open(cls, db_path: Path) -> "SVAFStore":
        db_path = Path(db_path)
        if not db_path.exists():
            raise StoreError(f"store not found: {db_path}")
        try:
            conn = _connect(db_path)
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version != SCHEMA_VERSION:
                raise StoreError(
                    f"unsupported schema version {version}; expected {SCHEMA_VERSION}"
                )
            table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media'"
            ).fetchone()
            if not table:
                raise StoreError("store is missing the media table")
            check = conn.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise StoreError(f"store quick_check failed: {check}")
            media = conn.execute("SELECT * FROM media WHERE id = 1").fetchone()
            if media is None:
                raise StoreError("store has no media row")
            return cls(db_path, conn)
        except StoreError:
            raise
        except sqlite3.DatabaseError as exc:
            raise StoreError(f"cannot open store: {exc}") from exc

    @property
    def schema_version(self) -> int:
        with self._lock:
            return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    @property
    def meta(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value FROM meta").fetchall()
            return {row["key"]: row["value"] for row in rows}

    @property
    def media(self) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM media WHERE id = 1").fetchone()
            return dict(row) if row else {}

    @property
    def media_id(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT id FROM media WHERE id = 1").fetchone()
            if row is None:
                raise StoreError("store has no media row")
            return int(row["id"])

    def verify(self) -> bool:
        with self._lock:
            result = self._conn.execute("PRAGMA integrity_check").fetchone()[0]
            return result == "ok"

    def pack(self, destination: Path) -> Path:
        destination = Path(destination)
        if destination.exists():
            raise StoreError(f"destination already exists: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._conn.execute("VACUUM INTO ?", (str(destination),))
        return destination

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None  # type: ignore[assignment]

    def __enter__(self) -> "SVAFStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
