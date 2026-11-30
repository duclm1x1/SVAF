# SVAF v2 — Full-Context Video Knowledge Index
## Complete Build Blueprint (Superpowers × Karpathy)

**Version:** 1.0  
**Date:** 2026-12-01  
**Status:** proposed; Wave 1 not started  
**Live repo:** `D:\AI\SVAF - AI Video reading\SVAF`  
**Baseline:** SVAF v1.0.1, 38 tests passing, MCP 2.x, local OCR/ASR, optional vision  
**Consolidates:** all v2 design, architecture, roadmap, and execution planning into this one document

---

## 0. How to use this document

This is the single source of truth for building SVAF v2. It contains:

1. the operating rules (Superpowers + Karpathy),
2. the product definition of “literal everything”,
3. the architecture and data model,
4. the full build roadmap,
5. an executable Wave 1 plan with TDD tasks,
6. the quality gates, evaluation criteria, and release protocol.

**Agent instruction:** read the whole document once. Then execute **Wave 1 only**, task by task, in order. Do not start Wave 2 until Wave 1 is green, reviewed, and committed. Every task ends with a failing test, a passing test, the exact verify command, and a commit. Record deviations in the ledger.

---

## 1. Executive summary

SVAF v1 converts a video into a compact `.svaf.json` containing speech, scene boundaries, on-screen text, and optional frame descriptions. It is useful, but it is still a **sampled, lossy summary**.

SVAF v2 must become a **full-context video knowledge index**:

- every interval of the video is accounted for by a declared extraction layer;
- every observation is evidence-linked and confidence-scored;
- every event, entity, relation and claim is queryable;
- anything not precomputed can be extracted from the source on demand;
- the index stays portable and compact enough to query locally.

The central engineering ruling:

> **Store facts, pointers, and gaps — not pixels.**  
> The source video remains the ground truth. The index is a compact, evidence-linked map of it.

This is how “literal everything” stays honest and affordable. A lossless copy of the video would simply be the video; a useful index must know what it knows, what it does not know, and how to fetch the missing detail.

---

## 2. Operating principles

### 2.1 Karpathy laws applied to this build

| Law | Concrete rule for SVAF v2 |
|---|---|
| **Think before coding** | Phase 0 freezes the ontology, schema, and interfaces. Assumptions go in this document and the ledger. Never silently choose between two interpretations. |
| **Simplicity first** | Core storage uses stdlib `sqlite3`. No mandatory vector DB, no mandatory GPU, no new required service. Heavy extractors are optional extras. |
| **Surgical changes** | v1 CLI/MCP behavior and `.svaf.json` remain untouched. New v2 code lives in new modules; schema is additive. |
| **Goal-driven execution** | Every task has a verify command. A task is done only when that command passes and is pasted into the ledger. |

### 2.2 Superpowers workflow applied to this build

```
brainstorm/spec → plan → TDD → wave verification → fresh review → fix pass → finish
```

Rules:

- **Spec first.** This document is the spec and plan.
- **TDD iron law.** No production code without a failing test that was watched failing for the expected reason.
- **One task, one commit.** The commit message names the behavior, not the file.
- **Verification before completion.** No “should”, “probably”, or “looks good”. Paste the command and output.
- **Systematic debugging.** Any unexpected failure: reproduce it with a test first; never patch the symptom.
- **Fresh review at each wave end.** The reviewer gets the diff, this blueprint, and the Review Focus. Critical/Important findings get one fix pass; Minor findings are ledgered, not fixed in the same pass.
- **Ledger every ruling.** Path: `.superpowers/sdd/svaf-v2/progress.md`. Format: commit range + test command + result; every deviation gets `Ruling: <what> — <why> — <cost if wrong>`.
- **Stop only for:** destructive/irreversible action, security-sensitive action, a side effect outside this project (push/merge/publish), or every path forward is a guess.
- **No interview loop.** Make a ruling, record it, continue.

### 2.3 Definition of done for any wave

- [ ] Every task has a failing test that was watched failing.
- [ ] Every task verify command passes.
- [ ] Full suite passes on the final tree.
- [ ] Ledger has one line per task and every ruling.
- [ ] Fresh reviewer’s Critical/Important findings are closed.
- [ ] Docs and changelog match behavior.
- [ ] No debug files, secrets, or commented-out code.
- [ ] `git status` clean; commits present.

---

## 3. Product definition

### 3.1 What SVAF v2 is

A local-first, provider-agnostic **video knowledge index** that:

- ingests a URL or local file,
- builds a time-aligned multimodal index,
- exposes it through CLI, Python API, MCP tools and MCP resources,
- supports search, seek, summarization, entity/relation queries, evidence verification, and on-demand zoom.

### 3.2 The “literal everything” contract

“Everything” is defined operationally:

1. **Temporal completeness** — the timeline is partitioned into intervals; the coverage ledger reports which layers cover each interval.
2. **Modal completeness** — speech, speakers, on-screen text, visual objects/actions, audio events/music, scene structure, and metadata each have a declared layer.
3. **Semantic completeness** — events, entities, relations and claims are stored in a graph, not only as prose.
4. **Evidential completeness** — every fact points to time, modality, extractor, confidence, and where relevant frame/bbox/track.
5. **Retrieval completeness** — `zoom` can extract any frame, clip, or audio segment from the source and add the result to the index.
6. **Honest gaps** — unprocessed or unmodeled detail is explicitly `missing`/`partial`, never invented.

### 3.3 Success criteria (v2.0)

Checkable, not aspirational:

- A 45-minute video ingests into a `.svaf` index plus `.svaf.json` projection.
- Coverage report shows per-layer completeness and explicit gaps.
- A natural-language query returns an answer with timestamps and evidence IDs.
- Every non-trivial claim in an answer has at least one citation.
- `svaf_zoom` can retrieve a frame at any timestamp and cache its analysis.
- The v1 `.svaf.json` can be imported and exported without losing event boundaries, transcript, on-screen text, or visual tags.
- Core install remains stdlib-only; optional extractors fail gracefully when missing.
- Full suite green on Windows and Linux.

### 3.4 Non-goals / anti-goals

- No lossless video copy, no re-encoding, no editing.
- No claim that every pixel/object/emotion is precomputed.
- No mandatory cloud/LLM/GPU dependency for core storage or v1 features.
- No breaking change to v1 CLI/MCP consumers.
- No hosted multi-tenant service, auth, or billing.
- No “frame-by-frame VLM captioning” as the default; it is expensive, redundant and structurally weak.

---

## 4. Architecture

### 4.1 Diagram

```
Source media (immutable; sha256; original stays on disk)
        │
        ▼
┌────────────────────────────────────────────────────────────┐
│ Coverage ledger: interval × layer × status × confidence    │
└────────────────────────────────────────────────────────────┘
        │  adaptive scheduler: cheap layers first
        ├─ speech: word-level ASR + speaker diarization
        ├─ text: OCR tracks (text + bbox + start/end)
        ├─ visual: shots, keyframes, objects/tracks, faces, actions
        ├─ audio: speech/music/noise/SFX events, audio embeddings
        └─ metadata: streams, chapters, subtitles, EXIF
        │
        ▼
Event fusion: time-aligned multimodal events
        │
        ▼
Entity / relation / claim graph, every edge evidence-linked
        │
        ▼
Hybrid index: SQLite FTS5 + time indexes + optional sqlite-vec
        │
        ├─ compact `.svaf.json` projection (v1-compatible)
        ├─ `.svaf` SQLite database (full index)
        └─ MCP tools/resources + on-demand `zoom`
```

### 4.2 Layer responsibilities

| Layer | Default (offline) | Optional heavy | Output |
|---|---|---|---|
| Speech | faster-whisper word timestamps, VAD | WhisperX + pyannote diarization | words + speakers |
| Text | RapidOCR 3 per sampled frame, track merge | region OCR, subtitle parser | text tracks |
| Visual | ffmpeg shot scan + keyframes | detector + SAM 2 tracking, face, action model | objects/tracks/actions |
| Audio | VAD, PANNs/CLAP tags | music/SFX event model | audio events |
| Metadata | ffprobe streams/chapters | EXIF, container tags | media metadata |
| Vision | none by default | VLM per keyframe/region | descriptions/tags |
| Graph | extractive entities/relations | LLM-assisted graph builder | entities/relations/claims |
| Summary | extractive | LLM hierarchical summaries | summaries |

### 4.3 Adaptive perception

A cheap baseline pass runs first:

1. probe streams,
2. shot/keyframe scan,
3. VAD + ASR,
4. OCR at shot midpoints,
5. metadata.

Then score each interval:

```
score = w_speech * speech_density
      + w_text   * text_density
      + w_motion * motion
      + w_scene  * scene_entropy
      + w_query  * query_demand
```

Expensive work (vision, object tracking, action models, graph extraction) goes to the highest-scoring intervals under a budget. Profiles:

- `fast` — speech + OCR + shots only,
- `balanced` — plus keyframe vision/tracks on high-signal intervals,
- `max` — dense sampling, diarization, audio events, object/action tracks, graph.

This is the difference between “literal everything” and “burn the GPU on every frame.”

### 4.4 Why this architecture

- **VideoRAG** demonstrates graph-based textual grounding plus multimodal encoding for extreme long video.
- **VideoTree** demonstrates query-adaptive hierarchical representation beats uniform sampling.
- **VideoAgent** demonstrates a few targeted frames selected by an agent can outperform brute-force frame feeding.
- v2 combines them: persistent evidence graph + coverage-aware selector + on-demand zoom.

---

## 5. Data model

### 5.1 Storage decision

One portable **SQLite database per video**: `episode.svaf`.

Why:

- single file, no server, portable;
- FTS5 for lexical search; normal indexes for time;
- optional `sqlite-vec` for vector search;
- transactions/WAL; blobs for thumbnails;
- core uses Python stdlib `sqlite3`.

Plus a small `episode.svaf.json` projection for v1 compatibility and human inspection.

### 5.2 Schema (core)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE media (
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL,
  sha256 TEXT,
  duration_ms INTEGER NOT NULL,
  fps REAL,
  width INTEGER,
  height INTEGER,
  streams_json TEXT
);

CREATE TABLE intervals (
  id INTEGER PRIMARY KEY,
  parent_id INTEGER REFERENCES intervals(id),
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  kind TEXT NOT NULL,
  level INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_intervals_time ON intervals(start_ms, end_ms);

CREATE TABLE observations (
  id INTEGER PRIMARY KEY,
  interval_id INTEGER NOT NULL REFERENCES intervals(id),
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  modality TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  confidence REAL NOT NULL,
  extractor TEXT NOT NULL,
  extractor_version TEXT NOT NULL,
  evidence_id TEXT
);
CREATE INDEX idx_obs_interval ON observations(interval_id);
CREATE INDEX idx_obs_time ON observations(t_start_ms, t_end_ms);
CREATE INDEX idx_obs_modality ON observations(modality, kind);

CREATE TABLE evidence (
  id TEXT PRIMARY KEY,
  modality TEXT NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  frame_ms INTEGER,
  bbox_json TEXT,
  track_id TEXT,
  observation_id INTEGER REFERENCES observations(id)
);

CREATE TABLE coverage (
  interval_id INTEGER NOT NULL REFERENCES intervals(id),
  layer TEXT NOT NULL,
  status TEXT NOT NULL,
  confidence REAL NOT NULL,
  extractor TEXT NOT NULL,
  PRIMARY KEY (interval_id, layer)
);
CREATE INDEX idx_coverage_layer ON coverage(layer, status);

CREATE TABLE entities (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  aliases_json TEXT
);

CREATE TABLE relations (
  id INTEGER PRIMARY KEY,
  subject_id INTEGER NOT NULL REFERENCES entities(id),
  predicate TEXT NOT NULL,
  object_id INTEGER NOT NULL REFERENCES entities(id),
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  confidence REAL NOT NULL,
  evidence_id TEXT
);

CREATE TABLE claims (
  id INTEGER PRIMARY KEY,
  text TEXT NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  confidence REAL NOT NULL,
  evidence_json TEXT
);

CREATE TABLE summaries (
  id INTEGER PRIMARY KEY,
  level TEXT NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  text TEXT NOT NULL,
  source TEXT NOT NULL,
  created_at TEXT NOT NULL
);
```

Optional, only when extras are installed:

```sql
CREATE VIRTUAL TABLE obs_fts USING fts5(text, content='');
CREATE VIRTUAL TABLE vec_text USING vec0(observation_id INTEGER PRIMARY KEY, embedding float[768]);
CREATE VIRTUAL TABLE vec_visual USING vec0(observation_id INTEGER PRIMARY KEY, embedding float[768]);
CREATE VIRTUAL TABLE vec_audio USING vec0(observation_id INTEGER PRIMARY KEY, embedding float[512]);
```

### 5.3 Time model

- All times are integer milliseconds.
- Intervals are half-open: `[start_ms, end_ms)`.
- Reject `end_ms <= start_ms`.
- Reject negative times.
- Reject observations outside their interval.
- The timeline must not have overlaps within a level; gaps are allowed but must be reported by coverage.

### 5.4 Coverage semantics

Layers: `speech`, `text`, `visual`, `audio`, `metadata`, `graph`.

Statuses: `missing`, `partial`, `complete`, `skipped`, `error`.

For each layer:

```
ratio = (complete_ms + 0.5 * partial_ms) / duration_ms
```

- Intervals with no row for a layer count as `missing`.
- `coverage_gaps(layer)` returns explicit `missing`/`error` intervals **and** any uncovered duration.
- `skipped` is deliberate (e.g. no audio stream); it does not count as covered.

### 5.5 Evidence model

Every observation may reference an `evidence` row:

- `modality` — speech/text/visual/audio/metadata,
- `t_start_ms` / `t_end_ms` — the evidence range,
- `frame_ms` — exact frame, when relevant,
- `bbox` — region in that frame,
- `track_id` — object/face track,
- `observation_id` — back-reference.

Answer contract:

```json
{
  "answer": "...",
  "citations": [
    {"t_start_ms": 610000, "t_end_ms": 640000,
     "modality": "speech", "observation_id": 42, "confidence": 0.91}
  ],
  "gaps": [{"t_start_ms": 0, "t_end_ms": 0, "reason": "no OCR in this interval"}],
  "coverage": {"speech": 0.98, "text": 0.71, "visual": 0.35}
}
```

No citation, no claim. The verifier returns `unknown` rather than guessing.

---

## 6. Query and MCP surface

### 6.1 Tools

Existing v1 tools remain. Add v2 tools:

| Tool | Purpose |
|---|---|
| `svaf_ingest_video` | Build index; optional `profile`, `layers`, `force` |
| `svaf_query` | Natural-language question → answer + citations + gaps |
| `svaf_search` | Lexical / semantic / hybrid / time / graph search |
| `svaf_timeline` | Interval/event listing for navigation |
| `svaf_entity` | Entity profile + appearances + relations |
| `svaf_relations` | Graph traversal around an entity/event |
| `svaf_coverage` | What is known, partial, missing, skipped |
| `svaf_zoom` | Extract frame/clip/audio and analyze on demand |
| `svaf_verify` | Check a claim against evidence → support/contradict/unknown |

Existing `svaf_summarize_video`, `svaf_search_video`, `svaf_seek_video`, `svaf_list_scenes`, `svaf_to_prompt`, `svaf_list_cached` stay backward-compatible.

### 6.2 Resources

Use MCP resources for read-only context, not only tools:

- `svaf://{index_id}/manifest`
- `svaf://{index_id}/coverage`
- `svaf://{index_id}/timeline`
- `svaf://{index_id}/events/{n}`
- `svaf://{index_id}/frame/{ts}` (image blob)
- `svaf://{index_id}/track/{track_id}`

Resource templates + `resources/subscribe` let clients watch ingest progress and updates. `index_id` is the `.svaf` filename stem; reject `/`, `\`, `..`.

### 6.3 Query planner

1. Parse question: entities, time ranges, modalities.
2. Hybrid retrieval: FTS5 lexical + optional vector + time filters.
3. Graph expansion: entities/relations/events.
4. Evidence assembly.
5. Optional `zoom` on the top 1–3 missing/ambiguous moments.
6. Answer with citations, gaps, coverage.
7. `svaf_verify` checks each claim before returning.

### 6.4 Compactness strategy

- Source pixels are never duplicated; only pointers + hashes.
- Timestamps are integers; exports delta-encode.
- Strings are interned; entities deduplicated.
- OCR is stored as text tracks, not per-frame copies.
- Embeddings optional, int8-quantized, only selected observations.
- Thumbnails optional, content-addressed, on demand.
- The LLM gets an evidence bundle, never the whole DB.
- JSON projection capped by a token budget.

Targets to benchmark, not promises: index < 1–2% of source size without thumbnails; 45-minute projection < 25k tokens; local query < 2s for indexed search.

---

## 7. Build roadmap

Later waves are milestones. Detail them only when the prior wave is green; planning every task now would be speculation.

### Phase 0 — Freeze and benchmark (before code)

Deliverables:

- ontology + schema frozen (this document),
- benchmark corpus selected: LongerVideos, Video-MME long split, plus 5–10 Vietnamese clips,
- baseline metrics recorded for v1.0.1: token count, ingest time, storage size, query latency,
- decision on optional extras and packaging.

Acceptance: `docs/BENCHMARK.md` exists with corpus, commands, baseline numbers.

### Phase 1 — Storage foundation (Wave 1; executable below)

Deliverables:

- `SVAFStore` SQLite lifecycle,
- intervals/observations/evidence,
- coverage ledger,
- v1 import/export,
- CLI `store-*`,
- MCP resources for manifest/coverage/timeline.

Acceptance: all Wave 1 tests green; v1 round-trip lossless for covered fields; `svaf://` resources readable by an MCP client.

### Phase 2 — Primitive extractors

Milestones:

- word-level ASR (WhisperX optional; faster-whisper fallback),
- diarization (pyannote, optional HF token),
- OCR track merging (text + bbox + start/end),
- shot/keyframe intervals,
- audio events (PANNs/CLAP, optional),
- object detection + tracking (YOLO/ByteTrack or SAM 2, optional),
- metadata/chapters/subtitles.

Acceptance: each extractor writes observations + evidence + coverage; missing optional deps produce `skipped` coverage, not crashes.

### Phase 3 — Fusion and graph

Milestones:

- event fusion across modalities,
- entity extraction/deduplication,
- relation extraction,
- claim extraction with evidence,
- hierarchical summaries (micro/meso/macro),
- optional LLM-assisted graph builder behind a provider interface.

Acceptance: every relation/claim has evidence; graph queries return timestamps; no orphan entities.

### Phase 4 — Query, zoom, verify

Milestones:

- hybrid search (FTS5 + optional sqlite-vec),
- query planner,
- `svaf_zoom` with cache,
- `svaf_verify`,
- MCP tools + resources,
- answer contract with gaps/coverage.

Acceptance: 20-question benchmark with citations; wrong/unsupported answers counted; zero uncited claims.

### Phase 5 — Evaluation and tuning

Metrics:

- coverage per layer,
- retrieval Recall@10 / MRR,
- QA accuracy + citation correctness,
- index bytes/minute,
- ingest time and query latency,
- token count of projection.

Acceptance thresholds are hypotheses until measured. Do not publish “97–99%” as a v2 guarantee; report measured numbers.

### Phase 6 — Packaging and release

- optional extras: `audio`, `visual`, `full`,
- v1 → v2 migration command,
- docs, changelog, version,
- CI on Linux + Windows,
- release artifacts; no push without explicit authorization.

---

## 8. Wave 1 — executable TDD plan

**Goal:** add the v2 storage foundation without changing v1 behavior.

**Files:**

- `python/svaf_store.py` — schema/lifecycle/CRUD/coverage.
- `python/svaf_v1_compat.py` — v1 JSON ↔ store.
- `python/svaf_cli.py` — four `store-*` subcommands.
- `python/svaf_mcp_server.py` — three resource templates.
- `test/test_store.py`, `test/test_v1_compat.py`, `test/test_cli_store.py`, `test/test_mcp_resources.py`.
- `.gitignore` — ignore `*.svaf`, `*.svaf.frames/`.
- `README.md`, `docs/ARCHITECTURE.md` — v2 storage docs.

**Global constraints:** Python 3.10+; stdlib SQLite only; no new required package; timestamps in ms; half-open intervals; v1 `.svaf.json` unchanged; MCP `index_id` path-safe.

**Review focus:** partial/corrupt DB, time boundaries, v1 round-trip fidelity, MCP URI safety, scale/indexes.

---

### Task 1 — SQLite schema, create/open, integrity

**Interfaces:**

```python
SCHEMA_VERSION = 2

class SVAFStore:
    @classmethod
    def create(cls, db_path: Path, *, source_path: str, duration_ms: int,
               source_sha256: str | None = None, fps: float | None = None,
               width: int | None = None, height: int | None = None) -> "SVAFStore": ...
    @classmethod
    def open(cls, db_path: Path) -> "SVAFStore": ...
    @property
    def schema_version(self) -> int: ...
    @property
    def meta(self) -> dict[str, str]: ...
    def integrity_ok(self) -> bool: ...
    def close(self) -> None: ...
```

- [ ] **Step 1: Write the failing test**

```python
def test_create_open_and_meta(tmp_path):
    db = tmp_path / "episode.svaf"
    with SVAFStore.create(db, source_path="video.mp4", duration_ms=9000) as store:
        assert store.schema_version == 2
        assert int(store.meta["duration_ms"]) == 9000
        assert store.meta["svaf_id"]
    with SVAFStore.open(db) as store:
        assert store.meta["source_path"] == "video.mp4"
        assert store.integrity_ok() is True
```

- [ ] **Step 2: Run it and watch it fail**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_store.py::test_create_open_and_meta
```

Expected: `ModuleNotFoundError: svaf_store`.

- [ ] **Step 3: Implement**

Create all core tables from §5.2. `create` writes `schema_version`, `svaf_id` (first 16 hex of sha256 of source path + duration + created_at), `created_at`, `source_path`, `duration_ms`. `open` rejects missing DB, unknown schema version, or failed `PRAGMA integrity_check` with `StoreError`. Add `*.svaf` and `*.svaf.frames/` to `.gitignore`.

- [ ] **Step 4: Verify**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_store.py::test_create_open_and_meta
```

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add python/svaf_store.py test/test_store.py .gitignore
git commit -m "feat(store): add SQLite v2 schema and lifecycle"
```

---

### Task 2 — Intervals, observations, evidence

**Interfaces:**

```python
@dataclass(frozen=True)
class EvidenceRef:
    modality: str
    t_start_ms: int
    t_end_ms: int
    frame_ms: int | None = None
    bbox: list[list[float]] | None = None
    track_id: str | None = None

def add_interval(self, start_ms: int, end_ms: int, *,
                 parent_id: int | None = None, kind: str = "shot",
                 level: int = 0) -> int: ...
def add_observation(self, interval_id: int, *, t_start_ms: int, t_end_ms: int,
                    modality: str, kind: str, payload: dict,
                    confidence: float, extractor: str, extractor_version: str,
                    evidence: EvidenceRef | None = None) -> int: ...
def observations(self, interval_id: int | None = None, *,
                 modality: str | None = None, limit: int = 1000) -> list[dict]: ...
def evidence_for(self, observation_id: int) -> list[dict]: ...
```

- [ ] **Step 1: Failing test**

```python
def test_interval_and_observation_with_evidence(tmp_path):
    store = SVAFStore.create(tmp_path / "x.svaf", source_path="v.mp4", duration_ms=9000)
    a = store.add_interval(0, 4000, kind="scene")
    b = store.add_interval(4000, 9000, parent_id=a, kind="scene")
    obs = store.add_observation(
        b, t_start_ms=4200, t_end_ms=5000, modality="speech", kind="word",
        payload={"text": "hello"}, confidence=0.9,
        extractor="faster-whisper", extractor_version="1.2.1",
        evidence=EvidenceRef(modality="speech", t_start_ms=4200, t_end_ms=5000),
    )
    assert store.observations(b)[0]["payload"] == {"text": "hello"}
    assert store.evidence_for(obs)[0]["modality"] == "speech"
```

- [ ] **Step 2: Watch it fail**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_store.py::test_interval_and_observation_with_evidence
```

Expected: missing `add_interval`.

- [ ] **Step 3: Implement**

Reject invalid times, unknown parent, observation outside interval, confidence outside `[0,1]`, unknown modality. Insert evidence before observation; link both ways.

- [ ] **Step 4: Verify**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_store.py::test_interval_and_observation_with_evidence
```

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add python/svaf_store.py test/test_store.py
git commit -m "feat(store): add intervals, observations and evidence"
```

---

### Task 3 — Coverage ledger

**Interfaces:**

```python
LAYERS = ("speech", "text", "visual", "audio", "metadata", "graph")
STATUSES = ("missing", "partial", "complete", "skipped", "error")

def set_coverage(self, interval_id: int, layer: str, status: str,
                 confidence: float, extractor: str) -> None: ...
def coverage_summary(self) -> dict: ...
def coverage_gaps(self, layer: str | None = None) -> list[dict]: ...
def counts(self) -> dict: ...
```

- [ ] **Step 1: Failing test**

```python
def test_coverage_weighted_ratio_and_gaps(tmp_path):
    store = SVAFStore.create(tmp_path / "c.svaf", source_path="v.mp4", duration_ms=9000)
    a = store.add_interval(0, 4000)
    b = store.add_interval(4000, 9000)
    store.set_coverage(a, "speech", "complete", 0.9, "asr")
    store.set_coverage(b, "speech", "partial", 0.6, "asr")
    assert store.coverage_summary()["speech"]["ratio"] == pytest.approx((4000 + 2500) / 9000)
    store.set_coverage(a, "text", "complete", 0.9, "ocr")
    store.set_coverage(b, "text", "missing", 0.0, "ocr")
    assert store.coverage_gaps("text") == [{"interval_id": b, "start_ms": 4000, "end_ms": 9000}]
```

- [ ] **Step 2: Watch it fail**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_store.py::test_coverage_weighted_ratio_and_gaps
```

Expected: missing `coverage_summary`.

- [ ] **Step 3: Implement**

Upsert with `ON CONFLICT(interval_id, layer) DO UPDATE`. Denominator is `media.duration_ms`. Intervals without a row count as `missing`. `ratio = (complete_ms + 0.5*partial_ms)/duration_ms`. Gaps include explicit missing/error plus uncovered time.

- [ ] **Step 4: Verify**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_store.py::test_coverage_weighted_ratio_and_gaps
```

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add python/svaf_store.py test/test_store.py
git commit -m "feat(store): add coverage ledger and gaps"
```

---

### Task 4 — v1 JSON import/export bridge

**Files:** `python/svaf_v1_compat.py`, `test/test_v1_compat.py`

**Interfaces:**

```python
def import_v1(json_path: Path, db_path: Path) -> SVAFStore: ...
def export_v1_json(self, path: Path) -> Path: ...
```

Mapping:

- v1 event → interval (`kind="scene"`), preserving `t_start/t_end`.
- `audio.transcript` → speech observation.
- `text.onscreen` + `text.observations` → text observations.
- `visual.description`/`tags` → visual observation.
- `visual.onscreen_text` → text observation.
- `manifest` → meta; `source` → media.
- Unknown event keys → `payload["v1_extra"]` for export.

- [ ] **Step 1: Failing round-trip test**

```python
def test_v1_round_trip(tmp_path, svaf_doc):
    src = tmp_path / "in.svaf.json"
    src.write_text(json.dumps(svaf_doc), encoding="utf-8")
    store = import_v1(src, tmp_path / "out.svaf")
    out = tmp_path / "out.svaf.json"
    store.export_v1_json(out)
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["svaf_version"] == "1.1"
    assert doc["source"]["duration_ms"] == 9000
    assert [(e["t_start"], e["t_end"]) for e in doc["events"]] == [(0, 4000), (4000, 8000), (8000, 9000)]
    assert doc["events"][0]["audio"]["transcript"] == "hello hero, meet the product"
    assert doc["events"][0]["text"]["onscreen"] == "TDEE 2000"
```

- [ ] **Step 2: Watch it fail**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_v1_compat.py::test_v1_round_trip
```

Expected: `ModuleNotFoundError: svaf_v1_compat`.

- [ ] **Step 3: Implement**

Deterministic ordering by `(t_start, id)`; reconstruct `manifest`, `index`, `events`; preserve unknown keys.

- [ ] **Step 4: Verify**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_v1_compat.py::test_v1_round_trip
```

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add python/svaf_v1_compat.py test/test_v1_compat.py
git commit -m "feat(store): bridge v1 JSON to the v2 index"
```

---

### Task 5 — CLI `store-*` commands

**Interfaces:**

- `store-info <db>` → `{schema_version, svaf_id, source_path, duration, counts}`
- `store-coverage <db> [--layer L]` → summary + gaps
- `store-export <db> <json_path>` → `{status:"success", path}`
- `store-import <json_path> <db_path>` → `{status:"success", path, schema_version}`

- [ ] **Step 1: Failing CLI test**

```python
def test_store_info_and_coverage(tmp_path, capsys, svaf_doc):
    src = tmp_path / "in.svaf.json"; src.write_text(json.dumps(svaf_doc), encoding="utf-8")
    db = tmp_path / "x.svaf"
    assert svaf_cli.main(["store-import", str(src), str(db)]) == 0
    capsys.readouterr()
    assert svaf_cli.main(["store-info", str(db)]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["schema_version"] == 2 and info["counts"]["intervals"] == 3
    assert svaf_cli.main(["store-coverage", str(db), "--layer", "text"]) == 0
```

- [ ] **Step 2: Watch it fail**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_cli_store.py
```

Expected: argparse `invalid choice: 'store-import'`.

- [ ] **Step 3: Implement**

Keep existing subcommands byte-compatible. Errors use `{"status":"error","error":...}` and non-zero exit.

- [ ] **Step 4: Verify**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_cli_store.py
```

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add python/svaf_cli.py test/test_cli_store.py
git commit -m "feat(cli): add store-info, coverage, export, import"
```

---

### Task 6 — MCP resources

**Interfaces:**

```python
@mcp.resource("svaf://{index_id}/manifest", mime_type="application/json")
def resource_manifest(index_id: str) -> str: ...

@mcp.resource("svaf://{index_id}/coverage", mime_type="application/json")
def resource_coverage(index_id: str) -> str: ...

@mcp.resource("svaf://{index_id}/timeline", mime_type="application/x-ndjson")
def resource_timeline(index_id: str) -> str: ...
```

`index_id` = `.svaf` filename stem; reject `/`, `\`, `..`, empty; resolve only inside `SVAF_DIR`.

- [ ] **Step 1: Failing MCP test**

```python
def test_mcp_lists_and_reads_store_resources(tmp_path, monkeypatch, svaf_doc):
    from mcp.client import Client
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)
    db = tmp_path / "episode.svaf"
    import_v1(_write_v1(tmp_path, svaf_doc), db).close()

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            templates = await client.list_resource_templates()
            manifest = await client.read_resource("svaf://episode/manifest")
            coverage = await client.read_resource("svaf://episode/coverage")
            return templates, manifest, coverage

    templates, manifest, coverage = asyncio.run(scenario())
    assert {t.uri_template for t in templates.resource_templates} >= {
        "svaf://{index_id}/manifest",
        "svaf://{index_id}/coverage",
        "svaf://{index_id}/timeline",
    }
    assert json.loads(manifest.contents[0].text)["schema_version"] == 2
```

- [ ] **Step 2: Watch it fail**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_mcp_resources.py
```

Expected: no matching resources.

- [ ] **Step 3: Implement**

Open store, return compact JSON/NDJSON, close in `finally`. Do not add tools here.

- [ ] **Step 4: Verify**

```powershell
.venv\Scripts\python.exe -m pytest -q test/test_mcp_resources.py
```

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add python/svaf_mcp_server.py test/test_mcp_resources.py
git commit -m "feat(mcp): expose v2 manifest, coverage and timeline resources"
```

---

### Task 7 — Docs, full suite, wave review

- [ ] Update `README.md` and `docs/ARCHITECTURE.md` with:
  - `.svaf` vs `.svaf.json`,
  - coverage semantics,
  - `store-*` commands,
  - resource URIs,
  - “facts + pointers + gaps” rule.
- [ ] Run the full suite:

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Expected: v1 38 tests + new store/resource tests all pass.

- [ ] Compile and check tree:

```powershell
.venv\Scripts\python.exe -m compileall -q python
git status --short
```

Expected: compile exit 0; clean tree.

- [ ] Commit:

```powershell
git add README.md docs/ARCHITECTURE.md
git commit -m "docs: document the v2 full-context index"
```

- [ ] Dispatch a fresh reviewer with the diff, this blueprint, and the Review Focus. Fix Critical/Important in one pass; ledger Minor findings.

---

## 9. Quality gates and execution protocol

### 9.1 Per task

```
1. Write one failing test.
2. Run it; confirm failure reason.
3. Write minimum code.
4. Run the test; confirm pass.
5. Run adjacent tests if the change touches shared code.
6. Commit.
7. Ledger: commit + command + result.
```

Never reorder. Never batch tests and code.

### 9.2 Per wave

- Full suite.
- `compileall`.
- `git status` clean.
- Fresh-context review.
- Fix Critical/Important with failing tests first.
- Update state/changelog.
- Present next options.

### 9.3 Ledger template

```
# SVAF v2 — Wave 1
Plan: docs/BLUEPRINT-SVAF-v2.md

Task 1 — <sha> | schema/lifecycle | `pytest ...` → pass
Ruling: <decision> — <why> — <cost if wrong>
```

### 9.4 Reviewer prompt essentials

- Read the blueprint and the diff.
- Verify plan alignment, time boundaries, evidence integrity, v1 compatibility, MCP URI safety, tests vs mocks.
- Severity: Critical / Important / Minor.
- Include “Declined to judge” list.
- Verdict: ready / with fixes / no.
- One fix pass only; no second review.

### 9.5 Stop conditions

Stop and ask only for:

- destructive/irreversible action,
- security-sensitive action,
- side effect outside the project (push, merge, publish),
- missing credentials/access,
- every path forward is a guess.

Everything else: ruling, ledger, continue.

---

## 10. Environment and operations

- Live repo: `D:\AI\SVAF - AI Video reading\SVAF`
- Old-E copy: `G:\AI\SVAF - AI Video reading\SVAF` (same commit/tag, foreign ACL; do not use unless needed)
- Python: 3.13.12 via `uv` (project `.venv` rebuilt)
- FFmpeg/ffprobe: `G:\AI\.Skills And Tools tổng hợp\tools\ffmpeg`
- No node required for core; Dive plugin TS build remains outside this blueprint.
- v1 baseline: 38 tests, MCP 2.x, local OCR/ASR.
- Remote: `github.com/duclm1x1/SVAF` currently returns “Repository not found”; push is blocked until a reachable remote + credentials are provided. No push without explicit authorization.
- HTTP MCP: loopback by default; no auth; remote exposure is operator responsibility.

---

## 11. Evaluation plan

### 11.1 Corpus

- LongerVideos (VideoRAG benchmark): lectures, documentaries, entertainment.
- Video-MME long split.
- 5–10 Vietnamese clips with speech, on-screen text, and scene changes.
- Synthetic edge cases: no audio, no text, fast cuts, static slides, overlapping speech.

### 11.2 Metrics

| Metric | Definition |
|---|---|
| Coverage | duration-weighted per layer, plus gap count |
| Retrieval | Recall@10, MRR for text/visual/audio queries |
| QA | accuracy, citation correctness, unsupported-claim rate |
| Compactness | index bytes per minute, projection tokens |
| Performance | ingest time, query latency, zoom latency |
| Cost | optional model calls per minute, per profile |

### 11.3 Acceptance hypotheses (validate, do not promise)

- Speech coverage ≥ 98% when audio exists.
- Text coverage ≥ 90% of text-likely intervals in `balanced`/`max`.
- Visual coverage ≥ 60% of intervals in `max`.
- Recall@10 ≥ 0.8 for text queries, ≥ 0.6 for visual queries.
- Zero uncited claims in the answer contract tests.
- Index ≤ 2% of source bytes without thumbnails.
- Local indexed query < 2s for a 45-minute video.

These are targets for Phase 5, not claims for v2.0 until measured.

---

## 12. Risks and mitigations

| Risk | Mitigation |
|---|---|
| “Everything” scope creep | Coverage ledger + ontology boundary; unmodeled detail via zoom |
| Cost explosion | Profiles + adaptive scheduler + budgets |
| Model drift | Extractor + version on every observation |
| OCR/ASR false confidence | Confidence + evidence + verifier |
| sqlite-vec pre-v1 | Optional, isolated behind an interface |
| Corrupt/partial DB | WAL, transactions, integrity check, schema version |
| v1 breakage | Separate modules, v1 import/export, unchanged tools |
| Privacy | Local by default; loopback MCP; no secrets in index |
| GPU availability | Heavy extractors optional; core works CPU-only |

---

## 13. Open questions (decide in Phase 0)

1. FTS5 tokenizer for mixed Vietnamese/English (`unicode61` vs `trigram`).
2. Thumbnails in SQLite blobs vs sidecar directory.
3. First optional extractor: speech diarization vs OCR tracking vs object tracking.
4. Embedding model(s) and dimensions; int8 quantization policy.
5. Graph extraction: deterministic rules vs LLM-assisted; provider interface.
6. Benchmark acceptance thresholds and release gate.
7. Whether `.svaf` is a single file or a directory bundle at scale.

---

## 14. References

- VideoRAG — graph-based textual knowledge + multimodal context encoding: <https://arxiv.org/abs/2502.01549>
- VideoTree — query-adaptive hierarchical video representation: <https://arxiv.org/abs/2405.19209>
- VideoAgent — LLM agent selecting targeted frames: <https://arxiv.org/abs/2403.10517>
- WhisperX — word-level timestamps + diarization: <https://github.com/m-bain/whisperX>
- pyannote.audio — speaker diarization: <https://github.com/pyannote/pyannote-audio>
- PANNs inference — audio tagging + sound event detection: <https://github.com/qiuqiangkong/panns_inference>
- SAM 2 — promptable video segmentation/tracking: <https://github.com/facebookresearch/sam2>
- sqlite-vec — vector search in SQLite: <https://github.com/asg017/sqlite-vec>
- MCP resources — templates, reads, subscriptions: <https://modelcontextprotocol.io/specification/2025-06-18/server/resources>
- OpenTimelineIO — editorial timeline interchange: <https://github.com/AcademySoftwareFoundation/OpenTimelineIO>

---

## 15. Appendix A — Example `.svaf` manifest and coverage

```json
{
  "schema_version": 2,
  "svaf_id": "a1b2c3d4e5f60718",
  "source_path": "episode.mp4",
  "source_sha256": "…",
  "duration_ms": 2700000,
  "created_at": "2026-12-01T00:00:00Z",
  "counts": {"intervals": 312, "observations": 18420, "coverage_rows": 1872}
}
```

```json
{
  "layers": {
    "speech": {"total_ms": 2700000, "complete_ms": 2646000,
               "partial_ms": 54000, "missing_ms": 0, "ratio": 0.99},
    "text":   {"total_ms": 2700000, "complete_ms": 1917000,
               "partial_ms": 324000, "missing_ms": 459000, "ratio": 0.77},
    "visual": {"total_ms": 2700000, "complete_ms": 945000,
               "partial_ms": 1080000, "missing_ms": 675000, "ratio": 0.55}
  },
  "gaps": [
    {"start_ms": 610000, "end_ms": 640000, "layer": "text", "status": "missing"}
  ]
}
```

## Appendix B — Example MCP resource read

```json
// read_resource("svaf://episode/manifest")
{"schema_version": 2, "duration_ms": 2700000, "counts": {"intervals": 312}}
```

```json
// read_resource("svaf://episode/coverage")
{"layers": {"speech": {"ratio": 0.99}, "text": {"ratio": 0.77}}}
```

## Appendix C — Glossary

- **Interval** — half-open `[start_ms, end_ms)` time range.
- **Observation** — one extracted fact at a time range (word, text box, object, audio event, description).
- **Evidence** — pointer from an observation/claim to source time/modality/frame/bbox/track.
- **Coverage** — per interval/layer status: missing, partial, complete, skipped, error.
- **Zoom** — on-demand extraction/analysis of a frame/clip/audio segment.
- **Projection** — `.svaf.json` compact view derived from the `.svaf` DB.
- **Profile** — `fast`/`balanced`/`max` extraction budget.

## Appendix D — Task card template

```
### Task N — <behavior>

**Files:** create/modify/test
**Interfaces:** consumes / produces
**Failing test:** name + assertions
**Verify:** exact command
**Commit:** message
**Ledger:** commit + command + result
```

---

**End of blueprint.**
