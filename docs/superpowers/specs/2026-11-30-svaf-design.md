# SVAF v1.0.1 — design (2026-11-30)

## Intent
Make SVAF's promise true on a fresh machine: any MCP client (Claude Desktop,
Cursor, Cline, a local model host) can ingest a video and query the resulting
`.svaf.json` with no bespoke integration.

## Goal (END)
1. `python -m venv .venv && pip install -r requirements.txt -r requirements_mcp.txt`
   succeeds on Python 3.13.
2. CLI: ingest a local video, hit the cache on re-run (relative path or custom
   `--output-dir`), and answer summarize/search/seek/scenes/info/to-prompt.
3. MCP: server runs on `mcp>=2,<3`; 7 tools with flat input schemas; an MCP
   client can ingest + summarize over stdio; streamable HTTP starts on the
   configured port.
4. `pytest` suite covers reader, fusion, CLI cache/query, MCP schema + round-trip.
5. Docs, CI, changelog and version match the verified behavior.

## Non-goals / anti-goals
- No paid API calls, no social download E2E (no key/network in verification).
- No new features (no deltas, chapters, embeddings, UI, hosted service).
- No rewrite of the pipeline; no new abstraction layer.
- Do not touch `SVAF - Github/`, the website, or the outer legacy scripts.
- Do not attempt the Dive plugin TS build here (needs the sibling monorepo).

## Constraints
- Python 3.10+ in docs; verified on 3.13.18. FFmpeg/ffprobe required.
- Keep the existing module split and JSON schema (`svaf_version` 1.1).
- Import-time env config stays; tests monkeypatch env before import.
- Tool names stay `svaf_*`; existing client configs keep working.

## Approaches
- **A. Patch on the current SDK (pick).** Port `FastMCP` → `MCPServer`, flatten
  tool signatures, fix `run(transport="streamable-http", host=..., port=...)`,
  add pytest. Smallest diff that is true on today's install.
- **B. Pin `mcp<2`.** Less code, but fresh installs stay on a superseded SDK and
  the flat-schema/HTTP bugs remain. Rejected: shipping stale.
- **C. Rewrite the MCP server.** More risk, no user-visible gain. Rejected.

## Decisions
- `rapidocr_onnxruntime` (no Python 3.13 build, max 1.4.4 nonexistent) is
  replaced by `rapidocr>=3` + `onnxruntime`; pipeline supports the v3 result
  object (`txts`/`scores`/`boxes`).
- Cache lookup moves to one shared helper in `svaf_converter.py`: same
  filename derivation as the writer, plus `source.input` comparison with
  normalized absolute paths. CLI passes its active output dir.
- MCP tools take flat arguments (`input`, `svaf_path`, `query`, ...). This is
  the shape MCP clients render; the old single-Pydantic-`params` wrapper is
  dropped.
- Tests use the 27 KB fixture `test/fixtures/svaf_test.mp4` and require ffmpeg;
  they skip with an explicit reason if ffmpeg is missing.
- Version 1.0.1 in `package.json` / `dive-plugin.json`; `CHANGELOG.md` added.

## Left to the builder
- Exact pytest layout and fixtures.
- HTTP transport test method (subprocess + MCP client vs. app-level probe).
- Wording of README quickstart (venv + MCP config).
