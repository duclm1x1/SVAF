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

## Read this honestly

- This is **not human-labeled**. The same DeepSeek model wrote the frame
  descriptions and the labels, so it is a consistency/grounding test, not an
  independent visual-accuracy proof.
- The labels are verifiable against the frames (signs, rooms, pickups); a human
  can replace the JSON and rerun the script.
- Visual coverage is partial: 20 of 160 intervals were sampled; 613 s are
  `missing`.
- The questions target coarse facts, not fine spatial reasoning.

## Reproduce

```bash
python python/svaf_visual_bench.py path/to/video.svaf \
  --questions test/fixtures/visual_qa_20.json
```
