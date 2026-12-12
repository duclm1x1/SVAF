# Diarization benchmark — AMI 5-minute excerpts

Open backend: SpeechBrain `spkrec-ecapa-voxceleb`, faster-whisper VAD, 1.5 s
windows (0.75 s hop), agglomerative cosine clustering, tiny-cluster reassignment
and centroid merging. No Hugging Face token.

## Corpus

Four AMI `Mix-Headset` meetings, first 300 s, 16 kHz mono:

| Meeting | Reference | Speakers | Speech / turns |
|---|---|---|---:|
| `ES2002a` | AMI RTTM (`only_words`) | 4 | 175.0 s / 38 |
| `ES2003a` | AMI RTTM (`only_words`) | 4 | 178.9 s / 44 |
| `ES2005a` | AMI RTTM (`only_words`) | 4 | — |
| `ES2006a` | AMI RTTM (`only_words`) | 4 | — |

Audio: `https://groups.inf.ed.ac.uk/ami/AMICorpusMirror/amicorpus/<id>/audio/<id>.Mix-Headset.wav`
RTTM: `https://github.com/pyannote/AMI-diarization-setup` (`only_words/rttms/train/<id>.rttm`).

Metric: frame DER at 10 ms, 250 ms collar, overlap frames ignored, Hungarian
speaker mapping. `DER = (miss + false alarm + confusion) / reference speech`.

## Result — tuned open backend

Settings: VAD threshold `0.30`, padding `300 ms`, min silence `150 ms`;
clustering threshold `0.85`; min cluster `2` windows; centroid merge distance
`0.30`.

| Meeting | DER | Hyp speakers | Turns |
|---|---:|---:|---:|
| ES2002a | 26.2% | 5 | 55 |
| ES2003a | 13.9% | 4 | 46 |
| ES2005a | 14.6% | 5 | 59 |
| ES2006a | 13.5% | 4 | 61 |
| **Mean** | **17.1%** | — | — |

## Before / after

Previous defaults: VAD `0.50` / pad `100 ms` / min silence `300 ms`, min cluster
`4`, merge `0.70`.

| Meeting | Before DER | After DER |
|---|---:|---:|
| ES2002a | 31.6% | 26.2% |
| ES2003a | 24.9% | 13.9% |
| ES2005a | 46.5% | 14.6% |
| ES2006a | 27.4% | 13.5% |
| **Mean** | **32.6%** | **17.1%** |

**47% relative reduction** on these four excerpts. The largest gain came from
lowering the VAD threshold/padding, which recovered speech the old settings
marked as silence (previously hurting miss rate and, on two meetings, collapsing
to two speakers). Tiny-cluster reassignment and centroid merging fixed the
resulting over-splitting.

## Held-out AMI split (untouched)

These three meetings were **not** used to choose the VAD/cluster settings:

| Meeting | DER | Hyp speakers | Turns |
|---|---:|---:|---:|
| ES2008a | 13.7% | 5 | 45 |
| ES2009a | 9.8% | 4 | 42 |
| ES2010a | 15.6% | 5 | 51 |
| ES2012a | 19.1% | 5 | 69 |
| **Mean** | **14.6%** | — | — |

That is a real held-out result for the open backend (four untouched meetings).
The tuning-set mean was 17.1%, so the settings generalize across these AMI
meetings rather than only fitting the four used for tuning.

pyannote was not run: this machine has no `HF_TOKEN` and pyannote is not
installed. It remains the preferred backend when credentials are available.

## Read this honestly

- The first four 5-minute excerpts are the tuning set; ES2008a/ES2009a/
  ES2010a/ES2012a are the untouched held-out split reported above.
- 13–17% DER is a usable baseline, not production-grade. ECAPA is a
  speaker-verification embedding; overlapping/far-field speech is its weak case.
- pyannote remains preferred when `HF_TOKEN` is available.
- The clean two-voice fixture still returns 2 speakers / 8 turns / coverage 1.0.
- Re-tune on your corpus with `SVAF_DIARIZER_THRESHOLD`,
  `SVAF_DIARIZER_VAD_THRESHOLD`, `SVAF_DIARIZER_VAD_PAD_MS`,
  `SVAF_DIARIZER_MIN_CLUSTER_WINDOWS`, `SVAF_DIARIZER_MERGE_DISTANCE`.

## Reproduce

```bash
python python/svaf_diarize_bench.py \
  --audio ES2002a_5min.wav --rttm ES2002a.rttm \
  --tune-start 0 --tune-end 300000 \
  --eval-start 0 --eval-end 300000 \
  --output bench.json
```
