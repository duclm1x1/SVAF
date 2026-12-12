# YouTube direct test — 2026-12-12

Source: `https://www.youtube.com/watch?v=ad0ujb_wCXM`
Title: *Solo GTA 6 Bank Vault Heist Where Nobody Can Interrupt Me*
Duration: 15:25 (924.7 s), 720p + English audio, local ingest.

## Ingest

- 160 shots, 2,365 ASR words (`faster-whisper` base, CPU)
- OCR tracks on all shots, sampled (text coverage 0.0102)
- Audio events coverage 1.0
- Graph: 160 events, 420 entities, 817 relations, 547 claims, 37 summaries
- `verify_graph`: ok
- SVAF prompt block: 25.7 KB (~6k tokens) for 15:25 of video

No vision replay was applied; the model test used ASR + OCR + graph facts.

## Visual layer

The downloaded video was sampled once per shot (160 frames), plus 148
motion-peak frames and the original 20 curated keyframes. The current DeepSeek
model read each frame and wrote descriptions/tags/on-screen text; these were
applied to the existing index with `vision-apply`, then OCR was densified:

- 328 visual observations, model `deepseek-v4.1-vision` (agent replay)
- visual coverage: 160 intervals `partial`, 10.8 s sampled, **0 missing**
- OCR: 2,193 observations, 4.1% coverage (8 frames/shot)
- graph rebuilt: 500 entities, 2,235 relations, 1,122 claims, 37 summaries
- `verify_graph`: ok

The 20 curated keyframes are kept because they carry the visual benchmark
facts; the 160 shot frames remove every visual blank. Full read:
`docs/GAME-VIDEO-READ.md`.

Visual queries then returned cited descriptions, e.g.:

- `00:05` → vault lockbox room, beige jacket, cigar, metal cart, `$39,000`
- `08:20` → outfit menu, pastel linen suit, `$1,556,793`
- `15:00` → Jason & Lucia map screen, green route, `$1,558,307`

These prove the visual path and citations; they are not an independent visual
accuracy benchmark because the same model authored the descriptions.

## DeepSeek test

The current session model (DeepSeek V4.1 Flash 1017) was given only
`prompt.txt` (the SVAF `<video_content>` block), not the video or external
sources, and asked 12 questions. It answered all 12 with timestamps and exact
quotes.

| # | Question | Answer | Evidence |
|---:|---|---|---|
| 1 | Main goal? | Rob the highest-security vault in Leonida (Lombank downtown), two approaches | 00:00, 02:22 |
| 2 | Where? | Downtown Leonida, Lombank downtown | 02:22 |
| 3 | How many runs? | Two | 02:22 |
| 4 | Who unlocks security vans? | Marnie | 01:03 |
| 5 | Tip cost? | 10k | 01:03 |
| 6 | Smoking inside vault? | Cigar | 00:00 |
| 7 | Payout? | ~$197.8k for the first run; final take a bit above 205k | 08:50 |
| 8 | Alarm trigger? | Stepping a foot inside the vault | 05:05 |
| 9 | Small safes? | C4 | 08:00 |
| 10 | Exits blocked? | Two (plus the garage door later) | 10:00 |
| 11 | Front desk? | Cash / marked bills | 08:00 |
| 12 | Avoid suspicion? | Change clothes, walk out calmly, call RydeMe | 13:50 |

Grade: **12/12 correct or acceptable**; #7 is run-specific, not the final total.

## Read this honestly

- This proves the model can read a 15-minute video through SVAF and answer
  grounded questions with timestamps; it is one video, not a benchmark.
- No visual layer was ingested, so questions about what is shown (rather than
  spoken/OCR) would be weaker.
- OCR is sampled (`partial` coverage), and auto-captions were not imported.
- The model was the current session model, not a separate API call.
