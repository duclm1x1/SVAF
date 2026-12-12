# SVAF v2.0.0 — release notes

Released locally on 2026-12-12. No remote push was performed.

## Highlights

- **Full-context index**: one `.svaf` SQLite store per video with runs,
  intervals, observations, evidence and segment coverage; v1 `.svaf.json`
  import/export stays compatible.
- **Real ingest**: shot detection, word-level ASR, subtitles/OCR, audio events,
  optional vision and speaker diarization.
- **Agent vision**: the AI agent reads frames and submits a replay; no second
  vision key. MCP tools expose the loop.
- **Diarization**: open SpeechBrain backend without a token. Four-meeting
  tuning set 17.1% mean DER; untouched AMI split **14.6% mean DER**
  (ES2008a 13.7%, ES2009a 9.8%, ES2010a 15.6%, ES2012a 19.1%).
  pyannote remains optional with `HF_TOKEN`.
- **Fusion graph**: events, canonical entities, evidence-backed relations,
  structured claims and micro/meso/macro summaries.
- **Query/verify**: FTS5 + optional hash-vector retrieval, cited query planner,
  cached zoom, claim verification, chapters and clip extraction.
- **12:35 contract**: deterministic answer with exact quote, observation id,
  coverage-in-range and explicit gaps; 20-question benchmark Recall@10 1.0,
  MRR 0.85, zero uncited claims.

## Verification

- `pytest -q` → 158 passed (see final run)
- `compileall` → exit 0
- Local tag: `v2.0.0`

## Known limits

- pyannote not exercised (no `HF_TOKEN`).
- Vector retrieval is a dependency-free hashed vector, not a neural embedding.
- The 20-question benchmark is truth-fixture based; real-corpus evaluation is
  Phase 5.
- Push remains blocked until the remote and credentials are available.
