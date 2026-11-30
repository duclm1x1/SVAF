# Changelog

## Unreleased — v2 storage foundation

- Added `python/svaf_store.py`: SQLite `.svaf` schema with `runs`, intervals,
  observations, evidence, tracks, events and segment-based coverage.
- Added `python/svaf_v1_compat.py`: v1 `.svaf.json` import/export bridge.
- Added CLI `store-info`, `store-coverage`, `store-export`, `store-import`.
- Added v2 ingest (`ingest-v2`) with profiles:
  - `fast`: real shot detection + word-level ASR + OCR tracks;
  - `balanced`: adds ffmpeg audio events + denser OCR + optional vision;
  - `max`: adds optional pyannote diarization + denser OCR + optional vision.
  Optional extractors record `skipped` coverage instead of failing.
- ASR decodes audio through ffmpeg into a WAV/numpy array, avoiding PyAV API
  drift between `faster-whisper` and new `av` releases.
- Verified real v2 ingest on a 9 s speech clip: 10 shots, 28 words,
  95 observations, speech/text coverage 1.0.
- Added MCP resources `svaf://{index_id}/manifest`, `/coverage`, and
  `/timeline/{from_ms}-{to_ms}` with `index_id` allowlist checks.
- Added a synthetic Vietnamese truth harness (cuts, `đ`, tone pairs, price)
  and tests for coverage partition math, provenance, v1 edge cases and MCP
  resource safety.
- No v2 extractors/query planner yet; Wave 1 is storage only.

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
