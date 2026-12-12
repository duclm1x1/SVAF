# SVAF v2.1.0 — release notes

Released locally on 2026-12-12. No remote push was performed.

## Highlights

- **Neural vector retrieval**: SentenceTransformers `all-MiniLM-L6-v2` is used
  by default when installed, fused with FTS5 via reciprocal rank fusion.
  `SVAF_VECTOR=hash` and `off` remain available.
- **Real-video 20-question benchmark**: Recall@10 1.0, MRR 0.72, zero uncited
  claims on a two-speaker clip with real ASR, diarization and graph.
- **Eight-meeting AMI study**: four tuning meetings 17.1% mean DER; four
  untouched held-out meetings **14.6% mean DER**.
- **LLM-authored graph enrichment** applied through the replay contract and
  checked against the truth graph with evidence intact.

## Verification

- `pytest -q` → 159 passed (final run)
- `compileall` → exit 0
- Local tag: `v2.1.0`

## Blocked

- pyannote requires `HF_TOKEN` and gated model access; not exercised.
- Push remains blocked until the remote and credentials are available.
