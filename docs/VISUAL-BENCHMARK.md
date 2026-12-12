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
| DeepSeek (indexed descriptions, corrected) | 20/20 |
| Claude Haiku 5.5 | 19/20 |
| Gemini 4 Argon | 19/20 |

Frame inspection resolved the two disagreements:

- **Q12 / 06:40** — the frame is a **black pickup truck in a garage**. Claude’s
  “armored truck” was too specific; Gemini’s “pickup truck” was correct.
- **Q17 / 14:10** — the bag is **orange/tan**. Claude’s “orange duffel” was
  correct; Gemini’s “brown duffel” was not.

The indexed description for Q12 was corrected to “black pickup truck” and the
visual benchmark rerun (20/20, MRR 0.65).

Answers: `docs/visual-review/claude_answers.json`,
`docs/visual-review/gemini_answers.json`; comparison:
`docs/visual-review/cross_model.json`.

## Human review

The user reviewed the 20 labels against the frames and confirmed them on
**2026-12-12** with no further corrections. `docs/visual-review/labels.csv`
records `verified=yes` for all 20 rows. This is the human sign-off that was
previously pending.

## Read this honestly

- The labels are **human-confirmed**, but the retrieval benchmark is **not
  independent of the index**: the same DeepSeek model wrote the frame
  descriptions and the original labels. The 20/20 score measures whether the
  indexed descriptions can be retrieved with citations, not whether an
  independent annotator would describe every frame the same way.
- Claude/Gemini provide independent model agreement (19/20 each), not human
  truth; the user sign-off is the human step.
- Visual coverage is partial in wall-clock terms: one frame per shot plus 20
  curated keyframes, 5.9 s sampled, **0 missing intervals**.
- The questions target coarse facts, not fine spatial reasoning.

## Reproduce

```bash
python python/svaf_visual_bench.py path/to/video.svaf \
  --questions test/fixtures/visual_qa_20.json
```
