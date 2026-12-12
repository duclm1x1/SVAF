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

- **Q12 / 06:40** — armored truck vs pickup truck.
- **Q17 / 14:10** — orange vs brown duffel bag.
- **Q9 / 05:10** — office vs conference room (both accepted).
- **Q4 / 00:35** — “hostages” vs “people kneeling with hands on head”.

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
