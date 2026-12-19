# SVAF v4 — Model-as-perceiver protocol + SVAF Runner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship SVAF v4: System A (model-as-perceiver MCP/CLI protocol + scout skill, no model keys) and System B (SVAF Runner: HTTP/CLI that calls configured models itself), both on a shared `.svaf` substrate with evidence/exposure, honest coverage, deterministic digest (dossier + overview contact sheet + waveform) and persistent scout jobs.

**Architecture:** Extend the v2/v3 store to schema v3 (additive: `served_evidence`, `scout_jobs`, `scout_segments`) with migration. New modules: `svaf_digest` (ffprobe/ffmpeg deterministic digest), `svaf_protocol` (open/map/frames/audio/search/record/verify + effective coverage), `svaf_scout` (segment planner, lease/claim/finish/status, budget enforcement), `svaf_model` (OpenAI-compatible chat client), `svaf_runner` (read/scout/answer loops, `/v1` routes, CLI), `svaf_eval_v4` (accuracy scoring). Track A wires the protocol into MCP/CLI + `skills/svaf-scout/SKILL.md`; Track B wires the runner into HTTP/CLI + docs. Tracks share only substrate modules and stay independently deployable.

**Tech Stack:** Python 3.13 `.venv`, SQLite (`SVAFStore`), ffmpeg/ffprobe, `httpx`, `cv2`/Pillow, `mcp` 2.x, Starlette/uvicorn (existing auth middleware), pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-19-svaf-v4-model-as-perceiver-design.md`

## Global Constraints

- Python 3.13 project `.venv` (`.venv\Scripts\python.exe -m pytest` on Windows); `ffmpeg`/`ffprobe` on `PATH` for ffmpeg tests (they skip otherwise); CPU-only; tests offline: no network, no paid model calls (use `httpx.MockTransport` / local mock handlers).
- No new dependencies; reuse `httpx`, `cv2`, Pillow, `mcp`, Starlette, uvicorn already installed.
- `.svaf` stays the single index format; schema change is additive (new tables only) with automatic migration from schema 2 -> 3 on open; v1 `.svaf.json` projection unchanged.
- Existing 250 tests must keep passing (update schema-version assertions 2 -> 3 and MCP tool-count assertions). Legacy v3.1 tools/CLI (`ingest-v2`, `look`, `perceive`, `svaf_read`, `svaf_look`, 24 tools, v1 pipeline) stay working.
- System A never makes model API calls and never reads model keys for protocol primitives. System B is opt-in only: without `SVAF_MODEL_BASE_URL` + `SVAF_MODEL_API_KEY` + `SVAF_MODEL`, runner functions raise `ModelError` before any HTTP call.
- Evidence rule: `svaf_record` rejects any observation without valid same-run `served_evidence` ids; cover notes (`cover`/`empty`) are accepted only when cited evidence covers the span at the layer's declared granularity (`shots@1` visual default, `continuous` audio default).
- Budget rule: `scout_try_add_usage` is atomic; exceeding a cap returns False and mutates nothing; media-serving calls raise `BudgetExhausted`; a capped segment/job ends `partial`/`skipped` with explicit gaps, never fake `complete`.
- Mode exclusivity: runner workers claim only `scout_jobs.mode="runner"`; `svaf_scout` external helpers claim only `mode="external"`.
- Do not touch `SVAF - Github/`, the website, legacy root scripts, `svaf_ingest_video` (v1), `svaf_ocr_densify.py`, `svaf_motion.py`.
- Commits authored via `git -c user.name="SVAF" -c user.email="svaf@local" commit -m "..." -- <paths>`.

## Review Focus

- **Schema migration and downgrade safety:** opening an existing schema-2 `.svaf` must add the three new tables and bump `user_version`/`meta.schema_version` to 3; `user_version` 1 or 4 must be rejected with `StoreError`; `verify()`/`quick_check` still pass; creating a fresh store writes schema 3.
- **Evidence containment edge cases:** a point frame `[t,t]` cannot validate a range observation; a sheet's samples are `sampled` not continuous; content observations cite evidence served to the same run only; `svaf_record` validation is all-or-nothing (any bad observation rejects the whole batch and writes nothing).
- **Coverage honesty:** exposure alone (even a full audio clip) shows as partial/not complete; `complete`/`empty` only after an accepted cover note; a scout `finish(done)` is coerced to `partial` when planned layers are not fully covered; a video pending planned layer audio cannot be `done` without audio evidence/clip coverage.
- **Atomic budget & lease races:** `scout_claim_segment` must lease exactly one segment atomically (two concurrent claims never get the same segment); expired leases are reclaimable with the same `run_id`; `scout_acquire_owner` refuses a second owner while lease is valid; `scout_try_add_usage` never partially updates when a delta would exceed any cap.
- **Runner robustness & config honesty:** no configured provider key -> `ModelError` before any HTTP request; malformed/non-JSON model output and HTTP errors do not crash the job (segment `partial`/`failed`, gaps preserved); HTTP `/v1/*` routes use the existing bearer auth (401 without token, 200/4xx with token); `GET /v1/jobs/{id}` requires `index` unless job known in memory.
- **No-audio and zero-cut videos:** digest waveform is `None`/absent for video-only sources; `serve_audio` raises `ProtocolError` for audio-less sources; segment planning falls back to fixed 60 s chunks when there are no shots.

---

### Task 1: Store schema v3 — served evidence, scout jobs/segments, migration

**Files:**
- Modify: `python/svaf_store.py`
- Create: `test/test_store_v4.py`
- Test updates: `test/test_store.py`, `test/test_cli_store.py`, `test/test_mcp_resources.py` (schema_version 2 -> 3)

**Interfaces:**
- Consumes: existing `SVAFStore` schema/create/open, `set_meta`, `add_observation`, `_validate_coverage`.
- Produces:
  - `SCHEMA_VERSION = 3`; `REQUIRED_TABLES` adds `"served_evidence"`, `"scout_jobs"`, `"scout_segments"`.
  - Tables (new):
    - `served_evidence(id TEXT PRIMARY KEY, media_id INTEGER, run_id INTEGER, kind TEXT, layer TEXT, t_start_ms INTEGER, t_end_ms INTEGER, grain TEXT, samples_json TEXT, params_json TEXT, source_sha256 TEXT, bytes_sha256 TEXT NOT NULL, created_at TEXT NOT NULL)` + index `(run_id, t_start_ms, t_end_ms)`.
    - `scout_jobs(id TEXT PRIMARY KEY, media_id INTEGER, mode TEXT NOT NULL, preset TEXT NOT NULL, layers_json TEXT NOT NULL, granularity_json TEXT NOT NULL, plan_json TEXT NOT NULL, budget_json TEXT NOT NULL, status TEXT NOT NULL, owner_id TEXT, owner_heartbeat_at TEXT, owner_expires_at TEXT, created_at TEXT NOT NULL, finished_at TEXT, stats_json TEXT NOT NULL DEFAULT '{}')`.
    - `scout_segments(id TEXT PRIMARY KEY, job_id TEXT NOT NULL, seq INTEGER NOT NULL, t_start_ms INTEGER NOT NULL, t_end_ms INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'queued', run_id INTEGER, lease_owner TEXT, lease_expires_at TEXT, attempts INTEGER NOT NULL DEFAULT 0, stats_json TEXT NOT NULL DEFAULT '{}')` + index `(job_id, seq)`.
  - `SVAFStore.open`: accept `user_version` 2 or 3; on 2, run additive migration (`CREATE TABLE IF NOT EXISTS` the three tables), set `PRAGMA user_version = 3`, update `meta.schema_version='3'`, commit; other versions -> `StoreError("unsupported schema version ...")`.
  - `add_served_evidence(self, *, run_id: int, kind: str, layer: str, t_start_ms: int, t_end_ms: int, grain: str, samples: list[int] | None = None, params: dict | None = None, bytes_sha256: str, source_sha256: str | None = None) -> str` — validates `kind in {"frame","sheet","audio","waveform","transcript"}`, `layer in {"visual","audio","text"}`, `grain in {"point","sampled","continuous"}`, `0 <= t_start_ms <= t_end_ms <= duration` (or duration None), non-empty `bytes_sha256`; deterministic id `"se_" + sha256(json of sorted descriptor)[:24]`; `INSERT OR IGNORE` served row and a matching `evidence` row (`id=served_id`, `modality=layer`, `source_sha256`, `params_json={"served_kind":..., "grain":..., "samples":..., "bytes_sha256":...}`); returns id.
  - `served_evidence_for_run(self, run_id: int) -> list[dict]` (parsed `samples`, `params`, ordered by `t_start_ms, id`).
  - `add_observation(..., evidence_ids: list[str] | None = None) -> int` — after existing EvidenceRef loop, insert `observation_evidence(observation_id, evidence_id, 'support')` for each id in `evidence_ids`; unknown id not in `served_evidence` -> `StoreError`.
  - `scout_create_job(self, *, mode: str, preset: str, layers: list[str], granularity: dict, plan: dict, budget: dict) -> str` (status `queued`, `stats_json={"usage":{}}`, id `"sj_" + uuid4().hex[:12]`).
  - `scout_add_segments(self, job_id: str, spans: list[tuple[int, int]]) -> list[dict]` (segment id `f"{job_id}:{seq:03d}"`, seq from 0).
  - `scout_get_job(self, job_id: str) -> dict` — job fields (`mode,preset,layers,granularity,plan,budget,status,owner_id,owner_expires_at,stats,created_at,finished_at`) + `"segments": [...]` (each `segment_id,seq,t_start_ms,t_end_ms,status,run_id,lease_owner,lease_expires_at,attempts,stats`).
  - `scout_list_jobs(self) -> list[dict]` (without segments or with counts).
  - `scout_claim_segment(self, job_id: str, *, worker_id: str, mode: str, lease_ms: int = 120_000, perceiver: str = "unknown", skill_version: str | None = None) -> dict | None` — job missing -> `StoreError`; job mode != mode -> `None`; job not claimable (status done/partial/cancelled or owner expired? statuses: queued/running allowed) -> `None`; atomically pick first segment with status `queued` or (`claimed` and lease expired); on new segment create run (`create_run(profile="scout", config={...})` then `finish_run(run,"ready")`; config: `mode="scout"`, `perceiver`, `skill_version`, `scout_job_id`, `scout_segment_id`, `layers`, `granularity`, `preset`), on reclaim reuse existing `run_id`; set status=`claimed`, `lease_owner=worker_id`, `lease_expires_at=now+lease_ms`, `attempts+=1`; set job status `running`; return `{"job_id","mode","preset","layers","granularity","budget","layers","segment": {...}, "run_id": int, "perceiver": ...}` (perceiver from run config).
  - `scout_finish_segment(self, job_id: str, segment_id: str, *, status: str, summary: dict | None = None) -> dict` — status in `{"done","partial","failed"}`; clears lease; merges summary into segment stats; returns updated job dict; caller (protocol/scout) validates `done` coverage before calling.
  - `scout_acquire_owner(self, job_id: str, owner_id: str, ttl_ms: int = 60_000) -> bool` (succeeds if no owner or owner expired or same owner); `scout_renew_owner(job_id, owner_id, ttl_ms) -> bool`; `scout_release_owner(job_id, owner_id) -> None` (only if current owner).
  - `scout_try_add_usage(self, job_id: str, delta: dict, *, segment_id: str | None = None) -> bool` — delta keys subset of `{"rounds","tokens","cost_usd","media_items","audio_ms","seconds"}`; checks both job budget (`budget["job"]`) and segment budget (`budget["segment"]`) when `segment_id` given; missing/None limit = unlimited; if any `used + delta > limit` -> False, no mutation; else atomically add to `stats_json["usage"]` on job and (if segment_id) on segment, return True.
  - `scout_update_job(self, job_id: str, *, status: str | None = None, finished: bool = False) -> None`.

- [ ] **Step 1: Write failing tests** (`test/test_store_v4.py` + update existing schema assertions)

```python
import json
import sqlite3
from pathlib import Path

import pytest

from svaf_store import SCHEMA_VERSION, SVAFStore, StoreError


def _store(tmp_path):
    store = SVAFStore.create(tmp_path / "v4.svaf", source_path="x.mp4", duration_ms=9000)
    return store


def test_schema_version_is_3_and_tables_exist(tmp_path):
    store = _store(tmp_path)
    try:
        assert SCHEMA_VERSION == 3
        assert store.schema_version == 3
        names = {r["name"] for r in store._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"served_evidence", "scout_jobs", "scout_segments"} <= names
    finally:
        store.close()


def test_v2_store_migrates_additively(tmp_path):
    store = _store(tmp_path)
    path = store.db_path
    with store._conn:
        for t in ("served_evidence", "scout_jobs", "scout_segments"):
            store._conn.execute(f"DROP TABLE {t}")
        store._conn.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
        store._conn.execute("PRAGMA user_version = 2")
    store.close()
    reopened = SVAFStore.open(path)
    try:
        assert reopened.schema_version == 3
        assert reopened.meta["schema_version"] == "3"
        assert reopened.media["duration_ms"] == 9000
        reopened.verify()
    finally:
        reopened.close()


def test_open_rejects_unknown_schema_version(tmp_path):
    store = _store(tmp_path)
    path = store.db_path
    with store._conn:
        store._conn.execute("PRAGMA user_version = 4")
    store.close()
    with pytest.raises(StoreError, match="unsupported schema version"):
        SVAFStore.open(path)


def test_served_evidence_and_observation_links(tmp_path):
    store = _store(tmp_path)
    try:
        run = store.create_run(profile="protocol", config={"perceiver": "m1"})
        store.finish_run(run, "ready")
        eid = store.add_served_evidence(
            run_id=run, kind="frame", layer="visual", t_start_ms=3000,
            t_end_ms=3000, grain="point", bytes_sha256="abc", source_sha256="src",
        )
        assert eid.startswith("se_")
        assert store.add_served_evidence(
            run_id=run, kind="frame", layer="visual", t_start_ms=3000,
            t_end_ms=3000, grain="point", bytes_sha256="abc",
        ) == eid
        rows = store.served_evidence_for_run(run)
        assert rows and rows[0]["id"] == eid and rows[0]["grain"] == "point"
        with pytest.raises(StoreError):
            store.add_served_evidence(
                run_id=run, kind="frame", layer="visual", t_start_ms=1,
                t_end_ms=2, grain="point", bytes_sha256="x",
            )
        obs = store.add_observation(
            None, media_id=store.media_id, run_id=run, raw_t_start_ms=3000,
            raw_t_end_ms=3000, modality="visual", kind="description",
            payload={"text": "slide"}, confidence=0.6,
            confidence_kind="model_score", extractor="perceiver",
            extractor_version="1", time_precision="point", evidence_ids=[eid],
        )
        with pytest.raises(StoreError):
            store.add_observation(
                None, media_id=store.media_id, run_id=run,
                raw_t_start_ms=10, raw_t_end_ms=10, modality="visual",
                kind="description", payload={"text": "x"}, confidence=0.6,
                confidence_kind="model_score", extractor="perceiver",
                extractor_version="1", time_precision="point",
                evidence_ids=["se_missing"],
            )
        assert store.evidence_for(obs)
    finally:
        store.close()


def test_scout_jobs_leases_claims_and_budget(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={"v": 1},
            budget={"job": {"media_items": 4, "rounds": 5},
                    "segment": {"media_items": 2, "rounds": 2}},
        )
        assert store.scout_add_segments(job, [(0, 3000), (3000, 6000)])
        assert store.scout_claim_segment(job, worker_id="w", mode="runner") is None
        c1 = store.scout_claim_segment(job, worker_id="w1", mode="external", perceiver="m1")
        c2 = store.scout_claim_segment(job, worker_id="w2", mode="external")
        assert c1["segment"]["segment_id"] != c2["segment"]["segment_id"]
        assert store.scout_claim_segment(job, worker_id="w3", mode="external") is None
        assert store.scout_try_add_usage(job, {"media_items": 2}, segment_id=c1["segment"]["segment_id"])
        assert not store.scout_try_add_usage(job, {"media_items": 1}, segment_id=c1["segment"]["segment_id"])
        assert not store.scout_try_add_usage(job, {"media_items": 3})  # job cap 4: 2 used + 3 > 4
        assert store.scout_get_job(job)["segments"][0]["attempts"] == 1
    finally:
        store.close()


def test_owner_lease_and_expired_claim_reclaims_same_run(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="runner", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {}, "segment": {}},
        )
        store.scout_add_segments(job, [(0, 3000)])
        assert store.scout_acquire_owner(job, "owner-a", ttl_ms=60_000) is True
        assert store.scout_acquire_owner(job, "owner-b", ttl_ms=60_000) is False
        assert store.scout_renew_owner(job, "owner-a", 60_000) is True
        c1 = store.scout_claim_segment(job, worker_id="w1", mode="runner", lease_ms=1)
        with store._conn:
            store._conn.execute(
                "UPDATE scout_segments SET lease_expires_at='2000-01-01T00:00:00Z'"
                " WHERE id=?", (c1["segment"]["segment_id"],),
            )
        c2 = store.scout_claim_segment(job, worker_id="w2", mode="runner")
        assert c2["segment"]["segment_id"] == c1["segment"]["segment_id"]
        assert c2["run_id"] == c1["run_id"]
        store.scout_release_owner(job, "owner-a")
        assert store.scout_acquire_owner(job, "owner-b", ttl_ms=60_000) is True
    finally:
        store.close()
```

Also update `test/test_store.py:18` `assert store.schema_version == SCHEMA_VERSION == 2` -> `== 3`; `test/test_cli_store.py:20,24` `schema_version == 2` -> `3`; `test/test_mcp_resources.py:35` manifest `schema_version == 2` -> `3`.

- [ ] **Step 2: Run tests, verify fail**
Run: `python -m pytest test/test_store_v4.py -q` -> fail (missing tables/methods).

- [ ] **Step 3: Implement** in `python/svaf_store.py` per Interfaces. Migration function `_migrate_v2_to_v3(conn)` runs inside `open()` after table check and before WAL; use `_utc_now()`. All scout mutating methods run under `with self._lock, self._conn:`; claim/usage/owner checks read+write atomically under the lock. Segment run config + `finish_run(run,"ready")` inside the claim transaction.

- [ ] **Step 4: Verify** `python -m pytest test/test_store_v4.py test/test_store.py test/test_cli_store.py test/test_mcp_resources.py -q` -> PASS.

- [ ] **Step 5: Commit** `git add python/svaf_store.py test/test_store_v4.py test/test_store.py test/test_cli_store.py test/test_mcp_resources.py && git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(store): schema v3 served evidence, scout jobs and additive migration"`

---

### Task 2: Deterministic digest (`svaf_digest.py`)

**Files:**
- Create: `python/svaf_digest.py`
- Test: `test/test_digest.py`

**Interfaces:**
- Consumes: `svaf_scan.scan_shots`, `svaf_scan.iter_raw_frames`, `svaf_scan.probe_fps`, `online_reader.get_video_info`, `SVAFStore.set_meta`/`meta`, `cv2`.
- Produces:
  - `probe_media(path: str | Path) -> dict` — ffprobe `-v error -print_format json -show_format -show_streams -show_chapters`; returns `{"duration_ms": int, "format_name": str, "size_bytes": int|None, "video": [{"codec","width","height","fps","rotation"}...], "audio": [{"codec","channels","sample_rate","language"}...], "chapters": [{"t_start_ms","t_end_ms","title"}], "tags": {str:str}}`. Rotation from stream `side_data_list` `rotation` or tags `rotate` (int degrees).
  - `keyframe_times(path: str | Path, *, limit: int = 2000) -> list[int]` (ffprobe `-select_streams v:0 -skip_frame nokey -show_entries frame=pts_time -of csv=p=0`, sorted ints ms capped).
  - `parse_video_signals(stderr: str) -> dict` — parses `blackdetect` (`black_start:`, `black_end:`), `freezedetect` (`freeze_start:`, `freeze_end:`), `cropdetect` (last `crop=w:h:x:y`); returns `{"black": [[a,b]...], "freeze": [[a,b]...], "crop": [w,h,x,y] | None}` in ms.
  - `detect_signals(path: str | Path, duration_ms: int) -> dict` — video ffmpeg command `-hide_banner -nostdin -i <path> -an -vf "blackdetect=d=0.2:pix_th=0.10,freezedetect=n=-60dB:d=0.5,cropdetect=limit=24:round=2:reset=0" -f null -` (stderr captured, text, errors="replace"); audio ffmpeg command (only if audio streams) `-vn -af "silencedetect=noise=-35dB:d=0.4,ebur128=peak=true" -f null -`; parse silence_start/end (regex `-?[\d.]+`), integrated loudness `Integrated loudness:`/`I:` value from ebur128 summary (float or None); returns `{"black","freeze","crop","silence": [[a,b]...], "loudness_lufs": float|None}` (empty lists when no signal / no audio).
  - `overview_times(shots: list[Shot], duration_ms: int, *, max_tiles: int = 128) -> list[int]` — one midpoint per shot when `len(shots) <= max_tiles`; otherwise evenly spaced `max_tiles` points across `[0, duration_ms)` (builder decides exact spacing; unique sorted, inside `[0, duration_ms-1]`).
  - `build_overview_sheet(source: str | Path, timestamps_ms: list[int], out_dir: str | Path, *, cols: int = 8, thumb_w: int = 192, max_pages: int = 2, name: str = "overview") -> list[str]` — uses `iter_raw_frames` (chunked seek), composes tiles with `cv2` (cell ≈ thumb_w x 9/16*thumb_w, label `mm:ss` or `hh:mm:ss` via `cv2.putText` top-left with dark backing), grid cols; writes JPEG(s) `out_dir/name_1.jpg...`; returns page paths (empty if no frames).
  - `build_waveform(source: str | Path, out_path: str | Path, *, width: int = 900, height: int = 160) -> str | None` — ffmpeg `-filter_complex "showwavespic=s={w}x{h}:colors=white" -frames:v 1 <out_path>`; returns path, or `None` when no audio stream/failure.
  - `make_digest(store: SVAFStore, source_path: str | Path, *, warnings: list[str] | None = None) -> dict` — idempotent (if `store.meta["digest_json"]` parses and all artifact paths exist -> return `{**digest, "cached": True}`); otherwise compute probe, shots (`scan_shots`), keyframes, signals, overview sheet (`overview_times(shots, duration)` into `db_path.parent / f"{db_path.stem}.digest"`), waveform (`waveform.png` same dir, None when no audio); assemble dossier `{"version":1, "duration_ms", "probe", "shots": {"n", "cuts_per_min", "items": [[s,e],...]}, "keyframes_ms": [...], "signals", "text": {"subtitles": 0, "local_transcript": "not_run", "ocr_index": "not_run"}, "artifacts": {"overview_sheets": [...], "waveform": str|None}, "build_ms": int}`; `store.set_meta("digest_json", json.dumps(dossier))`; return `{**dossier, "cached": False}`. Errors in individual ffmpeg tools append to `warnings` and continue with empty signals instead of failing the whole digest (except source probe failure -> `ExtractorUnavailable`).

- [ ] **Step 1: Write failing tests** (`test/test_digest.py`; `needs_ffmpeg` skip marker like `test/test_svaf_scan.py`; `sample_video` fixture for silent video, `generate(tmp_path, duration_ms=9000)` for audio)

```python
def test_parse_video_signals_extracts_black_freeze_crop():
    stderr = """
[blackdetect @ 0x1] black_start:1 black_end:2.5 black_duration:1.5
[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 4
[freezedetect @ 0x2] lavfi.freezedetect.freeze_end: 4.5
[freezedetect @ 0x2] lavfi.freezedetect.freeze_duration: 0.5
[cropdetect @ 0x3] crop=640:360:0:0
"""
    out = svaf_digest.parse_video_signals(stderr)
    assert out["black"] == [[1000, 2500]]
    assert out["freeze"] == [[4000, 4500]]
    assert out["crop"] == [640, 360, 0, 0]


@needs_ffmpeg
def test_probe_and_digest_on_synthetic_and_silent(tmp_path, sample_video):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    audio_video = gen / "synthetic.mp4"
    probe = svaf_digest.probe_media(audio_video)
    assert probe["duration_ms"] == 9000 and probe["video"] and probe["audio"]
    assert probe["video"][0]["width"] == 640
    assert svaf_digest.probe_media(sample_video)["audio"] == []

    store = SVAFStore.create(tmp_path / "idx.svaf", source_path=str(audio_video), duration_ms=9000)
    try:
        d1 = svaf_digest.make_digest(store, audio_video)
        assert d1["cached"] is False and d1["shots"]["n"] >= 2
        assert d1["artifacts"]["waveform"] and Path(d1["artifacts"]["waveform"]).is_file()
        assert d1["artifacts"]["overview_sheets"]
        img = cv2.imread(d1["artifacts"]["overview_sheets"][0])
        assert img is not None and img.ndim == 3
        assert any(abs(s[0] - 3000) < 400 and abs(s[1] - 6000) < 400 for s in d1["signals"]["silence"])
        assert d1["signals"]["loudness_lufs"] is not None
        d2 = svaf_digest.make_digest(store, audio_video)
        assert d2["cached"] is True
        assert d2["artifacts"]["overview_sheets"] == d1["artifacts"]["overview_sheets"]
        assert svaf_digest.make_digest(svaf_store_for(sample_video, tmp_path), sample_video)["artifacts"]["waveform"] is None
    finally:
        store.close()
```

(Add small local helper `svaf_store_for(video, tmp_path)` creating a `SVAFStore` with `SVAFStore.create(tmp_path/f"{video.stem}.svaf", source_path=str(video), duration_ms=9000)`.)

- [ ] **Step 2: Run fail** `python -m pytest test/test_digest.py -q`.
- [ ] **Step 3: Implement `python/svaf_digest.py`** per Interfaces (reuse `svaf_scan._scene_cut_times`? use `svaf_scan.scan_shots`; reuse `_read_exact`/`iter_raw_frames`; `cv2.putText` labels).
- [ ] **Step 4: Verify** `python -m pytest test/test_digest.py -q` + existing `test/test_svaf_scan.py` PASS.
- [ ] **Step 5: Commit** `git add python/svaf_digest.py test/test_digest.py && git -c user.name="SVAF" -c user.email="svaf@local" commit -m "feat(digest): deterministic dossier, overview contact sheets and waveform"`

---

### Task 3: Protocol core — open/map + effective coverage (`svaf_protocol.py` part 1)

**Files:**
- Create: `python/svaf_protocol.py`
- Test: `test/test_protocol_map.py`

**Interfaces:**
- Consumes: Task 1 store methods, Task 2 digest, `online_reader.get_ffmpeg_input`, `svaf_scan.probe_fps`, `svaf_converter._auto_output_name` (for index naming), `svaf_answer.format_timestamp`/`parse_timestamp`, `svaf_query.query`, `svaf_context`.
- Produces:
  - `class ProtocolError(RuntimeError)` with `.code: str` (`"invalid"`, `"budget_exhausted"`, `"not_found"`, `"no_audio"`, ...); `class BudgetExhausted(ProtocolError)` (code `"budget_exhausted"`).
  - `parse_ts(value: str | int) -> int` (accepts `"12:35"`, `"00:12:35.250"`, int ms).
  - `index_path_for(source: str | Path, output_dir: str | Path) -> Path` — `.svaf` path: `<output_dir>/<Path(_auto_output_name(str(source))).stem>.svaf`; if source itself ends `.svaf` -> that path.
  - `open_source(source, *, output_dir=None, perceiver: str = "unknown", skill_version: str | None = None, run_id: int | None = None) -> dict`:
    - `source` may be `.svaf` index path or video/URL; resolve video via `get_ffmpeg_input`; probe with `online_reader.get_video_info`; create or reuse index (same deterministic path; reuse if exists); source sha256 (existing `_sha256_file` logic for local); `SVAFStore.create` or `open`; `make_digest(store, src)` when digest missing; create run (if `run_id` belongs to store reuse; else `create_run(profile="protocol", config={"mode":"external","perceiver":perceiver,"skill_version":skill_version,"depth":"read"})` + `finish_run(run,"ready")`).
    - Returns `{"status":"success","index": str, "svaf_path": str, "svaf_id": meta["svaf_id"], "run_id": int, "created": bool, "perceiver": ..., "duration_ms": int, "shots": n, "has_audio": bool, "digest": {"artifacts": ..., "signals": ...}?, "coverage": coverage_view(store, run_id=run)}` (cleanup temp downloaded source as existing pattern).
  - `coverage_view(store: SVAFStore, *, run_id: int | None = None) -> dict[str, dict]` — effective coverage per layer over `[0, duration]` merging all store `coverage_segments` for the media (across runs; priority complete/empty > partial > skipped > missing, later id wins ties) **and** exposure from `served_evidence` (run_id filter when given; else all runs): visual exposure = served frames/sheets counts as `partial` with `sampled_ms = len(samples or [t]) * 33` within `[first,last]` extents; audio exposure = served audio clips `continuous` partial over clip span; layer result `{"ratio": float, "complete_ms": int, "partial_ms": int, "missing_ms": int, "gaps": [[a,b],...]}` where `gaps` are subranges not `complete`/`empty` (and `ratio` counts only complete/empty + partial*0.9 credit like store summary, over eligible non-skipped ms). Layers reported: `speech, speaker, text, visual, audio` (+ metadata optional). `run_id` param scopes exposure+segments to that run when given; when None merges all runs (default for map/status).
  - `build_dossier(store, *, focus: tuple[int,int] | None = None, question: str | None = None, at: int | None = None, token_budget: int = 2000, preset: str = "brief") -> dict` — text builder only (no I/O); returns `{"content": str, "dossier": dict}`:
    - Reads digest meta; coverage_view; store claims/summaries limited.
    - Text lines: `[SVAF map]`, `duration`, `video/audio streams`, `chapters` (title + times, max 12), `shots: n, cuts/min`, `pace` (top motion? signals) lines, `signals: black=..., freeze=..., silence=..., loudness=...` (bounded to first 8 spans each), `text: subtitles=n, local_transcript=<state>`, `coverage: visual 0.00 (gaps: ...) | audio ...` first gaps up to 8, `known: claims=n, observations=n` + up to 5 claim lines `[mm:ss] text [modality]` and up to 8 recorded observations as `obs#<id> [mm:ss] text [modality]` (so answerers can cite observation ids), `question`, `at` section (observations/claims within ±5 s, max 5), `next: svaf_frames(mode=sheet) ...; svaf_audio ...; svaf_record ...`, `preset`. `focus` limits content to `[a,b]` (duration line "focus a-b", shots/signals/gaps clipped).
    - `token_budget` enforced: `len(content) <= max(200, int(token_budget) * 4)` (truncate with `... [truncated]`, never raise).
    - `preset="rich"`: includes local transcript text (`speech` word observations joined, capped 8000 chars) when present, and a line noting extra sheets available via `svaf_frames` (capped same budget).
  - `map_index(index: str | Path, *, run_id: int, question: str | None = None, at: str | int | None = None, focus: tuple[int, int] | None = None, token_budget: int = 2000, preset: str = "brief") -> dict`:
    - Validate index exists (else `ProtocolError("not_found")`), run belongs to store; `preset in {"brief","rich"}`.
    - Build dossier; choose images: from digest artifacts `overview_sheets` (all returned pages, max 2) and `waveform` if present; when `focus` given, build (or reuse cached under artifacts dir, name `focus_<a>_<b>)` from `build_overview_sheet(source, overview_times(shots in focus))` and use those images instead of full overview; `preset="rich"` may add pages (builder detail).
    - Register each returned image in `served_evidence`: overview/focus sheet kind `"sheet"`, layer `"visual"`, grain `"sampled"`, `samples` = the timestamps used for tiles, `t_start_ms=min(samples)`, `t_end_ms=max(samples)`, `bytes_sha256=sha256(file)`; waveform kind `"waveform"`, layer `"visual"`, grain `"sampled"`, `samples=[]`, t_start/end = [0, duration] (does not satisfy shots@1 cover since no per-shot samples); charge media budget if run is a scout run (`_charge_media`: see Task 4 helper — in this task implement internal helper `_charge_media(store, run_id, *, media_items=0, audio_ms=0)` calling `scout_try_add_usage` when run config has `scout_job_id`; raise `BudgetExhausted` when False; task 4 uses it too).
    - Returns `{"content": dossier text, "dossier": dict, "images": [{"evidence_id","kind","path","mime":"image/jpeg","samples"}], "coverage": coverage_view(store), "gaps": dossier gaps summary, "preset": preset}`.

- [ ] **Step 1: Write failing tests** (`test/test_protocol_map.py`)

```python
def _open(tmp_path, video, **kw):
    return svaf_protocol.open_source(str(video), output_dir=tmp_path, **kw)


@needs_ffmpeg
def test_open_source_reuses_index_and_mints_runs(tmp_path, sample_video):
    r1 = _open(tmp_path, sample_video, perceiver="deepseek-v4.1-flash")
    r2 = _open(tmp_path, sample_video, perceiver="other")
    assert r1["created"] is True and r2["created"] is False
    assert r1["index"] == r2["index"] and r1["run_id"] != r2["run_id"]
    assert r1["shots"] >= 2 and r1["has_audio"] is False
    reopened = _open(tmp_path, r1["index"], perceiver="x")
    assert reopened["created"] is False


@needs_ffmpeg
def test_map_brief_returns_dossier_and_digest_images(tmp_path):
    gen = tmp_path / "gen"; generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    out = svaf_protocol.map_index(r["index"], run_id=r["run_id"], token_budget=800)
    assert len(out["content"]) <= 800 * 4 + 80
    for needle in ("duration", "shots", "coverage", "next:", "svaf_frames"):
        assert needle in out["content"]
    kinds = {img["kind"] for img in out["images"]}
    assert "sheet" in kinds and "waveform" in kinds
    assert all(Path(img["path"]).is_file() for img in out["images"])
    assert all(img["evidence_id"].startswith("se_") for img in out["images"])
    store = SVAFStore.open(Path(r["index"]))
    try:
        served = store.served_evidence_for_run(r["run_id"])
        assert any(s["kind"] == "sheet" and s["samples"] for s in served)
    finally:
        store.close()
    assert out["coverage"]["visual"]["ratio"] < 0.5  # sheet exposure is partial only


@needs_ffmpeg
def test_map_focus_and_rich_preset(tmp_path):
    r = _open(tmp_path, sample_video, perceiver="m1")
    focus = svaf_protocol.map_index(r["index"], run_id=r["run_id"], focus=(0, 3000))
    assert "focus" in focus["content"].lower()
    rich = svaf_protocol.map_index(r["index"], run_id=r["run_id"], preset="rich")
    assert rich["preset"] == "rich" and rich["images"]
    with pytest.raises(ProtocolError):
        svaf_protocol.map_index(r["index"], run_id=r["run_id"], preset="huge")
```

- [ ] **Step 2: fail run**. **Step 3: implement** per Interfaces (note `svaf_context` etc. not to break; `svaf_protocol` imports `svaf_digest`/`svaf_scan`/`svaf_store`). **Step 4: verify** new tests + `test/test_store_v4.py`. **Step 5 commit** `feat(protocol): open, map dossier/coverage view and digest serving`.

---

### Task 4: Protocol core — frames/audio/search serving + evidence ledger + budget hook

**Files:**
- Modify: `python/svaf_protocol.py`
- Test: `test/test_protocol_serve.py`

**Interfaces:**
- Consumes: Task 1 `add_served_evidence`, `scout_try_add_usage`, Task 3 `_charge_media` helper, `svaf_scan.iter_raw_frames`/`probe_fps`/`decode_audio`, `svaf_digest` (sheet composition), `svaf_query.query`.
- Produces:
  - `serve_frames(index, *, run_id: int, points: list[str | int] | None = None, spans: list[tuple[str | int, str | int]] | None = None, mode: str = "frames", count: int = 1, long_edge: int = 1280) -> dict`:
    - Validate run; require `points` or `spans`; `mode in {"frames","sheet"}`; caps: frames mode max 24 points; sheet mode max 64 tiles per call.
    - Timestamps: points -> parsed ints clamped `[0, duration-1]`, dedupe, sorted; spans -> for each `(a,b)` clipped to duration, `count` evenly spaced midpoints (`a + round((b-a)*(i+0.5)/count)`), bounded.
    - Source path from `store.media["path"]`; frames via `iter_raw_frames(src, timestamps, long_edge=long_edge, fps=probe_fps(src))`; save JPEG files under `index.parent / f"{index.stem}.served" / f"run_{run_id}"` (`frame_<t>.jpg`; sheet `sheet_<first>_<last>_<i>.jpg`; cv2 encode q85). Sheet uses `build_overview_sheet`-style cv2 tiling with timecode labels (share helper from `svaf_digest`).
    - `_charge_media(store, run_id, media_items=len(items))` before writing? Charge first (on failure no files/served rows written; if budget false -> `BudgetExhausted`).
    - Register `served_evidence` per item: frames: kind `"frame"`, layer `"visual"`, grain `"point"`, t_start=t_end=t, samples=[t], bytes_sha256 file hash; sheet: kind `"sheet"`, grain `"sampled"`, samples=timestamps in that sheet, t_start=min, t_end=max.
    - Return `{"items": [{"evidence_id", "kind", "path", "mime": "image/jpeg", "t_start_ms", "t_end_ms", "grain", "samples"}], "mode": mode}`.
  - `serve_audio(index, *, run_id: int, spans: list[tuple[str | int, str | int]] | None = None, at: str | int | None = None, window_ms: int = 5000, max_seconds: float = 30.0) -> dict`:
    - Validate run; source has audio (from digest probe audio list; empty -> `ProtocolError("no_audio")`); determine spans: `spans` parsed/clipped or if `at` -> `[max(0, at-window_ms), min(duration, at+window_ms)]`; require non-empty; total seconds <= min(max_seconds, 60) else `ProtocolError("invalid")`; each span clipped to duration.
    - Decode each span to 16 kHz mono WAV via `svaf_scan.decode_audio(src, workdir=tempdir, start_ms=a, length_ms=b-a, need_16k=True, need_32k=False, detect_silence=False)` (or ffmpeg direct) and persist copy under `.../served/run_<id>/audio_<a>_<b>.wav`; charge `_charge_media(store, run_id, media_items=1, audio_ms=b-a)` before write; register served evidence kind `"audio"`, layer `"audio"`, grain `"continuous"`, samples None, t_start=a,t_end=b, bytes hash.
    - Return `{"items":[{"evidence_id","kind":"audio","path","mime":"audio/wav","t_start_ms","t_end_ms","grain":"continuous"}]}`.
  - `search_index(index, query: str, *, at: str | int | None = None, top_k: int = 10) -> dict` — validate non-empty query; delegate to `svaf_query.query(store, query, at=parsed_at, top_k=top_k)`; return `{"query", "at_ms", "hits": [{"text", "t_start_ms", "t_end_ms", "modality", "claim_id"|?}...]}` trimmed from claims/retrieved (builder maps existing result fields).

- [ ] **Step 1: Write tests** (`test/test_protocol_serve.py`)

```python
@needs_ffmpeg
def test_serve_frames_single_points_and_sheet(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    out = svaf_protocol.serve_frames(r["index"], run_id=r["run_id"], points=["00:03", 4500])
    assert len(out["items"]) == 2
    assert all(Path(i["path"]).is_file() and i["kind"] == "frame" for i in out["items"])
    assert [i["t_start_ms"] for i in out["items"]] == [3000, 4500]
    sheet = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], spans=[(0, 6000)], mode="sheet", count=2,
    )
    assert len(sheet["items"]) == 1 and sheet["items"][0]["kind"] == "sheet"
    assert len(sheet["items"][0]["samples"]) == 2
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_frames(r["index"], run_id=r["run_id"], points=[], mode="weird")


@needs_ffmpeg
def test_serve_frames_budget_exhausted(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    job = _scout_job_with_budget(Path(r["index"]), segment={"media_items": 1}, job={"media_items": 5})
    claim = _claim_for(Path(r["index"]), job)
    with pytest.raises(BudgetExhausted):
        svaf_protocol.serve_frames(
            r["index"], run_id=claim["run_id"], points=[1000, 2000, 3000],
        )


@needs_ffmpeg
def test_serve_audio_ok_and_audio_less(tmp_path, sample_video):
    gen = tmp_path / "gen"; generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    out = svaf_protocol.serve_audio(r["index"], run_id=r["run_id"], spans=[(3000, 4000)])
    item = out["items"][0]
    assert item["kind"] == "audio" and item["grain"] == "continuous"
    assert Path(item["path"]).is_file() and Path(item["path"]).stat().st_size > 1000
    silent = _open(tmp_path / "s", sample_video, perceiver="m1")
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_audio(silent["index"], run_id=silent["run_id"], spans=[(0, 1000)])
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_audio(r["index"], run_id=r["run_id"], spans=[(0, 2000), (2000, 4000), (4000, 6000)], max_seconds=4)
```

(Helpers `_scout_job_with_budget(index_path, *, segment, job)` and `_claim_for(index_path, job_id)` create a `mode="external"` scout job with given segment/job budgets, claim a segment with `perceiver="m1"`, return claim dict/run_id; place them in `test/test_protocol_serve.py`.)

- [ ] **Step 2: fail**; **Step 3 implement**; **Step 4 verify** `test/test_protocol_serve.py test/test_protocol_map.py`; **Step 5 commit** `feat(protocol): serve frames/audio with served_evidence and budget enforcement`.

---

### Task 5: Protocol core — record/verify + cover-note granularity + coverage honesty

**Files:**
- Modify: `python/svaf_protocol.py`
- Test: `test/test_protocol_record.py`

**Interfaces:**
- Consumes: Task 1 `add_observation(evidence_ids=...)`, `served_evidence_for_run`, `add_coverage_segment`, `coverage_spans`, `index_search`; Task 3 `coverage_view`; `svaf_store._validate_coverage`.
- Produces:
  - `record_observations(index, *, run_id: int, observations: list[dict]) -> dict`:
    - Each draft: `{"evidence_ids": [str], "modality": str, "kind": str, "t_start_ms": int, "t_end_ms": int, "text": str | None (or payload dict), "payload": dict | None, "confidence": float | None, "layer": str | None (cover only)}`.
    - Validate ALL before writing anything; on first invalid raise `ProtocolError` with `code="invalid"` and message naming index + reason; nothing written:
      1. run exists in store; evidence_ids non-empty list of ids present in `served_evidence_for_run(run_id)` (same run).
      2. `t_start_ms <= t_end_ms`, inside `[0, duration]`.
      3. Cover note: `kind in {"cover","empty"}`: require `layer` in `{"visual","audio","text"}`; cited evidence must cover `[t_start_ms, t_end_ms]` at the layer's **declared granularity** from run config `granularity.get(layer, default)` (`visual` default `"shots@1"`, `audio` `"continuous"`, `text` `"shots@1"`):
         - `continuous`: merged intervals of cited evidence with `grain="continuous"`/`kind="audio"` (and layer `audio`) cover `[a,b]` with no gap.
         - `shots@1`: using digest shots (or single `[0,duration]` if none), each shot intersecting `[a,b]` must contain at least one cited evidence sample timestamp (`samples` list for sheets/frames; `[t_start_ms]` for point frames; continuous evidence covers shots it spans) with evidence layer in `{"visual"}` (or `layer=="text"` accepts visual/text evidence); else invalid.
      4. Content observation (all other kinds): cited evidence extents merged bounding intervals must contain `[t_start_ms, t_end_ms]` (`extent = [ev.t_start_ms, ev.t_end_ms]`; for point frames extent is `[t,t]` so range obs fails unless all inside a continuous/bounding evidence; single-point observation at `t` with cited frame at `t` passes). For `modality in {"visual","text","audio","speech"}` (accepted set).
    - Write: for content: `add_observation(interval_id=None, media_id=store.media_id, run_id=run_id, raw_t_start_ms=t_start, raw_t_end_ms=t_end, modality, kind, payload={**(payload or {}), 
 "text": text if text is not None else payload.get("text","")} if text else payload or {}, confidence=conf default 0.6, confidence_kind="model_score", extractor="perceiver", extractor_version="1", model=run_perceiver, time_precision="point" if t_start==t_end else "range", evidence_ids=evidence_ids)`.
    - For cover notes: write observation `modality=layer, kind="cover"|"empty", payload={"text": text or ..., "covers":[a,b], "grain": grain_spec}`, evidence_ids, extractor="perceiver", model=perceiver, confidence default 0.8, `confidence_kind="model_score"`; and add coverage segment: `store.add_coverage_segment(run_id=run_id, layer=layer, t_start_ms=a, t_end_ms=b, status="complete" if kind=="cover" else "empty", sampled_ms=b-a, observations_n=1, reason=f"perceiver {perceiver} cover note"|"empty", extractor="perceiver")`. (`a<b` required for cover notes; zero-length cover invalid.)
    - After writes: `store.index_search(run_id)` so text is searchable; return `{"status":"success","observation_ids":[...],"evidence_count": n, "coverage_written": [{"layer","t_start_ms","t_end_ms","status"}]}`.
  - `verify_recorded(index, *, run_id: int | None = None) -> dict` — checks active observations with `extractor="perceiver"`: content obs must link ≥1 evidence row; cover obs coverage segment exists; every linked evidence must exist in `served_evidence` (row); returns `{"status":"ok"|"issues","checked": n,"ok": n,"problems":[...]}` (run filter when given).
  - Adjust `coverage_view`: cover-note `complete`/`empty` from store segments dominate; exposure partial only where not complete.

- [ ] **Step 1: Write tests** (`test/test_protocol_record.py`)

```python
@needs_ffmpeg
def test_record_requires_same_run_served_evidence_and_containment(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    fr = svaf_protocol.serve_frames(r["index"], run_id=r["run_id"], points=[3000])["items"][0]
    eid = fr["evidence_id"]
    bad = [
        {"evidence_ids": [], "modality": "visual", "kind": "description", "t_start_ms": 3000, "t_end_ms": 3000, "text": "x"},
        {"evidence_ids": [eid], "modality": "visual", "kind": "description", "t_start_ms": 2000, "t_end_ms": 4000, "text": "range"},
    ]
    for draft in bad:
        with pytest.raises(ProtocolError):
            svaf_protocol.record_observations(r["index"], run_id=r["run_id"], observations=[draft])
    check = SVAFStore.open(Path(r["index"]))
    try:
        assert check.observations(modality="visual") == []
    finally:
        check.close()
    ok = svaf_protocol.record_observations(
        r["index"], run_id=r["run_id"],
        observations=[{"evidence_ids": [eid], "modality": "visual", "kind": "description",
                       "t_start_ms": 3000, "t_end_ms": 3000, "text": "a slide"}],
    )
    assert len(ok["observation_ids"]) == 1
    assert svaf_protocol.verify_recorded(r["index"], run_id=r["run_id"])["status"] == "ok"


@needs_ffmpeg
def test_cover_note_needs_declared_granularity_then_completes(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    # shots on sample_video: cuts at 3000 and 6000 -> 3 shots; one frame is not enough for shots@1
    one = svaf_protocol.serve_frames(r["index"], run_id=r["run_id"], points=[1500])["items"]
    with pytest.raises(ProtocolError):
        svaf_protocol.record_observations(
            r["index"], run_id=r["run_id"],
            observations=[{"evidence_ids": [i["evidence_id"] for i in one],
                           "modality": "visual", "kind": "cover", "layer": "visual",
                           "t_start_ms": 0, "t_end_ms": 9000, "text": "overview"}],
        )
    frames = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=[1500, 4500, 7500]
    )["items"]
    res = svaf_protocol.record_observations(
        r["index"], run_id=r["run_id"],
        observations=[{"evidence_ids": [i["evidence_id"] for i in frames],
                       "modality": "visual", "kind": "cover", "layer": "visual",
                       "t_start_ms": 0, "t_end_ms": 9000, "text": "opening, title, ending"}],
    )
    assert res["coverage_written"][0]["status"] == "complete"
    cov = svaf_protocol.coverage_view(SVAFStore.open(Path(r["index"])))
    assert cov["visual"]["ratio"] == pytest.approx(1.0)
    assert cov["visual"]["gaps"] == []


@needs_ffmpeg
def test_record_batch_is_all_or_nothing_and_searchable(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    eid = svaf_protocol.serve_frames(r["index"], run_id=r["run_id"], points=[1500])["items"][0]["evidence_id"]
    with pytest.raises(ProtocolError):
        svaf_protocol.record_observations(
            r["index"], run_id=r["run_id"],
            observations=[
                {"evidence_ids": [eid], "modality": "visual", "kind": "description",
                 "t_start_ms": 1500, "t_end_ms": 1500, "text": "zeppelin"},
                {"evidence_ids": ["se_nope"], "modality": "visual", "kind": "description",
                 "t_start_ms": 1500, "t_end_ms": 1500, "text": "bad"},
            ],
        )
    store = SVAFStore.open(Path(r["index"]))
    try:
        assert not [o for o in store.observations(modality="visual") if o["kind"] == "description"]
    finally:
        store.close()
    svaf_protocol.record_observations(
        r["index"], run_id=r["run_id"],
        observations=[{"evidence_ids": [eid], "modality": "visual", "kind": "description",
                       "t_start_ms": 1500, "t_end_ms": 1500, "text": "red zeppelin"}],
    )
    hits = svaf_protocol.search_index(r["index"], "zeppelin")
    assert any("zeppelin" in str(h).lower() for h in hits["hits"])
```

- [ ] **Step 2 fail; Step 3 implement; Step 4 verify** `test/test_protocol_record.py test/test_protocol_map.py test/test_protocol_serve.py` (and fix map test's expectation coverage uses effective partial). Test that `verify` existing `store.verify()` passes. **Step 5 commit** `feat(protocol): evidence-bound record, cover-note coverage and verify`.

---

### Task 6: Scout coordination (`svaf_scout.py`)

**Files:**
- Create: `python/svaf_scout.py`
- Test: `test/test_scout.py`

**Interfaces:**
- Consumes: Task 1 store scout/job/usage/owner methods, Task 3 `open_source`/`map_index`, Task 5 `coverage_view`.
- Produces:
  - Constants: `DEFAULT_JOB_BUDGET = {"rounds": 40, "media_items": 64, "audio_ms": 120000, "tokens": 200000, "seconds": 900, "cost_usd": None}`; `DEFAULT_SEGMENT_BUDGET = {"rounds": 12, "media_items": 8, "audio_ms": 30000, "tokens": 50000, "seconds": 180, "cost_usd": None}`; `DEFAULT_GRANULARITY = {"visual": "shots@1", "audio": "continuous", "text": "shots@1"}`.
  - `plan_segments(shots: list[tuple[int,int]], duration_ms: int, *, min_ms: int = 60_000, max_ms: int = 120_000) -> list[tuple[int,int]]` — greedily merge shots until >= min_ms, close at shot boundary; if a shot > max_ms keep as own segment; if no shots -> fixed `[i*60000, min(duration, (i+1)*60000)]`; ensure cover `[0,duration)` without gaps (clamp last end=duration).
  - `start_job(index, *, mode: str = "external", preset: str = "brief", layers: list[str] | None = None, granularity: dict | None = None, segments: str | list[tuple[int,int]] = "all", budget: dict | None = None) -> dict`:
    - Validate mode in `{"external","runner"}`, preset in `{"brief","rich"}`; default layers from digest probe: `["visual"]` + (`["audio"]` if audio streams) ; if layers include `"audio"` on no-audio video raise ProtocolError? No: keep layers only visual when no audio; explicit audio on silent video -> ProtocolError("invalid"). Budget normalized `{"job": {**DEFAULT_JOB_BUDGET, **(budget or {}).get("job",{})}, "segment": {...}}`; granularity merged defaults for planned layers; plan = `{"preset","layers","granularity","shots": n}`; create job + segments via store; return `{"status":"success","job_id","mode","preset","layers","granularity","budget","segments":[{"segment_id","t_start_ms","t_end_ms"}]}`.
  - `claim_segment(index, job_id, *, worker_id: str, perceiver: str = "unknown", skill_version: str | None = None, lease_ms: int = 120_000) -> dict | None` — store claim with `mode="external"`; if None return None; else build segment map text via `map_index(index, run_id=claim_run, focus=(seg_start,seg_end), preset=job.preset, token_budget=1500)` and return `{"segment": {...}, "run_id", "job_id", "layers","granularity","budget":{"job":..., "segment":...}, "segment_map": {"content":..., "images":[...]}}` (images returned so caller can show them; map call charges media budget).
  - `finish_segment(index, job_id, segment_id, *, status: str = "done", summary: dict | None = None) -> dict`:
    - validate status in `{"done","partial","failed"}`; if `"done"`: fetch segment + job; compute `cov = coverage_view(store)` restricted to segment span using only the segment's run? Requirement: planned layer coverage for `[a,b]` from cover notes stored in store (any run) — compute per planned layer: all subranges of `[a,b]` status complete/empty in store coverage segments (across runs) ; if any layer incomplete -> coerce `status="partial"`, add `summary["reason"]="planned layers incomplete: <layers>"`. Any coercion recorded in summary.
    - call `store.scout_finish_segment`; then update job status: query all segments: if none queued/claimed -> `"done"` if all done else `"partial"`; set finished=true; return `job_status`-like dict (`{"job_id","status","segment": {...}, "coerced": bool, "reason": ...}`).
  - `job_status(index, job_id) -> dict` — `store.scout_get_job` + progress counts `{"queued","claimed","done","partial","failed"}` + per-planned-layer completed coverage ratio over union of segments (computed via store coverage spans cross-run; missing/partial counted not complete) + `coverage_view` overall; returns `{"job": {...}, "segments": [...], "progress": {...}, "coverage": {layer: {"complete_ratio": float}}}`.
  - Mode note: external helpers always call store claim/finish with mode `"external"`; store rejects claiming jobs of other mode by returning None.

- [ ] **Step 1: Write tests** (`test/test_scout.py`)

```python
def test_plan_segments_covers_timeline_and_groups_shots():
    shots = [(0, 3000), (3000, 6000), (6000, 9000), (9000, 12000)]
    segs = svaf_scout.plan_segments(shots, 12000, min_ms=6000, max_ms=12000)
    assert segs == [(0, 6000), (6000, 12000)]
    assert svaf_scout.plan_segments([], 130000) == [(0, 60000), (60000, 120000), (120000, 130000)]
    one = svaf_scout.plan_segments([(0, 130000)], 130000)
    assert one == [(0, 130000)]


@needs_ffmpeg
def test_external_scout_start_claim_finish_done_and_partial(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="driver")
    job = svaf_scout.start_job(r["index"], mode="external", budget={"segment": {"media_items": 8}})
    assert job["layers"] == ["visual"] and job["granularity"]["visual"] == "shots@1"
    c = svaf_scout.claim_segment(r["index"], job["job_id"], worker_id="w1", perceiver="m1")
    assert c and c["run_id"] and c["segment_map"]["content"]
    # finish done without coverage -> coerced partial
    fin = svaf_scout.finish_segment(r["index"], job["job_id"], c["segment"]["segment_id"], status="done")
    assert fin["coerced"] is True and fin["segment"]["status"] == "partial"
    # use a patch with fake frames 3 shots, cover note then finish done
    job2 = svaf_scout.start_job(r["index"], mode="external", segments="all")
    c2 = svaf_scout.claim_segment(r["index"], job2["job_id"], worker_id="w2", perceiver="m1")
    a, b = c2["segment"]["t_start_ms"], c2["segment"]["t_end_ms"]
    store = SVAFStore.open(Path(r["index"]))
    shots = store.meta  # digest shots read via svaf_digest helper or json
    # pick midpoints of the shots intersecting [a, b]
    import json
    dig = json.loads(store.meta["digest_json"])
    mids = [int((s[0] + s[1]) / 2) for s in dig["shots"]["items"] if s[1] > a and s[0] < b]
    store.close()
    frames = svaf_protocol.serve_frames(r["index"], run_id=c2["run_id"], points=mids)["items"]
    svaf_protocol.record_observations(
        r["index"], run_id=c2["run_id"],
        observations=[{"evidence_ids": [i["evidence_id"] for i in frames],
                       "modality": "visual", "kind": "cover", "layer": "visual",
                       "t_start_ms": a, "t_end_ms": b, "text": "seen"}],
    )
    fin2 = svaf_scout.finish_segment(r["index"], job2["job_id"], c2["segment"]["segment_id"], status="done")
    assert fin2["coerced"] is False and fin2["segment"]["status"] == "done"
    assert svaf_scout.finish_segment(r["index"], job["job_id"], "missing:000", status="partial")  # or raises?
    st = svaf_scout.job_status(r["index"], job2["job_id"])
    assert st["progress"]["done"] >= 1
```

(Adjust the unknown-segment expectation: `finish_segment` on unknown segment raises `ProtocolError` — assert with `pytest.raises(ProtocolError)`.)

- [ ] **Step 2 fail; Step 3 implement; Step 4 verify** `test/test_scout.py test/test_protocol_*.py`; **Step 5 commit** `feat(scout): persistent scout jobs, external claim/finish/status and done-coverage checks`.

---

### Task 7: System A surface — MCP tools + CLI protocol commands

**Files:**
- Modify: `python/svaf_mcp_server.py`, `python/svaf_cli.py`
- Test: `test/test_protocol_mcp.py`, `test/test_protocol_cli.py`, update tool counts/names in `test/test_mcp_server.py`, `test/test_mcp_stdio.py`, `test/test_mcp_http.py` (24 -> 35)

**Interfaces:**
- MCP new tools (flat args, returning lists `[TextContent, ImageContent/AudioContent...]` where media):
  - `svaf_open(source: str, output_dir: Optional[str]=None, perceiver: str="unknown", skill_version: Optional[str]=None) -> str` (JSON of `open_source`; `output_dir` default `str(SVAF_DIR)`).
  - `svaf_map(index: str, run_id: int, question: Optional[str]=None, at: Optional[str]=None, focus: Optional[str]=None ("start-end" timestamps), token_budget: int=2000, preset: Literal["brief","rich"]="brief") -> list` — run `map_index`; TextContent JSON `{"content","dossier","coverage","gaps","images":[{"evidence_id","kind","t_start_ms","t_end_ms","samples"}],"preset"}` + ImageContent for each image path.
  - `svaf_frames(index: str, run_id: int, points: Optional[str]=None (comma list), spans: Optional[str]=None (comma list of "a-b"), mode: Literal["frames","sheet"]="frames", count: int=1, long_edge: int=1280) -> list` — TextContent JSON items (`evidence_id`,`kind`,`t_start_ms`,`t_end_ms`,`grain`,`samples`) without local paths + ImageContent per image.
  - `svaf_audio(index: str, run_id: int, spans: Optional[str]=None, at: Optional[str]=None, window_ms: int=5000, max_seconds: float=30.0) -> list` — TextContent JSON items + `AudioContent(type="audio", data=base64, mimeType="audio/wav")` per item (import `AudioContent` from `mcp.types`; verify attribute name; if mcp.types lacks AudioContent, return structured JSON with base64 and path — builder notes). CLI keeps file paths.
  - `svaf_search(index: str, query: str, at: Optional[str]=None, top_k: int=10) -> str` JSON.
  - `svaf_record(index: str, run_id: int, observations: list[dict]) -> str` JSON.
  - `svaf_verify(index: str, run_id: Optional[int]=None) -> str` JSON.
  - `svaf_scout_start(index: str, mode: Literal["external","runner"]="external", preset: Literal["brief","rich"]="brief", layers: Optional[str]=None (comma), segments: Optional[str]=None, budget: Optional[dict]=None) -> str` JSON.
  - `svaf_scout_claim(index: str, job_id: str, worker_id: str, perceiver: str="unknown", lease_ms: int=120000) -> str` JSON (includes `segment_map`; images are JSON path metadata only? For harness use, claim should also return image content: return list [TextContent, ImageContent...] with segment map images — yes make it return list like map, JSON excluding image bytes + ImageContent for segment_map images; on None return TextContent "null" JSON).
  - `svaf_scout_finish(index: str, job_id: str, segment_id: str, status: Literal["done","partial","failed"]="done", summary: Optional[dict]=None) -> str` JSON.
  - `svaf_scout_status(index: str, job_id: str) -> str` JSON.
  - Update `mcp` instructions to mention v4 protocol loop (map → frames/audio → record → verify; scout_start/claim/finish) while keeping v3 note. Tools count 24 -> 35.
- CLI subcommands (argparse under existing `svaf_cli.py`; all emit JSON via `_emit`; catch `ProtocolError`/`BudgetExhausted` -> JSON `{"status":"error","error": str, "code": ...}` exit 2):
  - `protocol open <source> [--output-dir] [--perceiver] [--skill-version]`
  - `protocol map <index> --run-id N [--question] [--at] [--focus A-B] [--token-budget] [--preset brief|rich] [--images-dir]` (writes/returns image paths)
  - `protocol frames <index> --run-id N [--points CSV] [--spans CSV] [--mode frames|sheet] [--count] [--long-edge] [--output-dir]`
  - `protocol audio <index> --run-id N [--spans CSV] [--at] [--window-ms] [--max-seconds] [--output-dir]`
  - `protocol search <index> <query> [--at] [--top-k]`
  - `protocol record <index> --run-id N --observations JSON_FILE_OR_INLINE`
  - `protocol verify <index> [--run-id]`
  - `protocol scout-start <index> [--mode] [--preset] [--layers] [--segments] [--budget JSON]`
  - `protocol scout-claim <index> <job_id> --worker-id [--perceiver] [--lease-ms]`
  - `protocol scout-finish <index> <job_id> <segment_id> [--status done|partial|failed] [--summary JSON]`
  - `protocol scout-status <index> <job_id>`
  - Group via `sub = ... add_parser("protocol")` + nested `protocol_sub = p.add_subparsers(dest="protocol_command", required=True)`; `func=cmd_protocol` dispatcher.
- Tests:
  - `test/test_protocol_mcp.py`: `Client(svaf_mcp_server.mcp)` list_tools contains 35 tools and new names; in-memory call `svaf_open` (fixture, output_dir tmp), `svaf_map` (run_id, check text+images), `svaf_frames` (check ImageContent count), `svaf_record` + `svaf_verify`; `svaf_scout_start` + `svaf_scout_claim` returns text + images. Patch `svaf_mcp_server.SVAF_DIR` where needed.
  - `test/test_protocol_cli.py`: call `svaf_cli.main(["protocol","open",...])` with capsys -> JSON; `protocol map` includes images; `protocol record` with observations file; error path returns exit 2 JSON. Use `--output-dir tmp` in payloads to avoid touching repo output dir.
  - Update `test/test_mcp_server.py::test_lists_flat_tool_schemas` names set (+11), schema property assertions for new tools (e.g., svaf_open `{source, output_dir, perceiver, skill_version}`; svaf_frames `{index, run_id, points, spans, mode, count, long_edge}`; svaf_record `{index, run_id, observations}`; svaf_scout_start `{index, mode, preset, layers, segments, budget}`; svaf_map `{index, run_id, question, at, focus, token_budget, preset}`). `test_mcp_stdio.py:49` & `test_mcp_http.py:62` counts 24 -> 35 (and tool-name sets updated in both; `test_mcp_http.py` asserts full names set — add the 11 new names).

- [ ] Steps: write failing tests (update existing counts/sets + new tests), run fail, implement tool handlers (use `_open_store`? v4 index path direct: validate Path suffix `.svaf` and exists; `svaf_open` creates; follow existing tool annotations read_only flags: open/map/frames/audio/search/verify read-only except open/record/scout claim/finish/start (write); flat args), implement CLI, run tests green (targeted + `test_mcp_stdio.py` is slow; include), commit `feat(mcp,cli): v4 protocol primitives and scout coordination (35 tools)`.

---

### Task 8: System A skill "driver's license" + protocol docs

**Files:**
- Create: `skills/svaf-scout/SKILL.md`, `docs/MODEL-AS-PERCEIVER.md`
- Test: `test/test_skill_v4.py`

**Interfaces:**
- Skill content requirements (test reads file): frontmatter name/description; sections: "Drive loop" (open -> map -> frames/audio -> record -> verify; evidence ids required; cover notes; stop with gaps), "Scout subagent" (start_job external → claim_segment → map segment images → serve frames/audio → record cover/notes → finish done/partial; never claim job of other mode; do not fabricate evidence ids), "Coverage honesty" (exposure partial vs cover complete; declared granularity), "Local fallback" (audio-less model drivers: service may use local ASR co-pilot via v3 commands; if layer can't be perceived, finish partial), "Budget discipline" (map budget, frames caps), "Citation format". Must mention tool names `svaf_open`, `svaf_map`, `svaf_frames`, `svaf_audio`, `svaf_record`, `svaf_verify`, `svaf_scout_start`, `svaf_scout_claim`, `svaf_scout_finish`.
- `docs/MODEL-AS-PERCEIVER.md`: protocol overview (System A model-as-perceiver; two parallel systems with link to runner docs), load packet default (a) dossier + overview sheet + waveform; evidence/exposure + coverage semantics; tool reference table (11 tools args/returns); CLI `protocol` examples; scout both modes summary; compatibility with v3 legacy; note accuracy eval pending independent set.
- Test: `test_skill_v4.py` asserts both files exist and contain required tool names/sections keywords (`"svaf_open"`, `"svaf_scout_claim"`, `"cover"`, `"not_run"`? etc.).

- [ ] Steps: write failing test, create docs, run, commit `docs(v4): model-as-perceiver driver skill and protocol guide`.

---

### Task 9: System B — model provider client (`svaf_model.py`)

**Files:**
- Create: `python/svaf_model.py`
- Test: `test/test_model_client.py`

**Interfaces:**
- Consumes: `httpx`, `ssl`/`json`, env.
- Produces:
  - `class ModelError(RuntimeError)`
  - `provider_config() -> dict | None` — reads env `SVAF_MODEL_BASE_URL`, `SVAF_MODEL_API_KEY`, `SVAF_MODEL`; optional `SVAF_MODEL_SCOUT`, `SVAF_MODEL_ANSWER`, `SVAF_MODEL_SCOUT_AUDIO` (truthy `1/true/yes`), `SVAF_MODEL_PRICE_IN`/`SVAF_MODEL_PRICE_OUT` (USD per 1M tokens, optional floats). Returns `{"base_url" (rstrip "/"), "api_key", "model", "scout_model", "answer_model", "supports_audio": bool, "price_in": float|None, "price_out": float|None}`; `None` when any of base_url/api_key/model missing/empty. Also `configured() -> bool`.
  - `class ModelClient`:
    - `__init__(self, config: dict, *, client: httpx.Client | None = None, timeout: float = 120.0)`
    - `chat(self, messages: list[dict], *, model: str | None = None, max_tokens: int | None = None) -> dict` — POST `{base_url}/chat/completions` with headers `Authorization: Bearer {api_key}`, JSON `{"model": model or config["model"], "messages": messages}` (+ `max_tokens` if given); messages content parts may include `{"type":"text","text":...}`, `{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,..."}}`; returns `{"content": str, "model": str, "usage": {"prompt_tokens": int, "completion_tokens": int, "total_tokens": int}}` (missing usage -> zeros; content may be list of parts -> concatenate `text` fields); non-200/timeout/transport/JSON error -> raise `ModelError(f"model call failed: ...")`.
    - `estimate_cost(self, usage: dict) -> float | None` (None when price env absent).
  - `image_part(data: bytes, mime: str = "image/jpeg") -> dict` and `audio_part(data: bytes, fmt: str = "wav") -> dict` helpers (`{"type":"input_audio","input_audio":{"data": b64, "format": fmt}}`).
  - `parse_json_content(content: str) -> dict` — strips code fences, finds first JSON object; raises `ModelError` if invalid.

- [ ] **Step 1: failing tests** (`test/test_model_client.py`)

```python
def test_provider_config_requires_all_env(monkeypatch):
    for k in ("SVAF_MODEL_BASE_URL", "SVAF_MODEL_API_KEY", "SVAF_MODEL"):
        monkeypatch.delenv(k, raising=False)
    assert svaf_model.provider_config() is None and not svaf_model.configured()
    monkeypatch.setenv("SVAF_MODEL_BASE_URL", "http://x/v1")
    monkeypatch.setenv("SVAF_MODEL_API_KEY", "k")
    monkeypatch.setenv("SVAF_MODEL", "m")
    cfg = svaf_model.provider_config()
    assert cfg["base_url"] == "http://x/v1" and cfg["model"] == "m"
    assert cfg["supports_audio"] is False


def test_model_client_posts_openai_payload_and_parses_usage():
    import httpx
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={
            "model": "m", "choices": [{"message": {"content": "{\"ok\": true}"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        })
    cfg = {"base_url": "http://x/v1", "api_key": "sek", "model": "m",
           "scout_model": "m", "answer_model": "m", "supports_audio": False,
           "price_in": None, "price_out": None}
    client = svaf_model.ModelClient(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = client.chat([
        {"role": "system", "content": "s"},
        {"role": "user", "content": [
            {"type": "text", "text": "look"},
            svaf_model.image_part(b"jpegbytes"),
        ]},
    ])
    assert out["content"] == '{"ok": true}' and out["usage"]["total_tokens"] == 15
    req = calls[0]
    assert str(req.url) == "http://x/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sek"
    body = json.loads(req.content)
    assert body["model"] == "m" and body["messages"][1]["content"][1]["type"] == "image_url"
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_model_client_errors_and_json_parsing():
    import httpx
    cfg = {"base_url": "http://x/v1", "api_key": "k", "model": "m",
           "scout_model": "m", "answer_model": "m", "supports_audio": False,
           "price_in": None, "price_out": None}
    bad = svaf_model.ModelClient(cfg, client=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(500, text="boom"))))
    with pytest.raises(svaf_model.ModelError):
        bad.chat([{"role": "user", "content": "hi"}])
    assert svaf_model.parse_json_content('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(svaf_model.ModelError):
        svaf_model.parse_json_content("not json")
```

- [ ] Steps: test fail, implement, verify + full targeted, commit `feat(runner): OpenAI-compatible model client with role config and cost estimate`.

---

### Task 10: System B — runner core (`svaf_runner.py` part 1: read/scout/answer loops)

**Files:**
- Create: `python/svaf_runner.py`
- Test: `test/test_runner.py`

**Interfaces:**
- Consumes: `svaf_model` (Task 9), `svaf_protocol` (open/map/frames/audio/search/record/verify/coverage_view), `svaf_scout`/store jobs (Task 1/6), `svaf_digest` (shots), env.
- Produces:
  - `class RunnerError(RuntimeError)`; `class RunnerConfigError(RunnerError)` (missing provider config).
  - `DEFAULT_READ_BUDGET` = `{"job": svaf_scout.DEFAULT_JOB_BUDGET, "segment": svaf_scout.DEFAULT_SEGMENT_BUDGET}` overlay helper `_merge_budget(budget)`.
  - `scout_segment_loop(index, *, job_id, segment_id, run_id, model_config, client: ModelClient, budget: dict, max_rounds: int | None = None, warnings: list | None = None) -> dict`:
    - Builds initial user message: system prompt (versioned constant `SCOUT_PROMPT = "svaf-scout-v1:..."` describing actions JSON `{"action":"frames","mode":"sheet|frames","points":[ms|"mm:ss"]?,"spans":[[a,b]]?,"count":n} | {"action":"audio","spans":[[a,b]]} | {"action":"search","query":...} | {"action":"record","observations":[...]} | {"action":"finish","status":"done|partial","summary":...}`; rules: use evidence ids from responses only; record cover notes for planned layers; finish partial if unsure; reply ONLY JSON) + user text: segment `[t_start_ms,t_end_ms]`, planned layers/granularity, job budget summary, segment map content (built via `map_index(index, run_id=run_id, focus=(a,b), token_budget=1500)` + images attached as image parts? map serves images to run → attach as image parts in first message content; capture returned image paths/content to include; record map images count as media usage already charged by map).
    - Loop up to `min(max_rounds or segment budget rounds, remaining)` rounds: before each model call `store.scout_try_add_usage(job_id, {"rounds": 1}, segment_id=seg_id)`; if False -> finish(partial, reason "budget_exhausted") stop. Call `client.chat(messages, model=model_config["scout_model"])`; parse JSON via `parse_json_content` (on error: send correction message and continue once? Pin: append assistant content + user error "invalid JSON; reply ONLY a JSON action"; counts a round; after 2 invalid in a row → finish partial "invalid_model_output"). Add token/cost usage: `tokens=usage.total_tokens`; if not `store.scout_try_add_usage(job_id, {"tokens": n, "cost_usd": cost or 0.0}, segment_id=seg_id)`? If adding exceeds → finish partial "budget_exhausted" stop (usage not committed? Hmm try_add False means not added; we still need record? Record actual usage? For cap honesty, if exceeds, we stop; but usage exceeded budget not stored. Could allow adding and set job partial; builder detail. Pin behavior: stop with partial; store whatever fits; don't make further calls). Simpler test: rounds cap triggers partial.
    - Execute action:
      - `frames`: call `svaf_protocol.serve_frames(index, run_id=run_id, points=..., spans=..., mode=..., count=..., long_edge=...)`; on `BudgetExhausted`/`ProtocolError` return tool error text; success: append user message with JSON `{"items":[{evidence_id,kind,t_start_ms,t_end_ms,grain,samples}]}` + image parts for each item path; also record tool result text (includes evidence ids).
      - `audio`: if not `model_config.get("supports_audio")` → append user message `{"error":"audio_not_supported: model config lacks audio input; finish partial with gap"}` (do not serve/recharge); else `serve_audio` → JSON items + `audio_part(wav bytes)` parts.
      - `search`: `search_index(index, query)` → JSON text.
      - `record`: `record_observations(index, run_id=run_id, observations=obs)` → JSON result or error text (ProtocolError caught, not crash).
      - `finish`: call `svaf_scout.finish_segment(index, job_id, segment_id, status=..., summary=...)`? Runner should call store finish directly (job is mode runner; `svaf_scout.finish_segment` uses store finish + coverage validation — fine, it's shared logic; it doesn't check mode on finish). Return finish result; break.
      - Unknown action → user message error.
    - If loop exhausts without finish → `finish_segment(partial, reason "max_rounds")`.
    - Return `{"segment_id","status","rounds","usage": segment usage, "coerced": bool}`.
  - `run_scout_job(index, job_id, *, model_config: dict | None = None, client: ModelClient | None = None, workers: int = 1, lease_ms: int = 120_000, clock? ) -> dict`:
    - `model_config = model_config or provider_config()`; if none raise `RunnerConfigError("SVAF_MODEL_BASE_URL/API_KEY/MODEL not configured")`; create `ModelClient(model_config)` if client None.
    - acquire owner lease `owner_id = f"runner-{uuid4().hex[:8]}"` via `store.scout_acquire_owner(job_id, owner_id, ttl_ms=60_000)`; if False raise `RunnerError("job is owned by another runner or missing")`? missing job -> StoreError; owned -> RunnerError.
    - Worker pool: use `ThreadPoolExecutor(max_workers=max(1, workers))`: loop: claim via store `scout_claim_segment(job_id, worker_id=f"{owner_id}:{i}", mode="runner", lease_ms=lease_ms, perceiver=model_config["scout_model"])`; submit `_run_claimed_segment` wrapper; renew owner before claims/finishes (if renew False → stop claiming); keep claiming until None; wait futures; determine final status from store (job segments all done/partial/failed); set job finished via `scout_update_job` (status done if all done else partial; finished True) and release owner in finally. Return `{"job_id","status","progress": ..., "usage": ...}`.
    - Note: external jobs: claim returns None for mode runner (store). So run_scout_job on external job finishes with progress zeros and job unchanged? Pin: if job.mode != "runner" raise `RunnerError("not a runner job")` before owner acquire.
  - `read_video(source, *, question: str | None = None, output_dir: str | Path | None = None, preset: str = "brief", scout: bool = True, budget: dict | None = None, model_config: dict | None = None, client: ModelClient | None = None, workers: int = 1) -> dict`:
    - `model_config = model_config or provider_config()`; if none raise `RunnerConfigError`.
    - `opened = svaf_protocol.open_source(source, output_dir=output_dir, perceiver=model_config["answer_model"], skill_version="svaf-runner-1")` (index + answer run).
    - if scout: `job = svaf_scout.start_job(index, mode="runner", preset=preset, budget=merged)`; `scout_res = run_scout_job(index, job_id, model_config=model_config, client=client, workers=workers)`.
    - Build map for answer run: `m = svaf_protocol.map_index(index, run_id=answer_run, question=question, token_budget=3000, preset="brief")` (images served/charged to answer run? answer run isn't scout; map images registered served evidence in answer run — good).
    - Answer model call: system `ANSWER_PROMPT = "svaf-answer-v1: ... Reply ONLY JSON {"answer": str, "claims":[{"text": str, "t_start_ms": int, "t_end_ms": int, "observation_ids":[int]| "evidence_ids":[str]}], "not_covered": [str]}"` + user message: question + map content + images? Include map images as image_url parts in user message (overview sheet + waveform) so answerer can see digest; content list text + images. Use `client.chat(messages, model=config["answer_model"])`; parse via `parse_json_content`; malformed → retry once with correction prompt else fallback `{"answer": "", "claims": [], "error": ...}` status partial.
    - Validate/persist claims: for each claim in parsed claims: require non-empty text + t_start/t_end within `[0,duration]`; resolve cited observations: if claim has observation_ids ensure they exist (store.observations? add store method? Use store._conn query or store.observations paginated; simpler add store `observation_by_id(id)`? Task 10 may add helper to store? Can't modify store in this task? Allowed files only svaf_runner.py & test; use store.observations(limit=1000) pagination filter id or direct store._conn query within lock. Plan builder can use store `observations`/SQLite; keep interface not requiring store change: helper `_find_observation(store, obs_id)` reads via store._conn with lock.) If evidence_ids present ensure exist in served_evidence across job runs? For runner internal persistence allow any served_evidence id for that media. Persist each valid claim via `store.add_observation(None, media_id=..., run_id=answer_run, raw_t_start_ms=..., raw_t_end_ms=..., modality="claim", kind="answer_claim", payload={"text", "observation_ids", "evidence_ids"}, confidence=0.6, confidence_kind="model_score", extractor="perceiver", extractor_version="1", model=answer_model, time_precision="point"/"range", evidence_ids=[ev ids])` — for cross-run evidence ids, store.add_observation's `evidence_ids` check requires served_evidence id exists (Task 1 check was "unknown id not in served_evidence"; not same-run) — so passing scout evidence ids works since store check is existence in served_evidence! Same-run restriction is enforced in `record_observations`, not store. Good. Link evidence ids: collect cited observations' evidence or explicit evidence_ids; if none → drop claim/unverified. Return persisted claim ids.
    - Usage/cost aggregate: job stats usage + answer call usage (tokens from client usage; cost estimate).
    - Result: `{"status": "answered"|"partial"|"error", "answer": str, "claims": [{"observation_id","text","t_start_ms","t_end_ms","evidence_ids"}], "citations": [{"evidence_id","t_start_ms","t_end_ms","kind"}], "coverage": coverage_view(store), "gaps": ..., "index": str, "answer_run_id": int, "job_id": str|None, "models": {"scout":..., "answer":...}, "usage": {"scout": {...}, "answer": {"tokens": int, "cost_usd": float|None}}, "warnings": [...]}`.
  - Tests `test/test_runner.py`: scripted `ScriptedClient` (a fake ModelClient with `.chat(messages, model=...)` that inspects last user content for evidence ids/observation ids to construct valid JSON responses) — no HTTP needed for loop tests; HTTP client separately tested Task 9.
    - `test_read_video_end_to_end_with_scripted_model`: generate synthetic 9s; script state machine: first scout call → action frames (spans [[a,b]], mode sheet? For simple 3 shots fixture segment may be one segment [0,9000] with shots 0-3000,3000-6000,6000-9000; need cover with shots@1: action frames points? script can't know shot midpoints unless parse segment map text (contains shots list? map content shots count only maybe). Simpler script action: frames with spans [[a,b]], mode "frames"? Need one per shot: use action `{"action":"frames","spans":[[a,b]],"mode":"frames","count":3}` — our serve_frames spans with mode frames supports count evenly spaced per span → 3 frames maybe not exactly each shot (evenly spaced 1500,4500,7500 → exactly shot mids for 9s! but generic fixtures? For test 9s synthetic good). Then second call reads evidence ids from tool result JSON → record 3 descriptions + cover note visual [a,b] citing 3 ids; third call → finish done; fourth call is answer call: script sees question marker, extracts observation ids from map content (ensure map content lists known observations with ids! `build_dossier` known section should include observation ids lines like `obs#<id> [mm:ss] text` — update Task 3/10 requirement: dossier `known:` observations include up to 8 recent recorded observations with `obs#id` so answerer can cite observation_ids; add to Task 3 dossier builder requirement). Script returns answer JSON citing obs ids. Assert result["status"]=="answered", claims non-empty and evidence_ids present, coverage visual ratio 1.0, `result["index"]` exists, usage rounds >0.
    - `test_runner_refuses_without_config`: clear env -> `read_video(...)` raises RunnerConfigError; assert no "http" call (client never constructed).
    - `test_scout_budget_exhaustion_leaves_partial`: budget segment rounds 1, job rounds 1; script always returns frames action (never finish) -> segment partial with reason; job status partial; no fake complete; gaps nonempty.
    - `test_scout_audio_layer_without_audio_support_is_not_done`: source with audio (synthetic) + layers explicit `["audio"]`? read_video start_job default layers includes audio when audio present; script (no audio support) tries finish done without audio cover → coerced partial; assert coverage audio not complete.
    - `test_runner_job_mode_external_rejected`: start external job; `run_scout_job` raises RunnerError.
    - `test_runner_malformed_model_output`: script returns "not json" twice → segment partial/error, no crash; read result status partial/error with warning.

- [ ] Steps: test fail → implement → verify `test_runner.py` + `test_protocol_*` → commit `feat(runner): read/scout/answer loops with budgets, owner lease and mockable model client`.

---

### Task 11: System B surface — HTTP `/v1` routes + CLI (`run`, `scout`, `job`)

**Files:**
- Modify: `python/svaf_runner.py`, `python/svaf_mcp_server.py`, `python/svaf_cli.py`
- Test: `test/test_runner_http.py`, `test/test_runner_cli.py`

**Interfaces:**
- `svaf_runner.build_v1_routes() -> list[Route]` (Starlette `Route` objects):
  - `POST /v1/read` — JSON body `{source, question?, output_dir?, preset?, scout?=true, budget?}`; validates `source` present (400 JSON error otherwise); `await asyncio.to_thread(read_video, ...)`; returns JSON result (200) or `{"status":"error","error":...}` (400/500). Model config comes from env; `RunnerConfigError` -> 400? Pin: 400 with error "model provider not configured: set SVAF_MODEL_BASE_URL/SVAF_MODEL_API_KEY/SVAF_MODEL" (so callers see clear message). `ModelError` -> 502; `ProtocolError` -> 400.
  - `POST /v1/scout` — body `{source? | index?, index?, preset?, budget?, layers?}`: if `index`/source resolves; open if source; `svaf_scout.start_job(mode="runner",...)`; start background thread running `run_scout_job` (module-level `_RUNNER_THREADS: dict[str, threading.Thread]` + `_LAST_ERRORS`); respond 202 `{"job_id","index","status":"running"}` immediately. If provider not configured → 400 before creating job? check `configured()` -> 400.
  - `GET /v1/jobs/{job_id}` — query `index` required unless job in in-memory `_RUNNER_JOBS` registry; if index given open store; return `job_status` + `"runner"` info (thread alive/error) (404 if unknown job/index). Read-only.
- `svaf_mcp_server.main()`: before `app.add_middleware(_BearerAuthMiddleware, ...)` and before `uvicorn.run`, add `from svaf_runner import build_v1_routes; app.router.routes.extend(build_v1_routes())`? Starlette Router has `.routes` list; safer: `for route in build_v1_routes(): app.router.routes.append(route)` — note route order `/v1/*` distinct from `/mcp`; existing auth middleware applies to all paths (checks bearer for every HTTP path; OAuth well-known exception). Verify `/mcp` still works.
- CLI additions in `svaf_cli.py`:
  - `run <source> [--question Q] [--output-dir D] [--preset brief|rich] [--no-scout] [--budget JSON] [--workers N]` → calls `svaf_runner.read_video`; prints JSON; `RunnerConfigError` → JSON error exit 2.
  - `scout <source-or-index> [--output-dir D] [--preset] [--budget JSON] [--workers N]` → open if source/new index? If argument is `.svaf` use index; else open_source; start_job mode runner; `run_scout_job`; print JSON `{"job_id","index","status","progress","usage"}`.
  - `job <job_id> --index <path>` → `svaf_scout.job_status` JSON.
- Tests:
  - `test/test_runner_http.py`: build Starlette app with `routes=build_v1_routes()`; `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")` or sync `TestClient` from starlette.testclient (starlette installed via mcp? check; use starlette.testclient.TestClient). Monkeypatch `svaf_runner.read_video` to fake result (assert body passed), POST /v1/read returns 200; missing source → 400; missing config via monkeypatch provider_config None for a direct call? For route use monkeypatch `svaf_runner.provider_config` -> None and unpatched read_video? read_video raises RunnerConfigError -> 400. Auth: wrap app with `svaf_mcp_server._BearerAuthMiddleware(app, token="secret")`; request without Authorization -> 401; with `Bearer secret` -> 200/400. Job status route: create job/store via scout start (fixture) → GET /v1/jobs/{id}?index=<path> returns JSON; unknown → 404.
  - `test/test_runner_cli.py`: monkeypatch `svaf_runner.read_video` -> fake; `svaf_cli.main(["run", sample_video, "--question", "q", "--output-dir", str(tmp_path)])` capsys JSON; config error path (clear env) -> exit 2 JSON error; `job` command with nonexistent job/index -> error/404-like JSON exit 2.
  - MCP HTTP smoke: ensure existing `test_mcp_http.py` still passes; add check in `test_runner_http.py` that `svaf_mcp_server.main` wiring exposes routes? Optional light test: import `svaf_runner.build_v1_routes` non-empty; skip full subprocess (existing HTTP test covers /mcp).

- [ ] Steps: tests fail → implement → run `test_runner_http.py test_runner_cli.py test_mcp_http.py test_mcp_stdio.py` → commit `feat(runner): /v1 HTTP routes behind existing auth and run/scout/job CLI`.

---

### Task 12: Evaluation harness + System B docs

**Files:**
- Create: `python/svaf_eval_v4.py`, `test/test_eval_v4.py`, `test/fixtures/v4_eval_qa.json`, `docs/SVAF-RUNNER.md`, `docs/EVAL-v4.md`

**Interfaces:**
- `svaf_eval_v4.score_answer(result: dict, item: dict) -> dict` — item `{"question","expected_terms": [str,...], "t_start_ms"?: int, "t_end_ms"?: int, "genre"?: str}`; result from `read_video` (or A transcript normalized shape `{"answer","claims","coverage","gaps"}`): `answer_hit = term present (casefold) in answer or claim texts`; citation validity: claims with valid evidence ids in `citations`; honesty: `claims_outside_coverage` count of claims whose `[t_start_ms,t_end_ms]` lie in `gaps`; returns `{"answer_hit": bool, "citation_valid": bool, "claims_outside_coverage": int, "matched_terms": [...], "score": 1.0 if answer_hit and citation_valid and claims_outside_coverage == 0 else 0.0}`.
- `run_eval(video: str | Path, qa: list[dict], *, output_dir=None, model_config=None, client=None, preset="brief", budget=None) -> dict` — for each QA item call `svaf_runner.read_video(video, question=item["question"], output_dir=..., preset=preset, model_config=model_config, client=client)` (reuse same index across items); score; return `{"system":"B", "items":[{question, answer, score dict}], "accuracy": hits/n, "citation_rate": ..., "honesty_violations": total, "model": ...}`.
- CLI `main()`: `python python/svaf_eval_v4.py --video <path> --qa <json> [--output-dir] [--preset]` (uses env provider config; prints JSON) — no network when mocked in tests; offline tests monkeypatch `svaf_runner.read_video` or pass fake client.
- Fixture `test/fixtures/v4_eval_qa.json`: `{"independent": false, "note": "seed fixture; requires human-authored independent Q/A before claiming accuracy targets", "items": [ ... 5 items for synthetic/sample video ... ]}` (e.g., questions about shots/pacing/audio presence; no unverifiable claims).
- `docs/SVAF-RUNNER.md`: System B overview (call SVAF), HTTP `/v1/read`, `/v1/scout`, `/v1/jobs/{id}?index=...`, CLI `run/scout/job`, env vars (`SVAF_MODEL_*`, role overrides, prices, audio support), budget schema, job owner/lease/resume, security/auth reuse, provider seam notes, examples with curl/CLI, limitation: provider must be OpenAI-compatible chat completions with image_url content; audio only if `SVAF_MODEL_SCOUT_AUDIO=1`; no general agent tools.
- `docs/EVAL-v4.md`: independent Q/A protocol (authoring without seeing outputs, expected answer terms + timestamp spans, genres), metrics definitions (accuracy, citation validity, coverage honesty, tokens/cost/latency), systems A & B tiers, commands, warning that committed fixture is non-independent, target ≥80% with 100% citations / 0 unexposed claims only after independent set.
- Tests `test/test_eval_v4.py`: score_answer pure cases (hit vs miss, term casefold, honesty violation: claim inside gap -> invalid); run_eval with monkeypatched `svaf_runner.read_video` returning fake results for 2 items -> accuracy computed; fixture file loads and has `independent: false` and items list.

- [ ] Steps: tests fail → implement → verify → commit `feat(eval): v4 scorer/runner eval harness and System B docs`.

---

### Task 13: Integration docs sync (README, MCP docs, architecture, changelog)

**Files:**
- Modify: `README.md`, `docs/MCP.md`, `docs/ARCHITECTURE.md`, `CHANGELOG.md`
- Test: `test/test_docs_v4.py` (small presence checks)

**Interfaces:**
- README: add v4 section "Model-as-perceiver (two parallel systems)": System A protocol (11 MCP tools list, `svaf protocol ...` CLI examples, `skills/svaf-scout/SKILL.md`, load packet default = dossier + overview sheet + waveform), System B runner (`POST /v1/read`, `/v1/scout`, `GET /v1/jobs/{id}`, `svaf run/scout/job`, env `SVAF_MODEL_*`), link `docs/MODEL-AS-PERCEIVER.md`, `docs/SVAF-RUNNER.md`, `docs/EVAL-v4.md`; update MCP tool count 35 (24 v3 + 11 v4) in MCP section; keep v3 legacy section.
- docs/MCP.md: add v4 canonical table (11 tools + args/read-only flags) above v3 canonical, note v3 24 tools legacy/co-pilot; mention HTTP `/v1` endpoints from runner.
- docs/ARCHITECTURE.md: module rows for `svaf_digest.py`, `svaf_protocol.py`, `svaf_scout.py`, `svaf_model.py`, `svaf_runner.py`, `svaf_eval_v4.py`; tool count note.
- CHANGELOG: `## 4.0.0 — 2026-12-19` (or Unreleased) section Added/Changed/Notes (System A + System B, schema v3 migration, evidence/coverage rules, tests count).
- `test/test_docs_v4.py`: asserts README contains `model-as-perceiver`, `svaf_open`, `svaf_perceive`? no — `svaf_scout_start`, `/v1/read`, `SVAF_MODEL_BASE_URL`; MCP.md contains `svaf_open`/`svaf_scout_claim`; CHANGELOG contains `4.0.0` or `Model-as-perceiver`.

- [ ] Steps: failing test → edits → run targeted docs test → commit `docs(v4): model-as-perceiver + runner integration docs and changelog`.

---

## Final verification (after all tasks)

- [ ] Run full suite with ffmpeg on PATH: `python -m pytest -q` → all tests pass (existing 250 + new v4 tests; only dependency-skip markers allowed when optional deps absent).
- [ ] `python -m compileall -q python` → exit 0.
- [ ] `git log --oneline -20` shows the task commits; `git status --short` clean.
- [ ] Smoke: `python python/svaf_cli.py protocol open <fixture> --output-dir <tmp>` → JSON index + run_id; `python python/svaf_cli.py protocol map <index> --run-id 1 --preset brief` → dossier + sheet/waveform files; runner with no env → `svaf run <fixture> --question x` → JSON error exit 2 (not a crash, no network).
