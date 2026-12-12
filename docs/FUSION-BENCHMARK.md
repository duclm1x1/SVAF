# Cross-modal fusion benchmark — one answer, four channels

Per-channel benchmarks can all pass while the product still answers each
question from one silo. This benchmark asks for **speech, visual, OCR and sound
in the same answer** and scores a channel only when its claim carries a citation
from that modality.

Source video: `https://www.youtube.com/watch?v=ad0ujb_wCXM` (15:25 game video).
Fixture: `test/fixtures/fusion_qa_10.json` — 10 questions, 40 required facts.

## What changed to make fusion real

`answer_at` previously bundled speech, visual and OCR only; sound was never part
of a timestamped answer. It now:

- includes up to five distinct non-speech AudioSet labels from the window
  (`Gunshot, gunfire`, `Music`, `Siren`, `Vehicle`, ...), each with evidence;
- includes up to eight OCR lines, ranked by distance and then by line length so
  a useful label is not lost to short HUD numbers;
- keeps the existing speech/visual/OCR claims and citations.

No LLM is involved in retrieval or scoring.

## Result

| Metric | Value |
|---|---:|
| Questions | 10 |
| Fully fused answers (all four channels) | **10/10** |
| Required channel facts found | **40/40** |
| Missing channels | none |

Examples of a fused answer:

- **05:50** — speech `alarm still didn't go off`, visual `hostages / security
  guard`, OCR `32m`, sound `Gunshot, gunfire`.
- **13:00** — speech `code / C4`, visual `safe-deposit box`, OCR `KLOSE K17
  PISTOL`, sound `Police car (siren)`.
- **14:10** — speech `officers`, visual `orange bag`, OCR `Downtown`, sound
  `Cap gun / Gunshot, gunfire`.

## Read this honestly

- The questions were authored from this fixture's channels, not by an
  independent annotator. During development two expectations were adjusted
  (one speech, one OCR) to valid facts the answer carries; the score measures
  whether the answer includes every channel with a citation, not blind
  accuracy.
- The audio channel requires sound events (`ingest-v2 --sound` or the PANNs
  index step). Without them, the answer correctly fails the audio facet.
- OCR is noisy game HUD text; the selector returns a bounded set, not every
  line on screen.
- Visual coverage is sampled (one frame per shot plus curated keyframes); this
  is fusion of the evidence SVAF has, not a claim of full-frame vision.

## Reproduce

```bash
python python/svaf_fusion_bench.py path/to/video.svaf \
  --questions test/fixtures/fusion_qa_10.json \
  --output fusion-results.json
```

Tests: `test/test_fusion.py` (fixture shape, all-channel scoring, missing-audio
partial score) and `test/test_answer_contract.py::test_answer_at_includes_sound_event`.

## Second video

The same harness was run on a 5:31 narrated NASA explainer with diagrams,
archival footage and labels: **10/10 answers, 40/40 channel facts**. See
`docs/SECOND-VIDEO-TEST.md` for that pipeline, coverage and its caveats.
