# Second video test — NASA lunar explainer

The 15-minute game video proved the pipeline on one genre. This run uses a
different genre and edit style: a 5:31 narrated NASA explainer with archival
footage, diagrams, labels and a music bed.

Source: `https://www.youtube.com/watch?v=_T8cn2J13-4` — “How We Are Going to
the Moon - 4K”. NASA content is generally public domain, but the YouTube
upload and its music may carry separate terms; this is a local test fixture,
not redistributed.

## Pipeline

```bash
python python/svaf_cli.py ingest-v2 video.mp4 --profile balanced --sound
python python/svaf_cli.py vision-manifest video.mp4 --frames-per-shot 1
python python/svaf_cli.py motion-manifest video.mp4 --output-dir motion --per-shot 1
# agent describes the fixed and motion-peak frames into vision_replay.json
python python/svaf_cli.py vision-apply video.svaf vision_replay.json
python python/svaf_cli.py ocr-densify video.svaf video.mp4 --frames 8
python python/svaf_cli.py graph-build video.svaf
```

## What the index contains

| Layer | Result |
|---|---|
| Duration / shots | 331 s / 51 shots |
| Speech | 879 ASR words, coverage **1.00** |
| OCR | 191 observations, coverage **0.037** (8 frames/shot) |
| Vision | 153 agent-described frames (2 fixed + 1 motion per shot), coverage **0.0137** |
| Sound | 35 PANNs events + activity events, coverage **1.00** |
| Graph | 199 entities, 330 relations, 304 claims, 27 summaries |
| Graph verification | **ok**, no issues |
| Speaker diarization | skipped (balanced profile) |

Visual coverage is low in wall-clock terms because each shot is represented by
three sampled frames (5.0 s of keyframe credit across 331 s). The third frame is
an optical-flow motion peak; full-screen map/pause frames are skipped. Every
shot now has descriptions at fixed and motion-peak positions, so no interval is
`missing`; the answer contract still reports `partial` because it does not claim
full-frame vision.

## Cross-modal fusion

`test/fixtures/fusion_nasa_10.json` asks 10 questions, each requiring speech,
visual, OCR and sound in one cited answer.

| Metric | Value |
|---|---:|
| Questions | 10 |
| Fully fused answers | **10/10** |
| Required channel facts | **40/40** |
| Missing channels | none |

Example at **02:45**:

- speech — “pre-staging … Gateway”
- visual — Orion spacecraft travelling toward the Moon
- OCR — `PRE-STAGING`, `ARTEMIS`, `APOLLO`
- sound — Music, Vehicle

The answer status is `partial` because OCR/visual coverage is sampled; the
four channels are present and cited. That is the intended honest status, not a
failure.

## Read this honestly

- The questions were authored from this video after ingest, not by an
  independent annotator. This is a **generalization smoke test** across genre
  and edit style, not a blind accuracy benchmark.
- PANNs produces false positives on this audio (`Drip`, `Chopping (food)`,
  `Artillery fire`). Only the labels used by the fixture were checked against
  the timeline.
- OCR coverage is 3.7% with 8 frames per shot; many frames have no text. Absence
  of OCR is not proof that no text appeared.
- Visual coverage is two fixed frames plus one motion peak per shot, not every
  frame. It removes `missing` intervals but does not capture all motion between
  samples.
- One run, one video. A meeting corpus (AMI video) would test multi-speaker
  turn-taking; the AMI study here is audio-only.
- No human labels were collected for this video.

## Reproduce

```bash
python python/svaf_fusion_bench.py video.svaf \
  --questions test/fixtures/fusion_nasa_10.json \
  --output nasa-fusion.json
```

Expected: `{"count": 10, "accuracy": 1.0, "channel_recall": 1.0, "misses": []}`.

For the full timeline read, see `docs/CURRENT-VIDEO-READ.md`.
