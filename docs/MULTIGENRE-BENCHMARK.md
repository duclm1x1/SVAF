# Three-genre, one-call read benchmark

This benchmark tests the product surface an LLM actually uses: **one
`svaf_read` call** returning a token-budgeted `<video_content>` block with
timestamps, citations, coverage and gaps.

## Genres

| Genre | Source | Length | Index |
|---|---|---:|---|
| Game | GTA 6 bank-heist video (`ad0ujb_wCXM`) | 15:25 | 160 shots, 2,365 words, 327 visual frames, 2,193 OCR |
| Explainer | NASA “How We Are Going to the Moon - 4K” (`_T8cn2J13-4`) | 5:31 | 51 shots, 879 words, 153 visual frames, 191 OCR |
| Briefing | NASA Columbia shuttle briefing (`a665kUHj9ak`) | 2:27 | 11 shots, 188 words, 11 visual frames, 19 OCR |

The briefing adds a third edit style: mission-control footage, a press
conference, a map display and multiple speakers. It is used as a local test
fixture only (AP footage; not redistributed).

## Result

30 questions (10 per genre), fixed token budget 2,500, single read call:

| Genre | Questions | Accuracy | Timestamp citation rate |
|---|---:|---:|---:|
| Game | 10 | **1.00** | **1.00** |
| Explainer | 10 | **1.00** | **1.00** |
| Briefing | 10 | **1.00** | **1.00** |
| **Overall** | **30** | **1.00** | **1.00** |

The answer is counted as a hit when the expected fact appears in the context
block; citation rate checks for a `[mm:ss]` timestamp.

## Read this honestly

- This is **pre-registered, not human-independent**. The game and explainer
  fixtures were authored during earlier development; the briefing questions were
  written from the source transcript and frames before running this benchmark.
- Scoring is keyword presence, not an LLM judge or human grading.
- Two of the three genres are NASA content; the third is game footage. A real
  meeting corpus is still missing.
- A 30/30 result shows the one-call context path carries the expected facts and
  timestamps. It does not prove open-ended reasoning quality.
- The briefing has no diarization (balanced profile), so speaker attribution is
  not tested.

## Reproduce

```bash
python python/svaf_read_bench.py \
  --game path/to/game.svaf \
  --explainer path/to/nasa.svaf \
  --briefing path/to/briefing.svaf \
  --output multigenre.json
```

Fixtures: `test/fixtures/fusion_qa_10.json`,
`test/fixtures/fusion_nasa_10.json`,
`test/fixtures/read_briefing_10.json`.
