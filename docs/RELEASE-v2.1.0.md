# SVAF v2.1.0 — release notes

Released locally on 2026-12-12. No remote push was performed.

## Highlights

- **Productization**: installable wheel (`pip install ".[mcp]"`), Docker image,
  bearer-token HTTP auth, and OpenAI/Gemini schemas. Canonical MCP flow is
  `svaf_ingest` → `svaf_read`; all v2 tools accept `.svaf`, `.svaf.json` or a
  cached source.
- **Portable vision**: inline MCP image content and inline replay objects, so a
  hosted multimodal client does not need a shared filesystem. Sampling is
  deprecated in MCP 2.x and is not required.
- **Three-genre read benchmark**: game, NASA explainer and NASA briefing score
  **30/30 with 100% timestamp citations**. See `docs/MULTIGENRE-BENCHMARK.md`.
- **Neural vector retrieval**: SentenceTransformers `all-MiniLM-L6-v2` is used
  by default when installed, fused with FTS5 via reciprocal rank fusion.
  `SVAF_VECTOR=hash` and `off` remain available. Paraphrase benchmark: hash
  0.80 Recall@5 / 0.52 MRR vs neural **1.00 / 1.00**.
- **Real-video 20-question benchmark**: Recall@10 1.0, MRR 0.72, zero uncited
  claims on a two-speaker clip with real ASR, diarization and graph.
- **Direct YouTube test**: 15:25 video ingested to 160 shots / 2,365 words /
  547 claims; DeepSeek answered 12/12 questions with timestamps from the SVAF
  block alone, then described all 160 shot frames plus 20 curated keyframes
  applied with `vision-apply` (500 entities / 2,309 relations / 1,122 claims).
- **Sound understanding**: opt-in PANNs AudioSet tracks detect gunfire, music,
  sirens, vehicles and alarms; 386 events on the 15-minute game video, 10/10
  on a time-pinned retrieval check, and 10/10 top-5 on human-labeled ESC-50
  clips. DeepSeek cannot hear audio; PANNs does.
- **Cross-modal fusion**: a timestamped answer bundles speech, visual, OCR and
  non-speech sound with citations. A 10-question, 40-fact benchmark requires all
  four channels in one answer and scores **10/10 answers, 40/40 channel facts**.
  A 5:31 NASA explainer, a different genre, also scores **10/10, 40/40**; all
  51 shots have two agent descriptions and OCR is densified to 3.7%, with the
  full timeline read in `docs/CURRENT-VIDEO-READ.md`. See
  `docs/FUSION-BENCHMARK.md` and `docs/SECOND-VIDEO-TEST.md`.
- **Vision-apply**: an agent replay can be applied to an existing index without
  re-ingesting; visual coverage is replaced and marked partial/missing honestly.
  Visual benchmark: 20/20 cited answers, MRR 0.65, against manually authored
  frame labels; frame inspection resolved Q12/Q17; Claude and Gemini score
  19/20 each; the user confirmed all 20 labels on 2026-12-12.
- **Current-video depth**: the NASA explainer has two fixed frames plus a motion
  peak per shot (153 frames, no missing visual intervals) and OCR densified to
  3.7%; the GTA video has 160 shot frames + 147 motion peaks + 20 curated
  keyframes (327 descriptions, 0 missing) and OCR densified to 4.1%. Full
  reads: `docs/CURRENT-VIDEO-READ.md`, `docs/GAME-VIDEO-READ.md`.
- **Eight-meeting AMI study**: four tuning meetings 17.1% mean DER; four
  untouched held-out meetings **14.6% mean DER**.
- **LLM-authored graph enrichment** applied through the replay contract and
  checked against the truth graph with evidence intact.

## Verification

- `pytest -q` → 183 passed (final run)
- `compileall` → exit 0
- Wheel built: `svaf-2.1.0-py3-none-any.whl`; console scripts smoke-tested
- HTTP auth: 401 without bearer token, 200 with token
- Inline MCP image content + inline replay smoke-tested
- Docker build not run locally (Docker unavailable); Dockerfile/compose included
- Local tag: `v2.1.0`

## Blocked

- pyannote requires `HF_TOKEN` and gated model access; not exercised.
- Push remains blocked until the remote and credentials are available.
