# SVAF Architecture

SVAF (Semantic Video Abstraction Format) converts a video into a compact,
queryable JSON document. The design goal is **maximum information per token**:
an agent should be able to "watch" an hour of video for the cost of a few
thousand tokens.

```
Input (URL or file)
      │
      ▼
online_reader.detect_type ──► local | social | hls | dash | direct
      │                         (social → yt-dlp download)
      ▼
ffprobe metadata (duration, codec, size)
      │
      ├──────────────┬──────────────┐   (parallel, asyncio.gather)
      ▼              ▼
 Layer 1          Layer 2
 Audio            Scene
 ffmpeg→WAV       ffprobe I-frame scan
 Whisper/API STT  (no full decode)
      │              │
      └──────┬───────┘
             ▼
      Layer 3 (per keyframe)
      ├─ Vision: AI frame description (optional, 1 call/scene)
      └─ Text:   local OCR of on-screen text/captions
             │
             ▼
      fuse_layers → SVAFEvent[]
             │
             ▼
      build_temporal_index → .svaf.json
```

## Layers

| Layer | Module | Cost | Fallback |
|---|---|---|---|
| Audio | `svaf_pipeline.run_audio_layer` | API transcription, else local | faster-whisper, then `whisper` CLI |
| Scene | `svaf_pipeline.run_scene_layer` | ffprobe I-frame scan — no decode | ffmpeg `select(scene)` filter |
| Vision | `svaf_pipeline.run_vision_layer` | 1 model call per keyframe | skipped without a key |
| Text | `svaf_pipeline.run_text_layer` | local OCR, no API | RapidOCR 3 (onnxruntime) → pytesseract → off |

Vision routing (`_call_vision_api`) prefers an OpenAI-compatible gateway
(`SVAF_VISION_BASE_URL` → `/chat/completions`), then Anthropic-native
(`/messages`), then `api.anthropic.com`.

## The document

```jsonc
{
  "svaf_version": "1.1",
  "source":   { "type", "input", "duration_ms", "width", "height", "codec" },
  "manifest": { "total_events", "scenes", "has_speech", "language_detected", "text_engine" },
  "index":    [ { "t", "type", "offset" } ],
  "events":   [
    {
      "t_start": 0, "t_end": 5000, "type": "scene",
      "visual": { "description", "tags", "motion_intensity", "onscreen_text" },
      "audio":  { "transcript" },
      "text":   { "onscreen", "observations": [ { "t_ms", "text", "confidence", "engine", "bbox" } ] }
    }
  ]
}
```

## Modules

| File | Responsibility |
|---|---|
| `python/svaf_converter.py` | CLI + Python API; orchestrates the layers, writes `.svaf.json` |
| `python/svaf_pipeline.py` | The four async layers |
| `python/svaf_reader.py` | Query interface: `seek`, `search`, `summarize`, `to_prompt` |
| `python/online_reader.py` | URL detection + yt-dlp resolution + ffprobe metadata |
| `python/svaf_cli.py` | Unified CLI emitting JSON (used by the Dive tools) |
| `python/svaf_mcp_server.py` | MCP server exposing 38 tools: 11 v4 protocol + 24 v3 legacy + 3 code-video/pipeline (MCP SDK 2.x) |
| `python/svaf_store.py` | v2 SQLite store: runs, intervals, observations, evidence, coverage segments |
| `python/svaf_v1_compat.py` | v1 `.svaf.json` ↔ v2 store bridge |
| `python/svaf_extract.py` | Phase 2 extractors: shots, subtitles, OCR, audio events, diarization |
| `python/svaf_asr.py` | Word-level ASR: local faster-whisper and chunked OpenAI-compatible API, overlap dedupe |
| `python/svaf_diarize.py` | Speaker diarization: pyannote or open SpeechBrain ECAPA |
| `python/svaf_agent_vision.py` | Agent vision manifest/replay contract |
| `python/svaf_answer.py` | Deterministic cited answer at a timestamp |
| `python/svaf_context.py` | One-call token-budgeted `<video_content>` context |
| `python/svaf_look.py` | Source-frame inspection at a timestamp (one ffmpeg decode) |
| `python/svaf_scan.py` | Single-pass scene scan, dual-rate audio decode + silencedetect, chunked raw-frame iterator |
| `python/svaf_perceive.py` | On-demand window perception: gap-only OCR + sound, coverage/config updates, cache invalidation |
| `python/svaf_bench_fastread.py` | Fast-read benchmark (read/deep/deep+sound/look/perceive on a generated 12-minute fixture) |
| `python/svaf_actions.py` | Temporal action tracks from shot evidence |
| `python/svaf_prewarm.py` | Background neural-model prewarm |
| `python/svaf_web.py` | Local web player (timeline, query, frame inspect) |
| `python/svaf_eval.py` | Held-out evaluation + budget calibration |
| `python/svaf_multilingual.py` | Vietnamese query expansion |
| `python/svaf_read_bench.py` | Three-genre one-call read benchmark |
| `python/svaf_export_schemas.py` | OpenAI/Gemini function schemas from MCP tools |
| `python/svaf_graph.py` | Phase 3 fusion: events, entities, relations, claims, summaries |
| `python/svaf_graph_enrich.py` | Agent/LLM graph-enrichment replay contract |
| `python/svaf_sound.py` | PANNs AudioSet sound-event detection |
| `python/svaf_ocr_densify.py` | Replace OCR with a denser frame grid |
| `python/svaf_motion.py` | Optical-flow motion peaks with map/pause filtering |
| `python/svaf_fusion_bench.py` | Cross-modal (speech/visual/OCR/sound) scorer |
| `python/svaf_query.py` | FTS5 retrieval, cited query planner, zoom cache, verify |
| `python/svaf_der.py` | Frame-based diarization error rate |
| `python/svaf_ingest.py` | v2 ingest (`depth="read"` fast skeleton by default; `"deep"` with `fast`/`balanced`/`max` profiles) writing a `.svaf` index |
| `python/svaf_digest.py` | v4 deterministic digest: ffprobe metadata, shots, black/freeze/silence signals, overview contact sheet and waveform (no model calls) |
| `python/svaf_protocol.py` | v4 System A primitives: open/map/frames/audio/search/record/verify, evidence serving and effective coverage |
| `python/svaf_codevideo.py` | Bridge to the vendored `skills/video-code-studio/` analyzer: code-video forensics DOSSIER/viewer reports, slow-motion windows, ecosystem search |
| `python/svaf_scout.py` | v4 scout planner and persistent jobs: segment planning (fixed 60 s chunks without shots), lease/claim/finish/status, atomic budgets |
| `python/svaf_model.py` | v4 OpenAI-compatible chat client for System B (`SVAF_MODEL_*`; mockable transport) |
| `python/svaf_runner.py` | v4 System B: read/scout/answer loops, owner lease, `/v1/read`, `/v1/scout`, `/v1/jobs/{job_id}` and `svaf run/scout/job` |
| `python/svaf_eval_v4.py` | v4 accuracy scorer against independently authored questions (`test/fixtures/v4_eval_qa.json` is non-independent) |

## v4 two parallel systems

v4 separates perception from bookkeeping. SVAF always owns time, sensors,
evidence, coverage, budgets and memory; the model only looks and listens.

- **System A (protocol)**: the harness's own model calls the 11 `svaf_*` v4 MCP
  tools (or `svaf protocol ...`). SVAF makes no model calls and reads no model
  keys for these primitives. Guide: `skills/svaf-scout/SKILL.md`.
- **System B (runner)**: SVAF calls an OpenAI-compatible model through
  `svaf_model`, driven by `svaf_runner` loops and exposed as `svaf run/scout/job`
  and `/v1/*` HTTP routes. Opt-in via `SVAF_MODEL_BASE_URL`, `SVAF_MODEL_API_KEY`
  and `SVAF_MODEL`.

Both systems share the `.svaf` index. The store moves to **schema v3** with
purely additive tables, migrated automatically from v2 on open:

- `served_evidence`: evidence ids served by the protocol, keyed by `run_id`, with
  layer, span, grain and content hashes. Content observations must cite evidence
  served to the same run; `svaf_record` rejects the whole batch otherwise.
- `scout_jobs`: persistent scout jobs with `mode` (`external` for System A
  helpers, `runner` for System B workers, never mixed), layers, granularity,
  budget, status and owner heartbeat.
- `scout_segments`: planned time segments with status, `run_id`, lease owner and
  expiry, attempts and stats. A capped or unfinished segment ends `partial` or
  `skipped`, never `complete`.

Coverage stays honest: exposure alone is partial; `complete` or `empty` needs an
accepted cover note backed by cited evidence at the layer's granularity
(`shots@1` for visual, `continuous` for audio). Design details:
[MODEL-AS-PERCEIVER.md](MODEL-AS-PERCEIVER.md) and [SVAF-RUNNER.md](SVAF-RUNNER.md).

## v2 full-context storage (Wave 1)

The v2 index is a SQLite `.svaf` database:

- `runs` — one ingest attempt, status/config/model versions;
- `intervals` — shots/scenes/point ranges;
- `observations` + `evidence` — facts with provenance (source hash, extractor,
  model/prompt hash, frame hash, bbox coordinate space, confidence kind);
- `coverage_segments` — time-segment coverage per layer (`speech`, `speaker`,
  `text`, `visual`, `objects`, `audio`, `metadata`, `graph`), with status
  `complete`, `empty`, `partial`, `skipped`, `missing`, `error`;
- `tracks`/`track_points` — object/face tracks without per-frame rows;
- `events`, `entities`, `relations`, `claims` — graph layer reserved for later
  waves.

The v1 `.svaf.json` remains the compact, human-readable projection. `store-*`
CLI commands import/export it; MCP exposes `svaf://{index_id}/manifest`,
`/coverage` and `/timeline/{from}-{to}` resources. WAL sidecars (`-wal`,
`-shm`) are expected; use `SVAFStore.pack()` or checkpoint before copying the
main file. The full design is in `docs/BLUEPRINT-SVAF-v2.md`.

### v2 ingest (Phase 2)

`svaf_cli.py ingest-v2 <source> --profile fast|balanced|max` writes both a
`.svaf` index and a `.svaf.json` projection:

- real shot detection via PySceneDetect (ffmpeg keyframe fallback);
- word-level ASR via faster-whisper (`word_timestamps=True`), decoded through
  ffmpeg in 10-minute chunks with 1.5 s overlap and seam dedupe; `--asr-mode
  api` uses the same chunks against an OpenAI-compatible `/audio/transcriptions`
  endpoint (`SVAF_ASR_BASE_URL`, `SVAF_ASR_API_KEY`, `SVAF_TRANSCRIBE_MODEL`),
  so a 45-minute file stays under the 25 MB upload limit;
- embedded text subtitle streams plus `.srt`/`.vtt`/`.ass` sidecars (including
  `movie.vi.srt` language suffixes), with priority over OCR, language selection
  (`SVAF_SUBTITLE_LANG`) and text/time dedupe;
- OCR text tracks for shots not covered by subtitles (1/2/3 frames per
  profile), recorded as `partial` with the sampled milliseconds — including
  when the sample found no text;
- ffmpeg silence/activity audio events in `balanced`/`max`, stored run-scoped
  (not clipped to shot boundaries); a missing audio stream is `skipped`;
- speaker diarization in `max`: pyannote when `HF_TOKEN` is present, otherwise
  open SpeechBrain ECAPA embeddings + agglomerative clustering over VAD
  windows (`SVAF_DIARIZER`, `SVAF_DIARIZER_THRESHOLD`); the chosen extractor and
  model are recorded on the `speaker` coverage layer and the result.
- opt-in vision (`--vision`, capped by `--vision-max-frames`): one frame per
  shot is `partial` with `sampled_ms`, shots beyond the cap are `missing`,
  and a provider failure is `error`, never `empty`;
- agent-provided vision (`vision-manifest` → agent reads JPEGs → `--vision-replay`):
  the current AI agent supplies descriptions with its own model, recorded with
  `extractor="agent-vision"`, the agent model name, evidence and `partial`
  coverage. The MCP server exposes the same loop as `svaf_vision_manifest` and
  `svaf_ingest_agent_vision`.

OCR failure preserves subtitle text already extracted for the shot and splits
coverage into `partial` (subtitle-covered spans) and `error` (unread spans),
so crashes and caps appear in `coverage_gaps()` instead of disappearing from
the denominator.

Each layer writes observations + evidence + segment coverage. Missing
optional extractors are recorded as `skipped` coverage with a reason. A crash
marks the run `failed` and removes the partial index; output paths are
collision-safe and never overwrite an existing `.svaf`/`.svaf.json`. The store
remains run-scoped; the latest `ready` run is the default view.

### Phase 3 graph

`graph-build` is a deterministic second pass over a ready run:

- **events** are scene intervals linked to every overlapping observation
  (`event_observations`), so speech/visual/text/audio stay traceable;
- **entities** use `UNIQUE(kind, name_norm)` with number canonicalization
  (`2,000` / `2000` / `two thousand`) and money/date/name extraction;
- **relations** link a speaker (or `source:media`) to mentioned entities with
  an existing `evidence_id`;
- **claims** carry exact extractive text, `claim_evidence(stance)` rows and
  model/heuristic confidence;
- **summaries** are written at `micro`, `meso` and `macro` levels with run id
  and evidence ids.

A rebuild clears the run's events/relations/claims/summaries first. No LLM is
involved; `verify_graph()` fails on uncited relations/claims, orphan entities
or events without observations. The optional LLM-assisted builder is a later
provider on top of the same schema.

### Phase 4 retrieval and verify

`svaf_query.py` builds a persistent FTS5 index over observations, claims,
events and summaries. `query` combines lexical hits with the extractive
`answer_at` path, filters to an optional timestamp window, and emits only
claims with evidence citations. Optional neural vectors via
`sentence-transformers` (`SVAF_VECTOR=st`, default when installed) are fused
with FTS5 by RRF; `SVAF_VECTOR=hash` is the dependency-free fallback and
`off` keeps lexical-only. `zoom` caches raw windows in
`zoom_cache`; `verify_claim` checks citation rows and time overlap and returns
`unknown` when evidence is absent. `clip` cuts the source for a range. CLI
`query`/`zoom`/`verify`/`chapters`/`clip` and MCP
`svaf_query_video`/`svaf_zoom_video`/`svaf_verify_video`/`svaf_clip_video`
expose the same.

The 20-question truth benchmark reports Recall@10 1.0, MRR 0.85 and zero
uncited claims; gap questions return `unknown`. Lexical FTS5 is the no-key
provider; vector/hybrid providers remain a later layer.

## Token economics

| Source | Raw pixels (est.) | SVAF | Reduction |
|---|---|---|---|
| Facebook Reel, 1 min | ~108k | ~3k | 97% |
| YouTube video, 10 min | ~600k | ~8k | 99% |
| Episode, 45 min `.ts` | ~2.7M | ~25k | 99%+ |
