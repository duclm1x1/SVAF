# SVAF fast read

SVAF's default ingest is a **fast read skeleton** designed for an AI reader
that should answer quickly and ask for more only where a question needs it.
The expensive layers (OCR, PANNs sound events, diarization) are not run by
default: they move to an explicit `deep` mode or to an on-demand
`svaf_perceive_window` call for a single 10–30 s span.

## read vs deep

`svaf_ingest(...)` / `ingest_v2(...)` default to `depth="read"`. Deep is
available as `svaf_ingest(depth="deep")`, `ingest_v2(..., depth="deep")` and
CLI `ingest-v2 --deep`. `--sound` and `--profile max` only affect `deep`;
passing them with `read` is ignored with a warning (no silent upgrade).

| Layer | `read` (default) | `deep` |
|---|---|---|
| speech | word ASR per shot (`complete` / `empty`) | same |
| text | subtitle observations; subtitle-covered spans `partial` (`subtitle text; OCR not run (on-demand)`), uncovered spans `skipped` with reason `not run: on-demand layer (ocr)` | subtitles + OCR for shots not ≥ 90% covered |
| audio | silence/activity observations, `complete` with reason `sound events not run (on-demand)` when `sound=False` | same + PANNs when `sound=True` (`--deep --sound`) |
| speaker | whole-duration `skipped`, reason `not run: on-demand layer (diarization)` | unchanged (`max` profile attempts diarization) |
| visual | `skipped` unless an agent vision replay is supplied | unchanged (API vision only when requested) |
| metadata | `complete` | `complete` |

A layer that was not run is never reported `complete`; its coverage stays
`skipped` (or `complete` for audio activity, whose not-run sound events are
derived from the run config instead).

## `svaf_read`: the `not_run` hint

`svaf_read` (backed by `svaf_context.build_context`) returns one compact
`<video_content>` block with metadata, a coverage line, facts or a timeline,
gaps, and — when layers were not run — one hint line right after coverage:

```
not_run: text(ocr), audio(sound), speaker — use svaf_look (source pixels) or svaf_perceive_window (OCR+sound for a span) to fill gaps
```

The list is derived from the run config (`depth`, `sound`, `has_audio`,
`perceived_windows`) plus coverage, not from coverage alone:

- `text(ocr)`: text coverage has `skipped` spans (`skipped_ms > 0`).
- `audio(sound)`: only for `depth == "read"` with `sound` not run, a source
  that has audio, and `perceived_windows` sound spans not yet covering the
  whole video.
- `speaker`: speaker coverage is `skipped` for the whole duration.

Stores without `depth` in the run config (legacy fixtures) emit no `not_run:`
line. The line is omitted when everything relevant was run.

## Filling gaps: `svaf_look` and `svaf_perceive_window`

- **`svaf_look`** (CLI `look <index> <at> [--window-ms 3000] [--frames 4]`)
  returns the actual source frames around a timestamp (MCP image content;
  paths in the CLI) plus the claims around them. Use it when the answer
  depends on pixels: faces, objects, gestures, on-screen layout, a caption
  that looks wrong.
- **`svaf_perceive_window`** (CLI
  `perceive <index> <at> [--window-ms 5000] [--layers text,sound] [--frames 2]`)
  fills not-run layers for a span. `window_ms` is the half-window; the cap is
  30 000 (a 60 s span). Text: OCR runs only on spans whose text coverage is
  `skipped`, and only those spans are replaced — subtitle observations and
  deep/previous OCR coverage are untouched. Sound: PANNs runs only on the
  parts not yet covered by `perceived_windows` with layer `sound` (and is
  skipped entirely when the run was `deep` with `sound=True`, or when the run
  config records `has_audio: false`, in which case no source is resolved and
  no audio decode is launched). Silences from the trimmed audio clip are
  converted to clip-relative timestamps before sound-event detection. A
  repeated or overlapping call returns the existing facts with
  `ran: {text: false, sound: false}`, `cached: true`, no ffmpeg launch and no
  model inference when the requested layers succeeded or had nothing to do
  (including a video-only source). A failed extraction is reported with
  `cached: false`; a previously failed sound step on an audio-bearing source
  is not recorded in `perceived_windows`, so a repeat retries it. New
  observations refresh the FTS search index, invalidate stale vectors and
  clear the zoom cache for the window. Pixels never come from perceive; use
  `svaf_look` for those.

## Coverage semantics

Coverage statuses are unchanged: `missing`, `partial`, `complete`, `empty`,
`skipped`, `error`.

- `complete` / `empty`: the layer ran over the span (found something or
  found nothing).
- `partial`: sampled coverage (subtitles, OCR frames, vision keyframes) with
  `sampled_ms`; the effective ratio credits 90 % of the sampled span.
- `skipped`: the layer did not run; the reason names the on-demand layer.
- `missing` / `error`: a real gap or failure.

`svaf_perceive_window` narrows skipped text spans to `partial` (or `error`
on OCR failure) and records sound spans in the run config
`perceived_windows`; it never overwrites subtitle text or a deep run.

## Deep mode

Use deep only when the whole video needs a precomputed index (e.g. a batch
job, offline search over OCR, or PANNs sound events over the whole file):

```bash
python python/svaf_cli.py ingest-v2 video.mp4 --output-dir out --deep
python python/svaf_cli.py ingest-v2 video.mp4 --output-dir out --deep --sound
python python/svaf_cli.py ingest-v2 video.mp4 --output-dir out --deep --profile max
```

Through MCP: `svaf_ingest(depth="deep", sound=True)`;
`svaf_ingest_async` accepts `depth` too. `svaf_ingest_agent_vision` stays
pinned to `depth="deep"` because its documented behavior is replay plus the
profile's eager layers.

## The reader loop (DeepSeek V4.1 Flash via MCP)

The MCP server instructions describe the loop, and every tool description
repeats the relevant part:

`svaf_ingest(depth="read") → svaf_read → svaf_look / svaf_perceive_window →
cited answer`

1. `svaf_ingest {input, output_dir}` — builds the read-depth index (default).
2. `svaf_read {index}` — compact `<video_content>` with coverage, timeline or
   cited facts, gaps, and the `not_run:` hint.
3. `svaf_look {index, at, window_ms: 3000, frames: 4}` — when a claim needs
   the pixels or the context has no text/visual evidence at that timestamp.
4. `svaf_perceive_window {svaf_path: index, at, window_ms: 5000, layers: "text,sound"}` —
   a 10 s span around the timestamp when the `not_run` line lists text or
   sound (repeat calls are cached no-ops when the layers were perceived
   successfully).
5. `svaf_answer {svaf_path: index, at}` or `svaf_query_video` for cited
   facts; `svaf_verify_video` checks every claim's evidence.
6. `svaf_ingest(depth="deep")` only if a full precomputed OCR/sound index is
   needed.

### Recorded CLI walkthrough on the read-depth fixture index

The same loop through the CLI equivalents on the loop-built 12-minute
read-depth fixture (`long_80x.mp4`: `test/fixtures/svaf_test.mp4` repeated 80×;
the fixture is video-only, with on-screen text `SCENE ONE`, `SCENE TWO`,
`SCENE THREE`):

1. **Ingest (read depth).**

   ```text
   > python python/svaf_cli.py ingest-v2 <fixture> --output-dir <dir>
   {"status": "success", "profile": "fast", "depth": "read",
    "svaf_path": "<dir>\\long_80x.svaf", "duration": 720000, "shots": 161,
    "words": 0, "subtitles": 0, "subtitle_observations": 0, "ocr_failures": 0,
    "timings_ms": {"shots": 734, "audio": 0, "asr": 0, "diarization": 0,
                   "subtitles": 31, "ocr": 0, "sound": 0, "total": 13743},
    "coverage": {"speech": {"ratio": null, "skipped_ms": 720000},
                 "text": {"ratio": null, "skipped_ms": 720000},
                 "audio": {"ratio": null, "skipped_ms": 720000},
                 "speaker": {"ratio": null, "skipped_ms": 720000},
                 "visual": {"ratio": null, "skipped_ms": 720000},
                 "metadata": {"ratio": 1.0, "skipped_ms": 0}},
    "warnings": ["ASR skipped: no audio stream"]}
   ```

2. **Read (`build_context`, the CLI equivalent of `svaf_read`).**

   ```text
   <video_content>
   source: D:\Temp\opencode\svaf_fastread_bench\long_80x.mp4
   duration: 12:00.000
   not_run: text(ocr), speaker — use svaf_look (source pixels) or svaf_perceive_window (OCR+sound for a span) to fill gaps
   </video_content>
   ```

   `audio(sound)` is absent because the source has no audio stream
   (`has_audio: false`); `speaker` is listed because diarization was skipped
   for the full duration, `text(ocr)` because every shot's text is skipped.

3. **Look at `00:04`.**

   ```text
   > python python/svaf_cli.py look <index> 00:04 --output-dir <dir>\look
   {"at": "00:04.000", "at_ms": 4000, "window_ms": 3000,
    "frames": [{"t_ms": 1750, "path": "...\\look_00_1750ms.jpg"},
               {"t_ms": 3250, "path": "...\\look_01_3250ms.jpg"},
               {"t_ms": 4750, "path": "...\\look_02_4750ms.jpg"},
               {"t_ms": 6250, "path": "...\\look_03_6250ms.jpg"}],
    "claims": [], "gaps": []}
   ```

   Four source frames were decoded in one ffmpeg pass (launches: 1); no
   claims existed yet because read depth had not run OCR.

4. **Perceive the 6 s window `[1000, 7000]` ms around `00:04`.**

   ```text
   > python python/svaf_cli.py perceive <index> 00:04 --window-ms 3000
   {"status": "success", "at": "00:04.000", "at_ms": 4000,
    "window": {"start_ms": 1000, "end_ms": 7000},
    "layers": ["text", "sound"], "ran": {"text": true, "sound": false},
    "cached": false, "observations": 3,
    "perceived_windows": 3, "warnings": []}
   ```

   Returned text facts (RapidOCR on the skipped spans; 2 frames per shot,
   merged by text):

   | Observation | Span | Text |
   |---|---|---|
   | `text_track` | `00:01.500–00:02.533` | `SCENE ONE` |
   | `text_track` | `00:03.750–00:05.283` | `SCENE TWO` |
   | `text_track` | `00:06.250–00:06.783` | `SCENE THREE` |

   The video-only source has `has_audio: false` in the run config, so the
   sound layer is skipped before source resolution or audio decode: no sound
   warning is emitted and the text results are recorded. A repeat call returns
   the same 3 observations with `ran: {text: false, sound: false}`,
   `cached: true`, `warnings: []`, and no ffmpeg launch.

5. **Answer from the returned facts.**

   ```text
   > python python/svaf_cli.py answer <index> 00:04
   {"status": "partial", "at": "00:04.000",
    "answer": "On-screen text: \"SCENE TWO\" On-screen text: \"SCENE THREE\" On-screen text: \"SCENE ONE\"",
    "claims": [
      {"text": "SCENE TWO", "t_start_ms": 3750, "t_end_ms": 5283},
      {"text": "SCENE THREE", "t_start_ms": 6250, "t_end_ms": 6783},
      {"text": "SCENE ONE", "t_start_ms": 1500, "t_end_ms": 2533}]}
   ```

   Reader answer: at **00:04** the active on-screen slide is **SCENE TWO**
   (`00:03.750–00:05.283`), preceded by **SCENE ONE**
   (`00:01.500–00:02.533`) and followed by **SCENE THREE**
   (`00:06.250–00:06.783`). The fixture has no speech or audio stream, so the
   answer is sourced from perceived OCR text only and is `partial` in
   wall-clock coverage; on a narrated video the same loop includes ASR
   claims and sound events.

## Benchmark

See [FAST-READ-BENCHMARK.md](FAST-READ-BENCHMARK.md) for the protocol, targets,
and the recorded numbers from `python python/svaf_bench_fastread.py`. See
[FAST-READ-AB.md](FAST-READ-AB.md) for the A/B against the pre-fast-read core
on Elephants Dream (timings plus word, speaker, PANNs, shot and OCR deltas).
