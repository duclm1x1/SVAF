# Productization — install, host, connect any LLM

SVAF v4.3.0 ships as a Python package, a wheel, a Docker image, a CLI and an MCP
server. Two parallel systems share one `.svaf` index:

- **System A — protocol (no SVAF model keys).** The calling harness's own model
  perceives video through the 11 v4 protocol tools and `svaf protocol ...` CLI;
  SVAF serves evidence, enforces coverage and budgets, and stores memory.
- **System B — runner (opt-in).** SVAF calls an OpenAI-compatible model through
  `svaf_model` / `svaf_runner`, exposed as `svaf run|scout|job` and HTTP
  `/v1/read`, `/v1/scout`, `/v1/jobs/{job_id}`.

The MCP server exposes 38 tools: the 11 v4 protocol tools, the 24 legacy v3
co-pilot tools and 3 code-video/pipeline tools (`svaf_codevideo_analyze`, `svaf_codevideo_search`, `svaf_pipeline`). The legacy v3 flow (`svaf_ingest` → `svaf_read`) remains
available for compatibility; new work should start with the v4 protocol.

## Install

```bash
pip install ".[mcp]"                  # core + MCP
pip install ".[mcp,neural,sound]"     # + SentenceTransformers + PANNs
```

Console scripts:

```bash
svaf --help
svaf-mcp                              # stdio
svaf-mcp --http                       # HTTP :8090/mcp
svaf-schemas                          # OpenAI + Gemini schemas
```

`ffmpeg` and `ffprobe` must be on PATH. A wheel can be built with
`python -m pip wheel . --no-deps`; the wheel exposes the same three scripts.

## Docker

```bash
export SVAF_MCP_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
```

The container listens on `0.0.0.0:8090`, stores indexes in `./data`, and refuses
to start without a token when bound to a non-loopback address. For a trusted
private network only, `SVAF_MCP_ALLOW_INSECURE=1` disables that guard.

## HTTP auth bridge

```bash
SVAF_MCP_TRANSPORT=http \
SVAF_MCP_HOST=0.0.0.0 \
SVAF_MCP_PORT=8090 \
SVAF_MCP_TOKEN=... \
svaf-mcp --http
```

Every HTTP request must send:

```
Authorization: Bearer <SVAF_MCP_TOKEN>
```

The server answers `401` without it. The default bind is `127.0.0.1` and no
token is required there. A public deployment needs TLS in front (reverse proxy
or tunnel); the server does not terminate TLS itself. The `/v1/*` runner routes
use the same bearer or OAuth protection as `/mcp`.

## Connect an LLM

| Client | Path |
|---|---|
| Claude Desktop / Cursor / Cline / Dive | stdio MCP server (v4 protocol tools and legacy co-pilot tools) |
| ChatGPT connector / custom GPT action | authenticated HTTP MCP, or the OpenAI schemas |
| Gemini / Gemini CLI / Vertex tools | authenticated HTTP MCP, or the Gemini schemas |
| DeepSeek / any agent | MCP, CLI, Python API, or System B HTTP `/v1/*` |

Schemas are generated at `schemas/svaf.openai.json` and
`schemas/svaf.gemini.json` with `svaf-schemas`. They expose the 11 canonical v4
protocol tools; the legacy v3 co-pilot tools stay available through MCP and are
not included in the schema files.

## System A: protocol

- `svaf protocol open|map|frames|audio|search|record|verify|scout-start|scout-claim|scout-finish|scout-status`
  drives the protocol from a shell. The MCP tools are `svaf_open`, `svaf_map`,
  `svaf_frames`, `svaf_audio`, `svaf_search`, `svaf_record`, `svaf_verify`,
  `svaf_scout_start`, `svaf_scout_claim`, `svaf_scout_finish`,
  `svaf_scout_status`.
- Driver guide: `skills/svaf-scout/SKILL.md`. Design: `docs/MODEL-AS-PERCEIVER.md`.
- Evidence and coverage are strict: observations must cite evidence served to
  the same run; a batch is all-or-nothing; exposure alone is partial; a scout
  finish with uncovered layers is coerced to `partial`.

## System B: runner (opt-in)

- Set `SVAF_MODEL_BASE_URL`, `SVAF_MODEL_API_KEY` and `SVAF_MODEL` to enable.
  Optional: `SVAF_MODEL_SCOUT`, `SVAF_MODEL_ANSWER`,
  `SVAF_MODEL_SCOUT_AUDIO`, `SVAF_MODEL_PRICE_IN`, `SVAF_MODEL_PRICE_OUT`.
- Without the three core variables, runner calls raise `ModelError` / return
  `config_error` before any HTTP request.
- CLI: `svaf run`, `svaf scout`, `svaf job`. HTTP: `POST /v1/read`,
  `POST /v1/scout` (returns `202` and `job_id`), `GET /v1/jobs/{job_id}`.
- Details, budgets and request shapes: `docs/SVAF-RUNNER.md`. Evaluation
  protocol: `docs/EVAL-v4.md`. The committed seed fixture is not independent,
  so no v4 accuracy figure is claimed until an independent set is run.

## Look, tracks, prewarm, jobs (legacy co-pilot and local tools)

- `svaf_look` returns actual source frames as image content plus the claims
  around the timestamp.
- `svaf_build_tracks` / `svaf_tracks` provide temporal action spans.
- `svaf web index.svaf` serves the local web player; see `docs/WEB-PLAYER.md`.
- Held-out evaluation: `python/svaf_eval.py`; `docs/HELDOUT-EVAL.md`.
- Vietnamese query expansion: `docs/VIETNAMESE.md`.
- `SVAF_PREWARM` (default on) warms the neural vector model at server start.
- `svaf_ingest_async` + `svaf_job_status` run long ingests in the background.

## OAuth 2.1

Set `SVAF_OAUTH_ISSUER`, `SVAF_OAUTH_JWKS_URL`, `SVAF_OAUTH_AUDIENCE` and
`SVAF_OAUTH_RESOURCE` to run HTTP MCP as an OAuth resource server; see
`docs/OAUTH.md`. Static `SVAF_MCP_TOKEN` can run alongside OAuth.

## Vision without a shared filesystem

`svaf_vision_manifest(inline_images=true)` returns MCP **image content blocks**
plus the replay schema. A hosted multimodal client can read the images directly.
`svaf_apply_vision` and `svaf_ingest_agent_vision` accept an **inline replay
object**, so the client does not need to write a local file.

MCP 2.x deprecated the `sampling` capability (2026-07-28 / SEP-2577). SVAF does
not depend on it; image content plus inline replay is the portable path. A
legacy sampling client can still drive the loop by reading the returned frames.

## Legacy co-pilot one-call read

```json
{"index": "episode.svaf", "question": "What ships on Friday?", "token_budget": 6000}
```

returns a cited `<video_content>` block with coverage and gaps. Every tool
accepts `.svaf`, `.svaf.json` or a cached source; a v1 projection without a
sibling v2 index is imported into a temporary store. This v3 co-pilot path
remains available alongside the v4 protocol.

## Verification

- `pytest -q` → **458 passed** (verified 2026-12-21 on Windows, Python 3.13.18,
  FFmpeg N-127579; the first cold run hit one 60s `ffprobe` timeout, and the
  clean full rerun passed in 971.72s).
- wheel build (`svaf-4.3.0-py3-none-any.whl`) + console-script smoke test.
- HTTP 401 without bearer token; 200 with token; OAuth JWT + metadata tests.
- inline MCP image content smoke test.
- `svaf_look` image content + action-track tests.
- v4 protocol/scout/runner/eval tests and smoke: `svaf protocol open` / `map`
  on the fixture; `svaf run` without model env returns `config_error`.
- legacy v3 benchmarks: `docs/MULTIGENRE-BENCHMARK.md`.
