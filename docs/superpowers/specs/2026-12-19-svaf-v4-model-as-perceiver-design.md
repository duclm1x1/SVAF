# SVAF v4 — Model-as-perceiver protocol and SVAF Runner — design (2026-12-19)

## Intent

SVAF's job is to let an AI model read a video with high accuracy and citations,
and to get **stronger as models get stronger**. Before v4, SVAF's heavy
perception lived in fixed local models (Whisper tiny, RapidOCR, PANNs Cnn14,
SpeechBrain ECAPA). That was a snapshot of 2024-era small models: it competed
with model progress instead of riding it, and the platform still lacked an
independent measure of the 80–90% accuracy goal.

v4 turns SVAF into a **protocol where the model is the perceiver** (the model is
the driver; SVAF is the license, road, gearbox and odometer):

- SVAF owns time, sensors, evidence, coverage, memory, retrieval and rules.
- The model looks, listens, reads and records observations with evidence.
- Heavy local extractors become optional **co-pilots** writing through the same
  protocol, never masquerading as model reading.

v4 ships **two parallel, first-class systems** that share only a data/sensor
substrate (store, evidence, coverage, digest, sensors, record/search/verify).
Each is independently usable and deployable:

- **System A — SVAF Protocol (harness-native)**: the user's agent harness
  (OpenCode, Claude Code, Gemini, …) drives its own model(s) through SVAF's
  MCP tools + CLI + driver skill. SVAF holds no model key and makes no model
  API calls.
- **System B — SVAF Runner ("call SVAF")**: SVAF itself is called (HTTP API /
  CLI) and runs the reading loop: it calls configured model APIs (scout,
  answer), orchestrates segment workers, records evidence and answers with
  citations. Opt-in only when explicitly configured with keys.

A "scout" concept is supported by **both** systems: either harness-spawned
subagents (A) or SVAF's own segment workers (B) can run a full-coverage pass
once and leave a complete map in the shared index.

## What v3.1 told us

- Fast local skeleton works: 12-minute audio source read ~26 s, deep ~41 s,
  deep+sound ~60 s; A/B vs pre-fast-read core: 2.84x full parity, 9.10x
  default; ASR words, speaker turns and PANNs events matched (100%, 100%,
  >= 99.5%). See `docs/FAST-READ-BENCHMARK.md` and `docs/FAST-READ-AB.md`.
- Scene-cut heuristics and low-res OCR diverge from the old core; fixed local
  models remain the ceiling of what SVAF itself can perceive.
- The v3.1 reader loop (`ingest -> read -> look/perceive`) is still SVAF-driven
  text evidence plus small local extractors. It does not hand raw frames/audio
  to the model as a general driver, does not record model perception as
  first-class evidence, and has no independent accuracy benchmark (existing
  fixtures are non-independent).
- The MCP surface has grown to 24 tools (many legacy); a smaller stable
  primitive set is needed for the model-as-perceiver contract.

## Approaches considered

- **A. Model-as-perceiver protocol (chosen for System A).** Model under its
  harness drives; SVAF supplies deterministic digest, sensors, evidence,
  coverage and record/verify protocol. Rides model capability growth.
- **B. Keep improving the local perception engine (v3.1 direction).** Faster
  local extractors; model only reads compact evidence. Rejected as the primary
  architecture: competes with improving models and caps understanding at local
  model quality. Kept only as optional co-pilot perceivers.
- **C. Hosted multi-tenant platform.** Library, accounts, quotas, billing,
  marketplace. Deferred: infrastructure before the per-video loop and
  independent accuracy are proven.
- **System B shape choices:** (i) one shared contract with B as merely an
  optional runner of A — rejected by the human; (ii) **two parallel systems
  sharing a substrate** (chosen): A and B are independent products with their
  own orchestration, surfaces, keys and deployment.
- **Load payload:** (a) default brief = text dossier + one overview contact
  sheet + one waveform, details on demand (chosen); (b) eagerly attach all
  per-shot sheets + transcript (rejected as default: linear context growth,
  cost per turn, anchoring on wrong ASR, dies on long videos; kept as an
  opt-in `rich` preset only).

## Goals / END (verifiable)

1. **System A protocol works without keys.** MCP + CLI expose the v4 canonical
   primitives `svaf_open`, `svaf_map`, `svaf_frames`, `svaf_audio`,
   `svaf_search`, `svaf_record`, `svaf_verify` plus scout coordination
   `svaf_scout_start`, `svaf_scout_claim`, `svaf_scout_finish`,
   `svaf_scout_status`. No model API call is made by any of them (network-free
   tests; no key env read except existing local/paid-co-pilot paths which stay
   explicit).
2. **Load packet default (a).** `svaf_open` builds a cached deterministic
   digest; `svaf_map` returns, within a token budget, a text dossier (identity,
   chapters, shots/pace, signals, text availability, coverage, gaps, next
   actions) plus one overview contact sheet with burned timecodes and one
   waveform/spectrogram image when the client accepts images. Detail sheets,
   individual frames, audio clips and local transcript/OCR are on-demand
   primitives (`svaf_frames`, `svaf_audio`, `svaf_search`). A `preset="rich"`
   opt-in may include per-segment sheets + transcript with a hard cap.
3. **No citation without exposure.** Every served media item (frame, sheet,
   audio clip, digest image) gets an `evidence_id`. `svaf_record` rejects any
   observation that does not cite valid `evidence_id`s served to the same run
   inside the cited span; accepted observations link to those evidence rows and
   pass existing verify/answer evidence checks.
4. **Honest coverage.** Exposure alone yields `partial` (sampled); `complete`
   or `empty` for a span requires a model record covering that span (or local
   perceiver record through the same path). Coverage records the perceiver
   (model id/version or local extractor); `svaf_map` always reports coverage,
   gaps and who perceived. Re-reading with another model accumulates without
   corrupting earlier provenance.
5. **Scout in both systems.** A deterministic planner splits an index into
   shot-aligned segments (default 60–120 s) with a persistent job + segment
   lease table: harness subagents (A) and SVAF workers (B) claim/complete the
   same way; no duplicate segment work; expired leases are reclaimable; jobs
   resume after restart; stopping at budget leaves explicit gaps, never fake
   `complete`. A completed scout yields a full map readable by either system.
6. **System B Runner works end-to-end.** CLI `svaf run <source> --question Q`
   and HTTP `POST /v1/read` do open → (scout if needed) → map → answer using
   configured model endpoint(s), returning a cited answer plus coverage, gaps,
   model id and usage/cost. `POST /v1/scout` + `GET /v1/jobs/{id}` run
   persistent background scouts; workers use only the fixed actions
   (map/frames/audio/search/record/complete) with hard round/token/media caps.
   Without configured provider keys, B refuses with a clear error and never
   makes a paid call. Offline tests use a mock OpenAI-compatible endpoint.
7. **Two systems are independent and interoperable.** A runs with no B env or
   service; B runs with no harness. An index created/supplemented by either is
   readable and extendable by the other (shared `.svaf` schema/evidence/
   coverage).
8. **Independent accuracy evaluation.** An evaluation harness + protocol with
   independently authored Q/A (expected answers + timestamp/evidence spans,
   authored without seeing outputs) across at least three video genres
   measures: answer accuracy, citation validity, coverage honesty (claims
   outside served/recorded evidence are penalised), tokens/cost/latency, per
   system (A, B) and per model. Target: full-loop answer accuracy >= 80% with
   100% valid citations and zero unexposed claims; existing fixtures are
   labelled non-independent until replaced.
9. **Compatibility.** Existing 250 tests keep passing; schema change is
   additive with automatic migration; all v3.1 MCP tools, CLI subcommands and
   local paths (`ingest-v2`, `depth=read|deep`, `look`, `perceive`,
   `svaf_read`, v1 pipeline) keep working; legacy tools stay documented as
   legacy.
10. **Performance envelope (dev machine, CPU-only):** `svaf_open` digest
    (probe + scan + signals + overview sheet + waveform) <= 15 s for a
    12-minute 720p source; `svaf_map` <= 2 s when digest is cached;
    `svaf_frames` batch/sheet <= 5 s; `svaf_audio` clip <= 3 s;
    `svaf_record` <= 1 s per batch; runner adds no measurable overhead beyond
    model latency.

## Non-goals / anti-goals

- System B is **not** a general agent framework: no arbitrary tools, code
  execution, web browsing or free-form planning; only the protocol actions,
  fixed prompts and hard caps.
- No paid model call by default anywhere; System A never holds keys or calls
  model APIs; System B refuses without explicit configuration.
- No pretending coverage: exposure is not `complete`; unexposed claims are
  rejected; no fabricated timestamps/evidence.
- No default "rich preload" of all sheets/transcript; no huge digests.
- No UI/dashboard/billing/multi-tenant accounts, no marketplace, no Docker
  hosting work in this wave.
- Do not remove or break v3.1 local pipeline/tools; local extractors stay
  optional co-pilots.
- Do not touch `SVAF - Github/`, the website, legacy root scripts, the v1
  pipeline, `svaf_ocr_densify.py` or `svaf_motion.py`.
- No new mandatory dependencies beyond what is installed (ffmpeg/ffprobe,
  `httpx`, `cv2`, Pillow, `mcp`); no new model downloads required for tests.
- Do not hard-code a single model vendor into the core protocol; provider
  adapters are a thin seam.

## Constraints

- Python 3.13 `.venv`; Windows dev machine; CPU-only torch/onnxruntime;
  ffmpeg/ffprobe on PATH; tests offline (no network, no paid calls; mock
  OpenAI-compatible HTTP server for Runner tests).
- `.svaf` remains the single index format. Schema version bumps additively
  (new tables/columns only) with automatic migration on open/create for
  existing v2 stores; v1 `.svaf.json` projection unchanged.
- Existing MCP HTTP auth (bearer `SVAF_MCP_TOKEN` / OAuth 2.1 resource server)
  protects the new Runner HTTP endpoints; loopback default preserved.
- Commits authored as `SVAF <svaf@local>` via `git -c ...`.
- Media only served to the model that the caller configured/selected; no
  implicit uploads or API calls.

## Decisions

### D1 — Two parallel systems, one substrate

- **Substrate (shared library, not orchestration):** `.svaf` store,
  evidence/exposure rows, coverage accounting, `svaf_scan` deterministic scan,
  digest/contact-sheet/waveform builder, frame/audio serving, `record`
  validation, search/verify, `map` builders, scout job/lease tables.
- **System A** = substrate exposed to a harness through MCP/CLI + the driver
  skill. It owns no model loop and no keys.
- **System B** = substrate wrapped by SVAF's own runner: provider seam,
  planner/segment workers, answer loop, persistent jobs, HTTP/CLI. It does not
  require a harness.
- Neither system is a mode of the other. They share data so a video scouted by
  B is readable by A and observations recorded by A improve B's maps.

### D2 — Load packet

- `svaf_open(source)` (alias-friendly with v3.1 skeleton where sensible) runs
  deterministic, model-free work once per source hash and caches it in the
  index:
  - ffprobe: duration, streams (video codec/size/fps/rotation/HDR/color/bitrate,
    audio channels/rate/language), chapters, tags;
  - keyframe map (`-skip_frame nokey` / frame pict types);
  - one-pass video signals: shots/cuts (`svaf_scan` scene filter with
    PySceneDetect fallback), black spans, freeze spans, letterbox/crop, per-shot
    change/motion/complexity statistics;
  - audio signals: silencedetect, loudness summary (`ebur128`/`astats`),
    waveform and spectrogram images;
  - overview contact sheet: one thumbnail per shot (cap pages; 1 frame per N
    seconds for long sources) tiled with burned `HH:MM:SS` timecodes via
    ffmpeg `select/fps+scale+drawtext+tile`;
  - embedded/sidecar subtitle extraction (deterministic, no model).
- Explicitly **not** at open by default: ASR, OCR (RapidOCR), PANNs, diarization
  — these stay opt-in local co-pilots through v3.1 commands or `svaf_record`
  with a local perceiver label.
- `svaf_map(index, question?, at?, token_budget, preset="brief")` returns the
  text dossier (budgeted) + digest images as MCP image content when the caller
  can accept images; `preset="rich"` is an explicit opt-in (per-segment sheets
  + local transcript if available, capped). Everything else is fetched by
  `svaf_frames`/`svaf_audio`/`svaf_search`.

### D3 — Evidence and exposure ("no citation without exposure")

- Serving media through `svaf_frames`, `svaf_audio`, digest images in
  `svaf_map`, or `svaf_open` digest produces a row in the exposure ledger
  (`served_evidence`: id, media_id, run_id, kind, t_start_ms, t_end_ms,
  params_json, source_sha256, bytes_sha256, created_at; exact table/columns
  decided by builder but must support verify/citations) and returns its
  `evidence_id` to the caller.
- `svaf_record(index, observations, run_id?)` accepts a batch of observation
  drafts `{evidence_ids: [..], modality, kind, span/text/payload, confidence?,
  tags?}`. Validation: every evidence id must belong to the same media and run
  (or an explicit same-perceiver run), exist in `served_evidence`, and the
  observation span must fall inside the cited evidence span (point observations
  at a served frame timestamp). Invalid/uncited records are rejected with a
  structured error and nothing is written.
- Recorded observations create normal store observations + evidence links so
  existing `svaf_verify`, `svaf_answer`, `svaf_query`, FTS/vector indexing and
  coverage queries work. Provenance: perceiver model/version/skill version in
  the run config and observation extractor/model fields.
- Local co-pilot extractors write through the same record/coverage semantics
  with explicit local perceiver identity.

### D4 — Coverage semantics

- Two tracked facts: **exposure** (served media per run/span/kind; deterministic)
  and **recorded perception** (observations/cover notes by a perceiver).
- Statuses reuse the existing tuple (`missing/partial/complete/empty/skipped/
  error`):
  - `missing`: no exposure, no record.
  - `partial`: exposure exists (sampled frames/window) but no accepted cover
    note yet at the declared granularity.
  - `complete`: the layer's declared granularity covers the span via cited
    served evidence and the perceiver recorded a covering note for it (see
    builder-check resolution 1); `empty` is a recorded "nothing there" cover
    note for the span.
  - `error`/`skipped` as today.
- Granularity is per layer and declared in the job/run plan (default visual
  `shots@1`, audio `continuous`; see resolution 1).
- Coverage segments carry perceiver provenance; multi-run merges keep the
  best/recorded status per span with provenance list. `svaf_map` shows
  coverage %, per-layer gaps, and who perceived what. Budget exhaustion leaves
  `partial`/`missing` gaps.

### D5 — Shared scout contract (both systems)

- Planner splits index timeline into shot-aligned segments (default 60–120 s,
  builder tunes) and persists `scout_jobs` + `scout_segments`:
  job (media_id, preset, budget, mode `external|runner`, plan, status, stats)
  and segments (t_start_ms, t_end_ms, status, lease_owner, lease_expires_at,
  attempts, run_id).
- Protocol helpers (available in A via MCP/CLI and used internally by B):
  - `svaf_scout_start(index, segments="all", preset="brief", mode="external",
    budget={...}) -> {job_id, segments, plan}`;
  - `svaf_scout_claim(job_id, worker_id?) -> {segment_id, run_id, segment,
    budget, next actions}` (atomic lease; reclaims expired leases);
  - `svaf_scout_finish(job_id, segment_id, status="done"|"partial"|"failed",
    summary?)`;
  - `svaf_scout_status(job_id) -> {status, segments_done/total, coverage, gaps,
    usage}`.
- Driver loop per segment (same actions both systems): `map(segment)` →
  `frames` (sheet/frames) → optional `audio` → `record` → `finish`. Budget caps
  (rounds, images/audio items, tokens, seconds, optional cost) are enforced by
  the lease/job config; hitting a cap marks `partial` and leaves gaps.
- **System A:** harness spawns subagents per segment using a skill
  (`skills/svaf-scout/SKILL.md` — driver's license): read map, look/listen
  where needed, record with evidence, finish; no server-side orchestration.
  The main harness model can also drive ad hoc without scouts.
- **System B:** runner workers claim/complete segments from the same tables;
  parallel worker pool; resume/retry; no duplicate work.

### D6 — System A surface (SVAF Protocol)

- Canonical MCP tools (flat args, MCP 2.x style): `svaf_open`, `svaf_map`,
  `svaf_frames`, `svaf_audio`, `svaf_search`, `svaf_record`, `svaf_verify`,
  plus scout coordination (`svaf_scout_start`, `svaf_scout_claim`,
  `svaf_scout_finish`, `svaf_scout_status`). Existing 24 tools remain for
  compatibility and are documented as v3/legacy; new docs treat the v4 set as
  canonical.
- CLI mirrors for the protocol primitives (open/map/frames/audio/search/record/
  verify + scout coordinate) emitting JSON/images or writing files.
- Responses: image/audio content via MCP ImageContent/AudioContent (or file
  paths in CLI/JSON mode) plus `{evidence_id, t_start_ms, t_end_ms, meta}`;
  every tool is budget-aware and bounded.
- Driver skill (`skills/svaf-scout/SKILL.md` + docs `docs/MODEL-AS-PERCEIVER.md`):
  map first, cheap→expensive sensing, evidence-only recording, coverage/gap
  discipline, when to stop, citation formatting, scout subagent protocol and
  budgets. DeepSeek V4.1 Flash 1214 is the first driver tested (vision via
  images; audio path degrades to local ASR transcript for drivers without audio
  input).
- Local co-pilot options stay available but are opt-in (v3.1 `ingest-v2
  --deep`, `perceive`, `look`, `ocr-densify`, etc.) and write with local
  perceiver labels.

### D7 — System B surface (SVAF Runner)

- **API surface:** CLI `svaf run <source> [--question Q] [--preset brief|rich]
  [--budget ...]`; `svaf scout <source|index> ...`; `svaf job <job_id>`; HTTP
  on the existing MCP HTTP server (same auth): `POST /v1/read` (body: source or
  index, question?, preset?, budget?/overrides) → JSON result; `POST /v1/scout`
  → job; `GET /v1/jobs/{job_id}` → status/result. Synchronous `read` returns
  when answered or budget-stopped; long scouts use jobs.
- **Provider seam:** OpenAI-compatible chat completions endpoint configured by
  `SVAF_MODEL_BASE_URL`, `SVAF_MODEL_API_KEY`, `SVAF_MODEL` (default), with
  optional role overrides `SVAF_MODEL_SCOUT`, `SVAF_MODEL_ANSWER` and pricing
  env for cost estimate. Content parts: text + image data URLs (audio parts
  only if the configured provider supports them — degrade to local transcript
  otherwise). Gemini/Anthropic adapters are optional thin seams later; core
  stays vendor-neutral. Missing config → clear error; no fallback to paid calls.
- **Runner loop:** open/digest if needed → plan (segments/preset/budget) →
  scout workers (fixed actions: map/frames/audio/search/record/complete; hard
  caps and round limit; each segment its own run/perceiver) → map →
  answerer model call over map + selected evidence → result
  `{status, answer, claims:[{text,t_start_ms,evidence_ids}], citations,
  coverage, gaps, model(s), usage:{rounds,tokens,images,audio_ms}, cost?,
  index_path, job_id?}`. Recorded scout observations and answer claims are
  persisted with evidence; verify works on them.
- **Jobs:** persistent `scout_jobs`/`scout_segments` shared with D5; thread
  pool inside the server/CLI; lease expiry/retry; cancellation; status via
  `GET /v1/jobs/{id}` / CLI. Concurrency bounded by settings (`SVAF_SCOUT_WORKERS`).
- **Safety:** spends only with configured keys; per-job and per-run budget
  enforcement; no arbitrary tool execution outside the fixed protocol actions.

### D8 — Data model / migration

- Reuse existing store tables (media, runs, intervals, observations, evidence,
  observation_evidence, coverage_segments, claims, search indexes).
- Additive v3 schema: exposure ledger (`served_evidence` or equivalent
  evidence extensions), `scout_jobs`, `scout_segments`; run config gains
  perceiver/mode/budget/usage metadata. Automatic migration on open/create for
  existing v2 `.svaf` stores; `svaf_store.SCHEMA_VERSION` bumped and tests
  updated; v1 compat/export unchanged.
- Index invariant: citations/verify/answer keep working on observations from
  protocol records and legacy local extractors.

### D9 — Evaluation

- Protocol + harness (`python/svaf_eval_v4.py` or equivalent) with independent
  Q/A files (expected answer keywords/facts, expected timestamp/evidence
  spans, genre, video source) authored without seeing pipeline output; at
  least 3 genres/videos. Existing fixtures remain but are marked
  non-independent; no accuracy claim without independent labels.
- Tiers per system: map-only; +frames; +audio (when supported); full loop
  (+record/scout). Metrics: answer accuracy, citation validity (claims cite
  exposed evidence inside span), coverage honesty (claims outside coverage are
  errors), tokens/cost/latency/time-to-first-answer, per model/system.
- Target: full-loop accuracy >= 80% with 100% valid citations and zero
  unexposed claims; comparison table A (harness model) vs B (runner) and
  model-version progression ("stronger model → higher score, same protocol").
- Benchmark/demo must include a real video with speech/audio/text (e.g. the
  Elephants Dream A/B material plus a talk/explainer and a UGC/vertical clip).

### D10 — Compatibility

- v3.1 tools/CLI continue to work; existing `.svaf` schemas open after additive
  migration; v1 pipeline untouched.
- New canonical docs (README, MCP docs) put the v4 core primitives first and
  move the 24 v3 tools to a legacy/compat section; `svaf_read` etc. remain
  functional (legacy/co-pilot path).
- Existing benchmark docs remain valid; v4 docs add the protocol + runner +
  eval.

### Builder-check resolutions (controller calls, 2026-12-19)

1. **Evidence extent and granularity.** Every served item has a kind and a
   temporal extent: a single frame at `t` is a point `[t, t]`; an audio (or
   video) clip is continuous `[a, b]`; a contact sheet is a sampled item with
   declared decode samples (`t_start_ms=[first t]`, `t_end_ms=[last t]`,
   `samples` count, `grain="sampled"`). Sampling is not continuous coverage.
   The declared granularity of a scout/map plan is per layer and stored in the
   job/run plan: default visual granularity = `shots@1` (≥ 1 representatively
   timed served frame per shot in the span), audio granularity = `continuous`
   (clip covers the span). `svaf_record` accepts two record classes:
   (a) **content observations** whose span (or point `t`) must lie inside the
   union of the temporal extents of the cited evidence ids (a point observation
   may cite a point frame at exactly that `t`; a description of a shot must
   cite served frame(s) inside the shot), and (b) **cover notes**
   (`kind="cover"` or `"empty"`) for `[a, b]` on a layer, accepted only when
   the cited evidence ids together cover `[a, b]` at that layer's declared
   granularity. `complete`/`empty` coverage derives from accepted cover notes;
   exposure alone (even full `continuous`) stays `partial` until a cover note
   is recorded. A sheet alone never implies continuous coverage.

2. **Scout `done` means planned layers complete.** A scout job plan lists the
   layers it targets (default: `visual` when a video stream exists, `audio`
   when an audio stream exists; `speech`/`text` are extra observations and do
   not gate unless included in the plan). `svaf_scout_finish(status="done")` is
   accepted only when every planned layer for the segment is `complete` or
   `empty` from recorded coverage; otherwise the server coerces/stores
   `partial` (or `failed`) with a reason. A video with audio whose driver
   cannot hear audio cannot finish the `audio` layer as `done` unless a local
   co-pilot (e.g. ASR for a planned `speech` layer, or explicit audio
   perception) records via the same contract; the honest result is `partial`
   with a gap. "Full map" = all layers in the job plan complete/empty.

3. **Run identity in System A.** `svaf_open(source, perceiver="<model/version
   string>", skill_version?)` creates (or reopens) an index and creates a run,
   returning `{index, run_id}`. All sensing/recording primitives (`svaf_map`,
   `svaf_frames`, `svaf_audio`, `svaf_search` optional, `svaf_record`) take an
   explicit `run_id`; there is no hidden session run state. `svaf_scout_claim`
   returns the segment's persistent `run_id`. Concurrent subagents each have
   their own run; no exposure is shared implicitly.

4. **Perceiver identity is declared provenance.** The caller declares
   `perceiver` (model id/version) and optional `skill_version` when creating a
   run; the store records it as self-declared provenance and never treats it
   as authenticated. By default `svaf_record` only accepts evidence ids served
   in the same `run_id`. Cross-run exposure citation is not allowed. A
   segment's persistent run survives worker retry after lease expiry (re-claim
   returns the same `run_id` so exposures/observations from the earlier attempt
   remain valid). System B's answerer cites recorded observations/claims (which
   already carry evidence) and, if it looks at new media, does so in its own
   run.

5. **Budgets: job-level + segment-level, enforcement per system.** A job has an
   aggregate budget and each segment/attempt has a segment budget (`rounds`,
   `media_items`, `audio_ms`, `tokens`, `seconds`, optional `cost`). The server
   enforces media-serving caps for both systems (refusing further
   `frames`/`audio`/digest serves with a structured `budget_exhausted` error);
   for System B it additionally reserves/checks rounds/tokens/cost atomically
   around every model call. System A cannot see model calls: its token/round
   usage is worker-reported on `finish` (trusted, informational) while media
   caps are server-enforced. On exhaustion a segment ends `partial`/`skipped`
   with reason `budget_exhausted`; a job whose budget is exhausted ends
   `partial` with remaining queued segments `skipped`.

6. **Runner job ownership and restart.** Jobs are persistent; the processing
   Runner instance (server or CLI run) must hold a job-level owner lease
   (`owner_id`, heartbeat, expiry) before running the worker pool and before
   finalising the job; only the owner may finalise. Segment leases remain the
   unit of work. After a crash/restart no process auto-starts from `GET`; a
   new `POST /v1/scout`/`svaf run` resumes an existing job by acquiring the
   expired owner lease, or an explicit `svaf job resume <job_id>` / server
   sweeper (opt-in) does so. `GET /v1/jobs/{id}` is read-only and reports
   stale owners as recoverable.

7. **`mode` is exclusive ownership.** Runner workers claim only `mode="runner"`
   jobs; System A scout helpers claim only `mode="external"` jobs. A runner
   never picks up an external job (no surprise model costs), and external
   workers never join a runner job. Interoperability happens through the
   shared index/map and new jobs on the same index, not through cross-mode
   claims.

## Touchpoints (expected)

- New: `python/svaf_digest.py` (deterministic digest: chapters/keyframes/
  signals/contact sheet/waveform), `python/svaf_protocol.py` (open/map/frames/
  audio/record/search/verify/scout coordination), `python/svaf_scout.py`
  (planner/lease/job persistence), `python/svaf_runner.py` (provider seam,
  worker pool, answer loop, `/v1` handlers), `skills/svaf-scout/SKILL.md`,
  `docs/MODEL-AS-PERCEIVER.md` (+ eval docs/harness).
- Modify: `python/svaf_store.py` (additive schema/migration, exposure/scout
  persistence, coverage merge helpers), `python/svaf_scan.py` (additional
  signals reuse), `python/svaf_mcp_server.py` (new tools + HTTP `/v1` routes
  behind existing auth; HTTP server runner), `python/svaf_cli.py` (new
  subcommands), `svaf_context.py`/`svaf_look.py`/`svaf_perceive.py` (reuse
  sensors/record path where sensible), `README`/`docs/MCP.md`/`CHANGELOG`.
- Tests: new offline tests for digest, protocol evidence rule, coverage
  semantics, scout lease/claim/resume, runner loop with mock HTTP model server,
  HTTP `/v1` auth, skill/docs presence; updated store migration tests; full
  suite green.

## Left to the builder

- Exact DDL/migration and how served-evidence rows link to `evidence`/
  `observation_evidence` while keeping `verify`/answer citations working.
- Contact-sheet layout params (thumb size, grid, pages, burn-in font), image
  formats/caps, and overview sheet rules for long videos.
- Default budget numbers for map/digest/scout segments and the `rich` preset
  caps; lease expiry/worker pool defaults; CLI/HTTP payload details/field
  names.
- Runner prompt templates and their versioning (planner/scout/answerer),
  including how a scout gets its segment map and finishes; token/cost
  accounting details.
- Provider adapter shape (OpenAI-compatible first) and optional audio content
  part handling (degrade to local transcript).
- Eval harness code + independent Q/A fixture authoring process.
- Skill wording/doc structure and legacy-vs-canonical tool documentation
  layout.
