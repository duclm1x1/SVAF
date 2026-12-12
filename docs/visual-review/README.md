# Visual label review pack

This was the human-validation step for `docs/VISUAL-BENCHMARK.md`. The user
confirmed all 20 labels on **2026-12-12**; `labels.csv` now has `verified=yes`
for every row.

Files:

- `contact_sheet.jpg` — 20 frames from the 15:25 YouTube video, with timestamps
  and question references.
- `labels.csv` — the 20 questions and expected keywords, signed off by the user.
- `claude_answers.json`, `gemini_answers.json` — independent labels from Claude
  Haiku 5.5 and Gemini 4 Argon (19/20 agreement with the corrected labels).
- `cross_model.json` — per-question comparison.

Resolved disagreements:

- **Q12 / 06:40** — frame inspection: **black pickup truck** (Claude missed it,
  Gemini got it). Label corrected to `pickup truck`.
- **Q17 / 14:10** — frame inspection: **orange/tan duffel bag** (Claude got it,
  Gemini said brown). Label corrected to `orange`.
- **Q9 / 05:10** — office vs conference room (both accepted).
- **Q4 / 00:35** — “hostages” vs “people kneeling with hands on head”.

The labels cover visible facts only (rooms, signs, vehicles, pickups, screens),
so no audio or sound model is needed for this benchmark. This does not test
SVAF's audio path; that is covered separately by `docs/SOUND-BENCHMARK.md` and
`docs/SOUND-INDEPENDENT.md`.

Review is closed. Reproduce the score with:

```bash
python python/svaf_visual_bench.py path/to/video.svaf \
  --questions test/fixtures/visual_qa_20.json
```
