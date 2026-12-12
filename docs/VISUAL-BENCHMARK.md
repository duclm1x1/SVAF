# Visual benchmark — 20 keyframes, 20 questions

Source: `https://www.youtube.com/watch?v=ad0ujb_wCXM` (15:25 GTA 6 heist).
Keyframes: 20 samples from 00:05 to 15:00, described by DeepSeek and applied
with `vision-apply`.

Labels: `test/fixtures/visual_qa_20.json`, authored from the frames (bank name,
door sign, rooms, vehicles, pickups, map screen), not copied from the indexed
descriptions.

## Result

| Metric | Value |
|---|---:|
| Questions | 20 |
| Accuracy (expected keyword in a cited claim) | **1.00** |
| MRR | **0.65** |

All 20 answers had citations. A label/description mismatch on the Lombank door
sign was found and the description corrected; the benchmark is fixed after that.

## Independent model cross-check

Two different models labeled the same 20 frames without access to this fixture
or the indexed descriptions:

| Annotator | Matches labels |
|---|---:|
| DeepSeek (indexed descriptions) | 20/20 |
| Claude Haiku 5.5 | 20/20 |
| Gemini 4 Argon | 20/20 |

Answers: `docs/visual-review/claude_answers.json`,
`docs/visual-review/gemini_answers.json`; comparison:
`docs/visual-review/cross_model.json`.

Cross-model disagreements worth human review:

- **Q12 (06:40)** — Claude: “dark armored truck”; Gemini: “pickup truck”.
- **Q17 (14:10)** — Claude: “orange duffel bag”; Gemini: “brown duffel bag”.

The current labels accept the broad categories (`truck`/`van`, `bag`); a human
should decide the exact vehicle/colour from the frame.

## Read this honestly

- This is **not human-validated yet**. The same DeepSeek model wrote the frame
  descriptions and the original labels; Claude/Gemini provide independent model
  agreement, not human truth.
- The labels are verifiable against the frames (signs, rooms, pickups); a human
  can use `docs/visual-review/labels.csv` and the contact sheet to confirm or
  correct them.
- Visual coverage is partial: 20 of 160 intervals were sampled; 613 s are
  `missing`.
- The questions target coarse facts, not fine spatial reasoning.

## Reproduce

```bash
python python/svaf_visual_bench.py path/to/video.svaf \
  --questions test/fixtures/visual_qa_20.json
```
