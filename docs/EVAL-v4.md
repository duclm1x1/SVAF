# Evaluation: SVAF v4

This document defines how SVAF v4 answers are measured. It covers the
independent question protocol, the metrics that `python/svaf_eval_v4.py`
computes, how System A and System B are run, and what is and is not claimed.

## Status

The committed `test/fixtures/v4_eval_qa.json` is a **seed fixture and is not
independent**. Its questions were written from a description of the sample
video, not by a separate author, and they have not been checked against model
output. Do not quote accuracy numbers from it as v4 results. Accuracy targets
apply only after an independent set exists.

## Independent Q/A protocol

1. **Author first.** A person who did not build the pipeline writes the
   questions by watching the video, before any system output is seen.
2. **Expected terms.** For each question, list lowercase `expected_terms`
   containing synonyms. Any one term counts as a hit (for example
   `["three", "3"]`). Terms are matched case-insensitively on word boundaries.
3. **Spans.** Where the answer depends on time, record the reference span as
   `t_start_ms`/`t_end_ms`. Spans are carried in the file for review; scoring
   in v4 does not gate on them yet.
4. **Layer and genre.** Tag each item with `layer` (`visual`, `audio`, `text`)
   and `genre` (for example `synthetic`, `lecture`, `game`, `news`) so results
   can be broken down.
5. **Freeze.** Commit the set with `"independent": true` and the author's name
   or role in `note` before running any system. Do not edit items after seeing
   outputs; add new items in a new file instead.
6. **Unanswerable items.** Questions the video does not answer are useful for
   honesty, but the current scorer gives them 0 unless the system makes a
   cited claim that matches a term. An honest "not covered" with no claims
   scores 0 today. Report such items separately and do not count them as
   accuracy misses until the scorer has an explicit rule for them.

File format:

```json
{
  "independent": true,
  "note": "authored by <name> on <date> before any system output",
  "items": [
    {"question": "...", "expected_terms": ["..."], "t_start_ms": 0, "t_end_ms": 2000,
     "layer": "text", "genre": "lecture"}
  ]
}
```

A bare JSON list of items is also accepted.

## Metrics

`score_answer(result, item)` returns, per item:

| Field | Definition |
|---|---|
| `answer_hit` | True if any expected term appears in the answer or in any claim text. Matching is case-insensitive and on word boundaries (`"3"` does not match `"3000"`). Any-term match is a deliberate, lenient rule. |
| `matched_terms` | The expected terms that matched. |
| `citation_valid` | True only if there is at least one claim and every claim cites at least one `evidence_id` present in `citations`. No claims means False. |
| `claims_outside_coverage` | Number of claims that fall in a gap. If the item has a `layer`, only that layer's `gaps` are checked (a layer missing from `gaps` counts as no gaps). With no `layer`, a claim counts only when it overlaps gaps in **every** layer present in `gaps`, meaning no layer covered it. Range claims must overlap a gap (touching a boundary is not overlap); point claims must lie inside one. This is the honesty count. |
| `score` | 1.0 if `answer_hit` and `citation_valid` and `claims_outside_coverage == 0`, otherwise 0.0. |

`run_eval` aggregates over the set:

| Field | Definition |
|---|---|
| `n` | Number of items |
| `accuracy` | Items with `score == 1.0` divided by `n` |
| `citation_rate` | Items with `citation_valid` divided by `n` |
| `honesty_violations` | Sum of `claims_outside_coverage` over items |
| `items[]` | Per item: `question`, `answer`, `claims_n`, `score`; or `error` if the runner call failed, including unreadable sources (scored 0) |
| `model` | `answer_model` from the provider config |

Cost and latency are not in the scorer. Record them from the runner's
`usage` (`tokens`, `cost_usd`) and by timing each `read_video` call. Report
tokens and cost per question, and median and p90 latency, beside accuracy.
Costs are only as accurate as `SVAF_MODEL_PRICE_*`. Do not compare systems on
cost unless they used the same model.

## Systems

- **System A (harness transcript).** The harness's own model drives
  `svaf protocol` (or the MCP `svaf_*` tools) using
  `skills/svaf-scout/SKILL.md`. Score the harness's final answer and claims
  with the same fields: the transcript is normalized to
  `{"answer", "claims", "citations", "gaps"}` and passed to `score_answer`.
  The harness's `citations` come from the evidence ids it cites and that
  SVAF served. Count its model cost separately.
- **System B (runner).** `python/svaf_eval_v4.py` calls the runner once per
  question through `svaf_runner.read_video`, reusing the same index, and scores
  the result (see [`SVAF-RUNNER.md`](SVAF-RUNNER.md) for configuration).

Keep the two systems in separate result files. Use the same independent set,
the same video, and comparable budgets for both.

## Commands

```bash
# System B: needs SVAF_MODEL_BASE_URL, SVAF_MODEL_API_KEY, SVAF_MODEL (paid calls)
python python/svaf_eval_v4.py --video path/to/clip.mp4 --qa path/to/independent_qa.json \
    --output-dir out --preset brief > results-B.json

# Offline unit tests (no model calls)
.venv\Scripts\python.exe -m pytest test/test_eval_v4.py -q
```

Without the three provider variables, the CLI prints a JSON `config_error` and
exits 2 before making any call. A local source that does not exist prints
`invalid_source` and exits 2 before any call. A source that the protocol
rejects per item (for example zero duration) is recorded as that item's
`error` and scores 0.

## Targets

Target for a v4 claim, applied only to an independent set:

- accuracy ≥ 80%,
- citation rate 100%,
- 0 claims outside coverage (`honesty_violations == 0`).

Until an independent set exists and both systems are run on it, do not claim
these targets. A result that misses them should be reported as measured, with
the failing items listed.

## Reporting

Report the set's author and date, the video, model ids and preset, the counts
`n`, `accuracy`, `citation_rate`, `honesty_violations`, tokens and cost per
question, and latency. Include the failing items and their `error` or
`claims_outside_coverage` details, not only the aggregate.
