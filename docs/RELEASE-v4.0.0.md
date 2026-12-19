# SVAF v4.0.0 — release notes

SVAF v4 lets a model perceive video by looking and listening, while SVAF keeps
the parts a model should not own: time, sensors, evidence, coverage, budgets and
memory. The model reads what SVAF serves, records observations that cite that
evidence, and SVAF checks them.

## Highlights

- **Two parallel systems on one index.** System A (protocol) lets the calling
  harness's own model perceive video with no SVAF model keys. System B (runner)
  lets SVAF call a configured OpenAI-compatible model itself, and is opt-in only.
  Both share the `.svaf` index and are independently deployable.
- **Evidence-bound observations.** `svaf_record` rejects any observation that does
  not cite evidence served to the same run. The batch is all-or-nothing.
- **Honest coverage.** Exposure alone is partial. `complete` or `empty` requires
  an accepted cover note backed by cited evidence at the layer's granularity. A
  scout job that finishes with uncovered planned layers is `partial`, not `done`.
- **Deterministic digest.** `svaf_open` caches ffprobe metadata, shots,
  black/freeze/silence signals, an overview contact sheet and a waveform (absent
  for video-only sources), with no model calls.
- **Persistent scout jobs.** Segment planning, lease/claim/finish/status and
  atomic budgets, in both `external` (System A helper) and `runner` (System B)
  modes.
- **11 new MCP tools** (35 total, 24 of them v3 legacy/co-pilot).

## Quick use

System A (protocol, no model keys):

```bash
svaf protocol open video.mp4 --output-dir output
svaf protocol map output/video.svaf --run-id 1 --question "What happens?"
svaf protocol frames output/video.svaf --run-id 1 --points 00:01,00:05
svaf protocol record output/video.svaf --run-id 1 --observations obs.json
svaf protocol verify output/video.svaf
```

MCP loop: `svaf_open` → `svaf_map` (dossier + overview sheet + waveform) →
`svaf_frames` / `svaf_audio` / `svaf_search` on demand → `svaf_record` →
`svaf_verify`. Driver guide: `skills/svaf-scout/SKILL.md`.

System B (runner, opt-in):

```bash
export SVAF_MODEL_BASE_URL=https://your-gateway.example/v1
export SVAF_MODEL_API_KEY=...
export SVAF_MODEL=your-model-id
svaf run video.mp4 --question "What happens?" --preset brief
svaf scout output/video.svaf --layers visual --workers 2
svaf job --index output/video.svaf <job_id>
```

HTTP (same server and bearer auth as `/mcp`): `POST /v1/read`,
`POST /v1/scout` (returns `202` and a `job_id`), `GET /v1/jobs/{job_id}?index=...`.
Details: `docs/SVAF-RUNNER.md`.

## Upgrade notes

- **Store schema v3, migrated automatically.** Opening an existing schema-2
  `.svaf` adds the tables `served_evidence`, `scout_jobs` and `scout_segments`
  and bumps the version to 3. Schema versions 1 and 4 are rejected with a
  `StoreError`. The v1 `.svaf.json` projection is unchanged.
- **MCP:** 35 tools. The 24 v3 tools keep working unchanged and are legacy /
  co-pilot compatibility surfaces.
- **CLI additions:** the `protocol` group (11 subcommands), `run`, `scout` and
  `job`. Existing commands, including `ingest-v2`, `look` and `perceive`, are
  unchanged.
- **Configuration:** System B needs `SVAF_MODEL_BASE_URL`, `SVAF_MODEL_API_KEY`
  and `SVAF_MODEL`. Without them, runner calls fail before any HTTP request.
  Nothing is needed for System A.
- **No new dependencies.**

## Accuracy and eval honesty

- v4 does not claim an accuracy figure. The committed
  `test/fixtures/v4_eval_qa.json` is a **non-independent seed**: its questions
  were written from a description of the sample video, not by a separate author.
- A real accuracy result needs an independently authored, frozen question set
  as defined in `docs/EVAL-v4.md`. Until that exists, no accuracy percentage
  should be quoted for v4.

## Verification

- `python -m pytest -q` (ffmpeg on PATH) -> **458 passed**, 0 skipped.
- Smoke-checked on `test/fixtures/svaf_test.mp4`: `svaf protocol open`, `map`,
  `frames` and `scout-start` each return success JSON.
