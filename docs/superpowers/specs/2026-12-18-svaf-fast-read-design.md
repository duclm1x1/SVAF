# SVAF fast-read — design (2026-12-18)

## Intent

SVAF exists so an AI reader (Gemini, ChatGPT, DeepSeek) can understand a video
with ~80–90% accuracy — clearly, completely, with timestamps and citations.
Local processing is a means, not the product: it should hand the reader what it
needs as fast as possible, and let the reader ask for more only where a
question needs it. First reader: **DeepSeek V4.1 Flash 1214** (current OpenCode
agent, can inspect images through tools).

Trigger: the demo run (`max` profile + `--sound`) on a 12-minute video took
9 minutes: 2.3 min shots + ASR + diarization, 4 min OCR (468 frames, 3 per
shot, one `ffmpeg` spawn per frame), 2.7 min PANNs (1,468 one-second windows,
batch size 1). Measured on the dev machine (Ryzen 9 5900X 12C/24T, 64 GB,
CPU-only torch/onnxruntime): RapidOCR on a 1280×720 frame with no text ≈ 0.18 s;
per-frame `ffmpeg` spawn ≈ 0.09 s even on a 9 s fixture; PANNs 1 s window
56.4 ms at batch=1 vs 13.6 ms at batch=32 (≈ 4.2×).

## Approaches considered

- **A. Inner-loop optimization, eager pipeline.** Carry the same scan cost but
  remove per-frame spawns and batch PANNs. Rejected as the whole answer: heavy
  layers would still block the reader's first answer.
- **B. Lazy layers on the current pipeline.** Skip OCR/sound unless asked, but
  keep PySceneDetect + per-frame extraction. Rejected: decode is still repeated
  and on-demand OCR would still spawn one process per frame.
- **C. Single-pass scan + tiered perception (picked).** One scan pass produces
  shots and audio; cheap layers feed the reader first; expensive perception
  runs in parallel when deep-reading or on demand for a time window. Variant
  **C2 (answer-first default)** chosen over C1 (full-fast eager); C1 is kept
  as `deep` / `--deep`.
- Reader choice: DeepSeek V4.1 Flash 1214 first, via MCP tools + images.

## Goals / END (verifiable)

1. **Quick read**: default ingest of a 12-minute video writes a readable index
   (shots, word ASR, subtitles, audio silence/activity) and returns in
   **≤ 60 s** wall clock on the dev machine (target 30–45 s), measured by a
   committed bench script; today it is 9 min.
2. **No per-frame process spawning**: quick ingest uses at most 4 ffmpeg/ffprobe
   launches after probe (video scan, audio decode, subtitle extraction), and
   the count does not grow with shot/frame count — proven by an instrumented
   test.
3. **Deep read**: `deep` runs the eager layers for the `profile` (OCR, audio
   events for balanced/max, diarization for max) with in-memory frames, batched
   PANNs (32–64 windows per call) when `sound=True`, and parallel workers;
   PANNs labels/scores match the current sequential implementation within
   tolerance on the fixture; a 12-minute `deep` + `sound=True` run ≤ 2 min and
   `deep` without sound ≤ 90 s.
4. **Window perception**: new `svaf_perceive_window` (MCP) / `perceive` (CLI)
   takes an index + time window (≤ 60 s), fills only layers not yet perceived
   in that span (OCR sampled frames, PANNs batched + silence-skipped), persists
   observations + evidence, updates coverage for that span without double
   counting and invalidates stale `zoom_cache`, then returns text/sound facts +
   coverage. A 10 s uncovered window completes in ≤ 5 s; a repeat call (or a
   window already covered by deep ingest) returns existing facts with **no
   ffmpeg spawn and no model inference**.
5. **`svaf_look`** keeps returning source pixels and claims, but extracts all
   requested frames in one ffmpeg invocation instead of one per frame.
6. **Reader surface**: `svaf_read` states which layers were not run and how to
   get them; MCP server instructions teach the loop
   `svaf_ingest(depth="read") → svaf_read → svaf_look / svaf_perceive_window →
   cited answer`. DeepSeek V4.1 Flash is walked through this loop end-to-end on
   the fixture.
7. **Accuracy benchmark**: ~24–30 Q/A per 2 videos, three tiers measured
   (speech only; + `look` images; + `perceive` OCR/sound), reporting accuracy
   and timestamp citations; target ≥ 80% for the full loop. Questions authored
   independently of pipeline output; if only the existing fixtures are used
   they are labelled non-independent.
8. **No regressions**: existing 192 tests pass; new tests cover scanner, lazy
   coverage, window perception, single-call `look`, MCP schema/instructions,
   and PANNs batch equivalence.

## Non-goals / anti-goals

- No GPU/DirectML work, no new model downloads or model swaps (keep
  faster-whisper `tiny`, RapidOCR, PANNs Cnn14, SpeechBrain ECAPA).
- No new paid API calls; no change to the vision API path.
- No change to retrieval/query/graph semantics beyond what lazy coverage and
  zoom-cache invalidation require.
- No faking coverage: a layer not run is never reported `complete`. Reuse the
  existing `skipped` status with reason `not run: on-demand layer (...)` — no
  schema migration.
- No web player/UI work; do not touch `SVAF - Github/`, the website, or the
  outer legacy scripts.

## Constraints

- Python 3.13 project `.venv`; `ffmpeg`/`ffprobe` on PATH; Windows dev machine;
  CPU-only torch/onnxruntime. Network-free tests (optional-marked model tests).
- Existing MCP tool names and flat-argument shape stay; one new tool
  `svaf_perceive_window`; one new CLI subcommand `perceive`.
- Existing observations/evidence/coverage schemas unchanged; new observations
  use existing modalities/kinds/extractors. Run `config_json` gains
  `depth` and `perceived_windows`.
- `svaf_query.zoom` caches results per `(media, run, at, window, layers, max)`;
  new observations inside a cached window must not be hidden by stale cache.

## Decisions

1. **Depth switch.** `ingest_v2(..., depth="read" | "deep")`; default `"read"`.
   CLI `ingest-v2` gets `--deep`; MCP `svaf_ingest` gets `depth` (default
   `"read"`). `profile` and `sound` only affect `deep`. Result JSON adds
   `depth` and per-layer `timings_ms`; existing keys stay. Existing tests that
   assert eager OCR/audio/diarization call `depth="deep"`.

   **What each depth writes (coverage contract):**

   | Layer | `read` | `deep` |
   |---|---|---|
   | speech | ASR words, complete/empty per shot (as today) | same |
   | text | subtitle-covered shots: subtitle observations + `partial` coverage, reason `subtitle text; OCR not run (on-demand)` (existing `_write_text_coverage(cues=..., ocr_attempted=False)` path, extended reason); shots not ≥ 90% covered by subtitles: `skipped`, reason `not run: on-demand layer (ocr)` | subtitle + OCR for uncovered shots (as today) |
   | audio | silence/activity observations; coverage `complete`/`empty`, extractor `ffmpeg-silencedetect`, reason `sound events not run (on-demand)` when `sound=False` | same + PANNs when `sound=True`, extractor `ffmpeg-silencedetect+panns` |
   | speaker | whole-duration `skipped`, reason `not run: on-demand layer (diarization)` | as today (diarization only in `max`) |
   | visual | skipped unless `vision_replay` is given (replay is applied; no local model) | as today (+ API vision only when requested) |
   | metadata | complete | complete |

   `svaf_read` "not run" hints are derived from BOTH the run config (`depth`,
   `sound`, `profile`, `perceived_windows`) and coverage statuses — not from
   coverage alone (an audio layer can be `complete` for activity while PANNs
   did not run). PANNs "not run" is not encoded in coverage status; it is
   derived from `sound` / `perceived_windows`.

2. **`deep` + `sound` contract.** `deep` runs the eager layers of the chosen
   `profile`; PANNs runs only when `sound=True` (`--deep --sound`,
   `svaf_ingest(depth="deep", sound=True)`). `sound=True` with `depth="read"`
   is ignored with a warning in `result["warnings"]` (no auto-upgrade).
   Likewise `vision=True` (paid API) requires `deep`; in `read` it is skipped
   with a warning.

3. **Other entry points.**
   - `svaf_ingest_async`: add `depth` param, default `"read"`, forwarded.
   - `svaf_ingest_agent_vision`: pins `depth="deep"` (its documented behavior:
     agent replay plus the profile's eager layers; still no PANNs).
   - `svaf_ingest_video` (legacy v1 pipeline): untouched.

4. **Fast scanner (`python/svaf_scan.py`).**
   - `ffprobe` once for metadata.
   - Video scan: one ffmpeg process with `select='gt(scene,THRESHOLD)',showinfo`
     to `-f null -` — cut timestamps parsed from `showinfo` `pts_time` on
     stderr. Threshold tuned so the fixture still yields the 3 shots that
     `detect_shots` finds today (cuts at 3000 and 6000 ms; default threshold
     0.30 verified with ffmpeg on the fixture); fallback to existing
     `detect_shots` if the scan yields no cuts or fails. Shots are clamped to
     `[0, duration]` exactly as today.
   - Audio decode: one ffmpeg process in parallel with the video scan producing
     the 16 kHz mono WAV used by ASR/diarization and the 32 kHz mono WAV used
     by PANNs, with `silencedetect` events parsed from the same run. No
     per-chunk decode for files whose audio fits the existing 10-minute chunk
     plan; longer inputs reuse `plan_asr_chunks` with one decode per chunk.
   - Candidate frames (only for `deep` or window perception): one ffmpeg
     invocation per run extracts all requested timestamps as scaled raw RGB
     frames (`select` by frame index, `-fps_mode passthrough`, rawvideo to
     stdout); timestamps come from the existing shot-midpoint formula
     (`shots × frames_per_shot`). Frames are handed to OCR as numpy arrays;
     no temp JPEGs, no spawn per frame. When subtitles cover ≥ 90% of a shot,
     that shot has no OCR candidates (existing rule).
   - ASR, OCR and PANNs workers run concurrently (separate processes or worker
     pools with explicit thread caps) instead of one strict sequence. The
     worker/thread split is the builder's call, measured on this machine.

5. **OCR (`deep` and window perception).** Keep the current RapidOCR engine
   and filters. Deep candidates = existing `frames_per_shot` formula for the
   profile (1/2/3); window candidates = up to 3 frames per shot clipped to the
   window. No heuristic "no text" prefilter in v1 (unreliable); speed comes
   from not running OCR by default, one frame-extraction pass, in-memory
   arrays and parallel workers. Revisit a gate only with measured evidence.

6. **PANNs batching (`svaf_sound.py`).** Keep the 1 s window / 0.5 s hop grid,
   threshold, top-k and merge rule. Stack windows into batches of 32–64 and
   call `model.inference(batch)` once per batch. Windows fully inside a
   `silencedetect` silence span from the scan are skipped. Output must match
   the current loop on the fixture (same labels/spans, scores within 1e-3);
   deep and window perception use the same function.

7. **Window perception policy — fill gaps only, never overwrite.**
   - Args: index, `at` + `window_ms` (or `start`/`end`), `layers` subset of
     `text,sound` (default both), `frames` (default 2 per shot). Max window 60 s.
   - **text**: for each shot intersecting the window, OCR runs only on spans
     whose current text coverage is `skipped` (i.e. subtitles do not cover
     ≥ 90% and no deep/previous perceive OCR exists). Existing subtitle/deep
     observations are never deleted or duplicated. On the newly perceived
     spans, coverage is replaced (delete/trim only the overlapping `skipped`
     segments, insert new segments) with `partial` (sampled OCR, `sampled_ms`
     = frames × 33 ms, reason `sampled OCR`) or `empty` (`sampled OCR, no
     text`), using the existing `_write_text_coverage` semantics.
   - **sound**: short-circuits if run config `sound` is true (deep with sound)
     or the requested span is already inside the union of perceived sound
     windows; otherwise runs PANNs on the uncovered subranges, writes
     `sound_event` observations with evidence, and records those spans under
     `perceived_windows` in the run config (layer `sound`). Audio activity
     coverage from the scan stays as is; sound perception is tracked by
     `perceived_windows` because the `audio` layer is already `complete` for
     activity.
   - **Repeats / overlaps**: perceived spans are tracked per layer in the run
     config `perceived_windows` (`{start_ms, end_ms, layers, at}`). A repeated
     or overlapping call computes the uncovered subranges first; if none,
     it returns `ran: false` / `cached: true` with existing facts and does
     not spawn ffmpeg or run a model. Partial overlaps run only the uncovered
     ranges. The result always reports facts for the full requested window
     from the store after the update.
   - Writes happen under the store lock; then `zoom_cache` rows for the media
     overlapping the window are invalidated so `zoom` / `svaf_zoom_video` show
     the new observations.
   - Returns observations, coverage-in-range and gaps; text only (pixels stay
     in `svaf_look`). Store helpers: a coverage-span replace helper (trim or
     delete only overlapping segments of the target statuses and insert new
     ones) and a run-config update helper for `perceived_windows`; schema
     itself is unchanged.

8. **`svaf_look` single call.** All requested frame timestamps extracted in one
   ffmpeg invocation (raw-frame approach, written as JPEG outputs or encoded in
   Python) into the output dir; return shape unchanged (paths for CLI,
   `ImageContent` for MCP). `look` stays read-only.

9. **Reader surface.** `svaf_read` context adds one line listing layers that
   were not run and the tools to get them (e.g.
   `not_run: text(ocr), audio(sound), speaker — use svaf_look (pixels) or
   svaf_perceive_window (OCR+sound for a span)`); `build_context` gains a
   not-run/hint section derived from run config + coverage. MCP server
   `instructions` and tool descriptions for `svaf_ingest`, `svaf_read`,
   `svaf_look`, `svaf_perceive_window` describe the read loop. Example
   end-to-end read in docs (`docs/FAST-READ.md`) with DeepSeek V4.1 Flash:
   ingest → read → look/perceive → answer with timestamps.

10. **Benchmarks.**
    - `python/svaf_bench_fastread.py`: runs quick ingest, deep ingest (with
      and without `sound`), a 10 s window perceive (first call and repeat) and
      a 4-frame look against a source (default: generated 12-minute fixture
      built by looping `test/fixtures/svaf_test.mp4`; accepts any local path),
      prints JSON timings, ffmpeg launch counts and counts.
    - Accuracy: `docs/FAST-READ-BENCHMARK.md` records the three-tier question
      results and timings; `test/fixtures/fastread_qa.json` holds Q/A + expected
      timestamps. Existing `heldout_10` / `vietnamese_qa` fixtures may be reused
      but must be labelled non-independent if no fresh questions are authored.

## Compatibility / touchpoints

- `python/svaf_scan.py` (new): scanner helpers (video scan/cuts, audio decode +
  silence, candidate raw frames, timings).
- `python/svaf_ingest.py`: `ingest_v2(depth=...)`, skeleton default, parallel
  workers, `timings_ms`; coverage reasons as in Decision 1; warnings for
  deep-only flags in `read`.
- `python/svaf_extract.py`: `ocr_shot` becomes raw-frame based (keep signature
  or add array-based helper used by ingest/perceive); `detect_shots` fallback.
- `python/svaf_pipeline.py`: `_extract_frame_file`/`_ocr_frame` unchanged
  contract; engine cache remains.
- `python/svaf_sound.py`: batched detection honoring silence spans.
- `python/svaf_perceive.py` (new): window perception, gap-only policy, store
  updates (coverage replace + `perceived_windows`), zoom-cache invalidation.
- `python/svaf_store.py`: coverage-span replace helper; run-config
  `perceived_windows` update helper (no schema change).
- `python/svaf_look.py`: one-call frame extraction.
- `python/svaf_context.py`: not-run/hint lines from run config + coverage.
- `python/svaf_cli.py`, `python/svaf_mcp_server.py`: `--deep`/`depth`,
  `perceive`/`svaf_perceive_window`, `svaf_ingest_async` depth,
  `svaf_ingest_agent_vision` pinned deep, instructions.
- Tests: update eager-behavior tests to `depth="deep"`; add scanner test
  (ffmpeg launch count via instrumented `subprocess.run` wrapper or PATH shim),
  lazy coverage test, PANNs batch equivalence, perceive tests (gap-only fill,
  coverage replace without double count, zoom-cache invalidation, overlap
  short-circuit with zero ffmpeg/model calls, deep-covered window
  short-circuit), look single-call test, MCP schema test, instructions test.

## Left to the builder (settle during planning)

- Exact ffmpeg filter expressions, scene threshold and fallback trigger;
  prove cut parity on the fixture and tune.
- Worker pool sizes / thread caps for RapidOCR, PANNs, faster-whisper and
  diarization; measure before and after.
- Whether candidate frames stream via one `select` expression with `between`
  or frame-index list; handle VFR by frame timestamps from ffprobe/scan.
- Store mechanics for replacing coverage spans and run-config updates.
- Generated 12-minute fixture script and question-set mechanics.
- Wording of `svaf_read` hints and `svaf_perceive_window` result fields.
