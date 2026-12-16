# SVAF v3.0.0 — release notes

SVAF v3 turns the evidence index into a **verifiable, hosted video reading
layer** for any LLM.

## Highlights

- **`svaf_look` — inspect pixels on demand.** Returns actual source frames at a
  timestamp as MCP image content, alongside the claims they should verify. Use
  it after `svaf_read` to check a caption against the frame.
- **Temporal action tracks.** `svaf_build_tracks` extracts a lightweight action
  timeline per shot (walk, run, drive, shoot, launch, dock, splashdown, …) with
  motion score, merged spans and evidence; `svaf_tracks` filters by action,
  time or motion. Tracks are lexical/heuristic and labeled as such.
- **Local web player.** `svaf web index.svaf` serves a timeline, cited
  question box, clickable timestamps, source-frame inspection and coverage.
- **Held-out evaluation + budget calibration.** 10-question held-out split
  (game/explainer/briefing) scores **10/10** at budgets 600–4000, 100%
  timestamp citations. See `docs/HELDOUT-EVAL.md`.
- **Vietnamese multilingual layer.** Query expansion for common Vietnamese
  terms + Latin entities; fixture `test/fixtures/vietnamese_qa.json`; docs
  `docs/VIETNAMESE.md`.
- **OAuth 2.1 hosted connector auth.** HTTP MCP runs as an OAuth resource server
  with JWKS/JWT validation, protected-resource metadata and `WWW-Authenticate`
  discovery. Static `SVAF_MCP_TOKEN` remains for local/simple clients.
- **Prewarm + async ingest.** The MCP server warms the neural vector model in
  the background (`SVAF_PREWARM`, default on). `svaf_ingest_async` returns a job
  id and `svaf_job_status` reports queued/running/completed/failed.
- **Canonical tools expanded to 15** (23 MCP tools including legacy v1).
  OpenAI and Gemini schemas regenerated for the canonical set.
- **Three-genre read benchmark** remains **30/30 with 100% timestamp citations**
  (game, NASA explainer, NASA briefing). See `docs/MULTIGENRE-BENCHMARK.md`.

## Quick use

```bash
pip install ".[mcp,neural]"
svaf ingest-v2 video.mp4 --profile balanced --sound
svaf actions-build video.svaf
svaf look video.svaf 02:45 --frames 4
svaf-mcp --http
```

From an MCP client:

```text
svaf_read(index, question)
svaf_look(index, at, frames=4)        # image content + claims
svaf_build_tracks(index)              # then svaf_tracks(action="drive")
```

## OAuth

See `docs/OAUTH.md`. SVAF is a resource server; bring your own OAuth/OIDC
authorization server and put TLS in front.

## Verification

- `pytest -q` → 192 passed
- `compileall` → exit 0
- OAuth metadata + static bearer tests pass
- `svaf_look` returns MCP `ImageContent`; action tracks tested
- 3-genre read benchmark: 30/30, 100% timestamp citations
- Wheel + schemas built; release assets attached

## Honest limits

- `svaf_look` extracts sampled frames around a timestamp; it does not decode
  every frame.
- Action tracks are a deterministic lexicon over shot evidence, not a trained
  action-recognition model. False positives are possible (e.g. “drive” from
  speech).
- OAuth is resource-server verification; SVAF does not implement an
  authorization server or client registration.
- Three-genre benchmark is pre-registered but authored from the videos, not
  human-independent.
