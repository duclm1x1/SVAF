# SVAF Runner (System B)

System B is "call SVAF": you give SVAF a video and a question, and SVAF runs the
scout and answer loops itself by calling a model you configure. It is the
counterpart of System A ([`MODEL-AS-PERCEIVER.md`](MODEL-AS-PERCEIVER.md)), where
the harness's own model drives the protocol and SVAF holds no model keys. Both
systems share the `.svaf` index. System B is opt-in.

## What it does and does not do

- SVAF sends frames (and audio, only when enabled) to an OpenAI-compatible chat
  model, receives one JSON action per turn, serves the requested evidence, and
  records observations. The scout action set is fixed: `frames`, `audio`,
  `search`, `record`, `finish`. A separate answer call returns one JSON object
  (`answer`, `claims`, `not_covered`) built only from recorded observations.
- It is **not** a general agent. The model cannot call arbitrary tools, read
  arbitrary files, or reach the network beyond the configured endpoint.
- Coverage is honest. Exposure alone is `partial`; a segment is `done` only
  after accepted cover notes; budget exhaustion ends a segment `partial` with an
  explicit gap, never `complete`.

## Configuration

Without the three required variables, every runner function raises
`ModelError` or `RunnerConfigError` (a subclass of `RunnerError`, the base
class for runner errors) before any HTTP request is made.

| Variable | Required | Meaning |
|---|---|---|
| `SVAF_MODEL_BASE_URL` | yes | OpenAI-compatible base URL (chat completions are posted to it) |
| `SVAF_MODEL_API_KEY` | yes | Bearer key for that endpoint |
| `SVAF_MODEL` | yes | Default model id |
| `SVAF_MODEL_SCOUT` | no | Model for scouting; defaults to `SVAF_MODEL` |
| `SVAF_MODEL_ANSWER` | no | Model for answering; defaults to `SVAF_MODEL` |
| `SVAF_MODEL_SCOUT_AUDIO` | no | `1`/`true`/`yes` to send audio input to the scout; otherwise audio is unsupported |
| `SVAF_MODEL_PRICE_IN` | no | USD per 1M prompt tokens, used for cost estimates |
| `SVAF_MODEL_PRICE_OUT` | no | USD per 1M completion tokens, used for cost estimates |

Role overrides are per role: set `SVAF_MODEL_SCOUT` and `SVAF_MODEL_ANSWER`
independently of `SVAF_MODEL`. Prices are optional; without them `cost_usd`
is reported as `null` unless the client can estimate it.

### Provider seam

- The endpoint must be OpenAI-compatible chat completions.
- Images are sent as `{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,..."}}`.
- Audio is sent as an `input_audio` part only when `SVAF_MODEL_SCOUT_AUDIO=1`.
  When audio is not enabled, an `audio` action returns `audio_not_supported` to
  the model, and the audio layer stays `partial` with a gap. A text-only or
  image-only model is never credited with audio perception.
- Malformed (non-JSON) model output is retried once, then the segment ends
  `partial` or `failed` with gaps preserved. HTTP errors do not crash a job.

## Budgets

Budgets are per job and per segment. Any key may be overridden; missing keys
take the defaults below (from `python/svaf_scout.py`).

```json
{
  "job":     {"rounds": 40, "media_items": 64, "audio_ms": 120000, "tokens": 200000, "seconds": 900, "cost_usd": null},
  "segment": {"rounds": 12, "media_items": 8,  "audio_ms": 30000,  "tokens": 50000,  "seconds": 180, "cost_usd": null}
}
```

| Key | Meaning |
|---|---|
| `rounds` | Model turns |
| `media_items` | Frames/tiles/clips served |
| `audio_ms` | Audio milliseconds served |
| `tokens` | Model tokens (prompt + completion) |
| `seconds` | Wall-clock seconds |
| `cost_usd` | Estimated cost cap; `null` = no cap |

Usage is charged atomically: if a delta would exceed any cap, nothing is
updated and the media call is refused. Exhaustion ends the segment `partial`.

## Jobs, owner lease and resume

- A runner scout is a persistent job (`mode="runner"`). Runner workers claim
  only runner jobs; `svaf protocol scout-*` helpers claim only external jobs.
- Only one owner may run a job at a time. The owner lease is acquired with a
  TTL (default 60 s) and renewed by a background heartbeat, and again before
  every segment finish and before job finalization. A second runner is refused
  while the lease is valid.
- If the lease is lost, the runner stops claiming, does not finalize the job,
  and reports a warning. Its unfinished segment is left for a later run.
- Expired leases are reclaimable: calling the same job again resumes unfinished
  segments with the same `run_id`. Finished segments are not repeated.

## HTTP API

System B routes are mounted beside `/mcp` when the MCP server runs over HTTP:

```bash
SVAF_MCP_HOST=127.0.0.1 SVAF_MCP_PORT=8090 SVAF_MCP_TOKEN=change-me \
python python/svaf_mcp_server.py --http    # or SVAF_MCP_TRANSPORT=http
```

Non-loopback hosts require `SVAF_MCP_TOKEN` or OAuth; the same bearer/OAuth
middleware protects `/v1/*` (401 without a valid token).

Errors are JSON `{"status": "error", "error": "..."}`: 400 for invalid input or
configuration, 502 for model failures, 404 for an unknown job, 500 otherwise.

### `POST /v1/read`

Scouts (optionally) and answers a question synchronously. Returns the
`read_video` result.

```bash
curl -s -X POST http://127.0.0.1:8090/v1/read \
  -H "Authorization: Bearer $SVAF_MCP_TOKEN" -H "Content-Type: application/json" \
  -d '{"source": "clip.mp4", "question": "What text appears on screen?",
       "preset": "brief", "scout": true,
       "budget": {"segment": {"media_items": 4}}}'
```

Body: `source` (required), `question?`, `output_dir?`, `preset?` (`brief`|`rich`),
`scout?` (bool, default `true`), `budget?`.

Response (200, abridged):

```json
{
  "status": "answered",
  "answer": "The first title reads SCENE ONE.",
  "claims": [{"observation_id": 7, "text": "SCENE ONE shown", "t_start_ms": 0, "t_end_ms": 2000,
              "evidence_ids": ["ev-…"]}],
  "citations": [{"evidence_id": "ev-…", "kind": "frame", "t_start_ms": 1000, "t_end_ms": 1000}],
  "coverage": {"visual": {"total_ms": 9000, "ratio": 0.8, "gaps": []},
               "audio": {"total_ms": 9000, "ratio": 0.0, "gaps": [[0, 9000]]}},
  "gaps": {"visual": [], "audio": [[0, 9000]]},
  "index": "…/clip.svaf", "answer_run_id": 2, "job_id": "…",
  "models": {"scout": "model-a", "answer": "model-b"},
  "usage": {"scout": {}, "answer": {"tokens": 1234, "cost_usd": null}},
  "warnings": []
}
```

`gaps` is `{layer: [[start_ms, end_ms], ...]}`. In the example above the visual
claim is not in an audio gap, so it is not a coverage violation for a visual
question. The scorer in [`EVAL-v4.md`](EVAL-v4.md) checks a claim against the
gaps of the item's layer, or against gaps in every layer when the item has no
layer.

### `POST /v1/scout`

Starts a background scout job and returns immediately (202).

```bash
curl -s -X POST http://127.0.0.1:8090/v1/scout \
  -H "Authorization: Bearer $SVAF_MCP_TOKEN" -H "Content-Type: application/json" \
  -d '{"source": "clip.mp4", "preset": "brief", "layers": ["visual"], "workers": 1}'
```

Body: `source` or `index` (one is required; `index` must be an existing `.svaf`),
`output_dir?`, `preset?`, `budget?`, `workers?` (positive int, default 1),
`layers?` (list or comma-separated string).

Response (202):

```json
{"job_id": "…", "index": "…/clip.svaf", "status": "running"}
```

### `GET /v1/jobs/{job_id}?index=...`

Returns the persistent job status. `index` is required unless the job was
started by this server process (then it is remembered in memory).

```bash
curl -s "http://127.0.0.1:8090/v1/jobs/JOB_ID?index=/abs/path/clip.svaf" \
  -H "Authorization: Bearer $SVAF_MCP_TOKEN"
```

Response: the `svaf_scout.job_status` payload (job, segments, progress,
coverage) plus a `runner` block with `alive`, `error` and `result_status` for
jobs started in this process.

## CLI

All commands print JSON (`svaf --pretty ...` for indentation) and exit 2 on
configuration, protocol or model errors, with a `code` field.

```bash
# Scout (if needed) and answer one question
svaf run clip.mp4 --question "What text appears on screen?" --preset brief \
    --budget '{"segment": {"media_items": 4}}' --workers 1
svaf run clip.mp4 --question "..." --no-scout      # answer from the existing index

# Scout only, into a persistent job
svaf scout clip.mp4 --output-dir out --layers visual,audio --workers 2
svaf scout out/clip.svaf --budget budget.json

# Inspect a job
svaf job JOB_ID --index out/clip.svaf
```

`--budget` takes a JSON object or a file path (same schema as above).
`--workers` is the number of parallel segment workers in this process.

## Evaluation

`python/svaf_eval_v4.py` runs System B over a question set and scores answers.
It uses the same environment variables. See [`EVAL-v4.md`](EVAL-v4.md) for the
protocol and metrics:

```bash
python python/svaf_eval_v4.py --video clip.mp4 --qa questions.json --preset brief
```

## Limitations

- Provider must be OpenAI-compatible chat completions with `image_url` content.
- Audio is used only with `SVAF_MODEL_SCOUT_AUDIO=1` and a model that accepts
  `input_audio`; otherwise audio gaps remain.
- Runner actions are fixed; there are no general agent tools.
- Costs and latency depend on the provider; prices are only as accurate as the
  `SVAF_MODEL_PRICE_*` values you set.
- The committed accuracy fixture is a non-independent seed. No accuracy claim
  is made for System B until an independent question set exists
  ([`EVAL-v4.md`](EVAL-v4.md)).
- Tests are offline. Running System B makes paid model calls by design; nothing
  runs by default.
