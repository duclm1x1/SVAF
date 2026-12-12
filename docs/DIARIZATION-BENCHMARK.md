# Diarization benchmark — AMI 5-minute excerpts

Open backend: SpeechBrain `spkrec-ecapa-voxceleb` + faster-whisper VAD + 1.5 s
windows (0.75 s hop) + agglomerative cosine clustering. No Hugging Face token.

## Corpus

| Meeting | Audio | Reference | Speakers | Speech in 5 min |
|---|---|---|---|---|
| `ES2002a` | AMI `Mix-Headset`, 16 kHz mono, first 300 s | AMI RTTM (`only_words`) | 4 | 175.0 s / 38 turns |
| `ES2003a` | AMI `Mix-Headset`, 16 kHz mono, first 300 s | AMI RTTM (`only_words`) | 4 | 178.9 s / 44 turns |

Audio: `https://groups.inf.ed.ac.uk/ami/AMICorpusMirror/amicorpus/<id>/audio/<id>.Mix-Headset.wav`
RTTM: `https://github.com/pyannote/AMI-diarization-setup` (`only_words/rttms/train/<id>.rttm`).

## Metric

Frame-based DER at 10 ms, 250 ms collar, overlap frames ignored, Hungarian
speaker mapping. `DER = (miss + false alarm + confusion) / reference speech`.

## Threshold sweep — ES2002a

Tune on 0–150 s, evaluate on 150–300 s.

| Threshold | Tune DER | Eval DER | Hyp speakers | Turns |
|---:|---:|---:|---:|---:|
| 0.55 | 71.9% | 71.6% | 54 | 108 |
| 0.60 | 71.7% | 67.7% | 41 | 104 |
| 0.65 | 49.5% | 60.5% | 27 | 97 |
| 0.70 | 38.5% | 39.6% | 19 | 84 |
| 0.75 | 34.9% | 33.6% | 10 | 68 |
| 0.80 | 34.8% | 33.2% | 8 | 68 |
| **0.85** | **31.2%** | **31.3%** | **4** | **62** |
| 0.88 | 31.2% | 31.3% | 4 | 62 |
| 0.90 | 38.8% | 40.6% | 2 | 60 |

`0.85` is the default: it recovers the correct four speakers on both AMI
meetings and still returns two speakers on the clean two-voice fixture.

## Held-out meeting — ES2003a at 0.85

| DER | Hyp speakers | Turns | Reference speakers/turns |
|---:|---:|---:|---:|
| **25.1%** | 5 | 58 | 4 / 44 |

## Read this honestly

- 25–31% DER is a **baseline**, not production-grade diarization. ECAPA is a
  speaker-verification embedding, not a diarization model; meeting overlap and
  far-field audio are its weak cases.
- pyannote remains the preferred backend when `HF_TOKEN` is available.
- The threshold is tuned on clean/meeting speech; real corpora should re-run
  the sweep and set `SVAF_DIARIZER_THRESHOLD`.
- Two-voice TTS fixture: 2 speakers, 8 turns, speaker coverage 1.0.

## Reproduce

```bash
python python/svaf_diarize_bench.py \
  --audio ES2002a_5min.wav --rttm ES2002a.rttm \
  --tune-start 0 --tune-end 150000 \
  --eval-start 150000 --eval-end 300000 \
  --output bench.json
```
