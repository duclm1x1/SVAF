# Fast-read A/B: old core vs new core on one real video

Same video, same machine, same `.venv`, same ffmpeg, runs executed one after
another (no parallel load):

- **Old core:** commit `88bbade` (before fast-read), checked out in a temporary
  `git worktree`; the venv ran with that worktree's `python/` first on
  `sys.path`.
- **New core:** commit `af4c6e3` (`main`, after fast-read).
- **Video:** Elephants Dream HD (Blender Foundation, CC-BY), downloaded from
  <https://archive.org/download/ElephantsDream/ed_hd.mp4> — 653.8 s (10:54),
  640x360, 24 fps, H.264 + AAC, 67.8 MB, no subtitle stream (so OCR always
  runs).
- **Machine:** AMD Ryzen 9 5900X (12C/24T), 64 GB RAM, Windows, Python 3.13
  `.venv`, CPU-only torch/onnxruntime, faster-whisper `tiny`, RapidOCR, PANNs
  Cnn14, SpeechBrain ECAPA.

The video is a low-resolution stylised animation with dense editing and
stylised title cards. That makes OCR hard and stresses scene-cut detection; see
the caveats below.

## Full parity (all layers)

Old: `ingest_v2(video, out, profile="max", sound=True, skip_vision=True)`.
New: `ingest_v2(video, out, depth="deep", profile="max", sound=True,
skip_vision=True)`.

| | Old core | New core | Difference |
|---|---|---|---|
| Wall time | 361.5 s (6:01) | 127.3 s (2:07) | **2.84x faster** |
| Shots | 143 | 127 | -16 (different cut detector) |
| ASR words | 324 | 324 | 100% match (same text, start +/-300 ms) |
| OCR observations | 87 | 91 | text content differs heavily |
| Subtitles | 0 | 0 | none in source |
| Sound events (PANNs) | 443 | 442 | 441 label multiset overlap; 99.5% (old->new) / 99.8% (new->old) matched at same label and start +/-1 s |
| Speakers / turns | 7 / 84 | 7 / 84 | 100% turn match (label, start/end +/-500 ms) |
| Text coverage | 0.019 | 0.017 | -0.002 |
| Speech, speaker, audio, metadata coverage | 1.0 | 1.0 | same |

New `timings_ms`: shots 2.1 s, audio decode 1.1 s, ASR 22.0 s, diarization
31.9 s, subtitles 0.06 s, OCR 102.8 s, sound (PANNs) 19.3 s, total 126.7 s.
OCR is now the largest layer (3 frames/shot = 381 frames, in-memory RapidOCR,
single worker).

## Default path

Old: `ingest_v2(video, out, profile="fast", skip_vision=True)` (old CLI
default). New: `ingest_v2(video, out, depth="read")` (new default).

| | Old default | New default | Difference |
|---|---|---|---|
| Wall time | 85.1 s | 9.35 s | **9.10x faster** |
| Shots | 143 | 127 | as above |
| ASR words | 324 | 324 | 100% match |
| OCR | 30 observations (1 frame/shot, eager) | 0 (deferred to `deep` / `svaf_perceive_window`; coverage `skipped`) | by design |
| Audio activity | not run (old `fast` skipped it) | complete | new covers it |
| Sound / speaker | not run | `skipped` + `not_run:` hint | by design |

The 9.10x default speedup is not like-for-like information: the new default
defers OCR to on-demand perception. The like-for-like comparison is the full
parity table above (2.84x).

## Accuracy findings

- **ASR and speaker diarization are unchanged**: 324/324 words matched both
  ways (same text, start +/-300 ms); 84/84 speaker turns with the same 7
  speaker labels matched (start/end +/-500 ms).
- **Sound understanding is effectively unchanged**: 441 of 443 old events and
  441 of 442 new events matched by label and time (+/-1 s). Old-only labels:
  Owl, Hoot; new-only: Speech. Cause: new skips PANNs windows that lie fully
  inside a `silencedetect` silence span (< -35 dB, >= 0.4 s), plus batching
  rounding (scores within 1e-3).
- **Scene cuts differ**: old finds 143 shots, new finds 127. Boundary recall
  old->new is 0.688 and new->old is 0.773 within 500 ms. Old has 45 boundaries
  new lacks (mostly after ~101 s: fast cuts in animation); new has 15
  boundaries old lacks, including a cluster at 30.125 / 30.167 / 30.208 s
  (~40 ms apart, a flash-induced false rapid cut). PySceneDetect
  `ContentDetector(27)` vs ffmpeg `gt(scene,0.2)` is the difference; new falls
  back to PySceneDetect only when the ffmpeg scan finds no cuts at all. This
  changes shot count, OCR sample timestamps and text coverage slightly.
- **OCR content differs the most**: only 11 exact-text matches out of ~90
  observations. Both engines misread a lot on this 640x360 heavily compressed
  animation with stylised lettering:
  - 6.45 s title: old `"the arane opmove prject"` vs new
    `"palud aaddo fmuo alp"`; both read `"presents"`.
  - 12.90 s: old `"Slephauts ddrecam"` vs new `"elephants droaim"` (actual
    title: "Elephants Dream").
  - New read `"Orange Open Movie Team"` at 571.7 s with 0.98 confidence; old
    read several other title/number fragments.
  - Cause: old scaled every frame to width 1280 (upscaling 640x360) and
    compressed it as JPEG; new keeps the source resolution (no upscale, no JPEG
    artifacts) and samples at different shot midpoints. Neither result is
    reliable on this source; higher-resolution clips and a labelled set are
    needed to decide which is better. Text coverage is 0.019 (old) vs 0.017
    (new).

## Takeaways

- On the same video the new core is **2.84x faster at full parity** and
  **9.10x faster on the default path** (which defers OCR/sound).
- ASR, speaker turns and PANNs output are preserved; scene segmentation and
  low-resolution OCR are the two accuracy-sensitive differences to watch.
- If OCR quality on low-resolution sources matters, consider upscaling frames
  below 720p; if cut parity with the old detector matters, tune the scene
  threshold or run PySceneDetect for animation-heavy sources.
- New full-mode OCR is still the bottleneck (102.8 s at one OCR worker);
  parallel OCR workers are the next obvious speed lever.

## Reproduce

```powershell
# old core worktree
git worktree add --detach D:\Temp\opencode\svaf_old_88bbade 88bbade
# run old full / new full / old default / new default sequentially, with the
# new repo's .venv and the old worktree's python/ first on sys.path for old runs
# (see the A/B harness commands in the session log):
#   old full:    ingest_v2(video, out, profile="max", sound=True, skip_vision=True)
#   new full:    ingest_v2(video, out, depth="deep", profile="max", sound=True, skip_vision=True)
#   old default: ingest_v2(video, out, profile="fast", skip_vision=True)
#   new default: ingest_v2(video, out, depth="read")
git worktree remove D:\Temp\opencode\svaf_old_88bbade
```

Raw A/B artefacts from the recorded run: `D:\Temp\opencode\ab\*.json`,
`compare_full.txt`, `compare_default.txt` (local machine, not committed).
