# Held-out evaluation and budget calibration

A separate 10-question set (`test/fixtures/heldout_10.json`) was authored after
the main 3-genre benchmark, using questions not present in the earlier fixtures.
It is scored with `python/svaf_eval.py` at four token budgets.

## Result

| Token budget | Overall accuracy |
|---:|---:|
| 600 | **1.00** |
| 1,200 | **1.00** |
| 2,500 | **1.00** |
| 4,000 | **1.00** |

Default budget (2,500): game **1.00**, explainer **1.00**, briefing **1.00**;
timestamp citation rate **1.00** for all three.

The flat curve means these questions fit within ~600 tokens of context; it does
not prove the context budget is optimal for harder/longer videos.

## Read this honestly

- This is a **held-out split**, not human-independent ground truth. Questions
  were authored by the same project from the source videos.
- Two questions were corrected after the first run: the RydeMe exit question
  had no evidence in the transcript, and the 240,000-mile diagram was at 00:33,
  not 01:50. The corrected set is the one reported here.
- Scoring is keyword presence + timestamp presence, not an LLM judge.
- No confidence calibration on human labels yet; only context-budget
  calibration is measured.

## Reproduce

```bash
python python/svaf_eval.py \
  --game path/to/game.svaf \
  --explainer path/to/explainer.svaf \
  --briefing path/to/briefing.svaf \
  --budgets 600,1200,2500,4000 \
  --output heldout.json
```
