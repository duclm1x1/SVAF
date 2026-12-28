# Changelog

## 4.4.0 - 2026-12-28

### Added
- **Cookie support for yt-dlp social downloads** in `online_reader`:
  `cookies_file_for(url)` resolves a Netscape `cookies.txt` from
  `SVAF_COOKIES_<PLATFORM>` (e.g. `SVAF_COOKIES_YOUTUBE`) →
  `SVAF_COOKIES_FILE` → `<repo>/cookies/<platform>.txt` (e.g.
  `cookies/youtube.txt`) → `<repo>/cookies/cookies.txt`, and
  `_download_social` passes it to yt-dlp as `--cookies <path>`. Missing or
  empty env/explicit files fail with a clear `RuntimeError`; cookie values are
  never logged. Platforms: youtube, facebook, instagram, reddit, twitter,
  tiktok, pinterest.
- `cookies/README.md` (folder gitignored except the README); README env table
  and `docs/FULL-PIPELINE.md` document the cookie fields.

### Changed
- Version bumped 4.3.0 to 4.4.0 (`pyproject.toml`, `package.json`,
  `dive-plugin.json`, MCP server version, `docker-compose.yml` image);
  tests updated (`test/test_online_reader.py` cookie resolution and
  `--cookies` command coverage).

## 4.3.0 - 2026-12-27

### Added
- MCP tool **`svaf_pipeline`** (calls `svaf_e2e.run_pipeline`): run acquire →
  ingest-v2 (depth=read) → codevideo analyze on a video path/URL from any MCP
  client and get the aggregated `svaf-pipeline/1` JSON (steps + artifacts).
  Arguments: `source` (required), `output_dir` (default
  `<SVAF_DIR>/pipeline/<slug>`), `lang` (default `en`), `profile` (default
  `balanced`), `cut_sensitivity` (0.30), `min_clip` (0.35), `timeout` (1800 s).
  MCP server now exposes **38 tools** (11 v4 + 24 v3 + 3 code-video/pipeline).
- `test_e2e_pipeline.py` now also tests `svaf_pipeline` through the in-memory
  MCP client.

### Changed
- Version bumped 4.2.0 to 4.3.0 (`pyproject.toml`, `package.json`,
  `dive-plugin.json`, MCP server version, `docker-compose.yml` image);
  docs, MCP tool counts and tests updated.

## 4.2.0 - 2026-12-27

### Added
- **One-command full pipeline:** `svaf pipeline <source> [--output-dir DIR] [--lang en]
  [--profile balanced|fast|max] [--cut-sensitivity 0.30] [--min-clip 0.35]
  [--timeout 1800]` runs **acquire → ingest-v2 (depth=read) → codevideo analyze**
  on one video and returns one JSON document (`schema: svaf-pipeline/1`) listing
  every artifact path plus per-stage status, timings and a compact code-video
  digest. The same document is written to `<output_dir>/pipeline.json`.
  - New module `python/svaf_e2e.py` (URL sources are acquired once through
    `online_reader`/yt-dlp and kept in `<output_dir>/media/`; local files are
    used in place; `.svaf`/`.svaf.json`/URL/video source resolution reuses the
    code-video bridge).
  - Default output root: `<SVAF_OUTPUT_DIR or repo/output>/pipeline/<slug>/`
    with `media/`, `<name>.svaf` + `.svaf.json`, `codevideo/` (DOSSIER.md,
    viewer.html, contact_sheet.jpg, waveform.png, analysis/*, frames/*) and
    `pipeline.json`.
  - `docs/FULL-PIPELINE.md` (stages, options, JSON schema, artifacts, Suits
    timings) and `test/test_e2e_pipeline.py`.

### Changed
- Version bumped 4.1.0 to 4.2.0 (`pyproject.toml`, `package.json`,
  `dive-plugin.json`, MCP server version, `docker-compose.yml` image tag);
  docs/tests updated.

## 4.1.0 - 2026-12-27

### Added
- **Code-video forensics via the vendored `video-code-studio` skill** (MIT,
  upstream `zhenbai123/GPT-code-video-skills`, pinned at commit
  `7121f95bd0263069c0042e6fc35d5059f602c75e`). The skill is copied unmodified
  to `skills/video-code-studio/` (`SKILL.md`, 7 guides, 4 stdlib-only scripts,
  8-track ecosystem index, 6-language i18n docs; see `VENDOR.md`).
- `python/svaf_codevideo.py` bridge: resolves a local video, URL, `.svaf`
  index or `.svaf.json` projection, runs the vendored zero-dependency analyzer
  and returns JSON with `DOSSIER.md`, `analysis/*.md`, `viewer.html`
  (6-language), `contact_sheet.jpg`, `waveform.png`, per-clip metrics/swatches,
  audit templates and prompt specs; plus `digest`, `inspect-window`
  (dense grid + slow-motion MP4) and the 8-track open-source ecosystem search.
- CLI `svaf codevideo analyze|digest|inspect-window|search`.
- 2 MCP tools: `svaf_codevideo_analyze` and `svaf_codevideo_search`
  (37 tools total: 11 v4 protocol + 24 v3 + 2 code-video).
- `docs/CODE-VIDEO.md` and `test/test_codevideo.py`.

### Fixed
- `online_reader._download_social` now passes `--js-runtimes node` to yt-dlp
  when Node.js is on `PATH`, fixing YouTube downloads that fail with HTTP 403
  ("YouTube extraction without a JS runtime has been deprecated").
- `svaf codevideo analyze` accepts a `.svaf` index whose stored media path is a
  URL and resolves it through `online_reader` (same as video/URL sources).

### Changed
- `svaf_codevideo_analyze`'s returned `digest` compacts the upstream
  `pending=[...]` audit list for long videos (555 clips stays one short line
  instead of ~87 KB).
- Version bumped 4.0.0 to 4.1.0 (`pyproject.toml`, `package.json`,
  `dive-plugin.json`, MCP server version, `docker-compose.yml` image tag) and
  docs/tests updated for 37 MCP tools.

## 4.0.0 - 2026-12-19

### Added
- **System A: SVAF Protocol (model-as-perceiver, no model keys).** The calling
  harness's own model perceives the video; SVAF serves evidence and keeps time,
  coverage, budgets and memory. New module `python/svaf_protocol.py` with
  open/map/frames/audio/search/record/verify and effective coverage.
- 11 new MCP tools (35 total with the 24 v3 tools): `svaf_open`, `svaf_map`,
  `svaf_frames`, `svaf_audio`, `svaf_search`, `svaf_record`, `svaf_verify`,
  `svaf_scout_start`, `svaf_scout_claim`, `svaf_scout_finish`,
  `svaf_scout_status`.
- CLI `svaf protocol` group with 11 subcommands (`open`, `map`, `frames`,
  `audio`, `search`, `record`, `verify`, `scout-start`, `scout-claim`,
  `scout-finish`, `scout-status`).
- Deterministic digest in `python/svaf_digest.py`: ffprobe metadata, shots,
  black/freeze/silence signals, overview contact sheet and waveform (absent for
  video-only sources). The default load packet is a token-budgeted dossier, one
  overview contact sheet and the waveform; `preset="rich"` is an opt-in that adds
  capped detail sheets.
- Scout in both modes (`python/svaf_scout.py`): segment planner (fixed 60 s
  chunks when there are no shots), persistent jobs with lease/claim/finish/status,
  and atomic budget enforcement. `external` jobs are claimed by protocol helpers;
  `runner` jobs by System B workers.
- **System B: SVAF Runner (opt-in).** `python/svaf_model.py` (OpenAI-compatible
  chat client) and `python/svaf_runner.py` (read, scout and answer loops with
  owner lease, budgets and mockable transport). Configured with `SVAF_MODEL_BASE_URL`,
  `SVAF_MODEL_API_KEY`, `SVAF_MODEL`, plus optional `SVAF_MODEL_SCOUT`,
  `SVAF_MODEL_ANSWER` and `SVAF_MODEL_SCOUT_AUDIO`. Without the three core
  variables, runner calls raise `ModelError` before any HTTP request.
- HTTP runner routes on the existing server and auth: `POST /v1/read`,
  `POST /v1/scout` (returns `202` and a `job_id`) and `GET /v1/jobs/{job_id}`
  (requires `index` unless the job is known in memory).
- CLI `svaf run`, `svaf scout` and `svaf job`.
- Store schema v3: additive tables `served_evidence`, `scout_jobs` and
  `scout_segments`.
- Accuracy scorer `python/svaf_eval_v4.py` and the seed fixture
  `test/fixtures/v4_eval_qa.json`.
- Agent skill `skills/svaf-scout/SKILL.md` for the System A scouting loop.
- Docs: `docs/MODEL-AS-PERCEIVER.md`, `docs/SVAF-RUNNER.md`, `docs/EVAL-v4.md`,
  `docs/RELEASE-v4.0.0.md`, and the v4 sections of `README.md`, `docs/MCP.md` and
  `docs/ARCHITECTURE.md`.

### Changed
- Store schema version is 3. Opening a schema-2 `.svaf` adds the three new
  tables and bumps the version automatically. Schema versions 1 and 4 are
  rejected with `StoreError`. The v1 `.svaf.json` projection is unchanged.
- Evidence and coverage rules: `svaf_record` accepts an observation only when it
  cites valid evidence served to the same run; the whole batch is rejected if any
  observation is invalid. Cover notes (`cover`/`empty`) are accepted only when
  cited evidence covers the span at the layer's granularity (`shots@1` visual,
  `continuous` audio). Exposure alone is partial, never complete.
- A scout `finish(done)` is coerced to `partial` while planned layers are not
  fully covered.
- The MCP server version is `4.0.0`; the package, plugin manifest and Docker
  image are `4.0.0`. The 24 v3 tools and the v1 pipeline remain available as
  legacy/co-pilot compatibility.

### Fixed
- Found during v4 development, before this release: the new v4 eval scorer gates
  gaps per layer, matches terms on word boundaries (`3` does not match `3000`)
  and reports protocol errors as scored results instead of crashing the run.
  No 3.1.0 behaviour changed.

### Notes
- The v4 accuracy eval needs an independently authored question set (see
  `docs/EVAL-v4.md`). `test/fixtures/v4_eval_qa.json` is a non-independent seed;
  no v4 accuracy figure is claimed.
- No new dependencies.

## 3.1.0 — 2026-12-18

### Added
- Fast-read ingest: `ingest_v2(..., depth="read"|"deep")` with `read` as the new
  default. `read` runs shots + word ASR + subtitles + audio silence/activity
  (parallel workers, one-pass scanner); OCR, PANNs, diarization and API vision
  are recorded `skipped` with `not run: on-demand layer (...)` reasons. `deep`
  runs the eager layers for the chosen `profile` (CLI `--deep`, MCP
  `svaf_ingest(depth="deep")`; `svaf_ingest_agent_vision` pins deep).
  `ingest_v2` results add `depth` and per-layer `timings_ms`.
- `svaf_scan.py`: single-pass ffmpeg scene scan (`select='gt(scene,0.2)',showinfo`,
  PySceneDetect fallback), one ffmpeg audio decode producing 16 kHz + 32 kHz
  WAVs and `silencedetect` events, and chunked raw-frame extraction with
  per-chunk `-ss` seek and temp-file stderr capture.
- `svaf_perceive.py`: gap-only on-demand perception. MCP `svaf_perceive_window`
  and CLI `perceive <index> <at>` fill OCR + sound for a <= 60 s window, replace
  only `skipped` coverage, track `perceived_windows` in run config, refresh FTS
  + invalidate vector/zoom caches, and short-circuit cached repeats with no
  ffmpeg/model work. Video-only sources skip sound; failed sound steps stay
  retryable.
- `svaf_read` emits a `not_run:` hint line (text OCR, sound, speaker) with the
  follow-up tools; MCP instructions describe the loop
  `svaf_ingest -> svaf_read -> svaf_look / svaf_perceive_window`.
- Batched in-memory OCR: `svaf_extract.ocr_shots` + `OcrTaskResult` run
  RapidOCR on raw frame arrays (one frame-extraction pass, 32 timestamps per
  ffmpeg call, optional worker threads). `svaf_look` extracts all requested
  frames in one ffmpeg decode.
- Batched PANNs: `detect_sound_events` accepts `wav_path`, `silences` and
  `batch_size=32`, skipping windows fully inside detected silence while keeping
  the 1 s / 0.5 s grid and merge rule; `transcribe_words` accepts a predecoded
  `wav_path`.
- Store helpers: `coverage_spans`, `replace_coverage_spans`,
  `get_run_config`/`update_run_config`, `clear_zoom_cache`; `index_search`
  clears `vector_index_run_id` so in-place writers cannot leave stale vectors.
  WAL connections use `PRAGMA synchronous=NORMAL`.
- Benchmark + docs: `python/svaf_bench_fastread.py` (12-minute generated
  fixture), `docs/FAST-READ.md`, `docs/FAST-READ-BENCHMARK.md`,
  `docs/FAST-READ-AB.md` (A/B vs pre-fast-read core on Elephants Dream),
  `docs/RELEASE-v3.1.0.md`, `test/fixtures/fastread_qa.json`.
- MCP adds `svaf_perceive_window` (24 tools total); CLI adds `perceive` and
  `ingest-v2 --deep`.

### Changed
- `ingest-v2` and MCP `svaf_ingest` default to `depth="read"`; `profile`,
  `sound` and `vision` only take effect with `depth="deep"` (`sound`/`vision`
  in read warn and are ignored; `vision_replay` still applies).
- `svaf_read` coverage tracks the read/deep split; partially subtitled shots
  in read get `partial` (subtitle) + `skipped` (OCR) spans.
- `svaf_look` probes dimensions/fps via OpenCV and encodes JPEG in Python with
  a per-frame ffmpeg fallback only when probe info is unavailable.
- `svaf_ingest_async` accepts `depth`; `svaf_ingest_agent_vision` pins deep.

### Performance
- 12-minute audio-bearing benchmark (`docs/FAST-READ-BENCHMARK.md`): read
  ~26 s (6 ffmpeg/ffprobe launches), deep ~41 s, deep + sound ~60 s, look 4
  frames ~0.3 s (1 launch), 10 s perceive ~2 s (cached repeat 0 launches).
  A/B on Elephants Dream (10:54): old core 6:01 vs new full 2:07 (**2.84x**);
  old default 85.1 s vs new default 9.35 s (**9.10x**); ASR words, speaker
  turns and PANNs events matched (100%, 100%, >=99.5%); scene cuts and
  low-resolution OCR differ (see `docs/FAST-READ-AB.md`).

### Fixed
- Streaming raw-frame ffmpeg stderr is captured to a temp file instead of an
  unread pipe (prevents deadlock on error-heavy inputs) and zero-frame
  non-zero exits raise `ExtractorUnavailable` with the stderr tail.
- Many-shot OCR no longer fails ffmpeg filter init (`Cannot allocate memory`
  at 161 selected frames) thanks to 32-frame chunks with seek.
- Perceive converts `decode_audio`'s absolute silence spans back to
  clip-relative times before PANNs (no dropped sound events when start > 0).
- Per-observation SQLite commits no longer fsync each write (removed ~85 s of
  overhead on a 12-minute audio ingest).

## 3.0.0 — 2026-12-16

### Added
- `svaf_look`: on-demand source frames at a timestamp returned as MCP image
  content alongside claims for visual verification (CLI `look`).
- Temporal action tracks: `svaf_build_tracks` / `svaf_tracks` (CLI
  `actions-build` / `tracks`) with action lexicon, motion score, merged spans
  and evidence.
- OAuth 2.1 resource-server auth for hosted connectors: JWKS/JWT verification,
  protected-resource metadata, `WWW-Authenticate` discovery, static bearer
  fallback. See `docs/OAUTH.md`.
- Prewarm (`SVAF_PREWARM`) and background ingest jobs
  (`svaf_ingest_async` / `svaf_job_status`).
- 15 canonical MCP tools (23 total); OpenAI/Gemini schemas regenerated.
- Local web player (`svaf web index.svaf`) with timeline, query, clickable
  timestamps, frame inspection and coverage.
- Held-out 10-question evaluation + context-budget calibration (10/10 at
  600–4000 tokens); Vietnamese query expansion fixture and docs.
- Release notes: `docs/RELEASE-v3.0.0.md`.

## 2.1.0 — 2026-12-12

### Added
- Productization: `pyproject.toml` wheel with `svaf`, `svaf-mcp`,
  `svaf-schemas` scripts; Dockerfile + compose; bearer-token HTTP auth with
  loopback/non-loopback guard; OpenAI and Gemini function schemas.
- Unified MCP surface: `svaf_ingest` → `svaf_read`, plus `svaf_answer`,
  `svaf_coverage` and `svaf_apply_vision`; every v2 tool accepts `.svaf`,
  `.svaf.json` or a cached source.
- Portable vision: `svaf_vision_manifest` can return inline MCP image content;
  replay can be passed inline instead of a local path. MCP sampling remains
  deprecated by MCP 2.x, so SVAF does not depend on it.
- Three-genre one-call read benchmark (game, NASA explainer, NASA briefing):
  **30/30, 100% timestamp citations**. See `docs/MULTIGENRE-BENCHMARK.md`.
- Neural vector retrieval: `sentence-transformers`
  (`all-MiniLM-L6-v2`) behind the existing vector seam, fused with FTS5 via
  RRF. `SVAF_VECTOR=st` is the default when installed; `hash` and `off`
  remain available. Paraphrase benchmark: hash **0.80 Recall@5 / 0.52 MRR**
  vs neural **1.00 / 1.00**. See `docs/RETRIEVAL-BENCHMARK.md`.
- Real-video 20-question benchmark on a two-speaker clip with real ASR,
  diarization and graph: **Recall@10 1.0 / MRR 0.72**, zero uncited claims.
- Sound understanding: opt-in PANNs AudioSet tracks (`ingest-v2 --sound`,
  `svaf_sound.py`) detect gunfire, music, sirens, vehicles, footsteps and
  alarms as `sound_event` observations with evidence. The 15-minute game video
  yielded 386 merged events; a 10-question retrieval check scored 10/10, and
  ten human-labeled ESC-50 clips scored 10/10 top-5. See
  `docs/SOUND-BENCHMARK.md` and `docs/SOUND-INDEPENDENT.md`.
- Cross-modal fusion: a timestamped answer now bundles speech, visual, OCR and
  non-speech sound (up to 24 OCR lines and five AudioSet labels) with
  citations. A 10-question, 40-fact benchmark requires all four channels in one
  answer and scores **10/10 answers, 40/40 channel facts**. On a second,
  different genre — a 5:31 narrated NASA explainer — the same harness scores
  **10/10, 40/40**. See `docs/FUSION-BENCHMARK.md` and
  `docs/SECOND-VIDEO-TEST.md`; the full timeline read is
  `docs/CURRENT-VIDEO-READ.md`.
- Current-video depth: `ocr-densify` replaces OCR with 8 frames/shot (NASA:
  88→191 text observations, 0.9%→3.7%; GTA: 229→2,193, 1.0%→4.1%),
  `motion-manifest` adds optical-flow peaks with map/pause filtering, and both
  videos now have 0 `missing` visual intervals. Full reads:
  `docs/CURRENT-VIDEO-READ.md`, `docs/GAME-VIDEO-READ.md`.
- Agent vision applied to an existing index (`vision-apply`), with idempotent
  replacement of prior agent observations and honest visual coverage.
- Visual benchmark on 20 YouTube keyframes: **20/20 cited answers, MRR 0.65**
  against manually authored frame labels; frame inspection resolved Q12
  (pickup truck) and Q17 (orange bag); Claude/Gemini each score 19/20; the user
  confirmed all 20 labels on 2026-12-12. See `docs/VISUAL-BENCHMARK.md`.
- Direct YouTube test: a 15:25 GTA 6 video ingested to 160 shots / 2,365
  words / 547 claims; DeepSeek answered 12/12 questions with timestamps from
  the SVAF block alone, then described all 160 shot frames plus 20 curated
  keyframes applied with `vision-apply` (500 entities / 2,309 relations /
  1,122 claims after vision). See `docs/GAME-VIDEO-READ.md`.
  See `docs/YOUTUBE-TEST-2026-12-12.md`.
- Eight-meeting AMI study: four tuning meetings mean **17.1% DER**; four
  untouched held-out meetings mean **14.6% DER**.
- LLM-authored graph-enrichment payload applied through the replay contract;
  quality checked against the truth graph with evidence intact.

### Blocked
- pyannote still requires `HF_TOKEN` and gated model access; the open
  SpeechBrain backend remains the tested diarizer.

## 2.0.0 — 2026-12-12

SVAF v2: SQLite full-context index, real extractors, agent vision, diarization,
fusion graph, cited query/verify and MCP tools.

### Added
- v2 `.svaf` SQLite store with runs, intervals, observations, evidence and
  segment coverage; v1 `.svaf.json` import/export remains compatible.
- v2 ingest profiles (`fast`/`balanced`/`max`) with real shots, word ASR,
  subtitles/OCR tracks, audio events, vision and diarization.
- Chunked local/API ASR with overlap dedupe; 45-minute uploads stay under
  19 MB.
- Embedded/sidecar subtitles with language selection and OCR dedupe.
- Agent-provided vision (`vision-manifest` → replay) and MCP
  `svaf_vision_manifest`/`svaf_ingest_agent_vision`; no second vision key.
- Open SpeechBrain diarization (pyannote optional with `HF_TOKEN`); speaker
  turns are observations with evidence. Held-out AMI mean DER **13.0%**.
- Phase 3 fusion graph: events, canonical entities, evidence-backed relations,
  claims with `claim_evidence`, micro/meso/macro summaries; `graph-build`,
  `graph-query`, `graph-enrich-manifest/apply`.
- Phase 4 retrieval: FTS5 + optional hash-vector hybrid search, cited query
  planner, cached `zoom`, `verify`, `chapters`, `clip`; MCP query/zoom/verify/
  clip tools (13 total).
- Deterministic `answer <index> 12:35` with exact quotes, observation ids,
  coverage-in-range and gaps; 20-question truth benchmark Recall@10 1.0,
  MRR 0.85.
- `.env` loader and optional install notes for torch/speechbrain/scikit-learn.

### Fixed
- Honest coverage: sampled OCR/vision are `partial`, caps `missing`, provider
  failures `error`; no fabricated audio; failed runs remove partial indexes.
- v1 projection maps shots to scenes; output naming is collision-safe;
  projections are atomic.

## Unreleased — next wave

- Phase 5 evaluation/tuning and any remaining provider work.

### v2.0.0 detail — storage foundation

- Added `python/svaf_store.py`: SQLite `.svaf` schema with `runs`, intervals,
  observations, evidence, tracks, events and segment-based coverage.
- Added `python/svaf_v1_compat.py`: v1 `.svaf.json` import/export bridge.
- Added CLI `store-info`, `store-coverage`, `store-export`, `store-import`.
- Added v2 ingest (`ingest-v2`) with profiles:
  - `fast`: real shot detection + word-level ASR + subtitle/OCR text;
  - `balanced`: adds ffmpeg audio events + denser OCR;
  - `max`: adds optional pyannote diarization + denser OCR.
  Vision is opt-in (`--vision`, capped) rather than key-triggered.
- Text ingestion reads embedded/sidecar subtitles first (`.srt`, `.vtt`,
  `.ass`, text streams) and runs OCR only on shots subtitles do not cover;
  both are recorded as sampled `partial` coverage.
- ASR decodes audio through ffmpeg in 10-minute WAV chunks with 1.5 s overlap
  and seam dedupe (`SVAF_ASR_CHUNK_MS`, `SVAF_ASR_OVERLAP_MS`), avoiding PyAV
  API drift and bounding memory for long files.
- Added `python/svaf_asr.py` with an opt-in OpenAI-compatible API path
  (`--asr-mode api|auto`, `SVAF_ASR_BASE_URL`, `SVAF_ASR_API_KEY`,
  `SVAF_TRANSCRIBE_MODEL`). It requests word timestamps, offsets chunks into
  source time and dedupes the overlap. Verified a 45-minute fixture becomes
  five uploads (max 18.36 MB) with correct offsets.
- Sidecar subtitles now discover language suffixes (`movie.vi.srt`), keep the
  language on each cue, and select one track (`SVAF_SUBTITLE_LANG`) instead of
  mixing languages.
- Added `speaker` and `objects` coverage layers. Diarization, objects and
  graph each record an explicit `skipped`/`complete`/`empty` segment.
- Audio events are run-scoped, not clipped to shot boundaries; videos with no
  audio stream are `skipped` and never get fabricated activity. Audio decode
  failures surface as `ExtractorUnavailable`.
- A crashing extractor marks the run `failed`, removes the partial index, and
  never leaves a half-built store as the default view. Output names are
  collision-safe and never overwrite an existing `.svaf`/`.svaf.json`.
- Added agent-provided vision (no second key): `vision-manifest` extracts one
  JPEG per shot and a response schema; the current AI agent reads the frames
  and writes a replay; `ingest-v2 --vision-replay` stores descriptions as
  `agent-vision` observations with model name, evidence and partial coverage.
  The MCP server exposes `svaf_vision_manifest` and
  `svaf_ingest_agent_vision` for the same loop.
- Verified a real agent-vision smoke on a 9 s clip with DeepSeek V4.1 Flash
  (10 frames): 10 shots, 28 words, 10 visual observations, vision provider
  `agent-replay`, speaker `skipped` (pyannote absent), projection 10 scenes.
- Added `SVAFStore.add_coverage_segments` for one-transaction bulk coverage
  writes; the 10k-segment scale test now uses it instead of 10k commits.
- Added agent/LLM graph enrichment (`graph-enrich-manifest` →
  `graph-enrich-apply`): an agent can submit extra entities/relations/claims,
  each tied to an observation whose existing evidence is reused; uncited items
  are rejected.
- Added Phase 4 retrieval/query/verify (`python/svaf_query.py`): persistent
  FTS5 index over observations/claims/events/summaries, cited query planner,
  cached `zoom`, `verify_claim`, chapters, `clip`, and optional
  `SVAF_VECTOR=hash` hybrid retrieval. CLI `query`/`zoom`/`verify`/
  `chapters`/`clip`; MCP `svaf_query_video`, `svaf_zoom_video`,
  `svaf_verify_video`, `svaf_clip_video` (13 tools). 20-question truth
  benchmark: **Recall@10 1.0 / MRR 0.85**, zero uncited claims, gaps return
  `unknown`.
- Held-out diarization study: untouched AMI **13.0% mean DER** (ES2008a 13.7%,
  ES2009a 9.8%, ES2010a 15.6%) with the open SpeechBrain backend. pyannote
  remains unavailable without `HF_TOKEN`.
- Added Phase 3 fusion/graph (`python/svaf_graph.py`): scene events linked to
  cross-modal observations, canonical entities (`2,000`/`2000`/`two thousand`),
  speaker/source mention relations with evidence, structured claims with
  `claim_evidence(stance)`, and micro/meso/macro summaries. CLI `graph-build`
  and `graph-query`; `verify_graph()` rejects uncited relations/claims, orphan
  entities and empty events. Rebuilds are idempotent per run.
- Added `python/svaf_answer.py` and CLI `answer <index> 12:35`: deterministic
  per-claim speech/visual/text answer with exact quote, observation id,
  evidence, coverage-in-range and explicit gaps; `unknown` when no evidence.
  Truth fixture `test/fixtures/truth_1235.json` covers 12:00–13:00 with a
  12:40–12:42 gap.
- Added `python/svaf_der.py` and `python/svaf_diarize_bench.py`: frame DER with
  collar/overlap handling and threshold sweeps. Four AMI 5-minute excerpts
  improved from **32.6% mean DER to 17.1%** (ES2002a 26.2%, ES2003a 13.9%,
  ES2005a 14.6%, ES2006a 13.5%) after VAD tuning, tiny-cluster reassignment
  and centroid merging. Untouched held-out split: **14.6% mean DER**
  (ES2008a 13.7%, ES2009a 9.8%, ES2010a 15.6%, ES2012a 19.1%). Baseline,
  pyannote remains preferred. See `docs/DIARIZATION-BENCHMARK.md`.
- Added open speaker diarization (`svaf_diarize.py`): pyannote when `HF_TOKEN`
  is set, otherwise SpeechBrain ECAPA embeddings + VAD windows + agglomerative
  clustering. `max` now persists speaker turns as observations with evidence,
  plus the chosen extractor/model on coverage and the result.
- Verified real two-voice diarization: **2 speakers, 8 turns, 46 words, speaker
  coverage 1.0** (`speechbrain-ecapa`); a single-voice clip stays at one
  speaker.
- Verified a real 45-minute local ASR run: 1,056 words, monotonic timestamps.
- Shot intervals export as v1 `type: "scene"`, so `ingest-v2` projections are
  readable by every v1 consumer.
- Review fix pass 2: OCR failure preserves already-extracted subtitle cues and
  splits coverage into `partial` (subtitle spans) + `error` (unread spans);
  OCR sampling that finds nothing is `partial` with `sampled_ms` (never
  `empty`); vision is `partial` for a one-frame sample and `missing` beyond
  the frame cap, so `coverage_summary()` cannot claim 100% for unsampled time.
- No-audio files short-circuit ASR/diarization (no model load) and record the
  reason; invalid `SVAF_ASR_CHUNK_MS` falls back with a warning. An audio
  detector failure on a file that has audio is `error`, not `skipped`.
- Subtitle extractor timeouts and frame-extraction failures raise
  `ExtractorUnavailable` instead of crashing or reporting empty success;
  `--vision` failures, caps, and OCR crashes now appear in coverage gaps.
- Subtitle sidecar conversion failures warn; subtitle failure coverage counts
  pieces per span; atomic projection temp names are unique per write.
- Social download logs go to stderr, so `ingest-v2` stdout stays one JSON
  document for URL inputs too.
- The v1 projection is written atomically (temp + `os.replace`); the result
  reports `"projection": "ok"|"failed"` and `subtitle_observations`.
- Verified real v2 ingest on a 9 s speech clip: 10 shots, 28 words,
  speech coverage 1.0, text `partial` (sampled OCR), 95 observations.
  A 3-chunk ASR probe returned 31 monotonic words with correct offsets.
- Added MCP resources `svaf://{index_id}/manifest`, `/coverage`, and
  `/timeline/{from_ms}-{to_ms}` with `index_id` allowlist checks.
- Added a synthetic Vietnamese truth harness (cuts, `đ`, tone pairs, price)
  and tests for coverage partition math, provenance, v1 edge cases and MCP
  resource safety.

## 1.0.1 — 2026-11-30

### Fixed
- **MCP server runs on the current MCP Python SDK** (`mcp>=2,<3`): ported
  `FastMCP` to `MCPServer`, flattened all tool arguments, kept converter
  progress off stdout so stdio framing stays valid, and made streamable HTTP
  bind an explicit host/port (`/mcp` endpoint).
- **Fresh install on Python 3.13**: replaced the unavailable
  `rapidocr_onnxruntime>=1.4.4` with `rapidocr>=3` + `onnxruntime`; the OCR
  layer now reads the RapidOCR 3 result object (`txts`/`scores`/`boxes`).
- **Cache identity**: a cached `.svaf.json` is found by source path/URL across
  relative paths and custom output directories; two videos with the same
  filename no longer overwrite each other. Cache reads ignore malformed or
  truncated documents, and writes are atomic.
- **`--skip-vision` is honoured even when an API key is present** in the
  environment; the explicit opt-out no longer falls through to the vision API.
- **Transcript fusion**: a speech chunk is assigned to the scene where it starts
  instead of being duplicated in both adjacent scenes.

### Added
- `pytest` suite covering the reader, fusion, OCR adapter, CLI ingest/cache/
  query round-trip, MCP tool schemas and a real stdio/HTTP MCP client.
- `test/fixtures/svaf_test.mp4` (27 KB) for offline end-to-end tests.
- `requirements-dev.txt` and GitHub Actions CI on Python 3.11/3.13, plus a
  Windows job for the stdio transport.

### Tests
- FFmpeg/ffprobe-aware skips, explicit MCP transport/host isolation, and a
  stronger cached-file assertion.
- Malformed RapidOCR output is ignored instead of failing the ingest;
  `rapidocr` is capped below 4 until the next result-shape break is handled.

### Docs
- README quickstart with a virtualenv, tests, MCP 2.x usage and config table.
- `docs/MCP.md` documents flat tool arguments, stdio, streamable HTTP and the
  loopback-only default.

## 1.0.0 — 2026-09-30

- Initial public version: CLI, Python API, MCP server, Dive-Agent plugin.
