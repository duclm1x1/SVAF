# Visual label review pack

This is the human-validation step for `docs/VISUAL-BENCHMARK.md`.

Files:

- `contact_sheet.jpg` — 20 frames from the 15:25 YouTube video, with timestamps
  and question references.
- `labels.csv` — the 20 questions and expected keywords. Fill `verified`
  (`yes`/`no`) and put corrections in `correction`.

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
