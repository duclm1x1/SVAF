# Productization — install, host, connect any LLM

SVAF v3.0.0 ships as a Python package, a wheel, a Docker image, a CLI and an MCP
server. The canonical LLM surface is `svaf_read`; the canonical ingest is
`svaf_ingest`.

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
or tunnel); the server does not terminate TLS itself.

## Connect an LLM

| Client | Path |
|---|---|
| Claude Desktop / Cursor / Cline / Dive | stdio MCP server |
| ChatGPT connector / custom GPT action | authenticated HTTP MCP, or the OpenAI schemas |
| Gemini / Gemini CLI / Vertex tools | authenticated HTTP MCP, or the Gemini schemas |
| DeepSeek / any agent | MCP, CLI, or Python API |

Schemas are generated at `schemas/svaf.openai.json` and
`schemas/svaf.gemini.json` with `svaf-schemas`. They expose the 15 canonical
tools, not the legacy v1 family.

## Look, tracks, prewarm, jobs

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

## One-call read

```json
{"index": "episode.svaf", "question": "What ships on Friday?", "token_budget": 6000}
```

returns a cited `<video_content>` block with coverage and gaps. Every tool
accepts `.svaf`, `.svaf.json` or a cached source; a v1 projection without a
sibling v2 index is imported into a temporary store.

## Verification

- `pytest -q` → 192 tests
- wheel build + console-script smoke test
- HTTP 401 without bearer token; 200 with token; OAuth JWT + metadata tests
- inline MCP image content smoke test
- `svaf_look` image content + action-track tests
- three-genre read benchmark: `docs/MULTIGENRE-BENCHMARK.md`
