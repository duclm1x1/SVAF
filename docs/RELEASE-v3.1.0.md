# SVAF v3.1.0 — release notes

SVAF v3.1 makes reading fast by default: an AI can start reading a 12-minute
video in seconds, then look closer only where a question needs it.

## Highlights

- **Fast read by default.** `ingest_v2` / `svaf_ingest` now default to
  `depth="read"`: one ffmpeg pass finds shots while word ASR, subtitles and
  audio silence/activity run in parallel. OCR, PANNs sound events, diarization
  and API vision are recorded as `skipped` (`not run: on-demand layer (...)`)
  instead of blocking the first read. Add `--deep` / `depth="deep"` for the
  eager index (same layers as the old `profile` + `sound` path).
- **Look closer on demand.** New MCP tool `svaf_perceive_window` and CLI
  `perceive` fill OCR and sound for one <= 60 s window around a timestamp:
  gap-only (never overwrites subtitles or deep data), idempotent, cached
  repeats return with zero ffmpeg/model work, FTS/vector/zoom caches are
  refreshed. `svaf_read` lists what was not run (`not_run:`) with the tools to
  get it; `svaf_look` opens source pixels in a single ffmpeg decode.
- **Batched perception.** Deep OCR runs RapidOCR on in-memory raw frames
  (chunked frame extraction with per-chunk seek, no per-frame process spawn);
  PANNs runs batches of 32 windows and skips windows inside detected silence.
- **Benchmark on a 12-minute audio-bearing source:** read ~26 s (6 ffmpeg
  launches), deep ~41 s, deep + sound ~60 s, look 4 frames ~0.3 s, 10 s window
  perceive ~2 s (repeat 15-23 ms, 0 launches). See
  `docs/FAST-READ-BENCHMARK.md`.
- **A/B vs the pre-fast-read core on Elephants Dream (10:54):** full parity
  6:01 -> 2:07 (**2.84x**), default ingest 85.1 s -> 9.35 s (**9.10x**);
  identical ASR words (324/324), speaker turns (84/84, 7 speakers) and PANNs
  events (>= 99.5% matched). Scene-cut boundaries and low-resolution OCR
  differ; details and caveats in `docs/FAST-READ-AB.md`.
- **Store fixes:** WAL connections use `PRAGMA synchronous=NORMAL` (removed
  per-observation fsync overhead), `index_search` invalidates stale vector
  markers, and new coverage-span/run-config helpers back the on-demand updates.

## Quick use

```bash
pip install ".[mcp]"                 # or: pip install ".[mcp,neural,sound,oauth]"
svaf ingest-v2 video.mp4             # fast read skeleton (default)
svaf ingest-v2 video.mp4 --deep --profile max --sound   # full eager layers
svaf look video.svaf 02:45 --frames 4
svaf perceive video.svaf 02:45 --window-ms 5000
svaf-mcp --http                      # stdio by default; HTTP on :8090
```

MCP loop: `svaf_ingest` (default `depth="read"`) -> `svaf_read` -> follow the
`not_run:` hints with `svaf_look` (pixels) or `svaf_perceive_window` (OCR +
sound) -> cited answer. See `docs/FAST-READ.md` for the DeepSeek V4.1 Flash
walkthrough.

## Upgrade notes

- Existing commands keep working. `profile`, `sound` and `vision` only take
  effect together with `depth="deep"` / `--deep`; passing `sound=True` or
  `vision=True` in read depth is ignored with a warning. `vision_replay` still
  applies in both depths. `svaf_ingest_agent_vision` pins deep.
- No schema migration: `.svaf` stores stay schema version 2; run config gains
  `depth` and `perceived_windows`; `ingest_v2` results gain `depth` and
  `timings_ms`.
- MCP now exposes 24 tools (added `svaf_perceive_window`); CLI adds `perceive`
  and `ingest-v2 --deep`.
- Accuracy evaluation of the three reader tiers (speech; + look; + perceive)
  still needs an independently authored question set; the committed
  `test/fixtures/fastread_qa.json` is explicitly non-independent and no
  accuracy percentage is claimed.

## Verification

- `python -m pytest -q` -> **250 passed** (ffmpeg on PATH; local models
  cached); `python -m compileall -q python` exit 0.
- Benchmark recorded in `docs/FAST-READ-BENCHMARK.md`; A/B recorded in
  `docs/FAST-READ-AB.md`.
