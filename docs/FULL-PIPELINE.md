# Full pipeline: one video, one command

`svaf pipeline <source>` (SVAF 4.2.0) runs the three stages on one video and
returns a single JSON document (`schema: svaf-pipeline/1`) that lists every
artifact path, each stage's status and timing, and the compact code-video
digest. It makes **no model calls**.

```text
source (local video or URL)
  │
  ├─ 1. acquire         local passthrough, or online_reader/yt-dlp download
  │                     (URL media is kept in <output_dir>/media/video.<ext>)
  ├─ 2. ingest-v2       depth=read, profile=balanced, local ASR
  │                     → <name>.svaf (SQLite) + <name>.svaf.json (projection)
  └─ 3. codevideo       vendored video-code-studio analyzer
                        → codevideo/DOSSIER.md, analysis/*, viewer.html,
                          contact_sheet.jpg, waveform.png, frames/*
  ▼
<output_dir>/pipeline.json + stdout JSON (schema svaf-pipeline/1)
```

Implemented in `python/svaf_e2e.py` (`svaf pipeline` CLI subcommand in
`python/svaf_cli.py`).

## Usage

```bash
svaf pipeline path/to/video.mp4
svaf pipeline "https://www.youtube.com/watch?v=..." -o output/pipeline/my-run --lang en
svaf pipeline video.mov --profile fast --cut-sensitivity 0.25 --min-clip 0.4 --timeout 900
```

Options:

| Option | Default | Meaning |
|---|---|---|
| `source` | — | Local video path or http(s) URL |
| `-o, --output-dir` | `<output>/pipeline/<slug>` | Run directory (`slug` = source stem/`url` + sha1[:8]) |
| `--lang` | `en` | Code-video report language: `zh-CN`, `zh-TW`, `en`, `es`, `ru`, `ja` |
| `--profile` | `balanced` | ingest-v2 profile: `fast`, `balanced`, `max` |
| `--cut-sensitivity` | `0.30` | codevideo scene-cut threshold |
| `--min-clip` | `0.35` | codevideo minimum clip duration (seconds) |
| `--timeout` | `1800` | codevideo analyze timeout (seconds) |

Exit codes: `0` success; `2` typed error (`{"status":"error","error":...,"code":...}`)
with codes `invalid_source`, `invalid_language`, `invalid_profile`,
`acquire_failed`, `ingest_failed`, and the code-video codes (`invalid_output`,
`timeout`, ...).

### MCP (`svaf_pipeline`)

`svaf_pipeline(source, output_dir=None, lang="en", profile="balanced", cut_sensitivity=0.30, min_clip=0.35, timeout=1800)`
calls `svaf_e2e.run_pipeline` from any MCP client (for example OpenCode Code
Mode: `tools.svaf.svaf_pipeline({...})`) and returns the same JSON. When
`output_dir` is omitted it uses `<SVAF_DIR>/pipeline/<slug>`. Errors come back as
`{"status":"error","error":"...","code":"..."}` (for example `invalid_source`,
`invalid_language`, `acquire_failed`, `ingest_failed`).

## Output layout

```text
<output_dir>/
├── pipeline.json              # same JSON document printed to stdout
├── media/                     # only for URL sources (video.mp4 / webm / mkv ...)
├── <stem>.svaf                # v3 index (SQLite)
├── <stem>.svaf.json           # v3 projection
└── codevideo/
    ├── DOSSIER.md             # token-saving dossier front matter + index
    ├── viewer.html            # offline 6-language interactive report
    ├── contact_sheet.jpg
    ├── waveform.png           # only when audio is present
    ├── analysis_data.json
    ├── audit_queue.json / audit_notes.json
    ├── analysis/              # prompts, shotlist, cadence, overlays, assets, audio_map, clips/
    └── frames/                # clip_XXX_{tri,in,out}.jpg
```

## Result JSON

```jsonc
{
  "status": "success",
  "schema": "svaf-pipeline/1",
  "source": "path or URL",
  "output_dir": "absolute path",
  "steps": {
    "acquire":  {"status": "success", "kind": "local|social|direct|hls|dash",
                 "media": "...", "downloaded": false, "elapsed_ms": 12},
    "ingest":   {"status": "success", "elapsed_ms": 110, "profile": "balanced",
                 "depth": "read", "shots": 3, "words": 0, "duration_ms": 9000,
                 "coverage": {...}, "warnings": ["ASR skipped: no audio stream"],
                 "index": "...svaf", "projection": "...svaf.json"},
    "codevideo": {"status": "success", "elapsed_ms": 1590, "clip_count": 3,
                  "duration_s": 9.0, "fps": 25.0, "width": 640, "height": 360,
                  "has_audio": false, "bpm_est": null, "lang": "en",
                  "source_estimate_counts": {"procedural_code": 3},
                  "digest": "...compact digest text..."}
  },
  "artifacts": {
    "media": "...", "index": "...", "projection": "...",
    "codevideo_dir": "...", "dossier": "...", "viewer": "...",
    "contact_sheet": "...", "waveform": null, "analysis_data": "...",
    "analysis_dir": "...", "audit_queue": "...", "audit_notes": "...",
    "pipeline_json": ".../pipeline.json"
  }
}
```

Missing optional artifacts (for example `waveform` on a silent video) are
`null`.

## What each stage gives you

1. **acquire** — `online_reader.detect_type` + `get_ffmpeg_input`; URL sources
   are downloaded once with yt-dlp (with `--js-runtimes node` when Node.js is on
   `PATH`, and `--cookies <file>` when a cookie file is configured) and moved
   into `<output_dir>/media/` so later `svaf_look` / `svaf_audio` calls work
   without downloading again. Cookies resolve from `SVAF_COOKIES_<PLATFORM>`,
   `SVAF_COOKIES_FILE`, `cookies/<platform>.txt` (e.g. `cookies/youtube.txt`)
   or `cookies/cookies.txt`; see `cookies/README.md`. YouTube may answer
   "Sign in to confirm you're not a bot" without cookies; add `cookies/youtube.txt`
   (Netscape format, gitignored) and rerun.
2. **ingest-v2** — full v3 index: shots, word ASR (faster-whisper), subtitles,
   audio activity; `depth=read` leaves OCR/sound/diarization/vision as explicit
   `not_run` gaps. Follow-up tools: `svaf_read`, `svaf_answer`, `svaf_look`,
   `svaf_query_video`, `svaf_verify_video`, `svaf_perceive_window`.
3. **codevideo** — vendored `video-code-studio` skill: per-clip signal
   forensics, `DOSSIER.md`, `analysis/prompts.md`, 6-language `viewer.html`,
   contact sheet, waveform, tri-frames, audit queue. `source_estimate` is a
   signal heuristic; all clips stay flagged `needs_visual_audit: true` until
   visually audited (`audit_notes.json` + upstream `merge-audit`).

## Real run on the Suits video (41:01, 1080p)

Stages measured separately on this machine (2026-12-27):

| Stage | Time | Output |
|---|---:|---|
| acquire (YouTube, 579 MB) | 33 s | `video.mp4` |
| ingest-v2 `read` | ~2 min | `youtube_watch.svaf` 57 MB + `.svaf.json`; 675 shots, 5,978 words |
| codevideo analyze | 888.8 s | 555 clips, 2,233 files / 51.4 MB (`DOSSIER.md`, `viewer.html` 1.27 MB, 555 tri-frames) |

For a 9-second fixture the whole pipeline takes a few seconds (see tests).
Long videos spend almost all their time in ffmpeg-driven analysis, not in
Python logic; run with `--timeout 3600` for 40+ minute 1080p films.

## Tests

```bash
python -m pytest -q test/test_e2e_pipeline.py
```

`test/test_e2e_pipeline.py` covers the local fixture end-to-end (`run_pipeline`
+ CLI JSON), the URL acquire branch (mocked `online_reader` download moved into
`media/` and temp cleaned), typed errors, and `pipeline.json` persistence.
