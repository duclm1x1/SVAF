# SVAF v4 performance — protocol benchmark (no model calls)

Measured 2026-12-21 on the `bench/v4-performance` branch (base `465f1ba`).
This benchmark covers the deterministic v4 surfaces only:
`svaf_protocol.open_source`, `map_index` (`brief` vs `rich`) and `serve_frames`
(point frames and sampled sheet). It does **not** call a model, System B, or any
paid API.

## Reproduce

```bash
python python/svaf_bench_v4.py \
  --source fixture=test/fixtures/svaf_test.mp4 \
  --source "sintel=E:/AI/SVAF - AI Video reading/SVAF WEBSITE/svaf-cloud/media/web/sintel-720p.mp4" \
  --output-dir /tmp/svaf-bench-v4-2026-12-21 \
  --question "What happens?" --token-budget 2000 --sheet-tiles 8
```

`--source` is repeatable as `LABEL=PATH`; `--output-dir` must be fresh for each
run (the script refuses to overwrite an existing index). The command prints one
JSON document (`schema: "svaf-bench-v4/1"`).

## Method

- **Environment:** AMD Ryzen 9 5900X (12 cores / 24 threads), 63.9 GB RAM,
  Windows 11 Pro 10.0.26300, Python 3.13.18, FFmpeg/ffprobe
  `N-127579-g5cb9fcd211-20261016`.
- **Inputs:** `test/fixtures/svaf_test.mp4` (27,430 B, 9,000 ms, 3 shots, no
  audio) and the 720p Sintel web encode (201,701,887 B, 888,032 ms, H.264/AAC).
- **Runs:** 3 independent runs, each in a fresh output directory. Tables show
  **median (min–max)**.
- **What is timed:** the protocol function call only (in-process `perf_counter`);
  Python interpreter startup/imports are excluded.
- **Launches:** `subprocess.Popen` is wrapped during each measured call and
  counts `ffmpeg` and `ffprobe` process starts separately.
- **Tokens:** `text_tokens_est = len(map_content) // 4`, the same character/4
  heuristic as `svaf_context.py:166`. Image tokens depend on the receiving model
  and are not estimated; image bytes/count are reported instead.
- **Protocol index:** `svaf_open` builds a fresh `.svaf` + deterministic digest;
  no ingest (ASR/OCR/PANNs) is run. `map` is measured on the warm run; both
  presets use the same run, question, and `token_budget=2000`.
- **Frames:** point mode requests 4 frames at 10%, 35%, 60%, 85% of duration;
  sheet mode requests 8 tiles over `[0, duration]`.

## Results

### Fixture — 9 s, 3 shots, no audio

| Call | Wall ms (median, min–max) | ffmpeg | ffprobe | Output |
|---|---:|---:|---:|---|
| `open_cold` | **507** (421–537) | 4 | 7 | created index, 3 shots, 1 overview sheet, no waveform |
| `open_warm` | **43** (37–47) | 0 | 1 | reused index, new run, no digest rebuild |
| `map_brief` | **16** (13–16) | 0 | 0 | 796 chars / 199 tokens, 1 image (7,749 B), 5 gaps, not truncated |
| `map_rich` | **5** (4–6) | 0 | 0 | 859 chars / 214 tokens, 1 image (7,749 B), 5 gaps, not truncated |
| `frames_points` (4) | **166** (135–177) | 1 | 2 | 4 items, 35,386 B |
| `frames_sheet` (8 tiles) | **145** (139–152) | 1 | 2 | 1 page, 8 tiles, 15,008 B |

Rich vs brief on the fixture: **+63 chars / +15 estimated tokens**, **0 extra
images**.

### Sintel — 14:48 (888,032 ms), audio present

| Call | Wall ms (median, min–max) | ffmpeg | ffprobe | Output |
|---|---:|---:|---:|---|
| `open_cold` | **46,320** (41,678–69,008) | 8 | 9 | created index, 98 digest shots, 2 overview sheets + waveform |
| `open_warm` | **63** (48–13,349) | 0 | 1 | reused index, new run; one 13.3 s disk/AV outlier |
| `map_brief` | **28** (27–32) | 0 | 0 | 1,593 chars / 398 tokens, 3 images (469,925 B), 5 gaps, not truncated |
| `map_rich` | **11** (9–12) | 0 | 0 | 1,656 chars / 414 tokens, 3 images (469,925 B), 5 gaps, not truncated |
| `frames_points` (4) | **5,874** (5,400–6,251) | 1 | 2 | 4 items at 88,803 / 310,811 / 532,819 / 754,827 ms, 168,594 B |
| `frames_sheet` (8 tiles) | **5,973** (5,737–6,673) | 1 | 2 | 1 page, 8 tiles, 42,620 B |

Rich vs brief on Sintel: **+63 chars / +16 estimated tokens (~4%)**, **0 extra
images**. `map` never launches ffmpeg/ffprobe; it only reads the cached digest
and dossier.

## What the numbers mean

- **Cold open is the expensive step.** It builds the deterministic digest:
  17 total ffmpeg/ffprobe launches and 46 s median for a 14:48 film on this
  machine (range 42–69 s). Warm open is ~0.06 s with only one `ffprobe` call and
  no media regeneration. A repeated `svaf_open` is therefore cheap; pay the cold
  cost once per source.
- **`svaf_map` is negligible in CPU/launch terms.** Brief/rich return in
  5–32 ms with **0** ffmpeg/ffprobe launches. The dominant payload is images:
  470 KB (2 overview sheets + waveform) on Sintel; text is ~400 estimated tokens
  at budget 2000 and was not truncated.
- **`rich` is currently a text preset, not a richer image packet.** With no
  ingest transcript in this protocol-only index, rich adds only the fixed rich
  hint line (+63 chars, +15–16 tokens); image count/bytes are identical to
  brief. Extra detail sheets are fetched on demand with
  `svaf_frames(mode="sheet")`, not by `map(preset="rich")`.
- **Frames cost seconds on a long film, milliseconds on the fixture.** Four
  point frames and one 8-tile sheet each take ~5.4–6.7 s on Sintel, with exactly
  1 ffmpeg + 2 ffprobe launches. The server caps are 24 point frames/call and 64
  tiles/sheet; request only what the question needs.
- **Not an apples-to-apples comparison with v3.1 ingest timings.** v3.1
  fast-read numbers (`~26 s` read / `~41 s` deep / `~60 s` deep+sound on a
  12-minute audio source, `docs/FAST-READ-BENCHMARK.md`) include ASR, subtitles
  and audio extraction. v4 `open` builds only the deterministic digest and
  leaves heavy extractors as opt-in co-pilots, so the two measure different work.
- **Digest shot count differs from ingest shot count.** `open` found 98 shots on
  Sintel; the M7 deep ingest index has 141 shots (different detector). This
  benchmark reports the protocol digest's own count.

## Limitations

- One machine, one OS, 3 runs; cold-open and warm-open times are sensitive to
  filesystem/AV scanning (one warm-open outlier: 13.3 s).
- No model calls: System A end-to-end perception latency, System B runner
  latency, provider cost, and v4 answer accuracy are **not** measured here.
- `rich` with an ingested transcript, claims, and observations can be larger
  than this protocol-only index; rerun on an ingested `.svaf` to measure that.
- Image tokens are model-dependent and excluded from `text_tokens_est`.

## Verification

- `python -m pytest -q test/test_bench_v4.py` → **2 passed** (fixture run +
  CLI JSON contract).
- The report is checked by `test/test_docs_v4.py`.
