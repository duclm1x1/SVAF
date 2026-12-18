"""SVAF v2 SQLite store: schema, lifecycle, runs, observations, coverage.

The store is the v2 full-context index. It is intentionally stdlib-only:
sqlite3, json, hashlib, datetime, threading.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 2
CONFIDENCE_KINDS = {"model_score", "calibrated", "heuristic"}
TIME_PRECISIONS = {"point", "range"}
RUN_STATUSES = {"building", "ready", "failed", "cancelled"}
LAYERS = (
    "speech", "speaker", "text", "visual", "objects", "audio",
    "metadata", "graph",
)
STATUSES = ("missing", "partial", "complete", "empty", "skipped", "error")
REQUIRED_TABLES = (
    "meta", "media", "runs", "intervals", "observations", "evidence",
    "observation_evidence", "coverage_segments", "tracks", "track_points",
    "entities", "events", "event_observations", "relations", "claims",
    "claim_evidence", "summaries", "zoom_cache",
)


@dataclass(frozen=True)
class EvidenceRef:
    modality: str
    t_start_ms: int
    t_end_ms: int
    frame_ms: int | None = None
    frame_pts: int | None = None
    frame_sha256: str | None = None
    frame_w: int | None = None
    frame_h: int | None = None
    coord_space: str | None = None
    bbox: list[list[float]] | None = None
    track_id: str | None = None
    params: dict | None = None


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
CREATE INDEX idx_intervals_time ON intervals(media_id, run_id, level, start_ms, end_ms);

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


def _normalize_text(text: str) -> str:
    """NFC→NFD, strip combining marks, đ→d, lowercase; for FTS shadow text."""
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.replace("đ", "d").replace("Đ", "D")
    return " ".join(text.lower().split())


def _connect(path: Path, *, wal: bool = True) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    # WAL + NORMAL avoids an fsync per commit; on OS crash the last commits may
    # roll back, which is acceptable for this rebuildable evidence index.
    conn.execute("PRAGMA synchronous=NORMAL")
    if wal:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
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
        if duration_ms is not None and duration_ms < 0:
            raise StoreError("duration_ms must be non-negative or None")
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
        conn: sqlite3.Connection | None = None
        try:
            # Read version/schema before WAL so a rejected file is not modified.
            conn = _connect(db_path, wal=False)
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version != SCHEMA_VERSION:
                raise StoreError(
                    f"unsupported schema version {version}; expected {SCHEMA_VERSION}"
                )
            present = {
                row["name"] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            missing = [name for name in REQUIRED_TABLES if name not in present]
            if missing:
                raise StoreError(f"store is missing tables: {', '.join(missing)}")
            check = conn.execute("PRAGMA quick_check").fetchone()[0]
            if check != "ok":
                raise StoreError(f"store quick_check failed: {check}")
            media = conn.execute("SELECT * FROM media WHERE id = 1").fetchone()
            if media is None:
                raise StoreError("store has no media row")
            conn.execute("PRAGMA journal_mode=WAL")
            return cls(db_path, conn)
        except StoreError:
            if conn is not None:
                conn.close()
            raise
        except sqlite3.DatabaseError as exc:
            if conn is not None:
                conn.close()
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

    # ── Runs ────────────────────────────────────────────────────────────────

    def create_run(self, *, profile: str, config: dict) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO runs
                  (status, profile, config_json, started_at)
                VALUES ('building', ?, ?, ?)
                """,
                (profile, json.dumps(config, ensure_ascii=False), _utc_now()),
            )
            return int(cur.lastrowid)

    def finish_run(
        self, run_id: int, status: str, *, cost_usd: float | None = None
    ) -> None:
        if status not in RUN_STATUSES:
            raise StoreError(f"invalid run status: {status}")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE runs
                SET status = ?, finished_at = ?, cost_usd = ?
                WHERE id = ?
                """,
                (status, _utc_now(), cost_usd, run_id),
            )
            if cur.rowcount != 1:
                raise StoreError(f"unknown run: {run_id}")

    def get_run_config(self, run_id: int | None = None) -> dict:
        resolved = self._resolve_run_id(run_id)
        if resolved is None:
            return {}
        with self._lock:
            row = self._conn.execute(
                "SELECT config_json FROM runs WHERE id = ?", (resolved,)
            ).fetchone()
        return json.loads(row["config_json"]) if row else {}

    def update_run_config(self, run_id: int, config: dict) -> None:
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE runs SET config_json = ? WHERE id = ?",
                (json.dumps(config, ensure_ascii=False), run_id),
            )
            if cur.rowcount != 1:
                raise StoreError(f"unknown run: {run_id}")

    # ── Intervals ───────────────────────────────────────────────────────────

    def add_interval(
        self,
        start_ms: int,
        end_ms: int,
        *,
        run_id: int,
        parent_id: int | None = None,
        kind: str = "shot",
        level: int = 0,
        allow_overlap: bool = False,
    ) -> int:
        if start_ms < 0 or end_ms <= start_ms:
            raise StoreError(f"invalid interval: [{start_ms}, {end_ms})")
        media_id = self.media_id
        with self._lock, self._conn:
            if parent_id is not None:
                parent = self._conn.execute(
                    "SELECT media_id FROM intervals WHERE id = ?", (parent_id,)
                ).fetchone()
                if parent is None or parent["media_id"] != media_id:
                    raise StoreError(f"unknown parent interval: {parent_id}")
            if not allow_overlap:
                overlap = self._conn.execute(
                    """
                    SELECT 1 FROM intervals
                    WHERE media_id = ? AND run_id = ? AND level = ?
                      AND start_ms < ? AND end_ms > ?
                    LIMIT 1
                    """,
                    (media_id, run_id, level, end_ms, start_ms),
                ).fetchone()
                if overlap:
                    raise StoreError(
                        f"interval overlaps an existing level-{level} interval"
                    )
            cur = self._conn.execute(
                """
                INSERT INTO intervals
                  (media_id, run_id, parent_id, start_ms, end_ms, kind, level)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (media_id, run_id, parent_id, start_ms, end_ms, kind, level),
            )
            return int(cur.lastrowid)

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    # ── Observations and evidence ───────────────────────────────────────────

    def add_observation(
        self,
        interval_id: int | None,
        *,
        media_id: int,
        run_id: int,
        raw_t_start_ms: int,
        raw_t_end_ms: int,
        modality: str,
        kind: str,
        payload: dict,
        confidence: float,
        confidence_kind: str,
        extractor: str,
        extractor_version: str,
        time_precision: str = "range",
        model: str | None = None,
        model_hash: str | None = None,
        prompt_hash: str | None = None,
        calibration_id: str | None = None,
        params: dict | None = None,
        supersedes_id: int | None = None,
        evidence: list[EvidenceRef] | None = None,
    ) -> int:
        if media_id != self.media_id:
            raise StoreError("observation media does not match store media")
        if raw_t_start_ms < 0 or raw_t_end_ms < raw_t_start_ms:
            raise StoreError(
                f"invalid observation time: [{raw_t_start_ms}, {raw_t_end_ms})"
            )
        if not 0.0 <= float(confidence) <= 1.0:
            raise StoreError("confidence must be in [0, 1]")
        if confidence_kind not in CONFIDENCE_KINDS:
            raise StoreError(f"invalid confidence_kind: {confidence_kind}")
        if time_precision not in TIME_PRECISIONS:
            raise StoreError(f"invalid time_precision: {time_precision}")
        if raw_t_end_ms == raw_t_start_ms and time_precision != "point":
            raise StoreError("zero-length observation must be time_precision='point'")

        media = self.media
        source_sha = media.get("sha256")

        with self._lock, self._conn:
            run = self._conn.execute(
                "SELECT 1 FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
            if run is None:
                raise StoreError(f"unknown run: {run_id}")

            t_start = raw_t_start_ms
            t_end = raw_t_end_ms
            status = "active"
            boundary_slop = 250
            if interval_id is not None:
                interval = self._conn.execute(
                    "SELECT media_id, run_id, start_ms, end_ms FROM intervals WHERE id = ?",
                    (interval_id,),
                ).fetchone()
                if interval is None or interval["media_id"] != media_id:
                    raise StoreError(f"unknown interval: {interval_id}")
                if interval["run_id"] != run_id:
                    raise StoreError("observation run does not match interval run")
                start, end = interval["start_ms"], interval["end_ms"]
                if raw_t_end_ms <= start or raw_t_start_ms >= end:
                    distance = (
                        start - raw_t_end_ms
                        if raw_t_end_ms <= start
                        else raw_t_start_ms - end
                    )
                    t_start = t_end = start if raw_t_end_ms <= start else end
                    time_precision = "point"
                    if distance > boundary_slop:
                        status = "quarantined"
                else:
                    t_start = max(raw_t_start_ms, start)
                    t_end = min(raw_t_end_ms, end)
                    if t_end == t_start:
                        time_precision = "point"

            text_norm = None
            raw_text = payload.get("text")
            if isinstance(raw_text, str) and raw_text.strip():
                text_norm = _normalize_text(raw_text)

            cur = self._conn.execute(
                """
                INSERT INTO observations
                  (media_id, run_id, interval_id, t_start_ms, t_end_ms,
                   raw_t_start_ms, raw_t_end_ms, modality, kind, payload_json,
                   text_norm, confidence, confidence_kind, calibration_id,
                   extractor, extractor_version, model, model_hash, prompt_hash,
                   params_json, time_precision, status, supersedes_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    media_id, run_id, interval_id, t_start, t_end,
                    raw_t_start_ms, raw_t_end_ms, modality, kind,
                    json.dumps(payload, ensure_ascii=False), text_norm,
                    float(confidence), confidence_kind, calibration_id,
                    extractor, extractor_version, model, model_hash, prompt_hash,
                    json.dumps(params, ensure_ascii=False) if params else None,
                    time_precision, status, supersedes_id,
                ),
            )
            observation_id = int(cur.lastrowid)

            for ref in evidence or []:
                evidence_id = self._add_evidence(
                    media_id=media_id, run_id=run_id, source_sha256=source_sha,
                    ref=ref,
                )
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO observation_evidence
                      (observation_id, evidence_id, stance)
                    VALUES (?, ?, 'support')
                    """,
                    (observation_id, evidence_id),
                )
            return observation_id

    def _add_evidence(
        self,
        *,
        media_id: int,
        run_id: int,
        source_sha256: str | None,
        ref: EvidenceRef,
    ) -> str:
        descriptor = {
            "media_id": media_id,
            "run_id": run_id,
            "modality": ref.modality,
            "t_start_ms": ref.t_start_ms,
            "t_end_ms": ref.t_end_ms,
            "frame_ms": ref.frame_ms,
            "frame_pts": ref.frame_pts,
            "frame_sha256": ref.frame_sha256,
            "frame_w": ref.frame_w,
            "frame_h": ref.frame_h,
            "coord_space": ref.coord_space,
            "bbox": ref.bbox,
            "track_id": ref.track_id,
            "params": ref.params,
            "source_sha256": source_sha256,
        }
        evidence_id = hashlib.sha256(
            json.dumps(descriptor, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        self._conn.execute(
            """
            INSERT OR IGNORE INTO evidence
              (id, media_id, run_id, modality, t_start_ms, t_end_ms,
               frame_ms, frame_pts, frame_sha256, frame_w, frame_h,
               coord_space, bbox_json, track_id, source_sha256, params_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evidence_id, media_id, run_id, ref.modality,
                ref.t_start_ms, ref.t_end_ms, ref.frame_ms, ref.frame_pts,
                ref.frame_sha256, ref.frame_w, ref.frame_h,
                ref.coord_space,
                json.dumps(ref.bbox) if ref.bbox is not None else None,
                ref.track_id, source_sha256,
                json.dumps(ref.params, ensure_ascii=False) if ref.params else None,
            ),
        )
        return evidence_id

    def observations(
        self,
        interval_id: int | None = None,
        *,
        modality: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        limit = max(1, min(int(limit), 1000))
        offset = max(0, int(offset))
        sql = [
            "SELECT * FROM observations WHERE media_id = ? AND status != 'retracted'"
        ]
        params: list[Any] = [self.media_id]
        if interval_id is not None:
            sql.append("AND interval_id = ?")
            params.append(interval_id)
        if modality is not None:
            sql.append("AND modality = ?")
            params.append(modality)
        sql.append("ORDER BY t_start_ms, t_end_ms, id LIMIT ? OFFSET ?")
        params.extend([limit, offset])
        with self._lock:
            rows = self._conn.execute(" ".join(sql), params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            if item.get("bbox_json") is not None:
                item["bbox"] = json.loads(item["bbox_json"])
            result.append(item)
        return result

    def evidence_for(self, observation_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT e.* FROM evidence e
                JOIN observation_evidence oe ON oe.evidence_id = e.id
                WHERE oe.observation_id = ?
                ORDER BY e.t_start_ms, e.id
                """,
                (observation_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            if item.get("bbox_json") is not None:
                item["bbox"] = json.loads(item["bbox_json"])
            if item.get("params_json") is not None:
                item["params"] = json.loads(item["params_json"])
            result.append(item)
        return result

    # ── Coverage ────────────────────────────────────────────────────────────

    @staticmethod
    def _validate_coverage(
        *,
        layer: str,
        status: str,
        t_start_ms: int,
        t_end_ms: int,
        sampled_ms: int,
        confidence: float | None,
        confidence_kind: str | None,
    ) -> None:
        if layer not in LAYERS:
            raise StoreError(f"invalid coverage layer: {layer}")
        if status not in STATUSES:
            raise StoreError(f"invalid coverage status: {status}")
        if confidence_kind is not None and confidence_kind not in CONFIDENCE_KINDS:
            raise StoreError(f"invalid confidence_kind: {confidence_kind}")
        if t_start_ms < 0 or t_end_ms <= t_start_ms:
            raise StoreError(f"invalid coverage segment: [{t_start_ms}, {t_end_ms})")
        if sampled_ms < 0 or sampled_ms > (t_end_ms - t_start_ms):
            raise StoreError("sampled_ms must fit inside the segment")
        if confidence is not None and not 0.0 <= float(confidence) <= 1.0:
            raise StoreError("confidence must be in [0, 1]")

    def add_coverage_segment(
        self,
        *,
        run_id: int,
        layer: str,
        t_start_ms: int,
        t_end_ms: int,
        status: str,
        sampled_ms: int = 0,
        observations_n: int = 0,
        reason: str | None = None,
        confidence: float | None = None,
        confidence_kind: str | None = None,
        extractor: str | None = None,
    ) -> None:
        self._validate_coverage(
            layer=layer, status=status, t_start_ms=t_start_ms,
            t_end_ms=t_end_ms, sampled_ms=sampled_ms, confidence=confidence,
            confidence_kind=confidence_kind,
        )
        with self._lock, self._conn:
            run = self._conn.execute(
                "SELECT 1 FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
            if run is None:
                raise StoreError(f"unknown run: {run_id}")
            self._conn.execute(
                """
                INSERT INTO coverage_segments
                  (media_id, run_id, layer, t_start_ms, t_end_ms, status,
                   reason, extractor, sampled_ms, observations_n, confidence,
                   confidence_kind)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.media_id, run_id, layer, t_start_ms, t_end_ms,
                    status, reason, extractor, int(sampled_ms), int(observations_n),
                    confidence, confidence_kind,
                ),
            )

    def add_coverage_segments(self, segments: list[dict]) -> None:
        """Insert many coverage segments in one transaction."""
        if not segments:
            return
        rows = []
        run_ids: set[int] = set()
        for segment in segments:
            run_id = int(segment["run_id"])
            self._validate_coverage(
                layer=segment["layer"], status=segment["status"],
                t_start_ms=int(segment["t_start_ms"]),
                t_end_ms=int(segment["t_end_ms"]),
                sampled_ms=int(segment.get("sampled_ms") or 0),
                confidence=segment.get("confidence"),
                confidence_kind=segment.get("confidence_kind"),
            )
            run_ids.add(run_id)
            rows.append((
                self.media_id, run_id, segment["layer"],
                int(segment["t_start_ms"]), int(segment["t_end_ms"]),
                segment["status"], segment.get("reason"),
                segment.get("extractor"),
                int(segment.get("sampled_ms") or 0),
                int(segment.get("observations_n") or 0),
                segment.get("confidence"), segment.get("confidence_kind"),
            ))
        with self._lock, self._conn:
            for run_id in run_ids:
                run = self._conn.execute(
                    "SELECT 1 FROM runs WHERE id = ?", (run_id,)
                ).fetchone()
                if run is None:
                    raise StoreError(f"unknown run: {run_id}")
            self._conn.executemany(
                """
                INSERT INTO coverage_segments
                  (media_id, run_id, layer, t_start_ms, t_end_ms, status,
                   reason, extractor, sampled_ms, observations_n, confidence,
                   confidence_kind)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    def replace_coverage_spans(
        self,
        *,
        run_id: int,
        layer: str,
        t_start_ms: int,
        t_end_ms: int,
        segments: list[dict],
        only_statuses: tuple[str, ...] = ("skipped",),
    ) -> None:
        if layer not in LAYERS:
            raise StoreError(f"invalid coverage layer: {layer}")
        if t_start_ms < 0 or t_end_ms <= t_start_ms:
            raise StoreError(f"invalid replace window: [{t_start_ms}, {t_end_ms})")
        duration = self.media.get("duration_ms")
        if duration is not None and t_end_ms > int(duration):
            raise StoreError(f"replace window exceeds media duration: {t_end_ms}")
        new_rows = []
        for segment in segments:
            seg_layer = segment.get("layer", layer)
            seg_start = int(segment["t_start_ms"])
            seg_end = int(segment["t_end_ms"])
            if seg_start < t_start_ms or seg_end > t_end_ms:
                raise StoreError(
                    f"segment [{seg_start}, {seg_end}) outside replace window"
                )
            sampled_ms = int(segment.get("sampled_ms") or 0)
            self._validate_coverage(
                layer=seg_layer, status=segment["status"], t_start_ms=seg_start,
                t_end_ms=seg_end, sampled_ms=sampled_ms,
                confidence=segment.get("confidence"),
                confidence_kind=segment.get("confidence_kind"),
            )
            new_rows.append((
                self.media_id, run_id, seg_layer, seg_start, seg_end,
                segment["status"], segment.get("reason"), segment.get("extractor"),
                sampled_ms, int(segment.get("observations_n") or 0),
                segment.get("confidence"), segment.get("confidence_kind"),
            ))
        with self._lock, self._conn:
            run = self._conn.execute(
                "SELECT 1 FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
            if run is None:
                raise StoreError(f"unknown run: {run_id}")
            statuses = tuple(only_statuses)
            placeholders = ",".join("?" * len(statuses))
            overlapping = self._conn.execute(
                f"""
                SELECT * FROM coverage_segments
                WHERE media_id = ? AND run_id = ? AND layer = ?
                  AND t_end_ms > ? AND t_start_ms < ?
                  AND status IN ({placeholders})
                """,
                (self.media_id, run_id, layer, t_start_ms, t_end_ms, *statuses),
            ).fetchall()
            remainder_rows = []
            for row in overlapping:
                self._conn.execute(
                    "DELETE FROM coverage_segments WHERE id = ?", (row["id"],)
                )
                start, end = int(row["t_start_ms"]), int(row["t_end_ms"])
                old_sampled = int(row["sampled_ms"] or 0)
                for r_start, r_end in (
                    (start, min(end, t_start_ms)),
                    (max(start, t_end_ms), end),
                ):
                    if r_end <= r_start:
                        continue
                    remainder_rows.append((
                        self.media_id, run_id, layer, r_start, r_end,
                        row["status"], row["reason"], row["extractor"],
                        min(old_sampled, r_end - r_start),
                        int(row["observations_n"] or 0),
                        row["confidence"], row["confidence_kind"],
                    ))
            self._conn.executemany(
                """
                INSERT INTO coverage_segments
                  (media_id, run_id, layer, t_start_ms, t_end_ms, status,
                   reason, extractor, sampled_ms, observations_n, confidence,
                   confidence_kind)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                remainder_rows + new_rows,
            )

    def _resolve_run_id(self, run_id: int | None = None) -> int | None:
        with self._lock:
            if run_id is not None:
                row = self._conn.execute(
                    "SELECT id FROM runs WHERE id = ?", (run_id,)
                ).fetchone()
                if row is None:
                    raise StoreError(f"unknown run: {run_id}")
                return int(row["id"])
            row = self._conn.execute(
                "SELECT id FROM runs WHERE status = 'ready' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row is None:
                row = self._conn.execute(
                    "SELECT id FROM runs ORDER BY id DESC LIMIT 1"
                ).fetchone()
            return int(row["id"]) if row else None

    def _coverage_spans(
        self,
        layer: str,
        start_ms: int | None = None,
        end_ms: int | None = None,
        run_id: int | None = None,
    ) -> list[dict]:
        duration = self.media.get("duration_ms")
        if duration is None:
            return []
        start_ms = 0 if start_ms is None else max(0, int(start_ms))
        end_ms = int(duration) if end_ms is None else min(int(duration), int(end_ms))
        if end_ms <= start_ms:
            return []
        resolved_run = self._resolve_run_id(run_id)
        if resolved_run is None:
            return [{"t_start_ms": start_ms, "t_end_ms": end_ms, "status": "missing",
                     "sampled_ms": 0, "observations_n": 0, "reason": "no run"}]

        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM coverage_segments
                WHERE media_id = ? AND layer = ? AND run_id = ?
                  AND t_end_ms > ? AND t_start_ms < ?
                ORDER BY t_start_ms, t_end_ms, id
                """,
                (self.media_id, layer, resolved_run, start_ms, end_ms),
            ).fetchall()
        clipped = []
        for row in rows:
            s = max(start_ms, int(row["t_start_ms"]))
            e = min(end_ms, int(row["t_end_ms"]))
            if e > s:
                clipped.append((s, e, row))
        if not clipped:
            return [{"t_start_ms": start_ms, "t_end_ms": end_ms, "status": "missing",
                     "sampled_ms": 0, "observations_n": 0, "reason": None}]

        points = {start_ms, end_ms}
        by_start: dict[int, list] = {}
        by_end: dict[int, list] = {}
        by_id: dict[int, object] = {}
        for s, e, row in clipped:
            points.add(s)
            points.add(e)
            by_start.setdefault(s, []).append(row)
            by_end.setdefault(e, []).append(row)
            by_id[row["id"]] = row

        priority = {
            "error": 0,
            "missing": 1,
            "skipped": 2,
            "partial": 3,
            "complete": 4,
            "empty": 4,
        }
        active: set[int] = set()
        spans = []
        ordered = sorted(points)
        for a, b in zip(ordered, ordered[1:]):
            if b <= a:
                continue
            for row in by_end.get(a, ()):  # half-open: end == a is no longer active
                active.discard(row["id"])
            for row in by_start.get(a, ()):
                active.add(row["id"])
            if not active:
                spans.append({"t_start_ms": a, "t_end_ms": b, "status": "missing",
                              "sampled_ms": 0, "observations_n": 0, "reason": None})
                continue
            row = max(
                (by_id[rid] for rid in active),
                key=lambda r: (priority.get(r["status"], 1), r["id"]),
            )
            sampled = int(row["sampled_ms"] or 0)
            row_len = max(1, int(row["t_end_ms"]) - int(row["t_start_ms"]))
            overlap = b - a
            effective_sampled = min(overlap, round(sampled * overlap / row_len))
            effective_obs = round(
                int(row["observations_n"] or 0) * overlap / row_len
            )
            spans.append({
                "t_start_ms": a,
                "t_end_ms": b,
                "status": row["status"],
                "sampled_ms": effective_sampled,
                "observations_n": effective_obs,
                "reason": row["reason"],
                "run_id": row["run_id"],
            })
        return spans

    def coverage_spans(
        self,
        layer: str,
        start_ms: int | None = None,
        end_ms: int | None = None,
        run_id: int | None = None,
    ) -> list[dict]:
        if layer not in LAYERS:
            raise StoreError(f"invalid coverage layer: {layer}")
        return self._coverage_spans(layer, start_ms, end_ms, run_id=run_id)

    @staticmethod
    def _merge_spans(spans: list[dict]) -> list[dict]:
        merged: list[dict] = []
        for span in sorted(spans, key=lambda s: (s["t_start_ms"], s["t_end_ms"])):
            if (
                merged
                and merged[-1]["t_end_ms"] == span["t_start_ms"]
                and merged[-1]["status"] == span["status"]
            ):
                merged[-1]["t_end_ms"] = span["t_end_ms"]
                merged[-1]["sampled_ms"] += span.get("sampled_ms", 0)
            else:
                merged.append(dict(span))
        return merged

    def coverage_summary(self, run_id: int | None = None) -> dict:
        duration = self.media.get("duration_ms")
        resolved_run = self._resolve_run_id(run_id)
        result: dict[str, dict] = {}
        for layer in LAYERS:
            spans = self._coverage_spans(layer, run_id=resolved_run)
            totals = {
                "complete_ms": 0,
                "empty_ms": 0,
                "partial_credit_ms": 0,
                "partial_sampled_ms": 0,
                "missing_ms": 0,
                "error_ms": 0,
                "skipped_ms": 0,
                "observations_n": 0,
            }
            for span in spans:
                length = span["t_end_ms"] - span["t_start_ms"]
                status = span["status"]
                totals["observations_n"] += int(span.get("observations_n") or 0)
                if status == "complete":
                    totals["complete_ms"] += length
                elif status == "empty":
                    totals["empty_ms"] += length
                elif status == "partial":
                    totals["partial_sampled_ms"] += int(span.get("sampled_ms") or 0)
                    totals["partial_credit_ms"] += round(
                        min(length, int(span.get("sampled_ms") or 0)) * 0.9
                    )
                elif status == "skipped":
                    totals["skipped_ms"] += length
                elif status == "error":
                    totals["error_ms"] += length
                else:
                    totals["missing_ms"] += length
            eligible = (int(duration) - totals["skipped_ms"]) if duration else 0
            ratio = None
            if eligible > 0:
                covered = (
                    totals["complete_ms"] + totals["empty_ms"]
                    + totals["partial_credit_ms"]
                )
                ratio = covered / eligible
            result[layer] = {
                "total_ms": duration,
                "eligible_ms": eligible,
                "ratio": ratio,
                **totals,
            }
        return result

    def coverage_gaps(
        self,
        layer: str | None = None,
        *,
        limit: int = 100,
        cursor: str | None = None,
        run_id: int | None = None,
    ) -> dict:
        if self.media.get("duration_ms") is None:
            return {
                "count": 0,
                "gaps": [],
                "next_cursor": None,
                "duration_unknown": True,
            }
        layers = [layer] if layer else list(LAYERS)
        resolved_run = self._resolve_run_id(run_id)
        gaps: list[dict] = []
        for name in layers:
            if name not in LAYERS:
                raise StoreError(f"invalid coverage layer: {name}")
            spans = self._merge_spans(
                self._coverage_spans(name, run_id=resolved_run)
            )
            for span in spans:
                if span["status"] in ("missing", "error"):
                    gaps.append({
                        "t_start_ms": span["t_start_ms"],
                        "t_end_ms": span["t_end_ms"],
                        "layer": name,
                        "status": span["status"],
                        "reason": span.get("reason"),
                    })
        gaps.sort(key=lambda g: (g["t_start_ms"], g["layer"]))
        offset = 0 if cursor is None else max(0, int(cursor))
        limit = max(1, min(int(limit), 1000))
        page = gaps[offset:offset + limit]
        next_cursor = str(offset + limit) if offset + limit < len(gaps) else None
        return {"count": len(gaps), "gaps": page, "next_cursor": next_cursor}

    def coverage_in_range(
        self,
        start_ms: int,
        end_ms: int,
        layer: str | None = None,
        run_id: int | None = None,
    ) -> dict:
        if end_ms <= start_ms:
            raise StoreError("coverage range must be non-empty")
        layers = [layer] if layer else list(LAYERS)
        resolved_run = self._resolve_run_id(run_id)
        out = {}
        for name in layers:
            if name not in LAYERS:
                raise StoreError(f"invalid coverage layer: {name}")
            spans = self._coverage_spans(name, start_ms, end_ms, run_id=resolved_run)
            total = sum(s["t_end_ms"] - s["t_start_ms"] for s in spans)
            skipped = sum(
                s["t_end_ms"] - s["t_start_ms"]
                for s in spans if s["status"] == "skipped"
            )
            eligible = total - skipped
            covered = 0
            for span in spans:
                length = span["t_end_ms"] - span["t_start_ms"]
                if span["status"] in ("complete", "empty"):
                    covered += length
                elif span["status"] == "partial":
                    covered += min(length, int(span.get("sampled_ms") or 0)) * 0.9
            out[name] = {"total_ms": total, "ratio": (covered / eligible) if eligible else None}
        return out

    # ── Search ──────────────────────────────────────────────────────────────

    def _ensure_search_table(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
                  text, kind UNINDEXED, ref_id UNINDEXED, run_id UNINDEXED,
                  t_start_ms UNINDEXED, t_end_ms UNINDEXED,
                  tokenize='unicode61 remove_diacritics 2'
                )
                """
            )

    def index_search(self, run_id: int | None = None) -> int:
        resolved = self._resolve_run_id(run_id)
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
                  text, kind UNINDEXED, ref_id UNINDEXED, run_id UNINDEXED,
                  t_start_ms UNINDEXED, t_end_ms UNINDEXED,
                  tokenize='unicode61 remove_diacritics 2'
                )
                """
            )
            self._conn.execute(
                "DELETE FROM search_fts WHERE run_id = ?", (str(resolved),)
            )
            rows = []
            for row in self._conn.execute(
                "SELECT * FROM observations WHERE media_id = ?"
                " AND (? IS NULL OR run_id = ?) AND status != 'retracted'",
                (self.media_id, resolved, resolved),
            ).fetchall():
                payload = json.loads(row["payload_json"])
                text = " ".join(str(value) for value in (
                    payload.get("text"),
                    payload.get("description"),
                    payload.get("label"),
                    " ".join(payload.get("onscreen_text") or []),
                ) if value)
                if text.strip():
                    rows.append((
                        text, "observation", str(row["id"]), str(resolved),
                        row["t_start_ms"], row["t_end_ms"],
                    ))
            for row in self._conn.execute(
                "SELECT id, text, t_start_ms, t_end_ms FROM claims"
                " WHERE media_id = ? AND (? IS NULL OR run_id = ?)",
                (self.media_id, resolved, resolved),
            ).fetchall():
                rows.append((
                    row["text"], "claim", str(row["id"]), str(resolved),
                    row["t_start_ms"], row["t_end_ms"],
                ))
            for row in self._conn.execute(
                "SELECT id, summary, t_start_ms, t_end_ms FROM events"
                " WHERE media_id = ? AND (? IS NULL OR run_id = ?)"
                " AND summary IS NOT NULL",
                (self.media_id, resolved, resolved),
            ).fetchall():
                rows.append((
                    row["summary"], "event", str(row["id"]), str(resolved),
                    row["t_start_ms"], row["t_end_ms"],
                ))
            for row in self._conn.execute(
                "SELECT id, text, t_start_ms, t_end_ms FROM summaries"
                " WHERE media_id = ? AND (? IS NULL OR run_id = ?)",
                (self.media_id, resolved, resolved),
            ).fetchall():
                rows.append((
                    row["text"], "summary", str(row["id"]), str(resolved),
                    row["t_start_ms"], row["t_end_ms"],
                ))
            self._conn.executemany(
                "INSERT INTO search_fts"
                " (text, kind, ref_id, run_id, t_start_ms, t_end_ms)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES"
                " ('search_index_run_id', ?)",
                (str(resolved),),
            )
            self._conn.execute(
                "DELETE FROM meta WHERE key = 'vector_index_run_id'"
            )
            return len(rows)

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        raw: bool = False,
        start_ms: int | None = None,
        end_ms: int | None = None,
    ) -> list[dict]:
        terms = str(query).strip() if raw else " ".join(
            re.findall(r"[^\W_]+", str(query), re.UNICODE)
        )
        if not terms:
            return []
        self._ensure_search_table()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT text, kind, ref_id, t_start_ms, t_end_ms,
                       bm25(search_fts) AS rank
                FROM search_fts
                WHERE search_fts MATCH ?
                  AND (? IS NULL OR t_end_ms >= ?)
                  AND (? IS NULL OR t_start_ms <= ?)
                ORDER BY rank LIMIT ?
                """,
                (terms, start_ms, start_ms, end_ms, end_ms,
                 max(1, min(limit, 100))),
            ).fetchall()
        return [
            {
                "text": row["text"],
                "kind": row["kind"],
                "ref_id": int(row["ref_id"]),
                "t_start_ms": int(row["t_start_ms"]),
                "t_end_ms": int(row["t_end_ms"]),
                "score": -float(row["rank"]),
            }
            for row in rows
        ]

    def observation(self, observation_id: int) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM observations WHERE id = ? AND media_id = ?",
                (observation_id, self.media_id),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["payload"] = json.loads(item.pop("payload_json"))
        return item

    def evidence(self, evidence_id: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM evidence WHERE id = ?", (evidence_id,)
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        if item.get("bbox_json"):
            item["bbox"] = json.loads(item["bbox_json"])
        if item.get("params_json"):
            item["params"] = json.loads(item["params_json"])
        return item

    # ── Graph ───────────────────────────────────────────────────────────────

    @staticmethod
    def canonical_name(value: str) -> str:
        from svaf_text import canonical_name

        return canonical_name(value)

    def add_event(
        self,
        *,
        run_id: int,
        t_start_ms: int,
        t_end_ms: int,
        kind: str,
        summary: str | None,
        confidence: float,
        observation_ids: list[int],
    ) -> int:
        if t_start_ms < 0 or t_end_ms <= t_start_ms:
            raise StoreError(f"invalid event time: [{t_start_ms}, {t_end_ms})")
        if not 0.0 <= float(confidence) <= 1.0:
            raise StoreError("confidence must be in [0, 1]")
        with self._lock, self._conn:
            if not self._conn.execute(
                "SELECT 1 FROM runs WHERE id = ?", (run_id,)
            ).fetchone():
                raise StoreError(f"unknown run: {run_id}")
            cursor = self._conn.execute(
                """
                INSERT INTO events
                  (media_id, run_id, t_start_ms, t_end_ms, kind, summary, confidence)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (self.media_id, run_id, t_start_ms, t_end_ms, kind, summary,
                 float(confidence)),
            )
            event_id = int(cursor.lastrowid)
            for observation_id in observation_ids:
                row = self._conn.execute(
                    "SELECT 1 FROM observations WHERE id = ? AND media_id = ?",
                    (observation_id, self.media_id),
                ).fetchone()
                if row:
                    self._conn.execute(
                        "INSERT OR IGNORE INTO event_observations"
                        " (event_id, observation_id) VALUES (?, ?)",
                        (event_id, observation_id),
                    )
            return event_id

    def intervals(
        self, run_id: int | None = None, *, level: int = 0, limit: int = 1000
    ) -> list[dict]:
        resolved = self._resolve_run_id(run_id)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM intervals WHERE media_id = ? AND level = ?"
                " AND (? IS NULL OR run_id = ?)"
                " ORDER BY start_ms, end_ms, id LIMIT ?",
                (self.media_id, int(level), resolved, resolved,
                 max(1, min(limit, 1000))),
            ).fetchall()
        return [dict(row) for row in rows]

    def events(
        self, run_id: int | None = None, *, limit: int = 200
    ) -> list[dict]:
        resolved = self._resolve_run_id(run_id)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE media_id = ?"
                " AND (? IS NULL OR run_id = ?)"
                " ORDER BY t_start_ms, id LIMIT ?",
                (self.media_id, resolved, resolved, max(1, min(limit, 1000))),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["observation_ids"] = [
                    int(link["observation_id"])
                    for link in self._conn.execute(
                        "SELECT observation_id FROM event_observations"
                        " WHERE event_id = ?", (row["id"],)
                    ).fetchall()
                ]
                result.append(item)
            return result

    def add_entity(
        self, kind: str, name: str, aliases: list[str] | None = None
    ) -> int:
        name_norm = self.canonical_name(name)
        if not name_norm:
            raise StoreError("entity name is empty")
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT id FROM entities WHERE kind = ? AND name_norm = ?",
                (kind, name_norm),
            ).fetchone()
            if row:
                if aliases:
                    current = self._conn.execute(
                        "SELECT aliases_json FROM entities WHERE id = ?",
                        (row["id"],),
                    ).fetchone()
                    values = []
                    if current and current["aliases_json"]:
                        values = json.loads(current["aliases_json"])
                    values = sorted({*values, *aliases})
                    self._conn.execute(
                        "UPDATE entities SET aliases_json = ? WHERE id = ?",
                        (json.dumps(values, ensure_ascii=False), row["id"]),
                    )
                return int(row["id"])
            cursor = self._conn.execute(
                "INSERT INTO entities (kind, name, name_norm, aliases_json)"
                " VALUES (?, ?, ?, ?)",
                (kind, name, name_norm,
                 json.dumps(sorted(set(aliases or [])), ensure_ascii=False)),
            )
            return int(cursor.lastrowid)

    def entities(self, *, limit: int = 500) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM entities ORDER BY kind, name_norm LIMIT ?",
                (max(1, min(limit, 1000)),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["aliases"] = (
                json.loads(item.pop("aliases_json"))
                if item.get("aliases_json") else []
            )
            result.append(item)
        return result

    def add_relation(
        self,
        *,
        subject_id: int,
        predicate: str,
        object_id: int,
        t_start_ms: int,
        t_end_ms: int,
        confidence: float,
        evidence_id: str,
        event_id: int | None = None,
    ) -> int:
        if not evidence_id:
            raise StoreError("relation requires evidence")
        if t_start_ms < 0 or t_end_ms <= t_start_ms:
            raise StoreError(f"invalid relation time: [{t_start_ms}, {t_end_ms})")
        with self._lock, self._conn:
            for entity_id in (subject_id, object_id):
                if not self._conn.execute(
                    "SELECT 1 FROM entities WHERE id = ?", (entity_id,)
                ).fetchone():
                    raise StoreError(f"unknown entity: {entity_id}")
            if not self._conn.execute(
                "SELECT 1 FROM evidence WHERE id = ?", (evidence_id,)
            ).fetchone():
                raise StoreError(f"unknown evidence: {evidence_id}")
            if event_id is not None and not self._conn.execute(
                "SELECT 1 FROM events WHERE id = ? AND media_id = ?",
                (event_id, self.media_id),
            ).fetchone():
                raise StoreError(f"unknown event: {event_id}")
            cursor = self._conn.execute(
                """
                INSERT INTO relations
                  (subject_id, predicate, object_id, event_id, t_start_ms,
                   t_end_ms, confidence, evidence_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (subject_id, predicate, object_id, event_id, t_start_ms,
                 t_end_ms, float(confidence), evidence_id),
            )
            return int(cursor.lastrowid)

    def relations(
        self, *, event_id: int | None = None, limit: int = 500
    ) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM relations WHERE (? IS NULL OR event_id = ?)"
                " ORDER BY t_start_ms, id LIMIT ?",
                (event_id, event_id, max(1, min(limit, 1000))),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_claim(
        self,
        *,
        text: str,
        t_start_ms: int,
        t_end_ms: int,
        confidence: float,
        confidence_kind: str,
        evidence: list[tuple[str, str]],
        run_id: int | None = None,
        subject_id: int | None = None,
        predicate: str | None = None,
        object_id: int | None = None,
        polarity: str = "positive",
    ) -> int:
        if not str(text).strip():
            raise StoreError("claim text is empty")
        if not evidence:
            raise StoreError("claim requires evidence")
        if confidence_kind not in CONFIDENCE_KINDS:
            raise StoreError(f"invalid confidence_kind: {confidence_kind}")
        with self._lock, self._conn:
            for evidence_id, _stance in evidence:
                if not self._conn.execute(
                    "SELECT 1 FROM evidence WHERE id = ?", (evidence_id,)
                ).fetchone():
                    raise StoreError(f"unknown evidence: {evidence_id}")
            cursor = self._conn.execute(
                """
                INSERT INTO claims
                  (media_id, run_id, text, subject_id, predicate, object_id,
                   polarity, t_start_ms, t_end_ms, confidence, confidence_kind)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (self.media_id, run_id, text, subject_id, predicate, object_id,
                 polarity, t_start_ms, t_end_ms, float(confidence),
                 confidence_kind),
            )
            claim_id = int(cursor.lastrowid)
            for evidence_id, stance in evidence:
                self._conn.execute(
                    "INSERT OR IGNORE INTO claim_evidence"
                    " (claim_id, evidence_id, stance) VALUES (?, ?, ?)",
                    (claim_id, evidence_id, stance),
                )
            return claim_id

    def claims(
        self, run_id: int | None = None, *, limit: int = 500
    ) -> list[dict]:
        resolved = self._resolve_run_id(run_id)
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM claims WHERE media_id = ?"
                " AND (? IS NULL OR run_id = ?)"
                " ORDER BY t_start_ms, id LIMIT ?",
                (self.media_id, resolved, resolved, max(1, min(limit, 1000))),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["evidence"] = [
                    {"evidence_id": link["evidence_id"], "stance": link["stance"]}
                    for link in self._conn.execute(
                        "SELECT evidence_id, stance FROM claim_evidence"
                        " WHERE claim_id = ?", (row["id"],)
                    ).fetchall()
                ]
                result.append(item)
            return result

    def add_summary(
        self,
        *,
        level: str,
        t_start_ms: int,
        t_end_ms: int,
        text: str,
        source: str,
        run_id: int | None = None,
        evidence: list[str] | None = None,
    ) -> int:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO summaries
                  (media_id, run_id, level, t_start_ms, t_end_ms, text, source,
                   evidence_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (self.media_id, run_id, level, t_start_ms, t_end_ms, text,
                 source, json.dumps(evidence or [], ensure_ascii=False),
                 _utc_now()),
            )
            return int(cursor.lastrowid)

    def summaries(
        self, level: str | None = None, *, limit: int = 200
    ) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM summaries WHERE media_id = ?"
                " AND (? IS NULL OR level = ?)"
                " ORDER BY t_start_ms, id LIMIT ?",
                (self.media_id, level, level, max(1, min(limit, 1000))),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["evidence"] = json.loads(item.pop("evidence_json") or "[]")
            result.append(item)
        return result

    def clear_zoom_cache(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM zoom_cache WHERE media_id = ?", (self.media_id,)
            )

    def clear_graph(self, run_id: int) -> None:
        with self._lock, self._conn:
            event_ids = [
                int(row["id"]) for row in self._conn.execute(
                    "SELECT id FROM events WHERE media_id = ? AND run_id = ?",
                    (self.media_id, run_id),
                ).fetchall()
            ]
            claim_ids = [
                int(row["id"]) for row in self._conn.execute(
                    "SELECT id FROM claims WHERE media_id = ? AND run_id = ?",
                    (self.media_id, run_id),
                ).fetchall()
            ]
            for claim_id in claim_ids:
                self._conn.execute(
                    "DELETE FROM claim_evidence WHERE claim_id = ?", (claim_id,)
                )
            self._conn.execute(
                "DELETE FROM claims WHERE media_id = ? AND run_id = ?",
                (self.media_id, run_id),
            )
            for event_id in event_ids:
                self._conn.execute(
                    "DELETE FROM relations WHERE event_id = ?", (event_id,)
                )
                self._conn.execute(
                    "DELETE FROM event_observations WHERE event_id = ?",
                    (event_id,),
                )
            self._conn.execute(
                "DELETE FROM events WHERE media_id = ? AND run_id = ?",
                (self.media_id, run_id),
            )
            self._conn.execute(
                "DELETE FROM summaries WHERE media_id = ? AND run_id = ?",
                (self.media_id, run_id),
            )
            self._conn.execute(
                "DELETE FROM entities WHERE id NOT IN ("
                " SELECT subject_id FROM relations WHERE subject_id IS NOT NULL"
                " UNION SELECT object_id FROM relations"
                " WHERE object_id IS NOT NULL"
                " UNION SELECT subject_id FROM claims"
                " WHERE subject_id IS NOT NULL"
                " UNION SELECT object_id FROM claims"
                " WHERE object_id IS NOT NULL"
                ")"
            )

    def verify_graph(self) -> dict:
        issues: list[str] = []
        with self._lock:
            for row in self._conn.execute(
                "SELECT id FROM relations WHERE evidence_id IS NULL OR evidence_id = ''"
            ).fetchall():
                issues.append(f"relation {row['id']} has no evidence")
            for row in self._conn.execute(
                "SELECT c.id FROM claims c LEFT JOIN claim_evidence ce"
                " ON ce.claim_id = c.id WHERE ce.claim_id IS NULL"
            ).fetchall():
                issues.append(f"claim {row['id']} has no evidence")
            used = {
                int(row["id"])
                for row in self._conn.execute(
                    "SELECT subject_id AS id FROM relations"
                    " UNION SELECT object_id FROM relations"
                    " UNION SELECT subject_id FROM claims WHERE subject_id IS NOT NULL"
                    " UNION SELECT object_id FROM claims WHERE object_id IS NOT NULL"
                ).fetchall()
            }
            for row in self._conn.execute("SELECT id FROM entities").fetchall():
                if int(row["id"]) not in used:
                    issues.append(f"entity {row['id']} is orphaned")
            for row in self._conn.execute(
                "SELECT e.id FROM events e LEFT JOIN event_observations eo"
                " ON eo.event_id = e.id WHERE eo.event_id IS NULL"
            ).fetchall():
                issues.append(f"event {row['id']} has no observations")
        return {"ok": not issues, "issues": issues}

    def counts(self) -> dict:
        with self._lock:
            def count(table: str) -> int:
                return int(self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            return {
                "intervals": count("intervals"),
                "observations": count("observations"),
                "coverage_segments": count("coverage_segments"),
                "entities": count("entities"),
                "relations": count("relations"),
                "runs": count("runs"),
            }

    def timeline(
        self,
        start_ms: int,
        end_ms: int,
        *,
        limit: int = 100,
        run_id: int | None = None,
    ) -> dict:
        if start_ms < 0 or end_ms <= start_ms:
            raise StoreError("timeline range must be non-empty")
        limit = max(1, min(int(limit), 500))
        resolved_run = self._resolve_run_id(run_id)
        run_clause = " AND (? IS NULL OR run_id = ?)"
        run_params = (resolved_run, resolved_run)
        with self._lock:
            total_intervals = int(self._conn.execute(
                "SELECT COUNT(*) FROM intervals WHERE media_id = ? "
                "AND start_ms < ? AND end_ms > ?" + run_clause,
                (self.media_id, end_ms, start_ms, *run_params),
            ).fetchone()[0])
            intervals = self._conn.execute(
                "SELECT * FROM intervals WHERE media_id = ? "
                "AND start_ms < ? AND end_ms > ?" + run_clause +
                " ORDER BY start_ms, end_ms, id LIMIT ?",
                (self.media_id, end_ms, start_ms, *run_params, limit),
            ).fetchall()
            total_observations = int(self._conn.execute(
                "SELECT COUNT(*) FROM observations WHERE media_id = ? "
                "AND status != 'retracted' "
                "AND t_start_ms < ? "
                "AND (t_end_ms > ? OR (t_end_ms = t_start_ms AND t_start_ms >= ?))"
                + run_clause,
                (self.media_id, end_ms, start_ms, start_ms, *run_params),
            ).fetchone()[0])
            observations = self._conn.execute(
                "SELECT * FROM observations WHERE media_id = ? "
                "AND status != 'retracted' "
                "AND t_start_ms < ? "
                "AND (t_end_ms > ? OR (t_end_ms = t_start_ms AND t_start_ms >= ?))"
                + run_clause +
                " ORDER BY t_start_ms, t_end_ms, id LIMIT ?",
                (self.media_id, end_ms, start_ms, start_ms, *run_params, limit),
            ).fetchall()
        obs_out = []
        for row in observations:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            obs_out.append(item)
        truncated = total_intervals > limit or total_observations > limit
        return {
            "from_ms": start_ms,
            "to_ms": end_ms,
            "run_id": resolved_run,
            "intervals": [dict(row) for row in intervals],
            "observations": obs_out,
            "total_intervals": total_intervals,
            "total_observations": total_observations,
            "counts": {"intervals": len(intervals), "observations": len(obs_out)},
            "limit": limit,
            "truncated": truncated,
            "next_cursor": str(limit) if truncated else None,
        }

    def export_v1_json(self, path: Path) -> Path:
        from svaf_v1_compat import export_v1_json

        return export_v1_json(self, Path(path))

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None  # type: ignore[assignment]

    def __enter__(self) -> "SVAFStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
