# SVAF v2 — Full-Context Video Knowledge Index
## Complete Build Blueprint (Superpowers × Karpathy)

**Version:** 1.1 — simulation-revised  
**Date:** 2026-12-01  
**Status:** proposed; revised after tabletop simulation; Wave 1 not started  
**Live repo:** `D:\AI\SVAF - AI Video reading\SVAF`  
**Baseline:** SVAF v1.0.1, 38 tests passing, MCP 2.x, local OCR/ASR, optional vision  
**Consolidates:** all v2 design, architecture, roadmap, and execution planning into this one document  
**Simulation report:** `.superpowers/reviews/2026-12-01-v2-simulation.md`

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
- every **extracted** event, entity, relation and claim is queryable, and coverage states what was not extracted;
- anything not precomputed can be extracted from the source on demand;
- the index stays portable and compact enough to query locally.

The central engineering ruling:

> **Store facts, pointers, and gaps — not pixels.**  
> The source video remains the ground truth. The index is a compact, evidence-linked map of it.

This is how “literal everything” stays honest and affordable. A lossless copy of the video would simply be the video; a useful index must know what it knows, what it does not know, and how to fetch the missing detail.

### 1.1 Simulation verdict (v1.1)

A tabletop simulation of a 45-minute Vietnamese video and a 3-hour/10k-interval case reached:

> **Sound with changes — not ready to start Wave 1 as originally written.**

The core ruling is right: **facts + pointers + gaps**, not pixels. The coverage ledger is the right primitive. But three early choices are expensive to reverse once observations exist:

1. **coverage keyed by interval** — double-counts levels, cannot represent a 1 s zoom, cannot distinguish `empty` from `failed`, and includes `skipped` in the denominator;
2. **single-file WAL assumption** — WAL creates `-wal`/`-shm` sidecars; copying only `.svaf` can lose data;
3. **no `runs` table** — re-ingest, model drift and “which extractor produced this” are unrepresentable.

The blueprint below has been updated to include the simulation’s top 10 fixes. The short version:

- add `runs`, `events`, `event_observations`, `tracks`, `track_points`, `claim_evidence`, `zoom_cache`;
- replace interval-keyed coverage with **time segments** (merge/clip invariant; `skipped` excluded; `empty` distinct from `failed`);
- add provenance: source hash, run id, model/prompt hashes, bbox coordinate space, frame hash, confidence kind, supersession;
- make citations **per claim**, with quotes and observation ids;
- test v1 round-trip with real fixtures (delta, zero-length, out-of-range, point OCR, motion, source fields);
- harden storage: `user_version`, `open()` ≠ `verify()`, WAL pack/checkpoint, sidecar gitignore, busy timeout;
- normalize Vietnamese text (`đ→d`, tone strip) into a shadow column; do not trust the tokenizer alone;
- fix MCP: no `resources/subscribe` on current SDK; paginate; allowlist `index_id`; frame as tool/blob; structured output;
- secure defaults: URL/local allowlists, max bytes/duration, protocol whitelist, uploads off, loopback MCP;
- build a **synthetic ground-truth harness** before Task 3, not after.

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
- **Ledger every ruling.** Path: `docs/superpowers/sdd/svaf-v2/progress.md` (tracked; `.superpowers/` is gitignored). Format: commit range + test command + result; every deviation gets `Ruling: <what> — <why> — <cost if wrong>`.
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
- **No cross-video library in v2.0**; one `.svaf` per video. `svaf_list_cached` is an inventory, not a cross-index search. A library is a later product layer.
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

One logical **SQLite database per video**: `episode.svaf`.

Why:

- single logical index, no server, portable after checkpoint/pack;
- FTS5 for lexical search; normal indexes for time;
- optional `sqlite-vec` for vector search;
- transactions/WAL; blobs for thumbnails;
- core uses Python stdlib `sqlite3`.

Reality check: WAL creates `episode.svaf-wal` and `episode.svaf-shm` sidecars while open or after an unclean close. A portable single-file copy requires `wal_checkpoint(TRUNCATE)` + `VACUUM INTO` (`SVAFStore.pack(dest)`). The store is **single-writer per process**; set an explicit busy timeout and document that it is not a multi-writer database.

Plus a small `episode.svaf.json` projection for v1 compatibility and human inspection.

### 5.2 Schema (core)

Schema version lives in `PRAGMA user_version`, not a meta row.

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA user_version = 2;

CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE media (
  id INTEGER PRIMARY KEY,
  path TEXT NOT NULL,
  sha256 TEXT,                    -- null only when source was unavailable at ingest
  duration_ms INTEGER,            -- null when probe failed; never fabricate 300000
  duration_source TEXT NOT NULL,  -- probe | container | estimated | unknown
  source_status TEXT NOT NULL,    -- available | missing | changed
  fps REAL,
  width INTEGER,
  height INTEGER,
  streams_json TEXT
);

CREATE TABLE runs (
  id INTEGER PRIMARY KEY,
  status TEXT NOT NULL,           -- building | ready | failed | cancelled
  profile TEXT NOT NULL,          -- fast | balanced | max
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
  interval_id INTEGER REFERENCES intervals(id),  -- owner by start; null if no interval
  t_start_ms INTEGER NOT NULL,                  -- clamped for indexing
  t_end_ms INTEGER NOT NULL,
  raw_t_start_ms INTEGER NOT NULL,              -- original extractor time
  raw_t_end_ms INTEGER NOT NULL,
  modality TEXT NOT NULL,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  text_norm TEXT,                               -- NFC→NFD, strip marks, đ→d
  confidence REAL NOT NULL,
  confidence_kind TEXT NOT NULL,                -- model_score | calibrated | heuristic
  calibration_id TEXT,
  extractor TEXT NOT NULL,
  extractor_version TEXT NOT NULL,
  model TEXT,
  model_hash TEXT,
  prompt_hash TEXT,
  params_json TEXT,
  time_precision TEXT NOT NULL,                 -- point | range
  boundary_slop_ms INTEGER NOT NULL DEFAULT 250,
  status TEXT NOT NULL DEFAULT 'active',        -- active | superseded | retracted | quarantined
  supersedes_id INTEGER REFERENCES observations(id)
);
CREATE INDEX idx_obs_interval ON observations(interval_id);
CREATE INDEX idx_obs_time ON observations(media_id, t_start_ms, t_end_ms);
CREATE INDEX idx_obs_modality ON observations(media_id, modality, kind);
CREATE INDEX idx_obs_run ON observations(run_id);

CREATE TABLE evidence (
  id TEXT PRIMARY KEY,             -- content hash of the evidence descriptor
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
  coord_space TEXT,                -- pixel@frame_w x frame_h, normalized, or none
  bbox_json TEXT,
  track_id TEXT,
  source_sha256 TEXT,
  params_json TEXT
);

CREATE TABLE observation_evidence (
  observation_id INTEGER NOT NULL REFERENCES observations(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  stance TEXT NOT NULL DEFAULT 'support',  -- support | contradict | context
  PRIMARY KEY (observation_id, evidence_id)
);

-- Coverage is a time partition, not an interval attribute.
CREATE TABLE coverage_segments (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER NOT NULL REFERENCES runs(id),
  layer TEXT NOT NULL,
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  status TEXT NOT NULL,            -- missing | partial | complete | empty | skipped | error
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
  kind TEXT NOT NULL,              -- person | object | face | text_region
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
  polarity TEXT NOT NULL DEFAULT 'positive', -- positive | negative | uncertain
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  confidence REAL NOT NULL,
  confidence_kind TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',      -- active | superseded | retracted
  supersedes_id INTEGER REFERENCES claims(id)
);

CREATE TABLE claim_evidence (
  claim_id INTEGER NOT NULL REFERENCES claims(id),
  evidence_id TEXT NOT NULL REFERENCES evidence(id),
  stance TEXT NOT NULL,            -- support | contradict | unknown
  PRIMARY KEY (claim_id, evidence_id)
);

CREATE TABLE summaries (
  id INTEGER PRIMARY KEY,
  media_id INTEGER NOT NULL REFERENCES media(id),
  run_id INTEGER REFERENCES runs(id),
  level TEXT NOT NULL,             -- micro | meso | macro
  t_start_ms INTEGER NOT NULL,
  t_end_ms INTEGER NOT NULL,
  text TEXT NOT NULL,
  source TEXT NOT NULL,
  evidence_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE zoom_cache (
  cache_key TEXT PRIMARY KEY,      -- source_sha256 + t + mode + extractor + prompt_hash
  media_id INTEGER NOT NULL REFERENCES media(id),
  t_ms INTEGER NOT NULL,
  mode TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
```

Optional, only when extras are installed — never in the core create path:

```sql
-- FTS: external content over a normalized shadow table, not contentless.
CREATE TABLE observation_text (
  observation_id INTEGER PRIMARY KEY REFERENCES observations(id),
  text TEXT NOT NULL,
  text_norm TEXT NOT NULL
);
CREATE VIRTUAL TABLE obs_fts USING fts5(
  text_norm,
  content='observation_text',
  content_rowid='observation_id',
  tokenize='unicode61'
);
-- Add INSERT/UPDATE/DELETE triggers for observation_text.

-- Vector DDL is separate and guarded; sqlite-vec is pre-v1.
-- CREATE VIRTUAL TABLE vec_text USING vec0(...);
```

### 5.3 Time model

- All times are integer milliseconds.
- Intervals are half-open: `[start_ms, end_ms)`.
- Reject `end_ms < start_ms`; allow `end_ms == start_ms` only with `time_precision="point"`.
- Reject negative times.
- Intervals must not overlap **within the same `(media_id, level)`**; gaps are allowed and must be reported by coverage.
- `media.duration_ms` may be `NULL` when probe fails. Never fabricate a duration. `duration_source` records `probe|container|estimated|unknown`; coverage ratio is `null` when duration is unknown.
- Observations preserve `raw_t_start_ms`/`raw_t_end_ms`. Indexed `t_start_ms`/`t_end_ms` are clipped to the owning interval with `boundary_slop_ms` (default 250). Out-of-range observations are clamped, flagged, and quarantined if the raw range is impossible; they are never silently dropped.
- Duplicate `t_start_ms` is allowed; ordering is `(t_start_ms, t_end_ms, id)`.
- A 1-second `zoom` is a coverage **segment**, not an interval; it can add evidence without rewriting scene intervals.
- Partition invariant test: for every `(media_id, layer, run_id)`, merged coverage segments cover `[0, duration_ms]` exactly once, except explicit gaps which are reported.

### 5.4 Coverage semantics

Layers: `speech`, `text`, `visual`, `audio`, `metadata`, `graph`.

Statuses:

| Status | Meaning | Counts as covered? |
|---|---|---|
| `complete` | extraction ran and produced evidence | yes |
| `empty` | extraction ran successfully, found nothing (e.g. no text) | yes |
| `partial` | extraction sampled only part of the segment | proportional |
| `missing` | not attempted | no |
| `error` | attempted, failed | no |
| `skipped` | deliberately excluded (e.g. no audio stream) | excluded from denominator |

Coverage is stored as **time segments**, not interval rows:

```
coverage_segments(layer, t_start_ms, t_end_ms, status, sampled_ms, observations_n, reason, run_id)
```

For each `(media, layer, run)`:

- merge and clip segments to `[0, duration_ms]`; segments must not overlap;
- denominator excludes `skipped`;
- `ratio = (complete_ms + empty_ms + partial_credit_ms) / eligible_ms`;
- `partial_credit_ms = min(sampled_ms, segment_ms) * 0.9` (cap is a policy; record it);
- `ratio = null` when `eligible_ms == 0` or duration is unknown;
- `coverage_gaps()` merges adjacent gaps, clips, paginates (`limit`, `next_cursor`), and includes ranges with no segment;
- `coverage_in_range(start, end)` returns the same math for the answer range, not the whole video.

`complete` means “ran and produced evidence”; `empty` means “ran and found nothing”; `error` means “ran and failed”. These must never be conflated.

### 5.5 Evidence and answer contract

An observation may reference one or more evidence rows through `observation_evidence`. Evidence is not just a pointer; it carries provenance:

- `media_id`, `source_sha256` — which bytes;
- `run_id` — which ingest run;
- `modality`, `t_start_ms`, `t_end_ms`;
- `frame_ms`, `frame_pts`, `frame_sha256`, `frame_w`, `frame_h`;
- `coord_space` — `pixel@1280x720`, `pixel@768x432`, `normalized`, or `none`;
- `bbox`, `track_id`;
- `params_json`.

Observations carry `extractor`, `extractor_version`, `model`, `model_hash`, `prompt_hash`, `confidence_kind` (`model_score|calibrated|heuristic`), `calibration_id`, `run_id`, and `status`. A verification result that cannot name these is not reproducible.

Answer contract — **per claim**, not a flat citation list:

```json
{
  "answer": "...",
  "claims": [
    {
      "text": "At 12:35 she says the product costs 200,000 VND.",
      "citations": [
        {
          "observation_id": 42,
          "quote": "hai trăm nghìn",
          "t_start_ms": 754000,
          "t_end_ms": 756500,
          "modality": "speech",
          "confidence": 0.91,
          "confidence_kind": "calibrated"
        }
      ]
    }
  ],
  "gaps": [
    {"t_start_ms": 610000, "t_end_ms": 640000, "layer": "text", "reason": "OCR not sampled"}
  ],
  "coverage_in_range": {"speech": 0.98, "text": 0.71, "visual": 0.35},
  "retrieved": [{"observation_id": 42, "score": 0.87, "why": "transcript phrase"}],
  "source_status": "available"
}
```

Rules:

- every claim has at least one citation; a claim with zero citations is a schema error;
- every citation carries the exact `quote` and observation ids, so verification does not re-run ASR/OCR and get a different string;
- gaps are non-zero-length and clipped to the video;
- `coverage_in_range` answers the range the question is about, not the whole video;
- `retrieved` is returned by search (not necessarily the user-facing answer) so Recall@10/MRR can be computed;
- `source_status` is `available|missing|changed`; text queries may survive a missing source, but `zoom`/`verify` may not;
- the verifier returns `support|contradict|unknown`; `unknown` is a valid answer, never a guess.

`confidence_kind` matters: ASR model scores, OCR confidence, and VLM self-reports are not comparable. Calibration is per extractor and recorded; `0.9` from one model is not `0.9` from another.

---

## 6. Query and MCP surface

### 6.1 Tools

Existing v1 tools remain. Add v2 tools:

| Tool | Purpose |
|---|---|
| `svaf_ingest_video` | Build index; `profile`, `layers`, `force`, `dry_run` estimate |
| `svaf_query` | Question → per-claim answer + citations + gaps + coverage-in-range |
| `svaf_search` | Lexical / semantic / hybrid / time / graph search; returns `retrieved[]` |
| `svaf_timeline` | Interval/event listing, paginated |
| `svaf_chapters` | Meso/macro chapter view, not a full scene dump |
| `svaf_entity` | Entity profile + appearances + relations |
| `svaf_relations` | Graph traversal around an entity/event |
| `svaf_coverage` | Known/partial/missing/empty/skipped, paginated gaps |
| `svaf_zoom` | `t`, `before_ms`, `after_ms`, `mode=frame|clip|audio`, `analysis=ocr|vlm|both`; cached |
| `svaf_clip` | Playable clip/deep-link for a moment |
| `svaf_verify` | Claim → support/contradict/unknown with evidence ids |

`svaf_query` uses MCP structured output so `claims[].citations[]` is machine-checkable, not JSON-in-text.

If no LLM provider is configured, `svaf_query` returns:

```json
{"status": "unavailable", "fallback": "svaf_search", "reason": "no_provider"}
```

Core search/seek/coverage/zoom remain usable without a provider. Tests use a replay/fake provider.

Existing `svaf_summarize_video`, `svaf_search_video`, `svaf_seek_video`, `svaf_list_scenes`, `svaf_to_prompt`, `svaf_list_cached` stay backward-compatible.

### 6.2 Resources

Use MCP resources for read-only context, not only tools:

- `svaf://{index_id}/manifest`
- `svaf://{index_id}/coverage` — summary; range/gaps via `svaf_coverage` tool
- `svaf://{index_id}/timeline/{from_ms}-{to_ms}`
- `svaf://{index_id}/events/{n}`
- `svaf://{index_id}/frame/{ts}` — real image blob, or `svaf_frame` tool if the client cannot render blobs
- `svaf://{index_id}/track/{track_id}`

**Current MCP reality:** `resources/subscribe` is removed as of protocol `2026-07-28`; `Client.subscribe_resource` is deprecated/2025-era. Do not build ingest progress on it. Use a `progressToken` with `notifications/progress` for ingest; use `subscriptions/listen` only when the negotiated protocol supports it. If not supported, poll `svaf_status`.

**Pagination:** timeline/coverage have a 50–100 row default and `next_cursor`. URI templates cannot carry query params reliably; use path ranges or a tool for pagination.

**`index_id` safety:** allowlist `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`; reject Windows reserved names (`CON`, `NUL`, `COM1`…), trailing dots/spaces, ADS (`:`), case-insensitive collisions; resolve `(SVAF_DIR / f"{index_id}.svaf").resolve().is_relative_to(SVAF_DIR.resolve())`. Test `../`, `..\\`, reserved names, and symlinks/junctions.

### 6.3 Query planner

0. Check provider availability; if absent, return `unavailable` + search fallback.
1. Parse question: entities, time ranges, modalities.
2. Hybrid retrieval: FTS5 lexical (normalized `text_norm`) + optional vector + time filters.
3. Graph expansion: entities/relations/events.
4. Evidence assembly with provenance.
5. Optional `zoom` on the top 1–3 missing/ambiguous moments, under a budget.
6. Claim decomposition: one claim per assertion; attach citations per claim.
7. Verifier thresholds: support/contradict/unknown; drop unsupported claims or mark them unknown; never emit uncited prose.
8. Answer with `claims[]`, `gaps[]`, `coverage_in_range`, `retrieved[]`, `source_status`.

### 6.4 Compactness strategy

- Source pixels are never duplicated; only pointers + hashes.
- Timestamps are integers; exports delta-encode.
- Strings are interned; entities deduplicated (`UNIQUE(kind, name_norm)`).
- OCR is stored as text tracks, not per-frame copies.
- Object/face detections are **tracks + keyframes**, not per-frame rows.
- Embeddings optional, int8-quantized, only selected observations.
- Thumbnails optional, content-addressed, on demand.
- The LLM gets an evidence bundle, never the whole DB.
- Projection has explicit levels (`micro|meso|macro`) and `omitted_intervals`; never silently truncate and call it complete.
- Timeline/coverage/search default to pagination; full dumps are CLI-only.

Targets to benchmark, not promises: index < 1–2% of source size without thumbnails; 45-minute projection < 25k tokens; local query < 2s for indexed search. At 3 h/10k intervals, use meso/macro projection by default; a 500k-token JSON dump is not a projection.

---

## 7. Build roadmap

Later waves are milestones. Detail them only when the prior wave is green; planning every task now would be speculation.

### Phase 0 — Freeze, simulate, benchmark (before code)

Deliverables:

- ontology + revised schema frozen (this document);
- **synthetic truth harness spec** (`tests/fixtures/gen_synthetic.py`) before Task 3: ffmpeg `lavfi` + `drawtext` with known cuts, speakers, Vietnamese/English text (including `đ` and tone pairs), silence, music/SFX, no-text scenes, plus a truth JSON;
- benchmark corpus: HourVideo, LongVideoBench, MLVU, LVBench, VideoRAG LongerVideos + 5–10 Vietnamese clips;
- v1.0.1 baseline: token count, ingest time, storage size, query latency;
- cost model: `max_cost_usd`, `max_frames`, `dry_run` estimates per profile;
- security policy: URL/local allowlists, max bytes/duration, protocol whitelist, private-IP block, uploads off, loopback MCP.

Acceptance: `docs/BENCHMARK.md` + synthetic truth JSON exist; `svaf doctor` has a spec.

### Phase 0.5 — “12:35” vertical slice (product proof)

Before storage, prove the AI-user contract on a hand-authored truth index:

- `python/svaf_answer.py` — deterministic extractive answer over an existing `.svaf.json`/store fixture; no LLM required.
- `test/test_answer_contract.py` — question at 12:35 returns a claim with exact quote, observation id, coverage-in-range, and `unknown` when no evidence.
- `tests/fixtures/truth_1235.json` — known speech/visual/OCR at 12:35, 12:00–13:00 context, a gap at 12:40–12:42.

Acceptance: the answer is structurally per-claim, cites the exact quote, and reports the gap. This is the smallest demo that proves “AI knows 12:35”, before any extractor or storage work.

### Phase 1 — Storage foundation (Wave 1; executable below)

Deliverables:

- `SVAFStore` SQLite lifecycle with `PRAGMA user_version`, `runs`, intervals, observations, evidence, tracks, coverage segments;
- provenance and `open()` ≠ `verify()`;
- WAL checkpoint/`VACUUM INTO` pack + sidecar handling;
- v1 import/export with full-document fixtures;
- CLI `store-*`;
- MCP resources for manifest/coverage/timeline (paginated, safe `index_id`).

Acceptance: all Wave 1 tests green; v1 round-trip equality for covered fields; synthetic truth harness passes; `svaf://` resources readable by an MCP client; no false `complete`.

### Phase 2 — Primitive extractors

Milestones:

- word-level ASR with **VAD/10-minute chunking** for API upload limits; reassemble offsets;
- diarization (pyannote, optional HF token) with `overlap`, `speaker_candidates`, per-segment language ID, hotwords/`initial_prompt`;
- embedded/sidecar subtitle ingestion with priority over OCR and dedupe by text/time;
- OCR track merging (text + bbox + start/end), language/model metadata, **sampling ratio recorded in coverage**, not “one midpoint = complete”;
- real shot detection (PySceneDetect/TransNetV2), not only I-frame subsampling;
- audio events (PANNs/CLAP, optional);
- object/face detection + tracking as tracks + keyframes (YOLO/ByteTrack or SAM 2, optional);
- metadata/chapters/subtitles.

Acceptance: each extractor writes observations + evidence + coverage; `partial` reflects sampling; missing optional deps produce `skipped`, not crashes; API transcription works on a 45-minute file via chunking.

### Phase 3 — Fusion and graph

Milestones:

- `events` + `event_observations` fusion across modalities;
- canonicalization/dedupe (`2000` / `2,000` / "two thousand");
- entity extraction with `UNIQUE(kind, name_norm)`;
- relation extraction with evidence; reification for reported speech;
- structured claims + `claim_evidence(stance)`;
- hierarchical summaries (micro/meso/macro) with `run_id` and evidence links;
- optional LLM-assisted graph builder behind a provider interface.

Acceptance: every relation/claim has evidence; graph queries return timestamps; no orphan entities; claims are structurally verifiable.

### Phase 4 — Query, zoom, verify

Milestones:

- hybrid search (FTS5 normalized `text_norm` + optional sqlite-vec);
- provider interface + no-key behavior + replay/fake provider for tests;
- query planner, per-claim citations, `coverage_in_range`, `retrieved[]`;
- `svaf_zoom` with explicit params, cache, cost budget, idempotency;
- `svaf_verify`, `svaf_clip`, `svaf_chapters`;
- MCP tools + resources, structured output, pagination.

Acceptance: 20-question benchmark with per-claim citations; zero uncited claims; verifier returns unknown when evidence is insufficient; Recall@10/MRR computable.

### Phase 5 — Evaluation and tuning

Metrics:

- coverage per layer (segments, gaps, sampling ratio);
- retrieval Recall@10 / MRR;
- QA accuracy + citation correctness + unsupported-claim rate;
- index bytes/minute;
- ingest time and query latency;
- token count of projection by level;
- cost per profile.

Corpora: synthetic truth, HourVideo, LongVideoBench, MLVU, LVBench, VideoRAG LongerVideos, 5–10 Vietnamese clips. Acceptance thresholds are hypotheses until measured. Do not publish “97–99%” as a v2 guarantee; report measured numbers.

### Phase 6 — Packaging and release

- `svaf doctor` (ffmpeg, models, HF token, disk, GPU), `--offline`, `SVAF_MODEL_DIR`;
- optional extras: `audio`, `visual`, `full`;
- v1 → v2 migration command and schema upgrade path;
- cross-video library is explicitly **out of scope for v2.0** (document it; don't imply it via `list_cached`);
- docs, changelog, version;
- CI on Linux + Windows;
- release artifacts; no push without explicit authorization.

---

## 8. Wave 1 — executable TDD plan (simulation-revised)

**Goal:** add the v2 storage foundation with a coverage ledger that is a real measurement, provenance that is reproducible, a lossless-enough v1 bridge, safe MCP resources, and a synthetic truth harness.

**Files:**

- `python/svaf_store.py` — schema/lifecycle/runs/intervals/observations/evidence/coverage.
- `python/svaf_v1_compat.py` — v1 JSON ↔ store.
- `python/svaf_cli.py` — `store-info`, `store-coverage`, `store-export`, `store-import`.
- `python/svaf_mcp_server.py` — three resource templates.
- `tests/fixtures/gen_synthetic.py` + `truth_small.json` — synthetic ground truth.
- `test/test_synthetic_truth.py`, `test/test_store.py`, `test/test_coverage.py`, `test/test_v1_compat.py`, `test/test_cli_store.py`, `test/test_mcp_resources.py`.
- `.gitignore` — `*.svaf`, `*.svaf-wal`, `*.svaf-shm`, `*.svaf.frames/`.
- `README.md`, `docs/ARCHITECTURE.md` — v2 storage docs.

**Global constraints:** Python 3.10+; stdlib SQLite only; no new required package; integer ms; half-open intervals; v1 `.svaf.json` unchanged; MCP `index_id` allowlisted; no fabricated duration; no `integrity_check` on every open.

**Review focus:** corrupt/partial DB, time boundaries and slop, coverage partition math, v1 full-document fidelity, MCP traversal/reserved names, 3 h/10k pagination.

---

### Task 0 — Synthetic truth harness (before coverage)

**Files:** `tests/fixtures/gen_synthetic.py`, `tests/fixtures/truth_small.json`, `test/test_synthetic_truth.py`

**Interfaces:**

```python
def generate(out_dir: Path, *, duration_ms: int = 90_000) -> dict: ...
# returns truth: {"cuts": [...], "texts": [...], "speech": [...], "silence": [...], "duration_ms": 90000}
```

Generate with ffmpeg `lavfi`:

- `testsrc2` video with known hard cuts,
- `drawtext` windows containing Vietnamese/English text, including `đ` and tone pairs (`ma/má/mà`),
- `sine` speech-like tone segments and silence,
- no-text and no-audio scenes.

- [ ] **Step 1: Failing test**

```python
def test_synthetic_truth_covers_duration(tmp_path):
    truth = generate(tmp_path, duration_ms=9000)
    assert (tmp_path / "synthetic.mp4").exists()
    assert truth["duration_ms"] == 9000
    assert truth["cuts"][0] == 0
    assert truth["texts"][0]["text"]
```

- [ ] **Step 2: Watch fail** — `pytest -q test/test_synthetic_truth.py::test_synthetic_truth_covers_duration` → `ModuleNotFoundError`.
- [ ] **Step 3: Implement** generator; skip with explicit reason if ffmpeg missing.
- [ ] **Step 4: Verify** — same command → PASS.
- [ ] **Step 5: Commit** — `test: add synthetic Vietnamese truth harness`.

---

### Task 1 — Schema, create/open, integrity, runs

**Interfaces:**

```python
SCHEMA_VERSION = 2

class StoreError(Exception): ...

class SVAFStore:
    @classmethod
    def create(cls, db_path: Path, *, source_path: str,
               duration_ms: int | None,
               duration_source: str = "unknown",
               source_sha256: str | None = None,
               fps: float | None = None,
               width: int | None = None,
               height: int | None = None) -> "SVAFStore": ...
    @classmethod
    def open(cls, db_path: Path) -> "SVAFStore": ...
    @property
    def schema_version(self) -> int: ...       # PRAGMA user_version
    @property
    def meta(self) -> dict[str, str]: ...
    def verify(self) -> bool: ...               # full integrity_check, opt-in
    def close(self) -> None: ...                # idempotent
    def __enter__(self) -> "SVAFStore": ...
    def __exit__(self, *exc) -> None: ...
```

- [ ] **Step 1: Failing test**

```python
def test_create_open_and_user_version(tmp_path):
    db = tmp_path / "episode.svaf"
    with SVAFStore.create(db, source_path="video.mp4", duration_ms=9000) as store:
        assert store.schema_version == 2
        assert int(store.meta["duration_ms"]) == 9000
        assert store.verify() is True
    with SVAFStore.open(db) as store:
        assert store.meta["source_path"] == "video.mp4"
```

- [ ] **Step 2: Watch fail** — missing module.
- [ ] **Step 3: Implement** revised schema: `user_version`, `runs`, `tracks`, `events`, `claim_evidence`, `coverage_segments`; no vector DDL; `open()` runs `quick_check` and header checks only; `verify()` runs full `integrity_check`; sidecars ignored; WAL checkpoint/`VACUUM INTO` helper `pack(dest)`; mirror `source_path`, `duration_ms`, `duration_source`, `source_sha256` into `meta` for quick access (media remains the source of truth).
- [ ] **Step 4: Verify** — test → PASS; add future-schema and corrupt-DB tests.
- [ ] **Step 5: Commit** — `feat(store): add v2 schema, runs and integrity lifecycle`.

---

### Task 2 — Runs, intervals, observations, evidence

**Interfaces:**

```python
@dataclass(frozen=True)
class EvidenceRef:
    modality: str
    t_start_ms: int
    t_end_ms: int
    frame_ms: int | None = None
    frame_sha256: str | None = None
    coord_space: str | None = None
    bbox: list[list[float]] | None = None
    track_id: str | None = None

@property
def media_id(self) -> int: ...

def create_run(self, *, profile: str, config: dict) -> int: ...
def finish_run(self, run_id: int, status: str, *, cost_usd: float | None = None) -> None: ...
def add_interval(self, start_ms: int, end_ms: int, *, run_id: int,
                 parent_id: int | None = None, kind: str = "shot",
                 level: int = 0) -> int: ...
def add_observation(self, interval_id: int | None, *, media_id: int,
                    run_id: int, raw_t_start_ms: int, raw_t_end_ms: int,
                    modality: str, kind: str, payload: dict,
                    confidence: float, confidence_kind: str,
                    extractor: str, extractor_version: str,
                    time_precision: str = "range",
                    model: str | None = None, model_hash: str | None = None,
                    prompt_hash: str | None = None,
                    evidence: list[EvidenceRef] | None = None) -> int: ...
def observations(self, interval_id: int | None = None, *,
                 modality: str | None = None, limit: int = 100,
                 offset: int = 0) -> list[dict]: ...
def evidence_for(self, observation_id: int) -> list[dict]: ...
```

- [ ] **Step 1: Failing test** — word at 12:35 crossing a 250 ms boundary is clamped but `raw_t_*` preserved; two evidence rows link; point OCR allowed; impossible raw range quarantined.
- [ ] **Step 2: Watch fail** — missing methods.
- [ ] **Step 3: Implement** `boundary_slop_ms` clipping, many-to-many `observation_evidence`, run/media/source hashes, `coord_space`/frame hash, status/supersedes.
- [ ] **Step 4: Verify** — `pytest -q test/test_store.py` → PASS.
- [ ] **Step 5: Commit** — `feat(store): add runs, intervals, observations and provenance`.

---

### Task 3 — Coverage segments that are a real measurement

**Interfaces:**

```python
LAYERS = ("speech", "text", "visual", "audio", "metadata", "graph")
STATUSES = ("missing", "partial", "complete", "empty", "skipped", "error")

def add_coverage_segment(self, *, run_id: int, layer: str,
                         t_start_ms: int, t_end_ms: int, status: str,
                         sampled_ms: int = 0, observations_n: int = 0,
                         reason: str | None = None,
                         confidence: float | None = None) -> None: ...
def coverage_summary(self) -> dict: ...
def coverage_gaps(self, layer: str | None = None, *,
                  limit: int = 100, cursor: str | None = None) -> dict: ...
def coverage_in_range(self, start_ms: int, end_ms: int,
                      layer: str | None = None) -> dict: ...
```

- [ ] **Step 1: Failing tests**

```python
# test helper: _store_with_media(tmp_path, duration_ms) creates the DB + media + a ready run.
def test_coverage_partition_and_gaps(tmp_path):
    store = _store_with_media(tmp_path, duration_ms=9000)
    run = store.create_run(profile="fast", config={})
    store.add_coverage_segment(run_id=run, layer="speech", t_start_ms=0, t_end_ms=9000,
                               status="partial", sampled_ms=4500)
    store.add_coverage_segment(run_id=run, layer="text", t_start_ms=0, t_end_ms=4000,
                               status="empty", observations_n=0)
    store.add_coverage_segment(run_id=run, layer="text", t_start_ms=4000, t_end_ms=9000,
                               status="missing")
    assert store.coverage_summary()["speech"]["ratio"] == pytest.approx(0.45)
    assert store.coverage_summary()["text"]["ratio"] == pytest.approx(4000 / 9000)
    assert store.coverage_gaps("text")["gaps"] == [
        {"t_start_ms": 4000, "t_end_ms": 9000, "status": "missing"}
    ]
```

- [ ] **Step 2: Watch fail** — missing `add_coverage_segment`.
- [ ] **Step 3: Implement** merge/clip; `skipped` excluded; `empty` counts covered; `partial` uses `sampled_ms/segment_ms` capped 0.9; no-row = missing; gaps merged/clipped/paginated; 1 s zoom is a segment.
- [ ] **Step 4: Verify** — `pytest -q test/test_coverage.py` → PASS.
- [ ] **Step 5: Commit** — `feat(store): add segment-based coverage ledger`.

---

### Task 4 — v1 bridge with real-fixture fidelity

**Files:** `python/svaf_v1_compat.py`, `test/test_v1_compat.py`, `test/fixtures/v1_edge_cases.json`

**Interfaces:**

```python
def import_v1(json_path: Path, db_path: Path) -> SVAFStore: ...
def export_v1_json(self, path: Path) -> Path: ...
```

**Fixture must include:** delta events, zero-length event, event beyond `duration_ms`, duplicate `t_start`, point OCR (`text.observations`), `visual.motion_intensity`, `visual.onscreen_text`, `source.*`, `manifest.*`, UTF-8 Vietnamese.

- [ ] **Step 1: Failing test** — full parsed-document equality for covered fields; deltas preserved; zero-length/out-of-range clamped + warned; duplicate OCR deduped; source/manifest fields round-trip; `v2→v1` explicitly lossy for tracks/words.
- [ ] **Step 2: Watch fail** — missing module.
- [ ] **Step 3: Implement** deterministic ordering; `v1_extra`; manifest recomputation; `encoding="utf-8"`, `ensure_ascii=False`; level-0 projection + `omitted_intervals`.
- [ ] **Step 4: Verify** — `pytest -q test/test_v1_compat.py` → PASS.
- [ ] **Step 5: Commit** — `feat(store): bridge v1 JSON with full-document fidelity`.

---

### Task 5 — CLI `store-*`

**Interfaces:**

- `store-info <db>` → `{schema_version, media, counts, coverage_summary}`
- `store-coverage <db> [--layer L] [--limit N] [--cursor C]`
- `store-export <db> <json_path>` → `{status, path, omitted_intervals}`
- `store-import <json_path> <db_path>` → `{status, path, schema_version, warnings}`

- [ ] **Step 1: Failing tests** — happy path + missing/corrupt DB exit ≠ 0 with `{"status":"error"}`; pagination.
- [ ] **Step 2: Watch fail** — argparse invalid choice.
- [ ] **Step 3: Implement**; keep v1 commands byte-compatible.
- [ ] **Step 4: Verify** — `pytest -q test/test_cli_store.py` → PASS.
- [ ] **Step 5: Commit** — `feat(cli): add store commands with error contracts`.

---

### Task 6 — MCP resources (safe, paginated, no subscription)

**Interfaces:**

```python
@mcp.resource("svaf://{index_id}/manifest", mime_type="application/json")
def resource_manifest(index_id: str) -> str: ...

@mcp.resource("svaf://{index_id}/coverage", mime_type="application/json")
def resource_coverage(index_id: str) -> str: ...

@mcp.resource("svaf://{index_id}/timeline/{from_ms}-{to_ms}", mime_type="application/json")
def resource_timeline(index_id: str, from_ms: int, to_ms: int) -> str: ...
```

- `index_id` allowlist + `resolve().is_relative_to(SVAF_DIR.resolve())`; reject `..`, separators, reserved names, ADS, trailing dots/spaces.
- No `resources/subscribe`; use progress notifications for ingest; `subscriptions/listen` only when negotiated.
- `SVAF_DIR` read at call time; no import-time caching.
- Timeline/coverage default 50–100 rows; `next_cursor`.

- [ ] **Step 1: Failing tests** — templates list; read manifest/coverage; traversal/reserved names rejected; pagination; no subscription call.
- [ ] **Step 2: Watch fail** — no resources.
- [ ] **Step 3: Implement**; return JSON, close store in `finally`; `frame` is a separate tool/blob (later task).
- [ ] **Step 4: Verify** — `pytest -q test/test_mcp_resources.py` → PASS.
- [ ] **Step 5: Commit** — `feat(mcp): expose safe paginated v2 resources`.

---

### Task 7 — Docs, full suite, ledger, review

- [ ] Update `README.md`/`docs/ARCHITECTURE.md`: `.svaf` vs `.svaf.json`, coverage semantics, `store-*`, resources, WAL sidecars, v2→v1 lossiness, synthetic harness.
- [ ] `pytest -q` full suite; `compileall`; `git status`.
- [ ] Ledger at `docs/superpowers/sdd/svaf-v2/progress.md` (tracked; do not rely on gitignored `.superpowers/`).
- [ ] Fresh review with this blueprint + Review Focus; fix Critical/Important once.
- [ ] Commit — `docs: document v2 storage and coverage`.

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
Ledger: docs/superpowers/sdd/svaf-v2/progress.md (committed)

Task 1 — <sha> | schema/lifecycle | `pytest ...` → pass
Ruling: <decision> — <why> — <cost if wrong>
```

### 9.4 Reviewer prompt essentials

- Read the blueprint and the diff.
- Verify plan alignment, time boundaries/slop, coverage partition math, evidence/provenance, v1 full-document fidelity, MCP URI/reserved-name safety, pagination at 3 h/10k, tests vs mocks.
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

- HourVideo, LongVideoBench, MLVU, LVBench, VideoRAG LongerVideos.
- TStar / LV-Haystack for “find the moment” temporal retrieval.
- 5–10 Vietnamese clips with speech, on-screen text (`đ`, tones), and scene changes.
- Synthetic truth harness: no audio, no text, fast cuts, static slides, overlapping speech, music/SFX.

### 11.2 Metrics

| Metric | Definition |
|---|---|
| Coverage | per layer from time segments: complete/empty/partial/skipped/missing/error, sampling ratio, merged gap count |
| Retrieval | Recall@10, MRR for text/visual/audio queries; temporal IoU |
| QA | accuracy, per-claim citation correctness, unsupported-claim rate |
| Compactness | index bytes per minute, projection tokens by level |
| Performance | ingest time, query latency, zoom latency |
| Cost | optional model calls per minute, per profile |

### 11.3 Acceptance hypotheses (validate, do not promise)

- Speech coverage ≥ 98% when audio exists.
- Text coverage ≥ 90% of text-likely **segments** in `balanced`/`max`, with sampling ratio recorded.
- Visual coverage ≥ 60% of segments in `max`.
- Recall@10 ≥ 0.8 for text queries, ≥ 0.6 for visual queries.
- Zero claims without citations in the answer-contract test; verifier returns `unknown` when evidence is insufficient.
- Index ≤ 2% of source bytes without thumbnails, using tracks + keyframes.
- Local indexed query < 2s for a 45-minute video; `open()` does not full-scan a 300 MB DB.
- At 3 h/10k intervals, default projection is meso/macro and reports `omitted_intervals`.

These are targets for Phase 5, not claims for v2.0 until measured.

---

## 12. Risks and mitigations

| Risk | Mitigation |
|---|---|
| “Everything” scope creep | Coverage ledger + ontology boundary; unmodeled detail via zoom |
| Coverage overclaim (sampling called complete) | Segment ledger with `partial`, `sampled_ms`, `empty` vs `failed`; synthetic truth tests |
| Cost explosion | Profiles + adaptive scheduler + budgets + `dry_run` |
| Model drift | Extractor/model/prompt hashes + `run_id` on every observation |
| OCR/ASR false confidence | `confidence_kind` + calibration + evidence + verifier |
| API transcription upload limit | VAD/10-minute chunking + offset reassembly |
| sqlite-vec pre-v1 | Optional, separate guarded DDL, behind an interface |
| Corrupt/partial DB | WAL, transactions, `open()` quick check, `verify()` full check, `runs.status=building` |
| v1 breakage | Separate modules, full-fixture import/export, unchanged tools, explicit v2→v1 lossiness |
| MCP protocol churn | No `resources/subscribe`; progress notifications; feature-detect `subscriptions/listen` |
| URL/path abuse | Allowlists, protocol whitelist, max bytes/duration, private-IP block, uploads off |
| Vietnamese FTS misses `đ`/homographs | `text_norm` (`đ→d`, tone strip) + `unicode61`; test tone pairs |
| Privacy | Local by default; loopback MCP; redaction option; `.svaf` as sensitive as source |
| GPU availability | Heavy extractors optional; core works CPU-only |

---

## 13. Open questions (decide in Phase 0)

1. **Decided:** FTS5 uses `unicode61` over a normalized `text_norm` column (`đ→d`, optional tone strip); trigram only as a secondary substring index.
2. Thumbnails in SQLite blobs vs sidecar directory.
3. First optional extractor: speech diarization vs OCR tracking vs object tracking.
4. Embedding model(s) and dimensions; int8 quantization policy.
5. Graph extraction: deterministic rules vs LLM-assisted; provider interface.
6. Benchmark acceptance thresholds and release gate.
7. **Decided:** single `.svaf` + `.svaf.frames/` sidecar; WAL sidecars are expected; use `pack()`/`VACUUM INTO` for portability; a directory bundle waits for an `index_path()` abstraction.
8. Vietnamese OCR/ASR model choice and license (RapidOCR default vs VietOCR/PhoWhisper).
9. Whether `svaf_query` ships with a provider adapter or remains search-only in v2.0.

---

## 14. References

- VideoRAG — graph-based textual knowledge + multimodal context encoding: <https://arxiv.org/abs/2502.01549>
- VideoTree — query-adaptive hierarchical video representation: <https://arxiv.org/abs/2405.19209>
- VideoAgent — LLM agent selecting targeted frames: <https://arxiv.org/abs/2403.10517>
- Kubric — synthetic multi-object video with masks/depth/flow: <https://github.com/google-research/kubric>
- MCP Inspector — deterministic MCP testing: <https://github.com/modelcontextprotocol/inspector>
- HourVideo / LongVideoBench / MLVU / LVBench / TStar — long-video and temporal-search benchmarks: <https://github.com/vision-x-nyu/hourvideo>, <https://github.com/longvideobench/LongVideoBench>, <https://github.com/JUNJIE99/MLVU>, <https://github.com/zai-org/LVBench>, <https://github.com/mll-lab-nu/TStar>
- NVIDIA video search and summarization — production reference: <https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization>
- WhisperX — word-level timestamps + diarization: <https://github.com/m-bain/whisperX>
- pyannote.audio — speaker diarization: <https://github.com/pyannote/pyannote-audio>
- PANNs inference — audio tagging + sound event detection: <https://github.com/qiuqiangkong/panns_inference>
- SAM 2 — promptable video segmentation/tracking: <https://github.com/facebookresearch/sam2>
- PySceneDetect / TransNetV2 — shot detection: <https://github.com/Breakthrough/PySceneDetect>, <https://github.com/soCzech/TransNetV2>
- sqlite-vec — vector search in SQLite: <https://github.com/asg017/sqlite-vec>
- VietOCR / PhoWhisper — Vietnamese OCR/ASR references: <https://github.com/pbcquoc/vietocr>, <https://github.com/VinAIResearch/PhoWhisper>
- MCP resources — templates, reads, subscriptions: <https://modelcontextprotocol.io/specification/2025-06-18/server/resources>
- OpenTimelineIO — editorial timeline interchange: <https://github.com/AcademySoftwareFoundation/OpenTimelineIO>

---

## 15. Simulation findings (2026-12-01)

A fresh-context tabletop simulation of a 45-minute Vietnamese video and a 3-hour/10k-interval case reviewed the blueprint against the v1 code, MCP 2.3.0, SQLite FTS5 and a real 9 s `.svaf.json`.

**Verdict:** *Sound with changes — not ready for Wave 1 as originally written.* The core ruling (facts + pointers + gaps) and the coverage primitive are right. The failure modes below are why this document was revised to v1.1.

### First failures in a literal 45-minute run

1. I-frame subsampling merges fast cuts into ~18 s mega-scenes.
2. OCR samples only shot midpoints (~27% of shots at 45 min) but would claim `text: complete`.
3. API transcription uploads an 86 MB WAV for 45 min; the endpoint limit is ~25 MB, then silently falls back.
4. pyannote is gated; a clean machine gets a 401 without `svaf doctor`.
5. Coverage overstates speech/text because it is interval-keyed and, on v1 import, derives from “field present”.
6. Real v1 files with zero-length/out-of-range events fail to import.

### Must-fix list (now folded in)

1. `runs` table + `run_id` everywhere; `building`/`ready` atomic flip.
2. Coverage as **time segments**, with `empty` vs `complete`, `skipped` excluded, sampled-ratio partial credit, merged/clipped/paginated gaps.
3. Provenance: source hash, media id, run id, model/prompt hash, bbox coord space, frame hash, confidence kind, supersession.
4. Per-claim citations with quotes and observation ids; `coverage_in_range`, `retrieved[]`, no-provider contract.
5. v1 fixtures for delta, zero-length, out-of-range, duplicate start, point OCR, motion, source/manifest, UTF-8; v2→v1 is lossy.
6. Storage hardening: `user_version`, `open()` ≠ `verify()`, WAL pack/checkpoint, sidecar gitignore, busy timeout, single-writer.
7. Vietnamese FTS: `text_norm` (`đ→d`, tone strip) + `unicode61`; trigram only as secondary; external-content FTS or `contentless_delete=1`.
8. MCP: no `resources/subscribe`; pagination; `index_id` allowlist/reserved names; frame as tool/blob; structured output.
9. Security defaults: allowlisted URLs/local paths, max bytes/duration, protocol whitelist, private-IP block, uploads off, loopback MCP.
10. Synthetic truth harness before Task 3: known cuts, speakers, Vietnamese text (`đ`, tones), silence, music/SFX, no-text scenes, truth JSON.

### What the simulation says is still right

- The source video is the pixel store; the index is facts + pointers + gaps.
- Coverage is the right contract for “literal everything”.
- SQLite is the right default at 45 min; it is marginal at 3 h unless detections are tracks + keyframes, projection is hierarchical, and reads are paginated.
- The core should stay stdlib-only; heavy extractors are optional.

---

## 16. GitHub repo research for simulation and build

Star counts are approximate as of 2026-12-01; verify license and maintenance before adopting.

### Best simulation harnesses

| Repo | Why it matters |
|---|---|
| [`google-research/kubric`](https://github.com/google-research/kubric) (~2.9k) | Synthetic multi-object videos with instance masks, depth, optical flow and object metadata. Best ground truth for object tracks, coverage and zoom. Needs Docker/Blender; on Windows use a pre-generated MOVi subset or the ffmpeg synthetic harness. |
| [`modelcontextprotocol/inspector`](https://github.com/modelcontextprotocol/inspector) (~11.4k) | Deterministic CLI/web/TUI testing for MCP servers; connect → list → call → assert; ideal for tool/resource schemas, errors and pagination. |
| [`MCPJam/inspector`](https://github.com/MCPJam/inspector) (~2.3k) | MCP testing/eval/tracing platform; useful for agent-level traces and evals. |
| [`allenai/ai2thor`](https://github.com/allenai/ai2thor) (~1.8k) | Interactive 3D visual AI simulator with known object positions/actions; heavier than Kubric, useful for indoor/action simulation. |
| [`NVIDIA/synthda`](https://github.com/NVIDIA/synthda) | Synthetic human-action video generation; optional for action coverage. |

### Long-video understanding / RAG references

| Repo | Why it matters |
|---|---|
| [`HKUDS/VideoRAG`](https://github.com/HKUDS/VideoRAG) (~3.5k) | Graph-based textual knowledge + multimodal context encoding; LongerVideos benchmark. Reference architecture, not a dependency. |
| [`microsoft/DeepVideoDiscovery`](https://github.com/microsoft/DeepVideoDiscovery) (~429) | Deep-research-style agent for extra-long video; query-planner reference. |
| [`mll-lab-nu/TStar`](https://github.com/mll-lab-nu/TStar) (~99) | Keyframe search + LV-Haystack temporal search benchmark; ideal for “find the moment” tests. |
| [`JUNJIE99/MLVU`](https://github.com/JUNJIE99/MLVU) (~268) | Multi-task long-video benchmark. |
| [`zai-org/LVBench`](https://github.com/zai-org/LVBench) (~159) | Extreme long-video benchmark. |
| [`NVIDIA-AI-Blueprints/video-search-and-summarization`](https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization) (~2k) | Production reference for VLM/RAG/MCP video analytics; compare architecture, not copy. |

### Scene graph / event structure

| Repo | Why it matters |
|---|---|
| [`yrcong/STTran`](https://github.com/yrcong/STTran) (~213) | Dynamic video scene graph generation; relation schema reference. |
| [`MCG-NJU/TRACE`](https://github.com/MCG-NJU/TRACE) (~60) | Video scene graph generation with temporal context. |
| [`LilyDaytoy/OpenPVSG`](https://github.com/LilyDaytoy/OpenPVSG) (~104) | Panoptic video scene graph benchmark. |
| [`PolyX-Research/Response-G1`](https://github.com/PolyX-Research/Response-G1) (~239) | Streaming video scene graph modeling. |

### Extractors and storage

| Repo | Why it matters |
|---|---|
| [`m-bain/whisperX`](https://github.com/m-bain/whisperX) (~26k) | Word-level timestamps + diarization; fixes the “12:35 exactly” requirement. |
| [`pyannote/pyannote-audio`](https://github.com/pyannote/pyannote-audio) (~10.9k) | Speaker diarization, overlap handling. |
| [`qiuqiangkong/panns_inference`](https://github.com/qiuqiangkong/panns_inference) | Audio tagging + sound event detection. |
| [`facebookresearch/sam2`](https://github.com/facebookresearch/sam2) (~20k) | Promptable video segmentation/tracking. |
| [`asg017/sqlite-vec`](https://github.com/asg017/sqlite-vec) (~8.3k) | Vector search in SQLite; optional, pre-v1. |
| [`Breakthrough/PySceneDetect`](https://github.com/Breakthrough/PySceneDetect) | Real shot detection, already a v1 dependency. |
| [`soCzech/TransNetV2`](https://github.com/soCzech/TransNetV2) | Strong shot-boundary detection; optional. |

### Vietnamese-specific

| Repo | Why it matters |
|---|---|
| [`pbcquoc/vietocr`](https://github.com/pbcquoc/vietocr) | Diacritic-heavy Vietnamese OCR reference. |
| [`VinAIResearch/PhoWhisper`](https://github.com/VinAIResearch/PhoWhisper) | Vietnamese ASR; verify license and model size. |
| `undertheseanlp/underthesea`, `vncorenlp/VnCoreNLP` | Vietnamese normalization/segmentation references. |

### Recommended pre-build simulation kit

1. **Kubric** (or MOVi subset) for object/track ground truth; **ffmpeg synthetic harness** for Windows-local CI without Docker.
2. **MCP Inspector CLI** for every tool/resource contract, pagination and traversal test.
3. **TStar / LV-Haystack** for temporal retrieval; **MLVU / LVBench / HourVideo / LongVideoBench** for QA.
4. **VideoRAG / DeepVideoDiscovery / NVIDIA VSS** as architecture references, not dependencies.
5. **WhisperX / pyannote / PANNs / SAM 2 / sqlite-vec** as optional extractor/index extras.

---

## 17. Appendix A — Example `.svaf` manifest and coverage

```json
{
  "schema_version": 2,
  "svaf_id": "a1b2c3d4e5f60718",
  "source_path": "episode.mp4",
  "source_sha256": "…",
  "duration_ms": 2700000,
  "created_at": "2026-12-01T00:00:00Z",
  "counts": {"intervals": 312, "observations": 18420, "coverage_segments": 1872}
}
```

```json
{
  "layers": {
    "speech": {"eligible_ms": 2700000, "complete_ms": 2646000,
               "empty_ms": 0, "partial_credit_ms": 48600,
               "skipped_ms": 0, "missing_ms": 5400, "ratio": 0.99},
    "text":   {"eligible_ms": 2700000, "complete_ms": 1917000,
               "empty_ms": 0, "partial_credit_ms": 291600,
               "skipped_ms": 0, "missing_ms": 459000, "ratio": 0.77},
    "visual": {"eligible_ms": 2700000, "complete_ms": 945000,
               "empty_ms": 0, "partial_credit_ms": 972000,
               "skipped_ms": 0, "missing_ms": 675000, "ratio": 0.55}
  },
  "gaps": [
    {"t_start_ms": 610000, "t_end_ms": 640000, "layer": "text", "status": "missing"}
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
- **Coverage** — per time segment/layer status: missing, partial, complete, empty, skipped, error.
- **Run** — one ingest attempt with its own profile, config, model versions and status; observations/coverage reference it.
- **Segment** — a time range in the coverage ledger; a 1 s zoom can add a segment without rewriting scene intervals.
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
