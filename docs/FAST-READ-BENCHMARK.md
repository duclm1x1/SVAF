# SVAF fast-read benchmark

## Protocol

Script: `python/svaf_bench_fastread.py`.

```powershell
python python/svaf_bench_fastread.py --output-dir <tmp dir>
# options: --source PATH  --fixture-ms 720000  --skip-deep
```

1. **Fixture.** Flip a short local clip into a ~12-minute file with one
   ffmpeg concat (`-c copy`, no re-encode): loop
   `test/fixtures/svaf_test.mp4` until 720 000 ms
   (`long_<repeats>x.mp4`).
2. **Measured steps** (each wrapped separately; wall time and every
   `ffmpeg`/`ffprobe` process launch are counted by wrapping
   `subprocess.Popen`):
   - `read`: `ingest_v2(fixture, out/read, depth="read")`
   - `deep`: `ingest_v2(fixture, out/deep, depth="deep")`
   - `deep_sound`: `ingest_v2(fixture, out/deep_sound, depth="deep", sound=True)`
   - `look`: `look_frames` (4 frames, 3 s window) around the read index midpoint
   - `perceive_first`: `perceive_window` at 30 s (`window_ms=5000`, 10 s span)
   - `perceive_repeat`: the same call again (must be a cached no-op)
3. **Environment.** Windows development machine, Python 3.13 `.venv`,
   CPU-only torch/onnxruntime, ffmpeg/ffprobe on `PATH`, faster-whisper
   `tiny`, RapidOCR, PANNs Cnn14, SpeechBrain ECAPA. No network is needed
   once models are cached.
4. **Targets** (from the fast-read design):
   - `read` ≤ 60 000 ms (target 30–45 s)
   - `deep` ≤ 90 000 ms
   - `deep_sound` ≤ 120 000 ms
   - 10 s `perceive_first` ≤ 5 000 ms
   - `perceive_repeat`: cached, 0 ffmpeg launches
   - `look`: one ffmpeg decode for all requested frames (launches should not
     scale with frame count)

## Recorded run

### Environment

AMD Ryzen 9 5900X (12 cores / 24 threads), 64 GB RAM, Windows, Python 3.13.12,
CPU-only torch/onnxruntime, ffmpeg/ffprobe on `PATH`.

### Run 1 — default command (as specified)

```powershell
python python/svaf_bench_fastread.py --output-dir D:\Temp\opencode\svaf_fastread_bench
```

Fixture: `D:\Temp\opencode\svaf_fastread_bench\long_80x.mp4` — 80 loops of
`test/fixtures/svaf_test.mp4` (9.0 s each, concat `-c copy`), probed duration
720.000 s (12:00), 161 shots. **The default fixture is video-only (h264, no
audio stream)**, so ASR and PANNs had nothing to run on.

Recorded JSON (the long ffmpeg filter stderr inside the `deep` /
`deep_sound` failure warning is trimmed with `...`; all timings, launch
counts and other fields are verbatim):

```json
{
  "source": "D:\\Temp\\opencode\\svaf_fastread_bench\\long_80x.mp4",
  "read": {
    "wall_ms": 16220,
    "launches": 3,
    "result": {
      "depth": "read", "profile": "fast", "shots": 161, "words": 0,
      "subtitles": 0,
      "timings_ms": {"shots": 918, "audio": 0, "asr": 0, "diarization": 0,
                     "subtitles": 51, "ocr": 0, "sound": 0, "total": 16175},
      "coverage": {"speech": null, "speaker": null, "text": null,
                   "visual": null, "objects": null, "audio": null,
                   "metadata": 1.0, "graph": null},
      "warnings": ["ASR skipped: no audio stream"]
    }
  },
  "deep": {
    "wall_ms": 13339,
    "launches": 6,
    "result": {
      "depth": "deep", "profile": "fast", "shots": 161, "words": 0,
      "subtitles": 0,
      "timings_ms": {"shots": 811, "audio": 0, "asr": 0, "diarization": 0,
                     "subtitles": 35, "ocr": 4150, "sound": 0, "total": 13285},
      "coverage": {"speech": null, "speaker": null, "text": 0.0,
                   "visual": null, "objects": null, "audio": null,
                   "metadata": 1.0, "graph": null},
      "warnings": ["ASR skipped: no audio stream",
                   "ffmpeg raw frame extraction failed (ffmpeg 4294967284): ... Cannot allocate memory"]
    }
  },
  "deep_sound": {
    "wall_ms": 14306,
    "launches": 6,
    "result": {
      "depth": "deep", "profile": "fast", "shots": 161, "words": 0,
      "subtitles": 0,
      "timings_ms": {"shots": 996, "audio": 0, "asr": 0, "diarization": 0,
                     "subtitles": 36, "ocr": 4378, "sound": 0, "total": 14227},
      "coverage": {"speech": null, "speaker": null, "text": 0.0,
                   "visual": null, "objects": null, "audio": null,
                   "metadata": 1.0, "graph": null},
      "warnings": ["ASR skipped: no audio stream",
                   "ffmpeg raw frame extraction failed (ffmpeg 4294967284): ... Cannot allocate memory"]
    }
  },
  "look": {
    "wall_ms": 705,
    "launches": 1,
    "result": {
      "at": "06:00.000", "at_ms": 360000, "window_ms": 3000,
      "frames": [357750, 359250, 360750, 362250],
      "claims": 0, "gaps": 0
    }
  },
  "perceive_first": {
    "wall_ms": 2449,
    "launches": 4,
    "result": {
      "at": "00:30.000", "at_ms": 30000,
      "window": {"start_ms": 25000, "end_ms": 35000},
      "ran": {"text": true, "sound": false}, "cached": false,
      "observations": 4,
      "coverage": {"text": {"total_ms": 10000, "ratio": 0.01782},
                   "audio": {"total_ms": 10000, "ratio": null}},
      "perceived_windows": 3,
      "warnings": ["sound perception failed: ffmpeg audio decode failed (ffmpeg 4294967274): no audio stream"]
    }
  },
  "perceive_repeat": {
    "wall_ms": 32,
    "launches": 1,
    "result": {
      "at": "00:30.000", "at_ms": 30000,
      "window": {"start_ms": 25000, "end_ms": 35000},
      "ran": {"text": false, "sound": false}, "cached": true,
      "observations": 4,
      "coverage": {"text": {"total_ms": 10000, "ratio": 0.01782},
                   "audio": {"total_ms": 10000, "ratio": null}},
      "perceived_windows": 3,
      "warnings": ["sound perception failed: ffmpeg audio decode failed (ffmpeg 4294967274): no audio stream"]
    }
  }
}
```

Comparison against targets:

| Step | Target | Measured | Verdict |
|---|---|---|---|
| `read` | ≤ 60 000 ms | 16 220 ms (3 launches) | met |
| `deep` | ≤ 90 000 ms | 13 339 ms (6 launches) | time met, but **invalid for OCR**: 161-shot raw-frame extraction failed (`Cannot allocate memory`); `text` ratio 0.0 |
| `deep_sound` | ≤ 120 000 ms | 14 306 ms (6 launches) | time met, but **invalid for OCR/PANNs**: same extraction failure; no audio stream so PANNs did not run |
| `look` (4 frames) | 1 ffmpeg launch | 705 ms, 1 launch | met |
| `perceive_first` (10 s) | ≤ 5 000 ms | 2 449 ms, 4 launches | met (text OCR only; sound warned no audio stream) |
| `perceive_repeat` | cached, 0 launches | 32 ms, cached `true`, **1 launch** | text cached; sound was retried (1 ffmpeg audio-decode launch) because the failed sound step was not recorded as perceived |

Notes on this run:

- The default looped fixture is silent and has 161 shots. Read depth finished
  in 16.2 s with 3 ffmpeg/ffprobe launches (probe + video scan + subtitle
  probe) and wrote 161 shot intervals + skipped text/speaker coverage.
- Deep OCR failed on this fixture before recognising frames: the single
  `select` expression with 161 `eq(n,...)` terms makes ffmpeg fail filter
  initialization (`Error initializing filters` → `Cannot allocate memory`).
  The same call succeeds with 80 selected frames and fails with 161, so this
  is a many-shot limit in the raw-frame extraction path (outside Task 8's
  files), not a model or network failure.
- The repeat perceive call re-attempted sound because the first call's sound
  failure left no `sound` entry in `perceived_windows`; text was a cached
  no-op. This affects silent/audio-failure sources only.

### Run 2 — supplementary audio-bearing source

Because the default fixture is silent, the same command was also run with an
audio-bearing local source to exercise word ASR, PANNs sound events and a
successful sound perceive:

```powershell
python python/svaf_bench_fastread.py `
  --source "E:\AI\SVAF - AI Video reading\SVAF\test\fixtures\two_speakers.mp4" `
  --output-dir D:\Temp\opencode\svaf_fastread_bench_audio
```

Fixture: `long_28x.mp4` — 28 loops of `test/fixtures/two_speakers.mp4`
(25.9 s, h264 + aac), duration ≈ 725.2 s, 57 shots.

```json
{
  "source": "D:\\Temp\\opencode\\svaf_fastread_bench_audio\\long_28x.mp4",
  "read": {
    "wall_ms": 108636,
    "launches": 6,
    "result": {
      "depth": "read", "profile": "fast", "shots": 57, "words": 1292,
      "subtitles": 0,
      "timings_ms": {"shots": 5350, "audio": 192, "asr": 17609,
                     "diarization": 0, "subtitles": 35, "ocr": 0,
                     "sound": 0, "total": 108509},
      "coverage": {"speech": 1.0, "speaker": null, "text": null,
                   "visual": null, "objects": null, "audio": 1.0,
                   "metadata": 1.0, "graph": null},
      "warnings": ["scene scan produced no cuts; fallback to PySceneDetect",
                   "shot detection fell back to ffmpeg I-frame scan"]
    }
  },
  "deep": {
    "wall_ms": 87399,
    "launches": 8,
    "result": {
      "depth": "deep", "profile": "fast", "shots": 57, "words": 1292,
      "subtitles": 0,
      "timings_ms": {"shots": 4522, "audio": 193, "asr": 28263,
                     "diarization": 0, "subtitles": 37, "ocr": 19441,
                     "sound": 0, "total": 86964},
      "coverage": {"speech": 1.0, "speaker": null,
                   "text": 0.00235776538993441, "visual": null,
                   "objects": null, "audio": 1.0, "metadata": 1.0,
                   "graph": null},
      "warnings": ["scene scan produced no cuts; fallback to PySceneDetect",
                   "shot detection fell back to ffmpeg I-frame scan"]
    }
  },
  "deep_sound": {
    "wall_ms": 139520,
    "launches": 8,
    "result": {
      "depth": "deep", "profile": "fast", "shots": 57, "words": 1292,
      "subtitles": 0,
      "timings_ms": {"shots": 5063, "audio": 392, "asr": 30071,
                     "diarization": 0, "subtitles": 36, "ocr": 19385,
                     "sound": 22398, "total": 139356},
      "coverage": {"speech": 1.0, "speaker": null,
                   "text": 0.00235776538993441, "visual": null,
                   "objects": null, "audio": 1.0, "metadata": 1.0,
                   "graph": null},
      "warnings": ["scene scan produced no cuts; fallback to PySceneDetect",
                   "shot detection fell back to ffmpeg I-frame scan"]
    }
  },
  "look": {
    "wall_ms": 342,
    "launches": 1,
    "result": {
      "at": "06:02.631", "at_ms": 362631, "window_ms": 3000,
      "frames": [360381, 361881, 363381, 364881],
      "claims": 1, "gaps": 0
    }
  },
  "perceive_first": {
    "wall_ms": 1914,
    "launches": 4,
    "result": {
      "at": "00:30.000", "at_ms": 30000,
      "window": {"start_ms": 25000, "end_ms": 35000},
      "ran": {"text": true, "sound": true}, "cached": false,
      "observations": 10,
      "coverage": {"text": {"total_ms": 10000, "ratio": 0.01755},
                   "audio": {"total_ms": 10000, "ratio": 1.0}},
      "perceived_windows": 4,
      "warnings": []
    }
  },
  "perceive_repeat": {
    "wall_ms": 16,
    "launches": 0,
    "result": {
      "at": "00:30.000", "at_ms": 30000,
      "window": {"start_ms": 25000, "end_ms": 35000},
      "ran": {"text": false, "sound": false}, "cached": true,
      "observations": 10,
      "coverage": {"text": {"total_ms": 10000, "ratio": 0.01755},
                   "audio": {"total_ms": 10000, "ratio": 1.0}},
      "perceived_windows": 4,
      "warnings": []
    }
  }
}
```

Comparison against targets (Run 2):

| Step | Target | Measured | Verdict |
|---|---|---|---|
| `read` | ≤ 60 000 ms | 108 636 ms (6 launches) | **not met** on this audio fixture (ASR 17.6 s; 85 s of the total is outside the recorded layer timings) |
| `deep` | ≤ 90 000 ms | 87 399 ms (8 launches) | met (OCR 19.4 s, ASR 28.3 s; ~34 s outside layer timings) |
| `deep_sound` | ≤ 120 000 ms | 139 520 ms (8 launches) | **not met** (PANNs 22.4 s, OCR 19.4 s, ASR 30.1 s; ~62 s outside layer timings) |
| `look` (4 frames) | 1 ffmpeg launch | 342 ms, 1 launch | met |
| `perceive_first` (10 s) | ≤ 5 000 ms | 1 914 ms, 4 launches | met (text + sound) |
| `perceive_repeat` | cached, 0 launches | 16 ms, 0 launches, cached `true` | met |

Notes on Run 2:

- On a source with audio, the repeat perceive call is a true cached no-op
  (`cached: true`, `ran: {text: false, sound: false}`, `launches: 0`).
- The scene scan produced no cuts on the looped audio fixture and fell back
  to PySceneDetect then the I-frame scan (6 launches for read, 8 for deep).
- Read/deep/deep_sound wall time is dominated by work not accounted for in
  `timings_ms` (per-observation store writes / v1 projection export / first-run
  warm-up were not broken down in Task 8); `read` exceeded its 60 s target on
  this audio fixture and `deep_sound` exceeded 120 s. The default-fixture run
  (#1) met the read time only because it is silent and OCR failed early.

### Accuracy tiers

Not measured in this run: the default fixture has no speech/audio and only
repeating slide text, and no fresh independently authored Q/A set exists yet.
The three-tier protocol above defines how to measure it; no accuracy
percentage is claimed here.

## Accuracy tiers protocol

Question set: `test/fixtures/fastread_qa.json`.

Three tiers are answered per question, each with a timestamp citation:

1. **speech only** — the answer comes from `svaf_read` on a read-depth index
   (word ASR, subtitles, audio activity).
2. **+ look** — the reader may additionally call `svaf_look` at cited
   timestamps and inspect the returned frames.
3. **+ perceive** — the reader may additionally call
   `svaf_perceive_window` on skipped text/sound spans before answering.

Scoring: expected fact found in the answer + timestamp citation present;
report accuracy and citation rate per tier. Target: ≥ 80 % accuracy for the
full loop (all three tiers allowed) on ~24–30 questions per 2 videos, with
questions authored independently of pipeline output.

**Non-independent fixture warning.** `test/fixtures/fastread_qa.json` is
seeded from the existing `test/fixtures/vietnamese_qa.json` 5-item fixture
and the demo loop transcript, and is explicitly marked
`"independent": false`. It is not an independently authored question set:
**fresh human-authored Q/A with expected timestamps is required before
claiming 80–90 % accuracy.** No 80–90 % accuracy claim is made here.
