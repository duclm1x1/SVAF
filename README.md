# SVAF — Semantic Video Abstraction Format

<p align="center">
  <img src="docs/assets/svaf-logo.svg" alt="SVAF Logo" width="128" height="128">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Release-v4.4.0-blue?style=flat-square&logo=github" alt="Release">
  <img src="https://img.shields.io/badge/License-MIT-blue?style=flat-square" alt="License">
  <br>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/MCP-compatible-6d5efc?style=flat-square" alt="MCP">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey?style=flat-square" alt="Platform">
</p>

<p align="center">
  <strong><a href="docs/ARCHITECTURE.md">Architecture</a> | <a href="docs/MCP.md">MCP</a> | <a href="docs/PRODUCTIZATION.md">Install &amp; Host</a> | <a href="docs/DIVE_PLUGIN.md">Dive-Agent Plugin</a></strong>
</p>

<p align="center">
  <strong>Make video readable by AI.</strong>
</p>

<p align="center">
  SVAF turns any video — a YouTube/Facebook/TikTok/Instagram/X/Vimeo link, an HLS/DASH stream, or a local
  file — into a cited v2 evidence index (<code>.svaf</code>, with a v1 <code>.svaf.json</code> projection)
  that fuses speech, scenes, on-screen text, sound events and optional AI frame descriptions. An agent can
  then read an hour of video for the cost of a few thousand tokens: <strong>97–99% fewer tokens than raw
  pixels</strong>. One call — <code>svaf_read</code> — returns timestamps, citations, coverage and gaps for
  Claude, DeepSeek, ChatGPT, Gemini or any MCP-capable client.
</p>

---

## ✨ Features

- **One document per video** — a v2 `.svaf` evidence index plus a v1 projection. Searchable, seekable, quotable.
- **One-call LLM context** — `svaf_read` returns cited facts, coverage and gaps under a token budget.
- **Pixel-on-demand verification** — `svaf_look` returns actual source frames at a timestamp, plus the claims they verify.
- **Fast read by default** — one-pass ffmpeg scan + parallel ASR/subtitles return a readable skeleton fast; OCR, PANNs and diarization run batched in `deep` mode or on demand for a time window (`svaf_perceive_window`).
- **Temporal action tracks** — `svaf_build_tracks` / `svaf_tracks` expose merged action spans with motion and evidence.
- **Full-context layers** — word ASR, shots, OCR, sound events, optional vision and diarization.
- **Any source** — `facebook`, `youtube`, `tiktok`, `twitter/x`, `instagram`, `reddit`, `vimeo`, HLS `.m3u8`, DASH `.mpd`, direct HTTP, and 11 local container formats.
- **Token economics built in** — a 45-minute episode collapses from ~2.7M tokens to ~25k.
- **Every surface, one engine** — a plain **CLI**, a **Python API**, an **MCP server**, and a native **Dive-Agent plugin** (T4 tools + T1 skill).
- **Portable vision** — MCP clients get inline JPEG content, or a manifest/replay contract with no separate vision key.
- **Provider-agnostic** — works with Claude, DeepSeek, ChatGPT, Gemini or any MCP client; no LLM is required for storage or retrieval.
- **Offline-first** — local `faster-whisper` transcription and local OCR with graceful fallbacks at every layer.
- **Installable and hostable** — `pip install .[mcp]`, a wheel, and a Docker image with bearer-token or OAuth resource-server auth.
- **Portable** — no hardcoded paths; everything is env-configurable.

## 📼 Supported inputs

| Kind | Sources |
|---|---|
| **Social / streaming** | Facebook (incl. Reels), YouTube, TikTok, Twitter/X, Instagram, Reddit, Vimeo, Twitch, Dailymotion |
| **Streams** | HLS `.m3u8`, DASH `.mpd`, direct HTTP URLs |
| **Local files** | `.mp4` `.ts` `.m2ts` `.mov` `.mkv` `.hevc` `.avi` `.webm` `.wmv` `.flv` `.mxf` |

## 📥 Installation

**Requirements:** Python 3.10+ (verified on 3.13), and `ffmpeg` + `ffprobe` on
your PATH.

```bash
git clone https://github.com/duclm1x1/SVAF.git
cd SVAF

python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

For the MCP server, also install its dependencies:

```bash
pip install -r requirements_mcp.txt
```

Optional API keys (for AI vision + API transcription) go in a `.env` — copy
[`.env.example`](.env.example). SVAF works without any key using local
transcription + OCR.

```bash
cp .env.example .env      # then fill in SVAF_VISION_API_KEY / ANTHROPIC_API_KEY
```

### Tests

```bash
pip install -r requirements.txt -r requirements_mcp.txt -r requirements-dev.txt
pytest -q
```

Tests need `ffmpeg`/`ffprobe`; the 27 KB fixture in `test/fixtures/` is used for
the ingest/CLI/MCP round-trips. OCR assertions skip when `rapidocr` is absent.

## 🚀 Usage

## Quick start (v2/v3 legacy co-pilot)

```bash
pip install ".[mcp]"                 # or: pip install ".[mcp,neural,sound,oauth]"
svaf ingest-v2 "local.mp4"           # fast read skeleton (shots + ASR + subtitles + audio activity)
svaf ingest-v2 "local.mp4" --deep --profile balanced --sound   # full eager layers
svaf actions-build "local.svaf"
svaf look "local.svaf" 02:45 --frames 4
svaf perceive "local.svaf" 02:45 --window-ms 5000   # OCR + sound for that window only
svaf-mcp --http                      # stdio by default; HTTP on :8090
```

Docker:

```bash
export SVAF_MCP_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
```

See [docs/PRODUCTIZATION.md](docs/PRODUCTIZATION.md) for auth, hosted clients
and the OpenAI/Gemini schemas.

The legacy v3 co-pilot MCP flow is `svaf_ingest` → `svaf_read`. `svaf_ingest` defaults
to `depth="read"` (a fast skeleton: shots, word ASR, subtitles, audio
activity); `svaf_read` returns a token-budgeted `<video_content>` block with
timestamps, citations, coverage and a `not_run:` line naming layers that can be
filled on demand. Use `svaf_look` (source pixels) or `svaf_perceive_window`
(OCR + sound for a <= 60 s window, gap-only and cached on repeat), or
`svaf_ingest(depth="deep")` when a full eager index is needed.
`svaf_query_video`, `svaf_answer`, `svaf_zoom_video`, `svaf_verify_video` and
`svaf_coverage` are focused follow-ups.

### Model-as-perceiver (v4, two parallel systems)

SVAF v4 keeps time, sensors, evidence, coverage, budgets and memory in SVAF; the
model looks and listens. Both systems share one `.svaf` index (schema v3,
auto-migrated from v2 on open) and are independent of each other:

| | System A: protocol | System B: runner |
|---|---|---|
| Who calls a model | The harness's own model. No SVAF model keys. | SVAF itself, via an OpenAI-compatible endpoint. Opt-in only. |
| Surface | 11 MCP tools and `svaf protocol ...` CLI | `svaf run` / `svaf scout` / `svaf job`; `POST /v1/read`, `POST /v1/scout`, `GET /v1/jobs/{job_id}` |
| Driver guide | [`skills/svaf-scout/SKILL.md`](skills/svaf-scout/SKILL.md) | [docs/SVAF-RUNNER.md](docs/SVAF-RUNNER.md) |

**System A (protocol).** MCP tools: `svaf_open`, `svaf_map`, `svaf_frames`,
`svaf_audio`, `svaf_search`, `svaf_record`, `svaf_verify`, `svaf_scout_start`,
`svaf_scout_claim`, `svaf_scout_finish`, `svaf_scout_status`. The
default load packet from `svaf_map` is a token-budgeted dossier, one overview
contact sheet and a waveform (absent for video-only sources). Everything else is
fetched on demand; `preset="rich"` adds capped detail sheets.

```bash
svaf protocol open video.mp4 --output-dir output
svaf protocol map output/video.svaf --run-id 1 --question "What happens?"
svaf protocol frames output/video.svaf --run-id 1 --points 00:01,00:05
svaf protocol frames output/video.svaf --run-id 1 --mode sheet --spans 00:10-00:20
svaf protocol audio output/video.svaf --run-id 1 --spans 00:10-00:20
svaf protocol record output/video.svaf --run-id 1 --observations obs.json
svaf protocol verify output/video.svaf
svaf protocol scout-start output/video.svaf --mode external
svaf protocol scout-claim output/video.svaf <job_id> --worker-id w1
svaf protocol scout-finish output/video.svaf <job_id> <segment_id> --status done
svaf protocol scout-status output/video.svaf <job_id>
```

Evidence rule: `svaf_record` rejects any observation that does not cite valid
evidence served to the same run, and a batch is all-or-nothing. A cover note
(`cover`/`empty`) counts only when cited evidence covers the span at the layer's
granularity. Exposure alone (even a full audio clip) is never complete coverage.

**System B (runner, opt-in).** Set all three variables; without them, runner
calls raise `ModelError` before any HTTP request:

```bash
export SVAF_MODEL_BASE_URL=https://your-gateway.example/v1
export SVAF_MODEL_API_KEY=...
export SVAF_MODEL=your-model-id
# optional: SVAF_MODEL_SCOUT, SVAF_MODEL_ANSWER, SVAF_MODEL_SCOUT_AUDIO=1

svaf run video.mp4 --question "What happens?" --preset brief
svaf scout output/video.svaf --layers visual --workers 2
svaf job --index output/video.svaf <job_id>
```

The same operations are HTTP routes on the MCP server, behind the existing
bearer auth (`SVAF_MCP_TOKEN`):

- `POST /v1/read` with `{"source": "...", "question": "...", "preset": "brief"}`
- `POST /v1/scout` with `{"source": "..."}` or `{"index": "..."}`; returns `202` and a `job_id`
- `GET /v1/jobs/{job_id}?index=output/video.svaf`

Scout jobs are persistent (`scout_jobs`, `scout_segments`). A capped segment
ends `partial` with explicit gaps, never a fake `complete`.

Accuracy is not yet measured. [docs/EVAL-v4.md](docs/EVAL-v4.md) defines the
independent question protocol. `test/fixtures/v4_eval_qa.json` is a
non-independent seed, so no v4 accuracy figure is claimed.

Read the full design in [docs/MODEL-AS-PERCEIVER.md](docs/MODEL-AS-PERCEIVER.md),
[docs/SVAF-RUNNER.md](docs/SVAF-RUNNER.md) and [docs/EVAL-v4.md](docs/EVAL-v4.md).
Protocol latency/token measurements (no model calls) are in
[docs/V4-PERFORMANCE.md](docs/V4-PERFORMANCE.md); reproduce them with
`python python/svaf_bench_v4.py`.

### Fast read (default)

`ingest_v2` defaults to `depth="read"`: one ffmpeg pass finds shots
(`svaf_scan.py`) while ASR, subtitles and audio silence/activity run in
parallel. OCR, PANNs sound events, diarization and API vision are recorded as
`skipped` (`not run: on-demand layer (...)`) and listed in `svaf_read`'s
`not_run:` line instead of blocking the first read. `--deep` /
`depth="deep"` runs the eager layers with in-memory batched RapidOCR and
batched PANNs; `svaf_perceive_window` / `svaf perceive` fills OCR and sound for
one time window using the same extractors.

On a 12-minute audio-bearing source: read **~26 s**, deep **~41 s**, deep +
sound **~60 s**, 10 s window perceive **~2 s** (cached repeat 0 ffmpeg
launches). An A/B on Elephants Dream (10:54) against the pre-fast-read core
measured **2.84x** faster full parity and **9.10x** faster default ingest with
identical ASR, speaker turns and PANNs output. See
[docs/FAST-READ.md](docs/FAST-READ.md),
[docs/FAST-READ-BENCHMARK.md](docs/FAST-READ-BENCHMARK.md) and
[docs/FAST-READ-AB.md](docs/FAST-READ-AB.md).

### CLI (JSON out)

Every command prints a single JSON object, so it pipes straight into an agent.
(`to-prompt` prints the `<video_content>` block; add `--json` for JSON.)

```bash
# Ingest a video (URL or local path) → .svaf.json
python python/svaf_cli.py ingest "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

# Fast pass: transcript + OCR only, no AI vision
python python/svaf_cli.py ingest "https://www.facebook.com/reel/1251969479701713" --skip-vision

# Query the result
python python/svaf_cli.py summarize output/<file>.svaf.json
python python/svaf_cli.py search    output/<file>.svaf.json "combat"
python python/svaf_cli.py seek      output/<file>.svaf.json 600000
python python/svaf_cli.py scenes    output/<file>.svaf.json
python python/svaf_cli.py to-prompt output/<file>.svaf.json        # <video_content> block
python python/svaf_cli.py list
```

### Python API

```python
import sys
sys.path.insert(0, "python")       # or run from the python/ directory

from svaf_reader import SVAFReader

r = SVAFReader(r"output/episode.svaf.json")
print(r)                              # SVAFReader(..., duration=00:45:00, events=52, ~22,000 tokens)
print(r.summarize())                  # Full summary, < 2k tokens
print(r.to_prompt())                  # AI-ready text block
print(r.seek(600_000))                # Event active at minute 10
print(r.search("combat"))             # Scenes tagged "combat"
print(r.search_transcript("hero"))    # Lines mentioning "hero"
print(r.search_text("TDEE"))          # Events with visible on-screen text/UI
```

### MCP server

The server targets the MCP Python SDK 2.x and works with any MCP client.

```bash
pip install -r requirements_mcp.txt
python python/svaf_mcp_server.py                 # stdio  (Claude Desktop, agents)
python python/svaf_mcp_server.py --http          # streamable HTTP on :8090/mcp
python python/svaf_mcp_server.py --http --port 9000
```

Wire the stdio server into Claude Desktop / Cursor / Cline with
[`examples/claude_desktop_config.json`](examples/claude_desktop_config.json).
The server exposes 38 tools with flat arguments: 11 v4 protocol tools (see
[Model-as-perceiver](#model-as-perceiver-v4-two-parallel-systems)), 24 v3 tools
and 3 code-video/pipeline tools (`svaf_codevideo_analyze`, `svaf_codevideo_search`, `svaf_pipeline`).
The v3 tools are legacy/co-pilot compatibility; their canonical subset is
`svaf_ingest`, `svaf_ingest_async`, `svaf_job_status`, `svaf_read`, `svaf_look`,
`svaf_perceive_window`, `svaf_query_video`, `svaf_answer`, `svaf_zoom_video`,
`svaf_verify_video`, `svaf_coverage`, `svaf_build_tracks`, `svaf_tracks`,
`svaf_vision_manifest`, `svaf_apply_vision` and `svaf_clip_video`. See
[docs/MCP.md](docs/MCP.md).

### Code-video forensics (vendored `video-code-studio` skill)

SVAF bundles the MIT-licensed
[`GPT-code-video-skills`](https://github.com/zhenbai123/GPT-code-video-skills)
skill (`skills/video-code-studio/`, pinned commit `7121f95`) and wraps its
stdlib-only analyzer. It writes a shot-by-shot `DOSSIER.md`, `analysis/*.md`
(prompt reverse specs, shot list, cadence, overlays/assets/audio maps),
6-language `viewer.html`, contact sheet, waveform, per-clip tri-frames and
signal metrics (dup ratio, flatness, dominant Hex swatches, source estimate,
BPM). No model calls.

```bash
svaf codevideo analyze path/to/video.mp4 -o output/codevideo/demo --lang en
svaf codevideo analyze output/demo.svaf --lang en      # reuse a SVAF index's media
svaf codevideo digest output/codevideo/demo --lang en
svaf codevideo inspect-window video.mp4 --start 5.2 --end 7.0 --step 0.05 --speed 0.25
svaf codevideo search "remotion" --track engines --lang en
```

MCP tools: `svaf_codevideo_analyze` and `svaf_codevideo_search`. See
[docs/CODE-VIDEO.md](docs/CODE-VIDEO.md).

### One-command full pipeline

```bash
svaf pipeline path/to/video.mp4          # acquire -> ingest-v2 (read) -> codevideo analyze
svaf pipeline "https://..." -o output/pipeline/my-run --lang en
```

Returns one JSON summary (`schema: svaf-pipeline/1`) with per-stage status and
timings plus every artifact path (`media`, `.svaf` index, `.svaf.json`
projection, `DOSSIER.md`, `viewer.html`, `contact_sheet.jpg`, `waveform.png`,
`analysis/`, `pipeline.json`). See
[docs/FULL-PIPELINE.md](docs/FULL-PIPELINE.md).

### v2 full-context index (legacy v3 index)

The v2 storage foundation is available alongside v1. It stores a video as a
SQLite `.svaf` index with intervals, observations, evidence, runs and a
segment-based coverage ledger. The v1 `.svaf.json` remains the compact
projection.

```bash
# Import an existing v1 document into a v2 index
python python/svaf_cli.py store-import output/episode.svaf.json output/episode.svaf

# Ingest directly into a v2 index (default depth=read: fast skeleton)
python python/svaf_cli.py ingest-v2 "local.mp4"
python python/svaf_cli.py ingest-v2 "https://www.youtube.com/watch?v=..." --asr-mode api
# Full eager layers (OCR + audio events; max adds diarization)
python python/svaf_cli.py ingest-v2 "local.mp4" --deep --profile balanced
python python/svaf_cli.py ingest-v2 "local.mp4" --deep --profile max
python python/svaf_cli.py ingest-v2 "local.mp4" --deep --profile balanced --sound
python python/svaf_cli.py ingest-v2 "local.mp4" --deep --profile balanced --vision
# On-demand OCR + sound for one timestamp window (fills only skipped layers)
python python/svaf_cli.py perceive output/episode.svaf 12:35 --window-ms 5000

# Agent-provided vision (no separate vision key)
python python/svaf_cli.py vision-manifest "local.mp4" --output-dir work
#   the AI agent reads the JPEGs, writes work/local.vision_replay.json
python python/svaf_cli.py ingest-v2 "local.mp4" --profile max \
  --vision-replay work/local.vision_replay.json
# or apply the replay to an existing index
python python/svaf_cli.py vision-apply output/episode.svaf work/local.vision_replay.json

# Inspect metadata and coverage
python python/svaf_cli.py store-info output/episode.svaf
python python/svaf_cli.py store-coverage output/episode.svaf --layer text

# Ask what is said/shown at 12:35 (deterministic, cited, no LLM)
python python/svaf_cli.py answer output/episode.svaf 12:35 --question "What ships?"

# Build and query the Phase 3 graph
python python/svaf_cli.py graph-build output/episode.svaf
python python/svaf_cli.py graph-query output/episode.svaf 12:35

# Phase 4 retrieval, zoom and verification
python python/svaf_cli.py query output/episode.svaf "What ships?" --at 12:35
python python/svaf_cli.py zoom output/episode.svaf 12:35 --layers speech,text
python python/svaf_cli.py verify output/episode.svaf 12:35
python python/svaf_cli.py chapters output/episode.svaf
python python/svaf_cli.py clip output/episode.svaf 12:35 12:45 --output clip.mp4

# Export a v1-compatible projection
python python/svaf_cli.py store-export output/episode.svaf output/episode.v1.json
```

`ingest-v2` defaults to `depth="read"` (shots, word ASR, subtitles and audio
silence/activity; OCR, PANNs sound events, diarization and API vision are
recorded `skipped` as `not run: on-demand layer (...)` and listed in
`svaf_read`'s `not_run:` line). Add `--deep` (or MCP `depth="deep"`) to run the
eager layers: `profile="fast"` = 1 OCR frame/shot; `balanced` adds ffmpeg audio
events and 2 OCR frames/shot; `max` adds speaker diarization and 3 OCR
frames/shot; `--sound` adds PANNs and `--vision` adds the paid vision layer.
`profile`, `sound` and `vision` only apply with `depth="deep"`;
`svaf_ingest_agent_vision` pins deep. Diarization prefers pyannote when
`HF_TOKEN` is set and
otherwise uses the open SpeechBrain ECAPA model, so `max` works without a
token (`SVAF_DIARIZER=auto|pyannote|speechbrain|off`; `SVAF_DIARIZER_THRESHOLD`
defaults to 0.85; measured DER is in
[docs/DIARIZATION-BENCHMARK.md](docs/DIARIZATION-BENCHMARK.md)). Embedded and sidecar
subtitles (`.srt`, `.vtt`, `.ass`, including `movie.vi.srt`) take priority over
OCR; set `SVAF_SUBTITLE_LANG=vi` to pick a track when several exist. OCR runs
only on shots not covered by subtitles and is recorded as sampled `partial`
coverage, including when a sample finds no text. Vision is opt-in (`--vision`,
capped by `--vision-max-frames`, default 20) and requires a provider key; each
frame is `partial`, shots beyond the cap are `missing`, and provider failures
are `error`.

ASR decodes audio in 10-minute chunks with 1.5 s overlap and dedupes words at
the seams (`SVAF_ASR_CHUNK_MS`, `SVAF_ASR_OVERLAP_MS`). `--asr-mode api`
uploads those chunks to an OpenAI-compatible `/audio/transcriptions` endpoint
(`SVAF_ASR_BASE_URL`, `SVAF_ASR_API_KEY`, `SVAF_TRANSCRIBE_MODEL=whisper-1`);
`auto` tries the API and falls back to local faster-whisper. A 45-minute file
becomes five uploads under 19 MB each. Missing optional extractors
are recorded as `skipped` coverage with a reason, never fatal. The first
faster-whisper run downloads the selected model. Ingest never overwrites an
existing `.svaf`/`.svaf.json` (numeric suffix on collision) and removes its
partial index if extraction crashes.

### Agent vision without a second key

`vision-manifest` is an MCP-shaped request/response contract for the AI agent
already reading the video: SVAF extracts one JPEG per shot and writes timestamps
plus the expected JSON schema; the agent reads those images with its own model
and writes a replay; `--vision-replay` stores the descriptions as visual
observations with `extractor="agent-vision"`, evidence and sampled `partial`
coverage. The MCP server exposes the same loop as `svaf_vision_manifest` and
`svaf_ingest_agent_vision`, so an MCP client can do it without a separate
vision API key. `HF_TOKEN` is only for pyannote's gated speaker weights; an LLM
such as DeepSeek cannot replace diarization.

### Sound understanding

`ingest-v2 --deep --sound` adds PANNs AudioSet labels (gunfire, music, sirens,
vehicles, footsteps, alarms) as `sound_event` observations with evidence.
The model is local and opt-in because inference is heavy for long videos.
DeepSeek can read the resulting labels but cannot hear the audio itself. A
10-question retrieval check scores 10/10; ten human-labeled ESC-50 clips also
score 10/10 top-5. See
[docs/SOUND-BENCHMARK.md](docs/SOUND-BENCHMARK.md) and
[docs/SOUND-INDEPENDENT.md](docs/SOUND-INDEPENDENT.md).

### Full-context fusion

`answer_at` now bundles speech, visual, OCR and non-speech sound in one cited
answer: up to 24 OCR lines and five distinct AudioSet labels from the window,
plus the nearest speech and visual claims. A 10-question, 40-fact fusion
benchmark requires every answer to cite all four channels and scores **10/10
answers, 40/40 channel facts**. The same harness scores **10/10, 40/40** on a
5:31 NASA explainer, a different genre with archival footage and diagrams; its
full timeline read is in
[docs/CURRENT-VIDEO-READ.md](docs/CURRENT-VIDEO-READ.md). See
[docs/FUSION-BENCHMARK.md](docs/FUSION-BENCHMARK.md) and
[docs/SECOND-VIDEO-TEST.md](docs/SECOND-VIDEO-TEST.md).
Both current videos are fully covered at shot level: the 15:25 game video has
160 shot frames + 147 motion peaks + 20 curated keyframes (**0 missing**) and
OCR densified to 4.1%; the NASA explainer has two fixed frames plus a motion
peak per shot with OCR densified from 0.9% to 3.7%. Full reads:
[docs/GAME-VIDEO-READ.md](docs/GAME-VIDEO-READ.md) and
[docs/CURRENT-VIDEO-READ.md](docs/CURRENT-VIDEO-READ.md).

### Denser OCR

`ocr-densify index.svaf video.mp4 --frames 8` replaces the OCR layer on an
existing index with a denser frame grid, without re-running ASR or sound. On the
5:31 NASA explainer it raised text observations from 88 to 191 and text coverage
from 0.9% to 3.7%.

### Motion-aware keyframes

`motion-manifest video.mp4 --per-shot 1` computes dense optical flow between
low-resolution candidates, keeps the strongest non-adjacent peaks inside each
shot, and OCR-filters full-screen map/pause menus. This targets real action and
transitions instead of fixed midpoint sampling or brightness changes.

### Look and tracks

`svaf_look` opens the actual source frames at a timestamp for visual
verification (MCP returns image content; CLI `look` writes JPEGs). Action
tracks are built with `svaf actions-build index.svaf` and queried with
`svaf tracks index.svaf --action drive`. Tracks are lexical/heuristic and carry
a motion score and evidence.

### Local web player

`svaf web output/episode.svaf --port 8765` opens a local player: timeline,
question box, clickable cited claims, source-frame inspection and coverage.
See [docs/WEB-PLAYER.md](docs/WEB-PLAYER.md).

### Vietnamese queries

Vietnamese questions are expanded to English retrieval terms while keeping
Latin entities; set `SVAF_VECTOR_MODEL` to a multilingual embedding model for
broader semantic search. See [docs/VIETNAMESE.md](docs/VIETNAMESE.md).

### OAuth hosted connector

HTTP MCP can run as an OAuth 2.1 resource server behind any OIDC provider. See
[docs/OAUTH.md](docs/OAUTH.md); `SVAF_MCP_TOKEN` remains available for static
bearer clients.

### Ask at a timestamp

`answer <index> 12:35` is the deterministic “12:35” contract: no LLM, no
free-form summary. It returns per-claim speech/visual/text with the exact
stored quote, `observation_id`, evidence, and the coverage ratio plus gaps for
the requested window. If the window is a gap or has no observations, the
answer is `unknown` and the gap is reported. See
`test/fixtures/truth_1235.json` and `test/test_answer_contract.py`.

### Build the graph

`graph-build <index.svaf>` fuses observations into scene events, extracts
canonical entities, links speaker/source mentions with evidence, writes
structured claims with `claim_evidence(stance)`, and produces micro/meso/macro
summaries. It is deterministic and rerunnable: a rebuild clears the run's graph
first. `graph-query <index> 12:35` returns events, claims, relations and
entities with timestamps. `SVAFStore.verify_graph()` reports missing evidence,
orphan entities or empty events.

Agent/LLM enrichment uses a replay contract: `graph-enrich-manifest <index>`
returns observations and evidence; an agent submits entities/relations/claims
to `graph-enrich-apply <index> payload.json`. Every accepted relation/claim
must name an observation, and SVAF uses its existing evidence id; uncited items
are rejected.

### Retrieval and verification

`query <index> "question" [--at 12:35]` indexes observations, claims, events and
summaries in FTS5, returns `retrieved[]` with scores and citations, and builds
only cited extractive claims. `zoom` returns the raw window with coverage and a
persistent cache; `verify` checks each claim's evidence and returns
`unknown` when citations are missing. The 20-question truth benchmark scores
**Recall@10 1.0 / MRR 0.85** with zero uncited claims. FTS5 is always on.
`sentence-transformers` is used for neural vectors when installed
(`SVAF_VECTOR=st`, default); `SVAF_VECTOR=hash` is the dependency-free
fallback, and `SVAF_VECTOR=off` keeps lexical-only. On the paraphrase
benchmark, hash scores **0.80 Recall@5 / 0.52 MRR** and neural scores
**1.00 / 1.00**. A 20-question visual benchmark on DeepSeek keyframes scores
**20/20, MRR 0.65**; Claude Haiku 5.5 and Gemini 4 Argon score 19/20 each on
the frame-corrected labels, and the user confirmed the labels on 2026-12-12. A
three-genre, one-call read benchmark (game, NASA explainer, NASA briefing)
scores **30/30 with 100% timestamp citations**. See
[docs/RETRIEVAL-BENCHMARK.md](docs/RETRIEVAL-BENCHMARK.md),
[docs/VISUAL-BENCHMARK.md](docs/VISUAL-BENCHMARK.md) and
[docs/MULTIGENRE-BENCHMARK.md](docs/MULTIGENRE-BENCHMARK.md). A separate
held-out 10-question split scores **10/10** at budgets 600–4000 with 100%
timestamp citations; see [docs/HELDOUT-EVAL.md](docs/HELDOUT-EVAL.md). `clip` cuts the
source video for a timestamp range.

MCP resources (read-only, bounded; timeline returns `truncated`/`next_cursor`):

- `svaf://{index_id}/manifest`
- `svaf://{index_id}/coverage`
- `svaf://{index_id}/timeline/{from_ms}-{to_ms}`

The v2 storage, extractors, graph and query planner are implemented as described above.
`.svaf` uses WAL; copy it with `SVAFStore.pack()` / checkpoint, not by copying
the main file while it is open. See `docs/ARCHITECTURE.md` and
`docs/BLUEPRINT-SVAF-v2.md` for the full design.

### Dive-Agent plugin

This repo is also a native Dive-Agent plugin (**T4 tools + T1 skill**): eight
`dive.svaf_*` tools plus the `svaf-video-reader` methodology. Build it inside the
Dive harness, or drop a built copy into `~/.dive/plugins/svaf-video-reader/`.
See [docs/DIVE_PLUGIN.md](docs/DIVE_PLUGIN.md).

## 🧠 Token economics

| Source | Raw pixels (est.) | SVAF | Reduction |
|---|---:|---:|---:|
| Facebook Reel, 1 min | ~108k tokens | ~3k | **97%** |
| YouTube video, 10 min | ~600k tokens | ~8k | **99%** |
| Episode, 45 min `.ts` | ~2.7M tokens | ~25k | **99%+** |

## 🏗️ Architecture

```
Input → URL detection → FFmpeg source resolution
                              ↓
          ┌──────────────┬──────────────┐
          │ Audio layer  │ Scene layer  │  (parallel)
          │ Whisper STT  │ FFmpeg I-scan│
          └──────┬───────┴──────┬───────┘
                 │              │
          Vision + OCR layer (per keyframe)
                 │
          Temporal index → .svaf.json
```

Full detail in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 📁 Project structure

```
SVAF/
├── python/
│   ├── svaf_converter.py     # CLI + Python API, orchestrates the layers
│   ├── svaf_pipeline.py      # the 4 async layers
│   ├── svaf_reader.py        # query interface
│   ├── online_reader.py      # URL detection + yt-dlp + ffprobe
│   ├── svaf_cli.py           # unified JSON CLI (used by the Dive tools)
│   ├── svaf_mcp_server.py    # MCP server (18 tools, stdio + streamable HTTP)
│   ├── svaf_store.py         # v2 SQLite index (runs, coverage, evidence)
│   ├── svaf_extract.py       # Phase 2 extractors (shots, ASR, OCR, audio)
│   ├── svaf_asr.py           # chunked word ASR (local + API, overlap dedupe)
│   ├── svaf_answer.py        # deterministic cited answer at a timestamp
│   ├── svaf_query.py         # FTS5 retrieval, cited query, zoom, verify
│   ├── svaf_graph.py         # Phase 3 fusion: events, entities, claims, summaries
│   ├── svaf_sound.py        # PANNs AudioSet sound events
│   ├── svaf_ingest.py        # v2 ingest profiles
│   └── svaf_v1_compat.py     # v1 JSON ↔ v2 store bridge
├── src/                      # Dive-Agent plugin (TypeScript)
│   ├── index.ts              # DivePlugin default export
│   ├── apply.ts              # registers tools + skill
│   ├── tools.ts              # 8 tool specs + handlers
│   ├── skill.ts              # T1 skill contribution
│   └── python-runner.ts      # spawns svaf_cli.py
├── skills/svaf-video-reader/SKILL.md
├── test/                     # pytest suite + fixture video
├── dive-plugin.json          # Dive-Agent plugin manifest (V3)
├── CHANGELOG.md
└── docs/ · examples/
```

## ⚙️ Configuration

All configuration is environment variables (see [`.env.example`](.env.example)):

| Variable | Purpose | Default |
|---|---|---|
| `SVAF_OUTPUT_DIR` | Where `.svaf.json` files are written/read | `<repo>/output` |
| `SVAF_PYTHON` | Interpreter used by the Dive tools | `python` |
| `SVAF_VISION_BASE_URL` | OpenAI-compatible gateway (preferred) | — |
| `SVAF_VISION_API_KEY` / `ANTHROPIC_API_KEY` | Vision + transcription key | — |
| `SVAF_VISION_MODEL` | Vision model | `claude-haiku-4-5-20251001` |
| `SVAF_TRANSCRIBE_MODEL` | API transcription model | `gpt-4o-mini-transcribe` |
| `SVAF_MCP_TRANSPORT` | `stdio` or `http` | `stdio` |
| `SVAF_MCP_HOST` / `SVAF_MCP_PORT` | HTTP bind host / port | `127.0.0.1` / `8090` |
| `SVAF_COOKIES_FILE` / `SVAF_COOKIES_<PLATFORM>` | Netscape cookies.txt for yt-dlp social downloads (`--cookies`); also auto-discovers `cookies/<platform>.txt` (e.g. `cookies/youtube.txt`) or `cookies/cookies.txt`; gitignored, never logged | - |
| `ANTHROPIC_BASE_URL` | Anthropic-native endpoint override | `api.anthropic.com` |

## ❓ FAQ

### Do I need an API key?

No. Without a key SVAF still produces a transcript (local `faster-whisper`) and
on-screen text (local OCR). The key only adds AI scene descriptions and lets you
use API transcription.

### It says "ffprobe not found".

Install FFmpeg and put `ffmpeg`/`ffprobe` on your PATH, then restart your shell.

### Vision is skipped / "gateway blocks image input".

Your gateway rejected image input; SVAF disables the vision layer and continues
with transcript + OCR. Set a vision-capable `SVAF_VISION_MODEL` or use
Anthropic-native.

### Cache misses a relative path.

SVAF stores the source string in the document and resolves local paths to
absolute paths against the current working directory. Use an absolute source
path (or run from the same directory) when reusing a cache across shells.

## 🤝 Contributing

1. Fork the project
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## 📄 License

MIT — see [LICENSE](LICENSE).

## 🙏 Acknowledgments

- [FFmpeg](https://ffmpeg.org/) — decoding, keyframe scan, frame extraction
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) — social/stream resolution
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) — local transcription
- [RapidOCR](https://github.com/RapidAI/RapidOCR) — local on-screen text OCR
- [Model Context Protocol](https://modelcontextprotocol.io/) — MCP server surface
- [Dive-Agent](https://github.com/duclm1x1/Dive-Agent) — plugin host
