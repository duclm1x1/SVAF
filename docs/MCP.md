# SVAF as an MCP server

`python/svaf_mcp_server.py` exposes SVAF to any Model Context Protocol client
(Claude Desktop, Cursor, Cline, Dive, ChatGPT connectors, Gemini clients, …)
using the MCP Python SDK **2.x** (`mcp>=2,<3`).

## Canonical v4 tools (System A: protocol)

These 11 tools let the calling model perceive video itself while SVAF serves
evidence, enforces coverage and budgets, and stores memory. They make no model
API calls and read no model keys. Driver guide:
[`skills/svaf-scout/SKILL.md`](../skills/svaf-scout/SKILL.md). Design:
[MODEL-AS-PERCEIVER.md](MODEL-AS-PERCEIVER.md).

| Tool | Read-only | Arguments |
|---|---|---|
| `svaf_open` | no | `source` (required), `output_dir`, `perceiver` (default `unknown`), `skill_version`. Mints a run and runs the deterministic digest once. |
| `svaf_map` | yes | `index`, `run_id` (required), `question`, `at`, `focus`, `token_budget` (default 2000), `preset` (`brief` default / `rich`). Default packet: dossier + overview contact sheet + waveform. |
| `svaf_frames` | yes | `index`, `run_id`, `points` (CSV timestamps), `spans` (CSV `start-end`), `mode` (`frames` / `sheet`), `count`, `long_edge` (default 1280). Serves evidence-backed frames or contact sheets. |
| `svaf_audio` | yes | `index`, `run_id`, `spans`, `at`, `window_ms` (default 5000), `max_seconds` (default 30). Serves WAV clips; errors for audio-less sources. |
| `svaf_search` | yes | `index`, `query` (required), `at`, `top_k` (default 10). Searches recorded claims and observations. |
| `svaf_record` | no | `index`, `run_id`, `observations` (required array). Evidence-bound, all-or-nothing: any observation without valid same-run `served_evidence` rejects the whole batch. |
| `svaf_verify` | yes | `index`, `run_id`. Verifies recorded observations against their cited evidence. |
| `svaf_scout_start` | no | `index`, `mode` (`external` default), `preset`, `layers`, `segments`, `budget`. Creates a persistent scout job. |
| `svaf_scout_claim` | no | `index`, `job_id`, `worker_id` (required), `perceiver`, `lease_ms` (default 120000). Leases exactly one segment atomically. |
| `svaf_scout_finish` | no | `index`, `job_id`, `segment_id` (required), `status` (`done` default / `partial` / `failed`), `summary`. A `done` finish is coerced to `partial` while planned layers are not covered. |
| `svaf_scout_status` | yes | `index`, `job_id` (required). Job status and per-segment progress. |

Mode exclusivity: `svaf_scout_claim` claims only `mode="external"` jobs. Runner
jobs (`mode="runner"`) are driven by System B and are never claimed here.

The v4 protocol is also available as `svaf protocol <subcommand>` in the CLI
(`open`, `map`, `frames`, `audio`, `search`, `record`, `verify`, `scout-start`,
`scout-claim`, `scout-finish`, `scout-status`).

## Code-video forensics and pipeline tools (vendored `video-code-studio` skill)

These 3 tools wrap the vendored MIT skill `skills/video-code-studio/`
(upstream `zhenbai123/GPT-code-video-skills`, pinned commit `7121f95`) and the
end-to-end pipeline. No model calls. Details: [CODE-VIDEO.md](CODE-VIDEO.md)
and [FULL-PIPELINE.md](FULL-PIPELINE.md).

| Tool | Read-only | Arguments |
|---|---|---|
| `svaf_codevideo_analyze` | no | `source` (required; video path/URL, `.svaf` index or `.svaf.json`), `output_dir` (default `<output>/codevideo/<stem>`), `lang` (`zh-CN|zh-TW|en|es|ru|ja`, default `en`), `cut_sensitivity` (default 0.30), `min_clip` (default 0.35). Runs shot-by-shot signal forensics and writes `DOSSIER.md`, `analysis/*.md`, `contact_sheet.jpg`, `waveform.png`, per-clip tri-frames, `viewer.html` and prompt specs; returns JSON paths + clip metrics + digest. |
| `svaf_codevideo_search` | yes | `query`, `track` (`engines|motion|promo|explainer|editing|shorts|animation|audio_avatar`), `live` (default false; GitHub), `min_stars`, `limit` (default 20), `lang`. Searches the curated 8-track open-source video ecosystem index. |
| `svaf_pipeline` | no | `source` (required; video path/URL), `output_dir` (default `<SVAF_DIR>/pipeline/<slug>`), `lang` (default `en`), `profile` (`fast|balanced|max`, default `balanced`), `cut_sensitivity` (0.30), `min_clip` (0.35), `timeout` (1800 s). Runs acquire → ingest-v2 (depth=read) → codevideo analyze and returns one `svaf-pipeline/1` JSON with steps, timings and all artifact paths; also writes `<output_dir>/pipeline.json`. |

CLI counterparts: `svaf codevideo analyze|digest|inspect-window|search`.

## v4 HTTP runner routes (System B)

System B (`svaf_runner`) calls a configured OpenAI-compatible model itself. It
is served from the same HTTP server as `/mcp`, with the same bearer auth
(`SVAF_MCP_TOKEN` / OAuth), and is opt-in: without `SVAF_MODEL_BASE_URL`,
`SVAF_MODEL_API_KEY` and `SVAF_MODEL`, runner calls raise `ModelError` before
any HTTP request. Routes:

- `POST /v1/read`: one-call read of a `source`, with optional `question`,
  `preset`, `scout` and `budget`.
- `POST /v1/scout`: starts a runner scout job for a `source` or an `index`;
  returns `202` with `job_id`.
- `GET /v1/jobs/{job_id}?index=<path>`: job status. `index` is required unless
  the job is known in memory.

Request and response details, budgets and the CLI counterparts (`svaf run`,
`svaf scout`, `svaf job`) are in [SVAF-RUNNER.md](SVAF-RUNNER.md).

## Legacy v3 tools (co-pilot compatibility)

The 24 v3 tools below remain available and unchanged for existing clients. They
are the co-pilot surface, where SVAF returns read/look/perceive results and the
client answers from them. New protocol work should use the v4 tools above.

## Canonical v2 tools

| Tool | Purpose |
|---|---|
| `svaf_ingest` | Build a v2 `.svaf` index (`depth="read"` default / `"deep"`, profile, sound, ASR, optional replay) |
| `svaf_ingest_async` | Start a background ingest job and return a job id |
| `svaf_job_status` | Check queued/running/completed/failed job status |
| `svaf_read` | One-call, token-budgeted `<video_content>` context with citations, gaps and `not_run:` hints |
| `svaf_look` | Actual source frames at a timestamp as MCP image content + claims |
| `svaf_perceive_window` | Fill skipped OCR/sound layers for a <= 60 s window around a timestamp |
| `svaf_query_video` | Hybrid retrieval + cited claims at an optional timestamp |
| `svaf_answer` | Deterministic cited answer at a timestamp |
| `svaf_zoom_video` | Observations, claims and coverage around one timestamp |
| `svaf_verify_video` | Verify each claim against its evidence |
| `svaf_coverage` | Per-layer coverage plus missing/error gaps |
| `svaf_build_tracks` | Build temporal action tracks from shot evidence |
| `svaf_tracks` | Query action spans by action, time or motion |
| `svaf_vision_manifest` | Frames (paths or inline MCP images) + replay schema |
| `svaf_apply_vision` | Apply an inline or file replay to an existing index |
| `svaf_clip_video` | Cut the source video to a timestamp range |

All `index` / `svaf_path` arguments accept `.svaf`, `.svaf.json`, or a cached
source. A v1 projection without a sibling v2 index is imported into a temporary
store, so an LLM does not need to know which format it has.

`svaf_ingest` defaults to `depth="read"` (fast skeleton: shots, word ASR,
subtitles, audio activity). Its `not_run:` line names layers that can be filled
with `svaf_look` (source pixels) or `svaf_perceive_window` (OCR + sound for a
window, gap-only, cached on repeat); pass `depth="deep"` for the eager layers
(`profile`, `sound`, `vision` only apply in deep). See
[FAST-READ.md](FAST-READ.md).

## Other tools

The legacy v1 family (`svaf_ingest_video`, `svaf_summarize_video`,
`svaf_search_video`, `svaf_seek_video`, `svaf_list_scenes`, `svaf_to_prompt`,
`svaf_list_cached`) remains for backward compatibility. New clients should use
the canonical tools above.

## Tools

All arguments are flat objects — no nested `params` wrapper.

| Tool | Read-only | Arguments |
|---|---|---|
| `svaf_ingest_video` | no | `input` (required), `output_dir`, `skip_vision`, `force_reingest` |
| `svaf_summarize_video` | yes | `svaf_path` |
| `svaf_search_video` | yes | `svaf_path`, `query`, `search_type` (`all`/`visual`/`transcript`/`text`), `max_results` |
| `svaf_seek_video` | yes | `svaf_path`, `timestamp_ms` |
| `svaf_list_scenes` | yes | `svaf_path` |
| `svaf_to_prompt` | yes | `svaf_path` |
| `svaf_list_cached` | yes | — |
| `svaf_vision_manifest` | no | `input` (required), `output_dir`, `frames_per_shot` |
| `svaf_ingest_agent_vision` | no | `input` (required), `replay_path` (required), `profile`, `output_dir`, `asr_mode` |
| `svaf_query_video` | yes | `svaf_path` (required), `question` (required), `at`, `window_ms`, `top_k` |
| `svaf_zoom_video` | yes | `svaf_path`, `at`, `window_ms`, `layers`, `max_items` |
| `svaf_perceive_window` | no | `svaf_path` (required), `at` (required), `window_ms` (0-30000, default 5000), `layers` (`text,sound`), `frames` (1-5, default 2) |
| `svaf_verify_video` | yes | `svaf_path`, `at`, `window_ms` |
| `svaf_clip_video` | no | `svaf_path`, `start`, `end`, `output` |

`svaf_path` is either a `.svaf.json` path or a source URL/path that was already
ingested. `svaf_ingest_video` reuses the cache unless `force_reingest: true`.

## Agent vision loop

`svaf_vision_manifest` extracts one JPEG per shot and returns a manifest with
timestamps and the expected reply schema. The MCP client reads those local
images with its own vision model, writes:

```json
{"model":"<agent model>","frames":[{"t_ms":516,"description":"...","tags":["..."],"onscreen_text":["..."],"motion_intensity":0.1}]}
```

then calls `svaf_ingest_agent_vision` with `replay_path`. Visual observations,
evidence and sampled coverage are written exactly like the API provider, with
no separate vision key. Server and client must share a filesystem.

## Transports

```bash
python python/svaf_mcp_server.py                  # stdio (default)
python python/svaf_mcp_server.py --http           # streamable HTTP :8090/mcp
python python/svaf_mcp_server.py --http --port 9000
```

Env: `SVAF_MCP_TRANSPORT=stdio|http`, `SVAF_MCP_HOST` (default `127.0.0.1`),
`SVAF_MCP_PORT` (default `8090`). HTTP clients connect to
`http://<host>:<port>/mcp`.

## Configure a client

See [`examples/claude_desktop_config.json`](../examples/claude_desktop_config.json).
Replace `<ABSOLUTE_PATH_TO_REPO>` with this repo's path, point `command` at the
virtualenv interpreter, and set a real key only if you want AI vision.

```json
{
  "mcpServers": {
    "svaf": {
      "command": "<ABSOLUTE_PATH_TO_REPO>/.venv/bin/python",
      "args": ["<ABSOLUTE_PATH_TO_REPO>/python/svaf_mcp_server.py"],
      "env": {
        "SVAF_OUTPUT_DIR": "<ABSOLUTE_PATH_TO_REPO>/output"
      }
    }
  }
}
```

On Windows use `<ABSOLUTE_PATH_TO_REPO>/.venv/Scripts/python.exe`; on
macOS/Linux use `<ABSOLUTE_PATH_TO_REPO>/.venv/bin/python`.

## HTTP auth

Set `SVAF_MCP_TOKEN` to require `Authorization: Bearer <token>` on every HTTP
request. For OAuth 2.1 / OIDC connectors set `SVAF_OAUTH_ISSUER`,
`SVAF_OAUTH_JWKS_URL`, `SVAF_OAUTH_AUDIENCE` and
`SVAF_OAUTH_RESOURCE`; see `docs/OAUTH.md`. Static token and OAuth can be enabled
together. Without auth, HTTP binds to loopback only; binding to `0.0.0.0`
without a token or OAuth is refused unless `SVAF_MCP_ALLOW_INSECURE=1`. Put TLS
in front for a public deployment.

## Inline images and replay

`svaf_vision_manifest(inline_images=true)` returns MCP `ImageContent` blocks for
the first `max_inline_images` frames, plus a text block with the manifest and
response schema. `svaf_apply_vision` and `svaf_ingest_agent_vision` accept an
inline `replay` object, so a hosted client does not need a shared filesystem.

MCP 2.x deprecated sampling (2026-07-28). SVAF does not require it; image content
and inline replay are the portable path.

## Notes

- The MCP server reuses the same cache as the CLI and the Dive tools, keyed by
  the source input — ingest once, query from any surface. Source lookup uses
  `SVAF_OUTPUT_DIR`; if ingest used a custom `output_dir`, pass the returned
  `svaf_path` to the query tools.
- Install with `pip install -r requirements.txt -r requirements_mcp.txt`.
- `ffmpeg`/`ffprobe` must be on PATH.
- HTTP binds to loopback by default. Set `SVAF_MCP_HOST=0.0.0.0` only behind a
  trusted network boundary; the server has no authentication.
