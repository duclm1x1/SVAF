# Visual label review pack

This is the human-validation step for `docs/VISUAL-BENCHMARK.md`.

Files:

- `contact_sheet.jpg` — 20 frames from the 15:25 YouTube video, with timestamps
  and question references.
- `labels.csv` — the 20 questions and expected keywords. Fill `verified`
  (`yes`/`no`) and put corrections in `correction`.
- `claude_answers.json`, `gemini_answers.json` — independent labels from Claude
  Haiku 5.5 and Gemini 4 Argon (20/20 agreement with the current labels).
- `cross_model.json` — per-question comparison.

Check these disagreements against the frames:

- **Q12 / 06:40** — frame inspection: **black pickup truck** (Claude missed it,
  Gemini got it). Label corrected to `pickup truck`.
- **Q17 / 14:10** — frame inspection: **orange/tan duffel bag** (Claude got it,
  Gemini said brown). Label corrected to `orange`.
- **Q9 / 05:10** — office vs conference room (both accepted).
- **Q4 / 00:35** — “hostages” vs “people kneeling with hands on head”.

These are now specific labels; a human should still sign off the CSV. The
cross-model check is independent but not a human review.
The labels are about visible facts only (rooms, signs, vehicles, pickups,
screens), so no audio or sound model is needed. DeepSeek can read the frames,
but it cannot hear the audio; SVAF's audio understanding is ASR text plus
ffmpeg audio events.

After review, replace the labels in `test/fixtures/visual_qa_20.json` if needed,
rerun:

```bash
python python/svaf_visual_bench.py path/to/video.svaf \
  --questions test/fixtures/visual_qa_20.json
```

and update `docs/VISUAL-BENCHMARK.md` from “not human-validated” to the
reviewer/date and the new accuracy.
