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

### Run 1 — default command (generated fixture from `test/fixtures/svaf_test.mp4`)

Command:

```powershell
python python/svaf_bench_fastread.py --output-dir D:\Temp\opencode\svaf_fastread_bench3
```

Fixture: `D:\Temp\opencode\svaf_fastread_bench3\long_80x.mp4` — 80 loops of
`test/fixtures/svaf_test.mp4` (9.0 s each, concat `-c copy`), probed duration
720.000 s (12:00), 161 shots. **The default fixture is video-only (h264, no
audio stream)**, so ASR and PANNs had nothing to run on.

Recorded JSON (printed by the script, verbatim):

```json
{
  "source": "D:\\Temp\\opencode\\svaf_fastread_bench3\\long_80x.mp4",
  "output_dir": "D:\\Temp\\opencode\\svaf_fastread_bench3",
  "read": {
    "wall_ms": 1493,
    "launches": 3,
    "result": {
      "depth": "read",
      "profile": "fast",
      "shots": 161,
      "words": 0,
      "subtitles": 0,
      "timings_ms": {
        "shots": 798,
        "audio": 0,
        "asr": 0,
        "diarization": 0,
        "subtitles": 33,
        "ocr": 0,
        "sound": 0,
        "total": 1308
      },
      "coverage": {
        "speech": null,
        "speaker": null,
        "text": null,
        "visual": null,
        "objects": null,
        "audio": null,
        "metadata": 1.0,
        "graph": null
      },
      "warnings": [
        "ASR skipped: no audio stream"
      ]
    }
  },
  "deep": {
    "wall_ms": 45585,
    "launches": 11,
    "result": {
      "depth": "deep",
      "profile": "fast",
      "shots": 161,
      "words": 0,
      "subtitles": 0,
      "timings_ms": {
        "shots": 839,
        "audio": 0,
        "asr": 0,
        "diarization": 0,
        "subtitles": 31,
        "ocr": 44251,
        "sound": 0,
        "total": 45248
      },
      "coverage": {
        "speech": null,
        "speaker": null,
        "text": 0.0067083333333333335,
        "visual": null,
        "objects": null,
        "audio": null,
        "metadata": 1.0,
        "graph": null
      },
      "warnings": [
        "ASR skipped: no audio stream"
      ]
    }
  },
  "deep_sound": {
    "wall_ms": 44282,
    "launches": 11,
    "result": {
      "depth": "deep",
      "profile": "fast",
      "shots": 161,
      "words": 0,
      "subtitles": 0,
      "timings_ms": {
        "shots": 941,
        "audio": 0,
        "asr": 0,
        "diarization": 0,
        "subtitles": 37,
        "ocr": 42875,
        "sound": 0,
        "total": 43973
      },
      "coverage": {
        "speech": null,
        "speaker": null,
        "text": 0.0067083333333333335,
        "visual": null,
        "objects": null,
        "audio": null,
        "metadata": 1.0,
        "graph": null
      },
      "warnings": [
        "ASR skipped: no audio stream"
      ]
    }
  },
  "look": {
    "wall_ms": 430,
    "launches": 1,
    "result": {
      "at": "06:00.000",
      "at_ms": 360000,
      "window_ms": 3000,
      "frames": [
        357750,
        359250,
        360750,
        362250
      ],
      "claims": 0,
      "gaps": 0
    }
  },
  "perceive_first": {
    "wall_ms": 2029,
    "launches": 3,
    "result": {
      "at": "00:30.000",
      "at_ms": 30000,
      "window": {
        "start_ms": 25000,
        "end_ms": 35000
      },
      "ran": {
        "text": true,
        "sound": false
      },
      "cached": false,
      "observations": 4,
      "coverage": {
        "text": {
          "total_ms": 10000,
          "ratio": 0.01782
        },
        "audio": {
          "total_ms": 10000,
          "ratio": null
        }
      },
      "perceived_windows": 3,
      "warnings": []
    }
  },
  "perceive_repeat": {
    "wall_ms": 1,
    "launches": 0,
    "result": {
      "at": "00:30.000",
      "at_ms": 30000,
      "window": {
        "start_ms": 25000,
        "end_ms": 35000
      },
      "ran": {
        "text": false,
        "sound": false
      },
      "cached": true,
      "observations": 4,
      "coverage": {
        "text": {
          "total_ms": 10000,
          "ratio": 0.01782
        },
        "audio": {
          "total_ms": 10000,
          "ratio": null
        }
      },
      "perceived_windows": 3,
      "warnings": []
    }
  },
  "fixture": {
    "path": "D:\\Temp\\opencode\\svaf_fastread_bench3\\long_80x.mp4",
    "source": "E:\\AI\\SVAF - AI Video reading\\SVAF\\test\\fixtures\\svaf_test.mp4",
    "target_ms": 720000
  }
}
```

Comparison against targets:

| Step | Target | Measured | Verdict |
|---|---|---|---|
| `read` | ≤ 60 000 ms | 1 493 ms (3 launches) | met |
| `deep` | ≤ 90 000 ms | 45 585 ms (11 launches) | met; OCR succeeded, `text` ratio 0.0067083333333333335, OCR 44 251 ms |
| `deep_sound` | ≤ 120 000 ms | 44 282 ms (11 launches) | time met; OCR succeeded with the same `text` ratio, but PANNs did not run (no audio stream) so this is not a sound measurement |
| `look` (4 frames) | 1 ffmpeg launch | 430 ms, 1 launch | met |
| `perceive_first` (10 s) | ≤ 5 000 ms | 2 029 ms, 3 launches | met (text OCR only; sound skipped because `has_audio` is false) |
| `perceive_repeat` | cached, 0 launches | 1 ms, `cached: true`, **0 launches** | met (text cached; sound not attempted on the video-only source) |

Notes on Run 1:

- These runs were recorded after `89c9075` (raw-frame selection chunked to
  ≤ 32 frame indices per ffmpeg call), `d632e90` (WAL
  `synchronous=NORMAL`), and the final fix wave `002b07e` (perceive
  silence/index/silent-source fixes), `b6f46dd` (raw-frame chunk seek and
  negative silence parsing) and `218820d` (effective vision config).
- Deep OCR succeeds on the 161-shot fixture: the 161 selected frames are
  extracted in 6 ffmpeg calls (ceil(161 / 32)), each seeking to ~1 s before
  its first requested frame instead of decoding from 00:00, counted in the
  11 total launches, OCR took 44 251 ms, and the warning is only `ASR skipped:
  no audio stream` (no `Cannot allocate memory`).
- `deep_sound` did not exercise PANNs because the default fixture is silent;
  its OCR/timing is valid but its sound path is a no-op.
- Read depth fell from 16 220 ms (pre-fix) to 1 493 ms with the same 3
  launches.
- On the silent fixture `perceive_window` now sees `has_audio: false` in the
  run config and skips sound before resolving the source or decoding audio:
  `perceive_first` uses 3 launches (no failed audio decode) and returns no
  sound warning; the repeat call is a true cached no-op (`cached: true`,
  0 launches, 1 ms). `has_audio: true` sources that fail sound extraction
  still report `cached: false` and retry on repeat (see Run 2 for the
  successful audio path).
- The chunk seek reduced `look` from 712 ms to 430 ms; deep OCR timings moved
  slightly with the same extracted frames.

### Run 2 — supplementary audio-bearing source

Because the default fixture is silent, the same command was also run with an
audio-bearing local source to exercise word ASR, PANNs sound events and a
successful sound perceive:

```powershell
python python/svaf_bench_fastread.py `
  --source "E:\AI\SVAF - AI Video reading\SVAF\test\fixtures\two_speakers.mp4" `
  --output-dir D:\Temp\opencode\svaf_fastread_bench_audio3
```

Fixture: `D:\Temp\opencode\svaf_fastread_bench_audio3\long_28x.mp4` — 28
loops of `test/fixtures/two_speakers.mp4` (25.9 s, h264 + aac), duration
≈ 725.2 s, 57 shots, 1 292 words.

Recorded JSON (printed by the script, verbatim):

```json
{
  "source": "D:\\Temp\\opencode\\svaf_fastread_bench_audio3\\long_28x.mp4",
  "output_dir": "D:\\Temp\\opencode\\svaf_fastread_bench_audio3",
  "read": {
    "wall_ms": 24269,
    "launches": 6,
    "result": {
      "depth": "read",
      "profile": "fast",
      "shots": 57,
      "words": 1292,
      "subtitles": 0,
      "timings_ms": {
        "shots": 4908,
        "audio": 196,
        "asr": 16754,
        "diarization": 0,
        "subtitles": 34,
        "ocr": 0,
        "sound": 0,
        "total": 23972
      },
      "coverage": {
        "speech": 1.0,
        "speaker": null,
        "text": null,
        "visual": null,
        "objects": null,
        "audio": 1.0,
        "metadata": 1.0,
        "graph": null
      },
      "warnings": [
        "scene scan produced no cuts; fallback to PySceneDetect",
        "shot detection fell back to ffmpeg I-frame scan"
      ]
    }
  },
  "deep": {
    "wall_ms": 33403,
    "launches": 9,
    "result": {
      "depth": "deep",
      "profile": "fast",
      "shots": 57,
      "words": 1292,
      "subtitles": 0,
      "timings_ms": {
        "shots": 4765,
        "audio": 182,
        "asr": 25834,
        "diarization": 0,
        "subtitles": 38,
        "ocr": 16473,
        "sound": 0,
        "total": 33101
      },
      "coverage": {
        "speech": 1.0,
        "speaker": null,
        "text": 0.00235776538993441,
        "visual": null,
        "objects": null,
        "audio": 1.0,
        "metadata": 1.0,
        "graph": null
      },
      "warnings": [
        "scene scan produced no cuts; fallback to PySceneDetect",
        "shot detection fell back to ffmpeg I-frame scan"
      ]
    }
  },
  "deep_sound": {
    "wall_ms": 51202,
    "launches": 9,
    "result": {
      "depth": "deep",
      "profile": "fast",
      "shots": 57,
      "words": 1292,
      "subtitles": 0,
      "timings_ms": {
        "shots": 4641,
        "audio": 290,
        "asr": 28119,
        "diarization": 0,
        "subtitles": 35,
        "ocr": 16149,
        "sound": 15324,
        "total": 50938
      },
      "coverage": {
        "speech": 1.0,
        "speaker": null,
        "text": 0.00235776538993441,
        "visual": null,
        "objects": null,
        "audio": 1.0,
        "metadata": 1.0,
        "graph": null
      },
      "warnings": [
        "scene scan produced no cuts; fallback to PySceneDetect",
        "shot detection fell back to ffmpeg I-frame scan"
      ]
    }
  },
  "look": {
    "wall_ms": 210,
    "launches": 1,
    "result": {
      "at": "06:02.631",
      "at_ms": 362631,
      "window_ms": 3000,
      "frames": [
        360381,
        361881,
        363381,
        364881
      ],
      "claims": 1,
      "gaps": 0
    }
  },
  "perceive_first": {
    "wall_ms": 1631,
    "launches": 4,
    "result": {
      "at": "00:30.000",
      "at_ms": 30000,
      "window": {
        "start_ms": 25000,
        "end_ms": 35000
      },
      "ran": {
        "text": true,
        "sound": true
      },
      "cached": false,
      "observations": 10,
      "coverage": {
        "text": {
          "total_ms": 10000,
          "ratio": 0.01755
        },
        "audio": {
          "total_ms": 10000,
          "ratio": 1.0
        }
      },
      "perceived_windows": 4,
      "warnings": []
    }
  },
  "perceive_repeat": {
    "wall_ms": 18,
    "launches": 0,
    "result": {
      "at": "00:30.000",
      "at_ms": 30000,
      "window": {
        "start_ms": 25000,
        "end_ms": 35000
      },
      "ran": {
        "text": false,
        "sound": false
      },
      "cached": true,
      "observations": 10,
      "coverage": {
        "text": {
          "total_ms": 10000,
          "ratio": 0.01755
        },
        "audio": {
          "total_ms": 10000,
          "ratio": 1.0
        }
      },
      "perceived_windows": 4,
      "warnings": []
    }
  },
  "fixture": {
    "path": "D:\\Temp\\opencode\\svaf_fastread_bench_audio3\\long_28x.mp4",
    "source": "E:\\AI\\SVAF - AI Video reading\\SVAF\\test\\fixtures\\two_speakers.mp4",
    "target_ms": 720000
  }
}
```

Comparison against targets (Run 2):

| Step | Target | Measured | Verdict |
|---|---|---|---|
| `read` | ≤ 60 000 ms | 24 269 ms (6 launches) | met (ASR 16 754 ms; pre-fix it was 108 636 ms) |
| `deep` | ≤ 90 000 ms | 33 403 ms (9 launches) | met (OCR 16 473 ms, ASR 25 834 ms; `text` ratio 0.00235776538993441) |
| `deep_sound` | ≤ 120 000 ms | 51 202 ms (9 launches) | met (OCR 16 149 ms, ASR 28 119 ms, PANNs 15 324 ms; pre-fix it was 139 520 ms) |
| `look` (4 frames) | 1 ffmpeg launch | 210 ms, 1 launch | met |
| `perceive_first` (10 s) | ≤ 5 000 ms | 1 631 ms, 4 launches | met (text + sound; 10 observations) |
| `perceive_repeat` | cached, 0 launches | 18 ms, 0 launches, `cached: true` | met |

Notes on Run 2:

- On a source with audio, the repeat perceive call is a true cached no-op
  (`cached: true`, `ran: {text: false, sound: false}`, `launches: 0`); the
  first call still runs text + sound, now with clip-relative silences for the
  trimmed audio clip.
- The 57 selected OCR frames are extracted in 2 ffmpeg calls (ceil(57 / 32)),
  counted in the 9 launches for `deep` / `deep_sound`; the silent default run
  uses 6 chunk calls for its 161 frames. Each chunk seeks to ~1 s before its
  first requested frame: `look` fell from 325 ms to 210 ms.
- The scene scan still produced no cuts on the looped audio fixture and fell
  back to PySceneDetect then the I-frame scan (the two warning strings in both
  runs); this is pre-existing behavior and is reflected in the launch counts
  (6 for read, 9 for deep).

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
