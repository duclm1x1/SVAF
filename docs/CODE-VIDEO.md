# Code-video forensics — vendored `video-code-studio` skill

SVAF v4.1.0 bundles the open-source **GPT-code-video-skills** skill (primary
skill name `video-code-studio`) and wraps it so SVAF sources can be run through
its zero-dependency shot-by-shot forensics pipeline without leaving SVAF.

- **Upstream:** <https://github.com/zhenbai123/GPT-code-video-skills> (MIT)
- **Pinned commit:** `7121f95bd0263069c0042e6fc35d5059f602c75e` (main, 2026-12-27)
- **Vendored at:** [`skills/video-code-studio/`](../skills/video-code-studio/VENDOR.md)
  (`SKILL.md`, `README.md`, `LICENSE`, `guides/`, `scripts/`, `data/`, `i18n/`;
  files copied unmodified, `VENDOR.md` added)
- **SVAF bridge:** [`python/svaf_codevideo.py`](../python/svaf_codevideo.py)

The analyzer needs only Python 3 stdlib plus `ffmpeg`/`ffprobe`. It makes **no
model calls** and does not replace SVAF's ingestion or evidence model: it is an
optional forensic/dossier layer that runs beside `svaf protocol` and
`svaf ingest-v2`.

## What it adds

For a video, the skill's analyzer writes:

- `DOSSIER.md` + `analysis/*.md` — token-saving three-level dossier, shot list,
  prompt reverse specs, cadence, overlays/assets/audio maps and per-clip notes;
- `viewer.html` — offline interactive report with a 6-language switcher
  (`zh-CN`, `zh-TW`, `en`, `es`, `ru`, `ja`) and printable `export-pdf`;
- `contact_sheet.jpg`, `waveform.png`, per-clip in/out/triple frames
  (`frames/clip_XXX_tri.jpg`), dominant Hex swatches;
- `analysis_data.json` — per-clip signal metrics: duplicate-frame ratio,
  flatness, dark/bright-UI share, palette count, estimated video source
  (`procedural_code`, `still_plate`, ...), BPM/beat alignment and pauses;
- `audit_queue.json` / `audit_notes.json` — a template for the human/model
  visual audit (`merge-audit` fuses it back into the reports);
- with `inspect-window`: a dense frame grid and a slow-motion MP4 for a
  moment (`window_clips/win_<start>s_<end>s_grid.jpg`, `..._slow.mp4`).

It also carries an offline index of **52 curated open-source video tools** across
8 tracks (`engines`, `motion`, `promo`, `explainer`, `editing`, `shorts`,
`animation`, `audio_avatar`), optionally querying GitHub live.

## CLI

```bash
# Analyze a video, a .svaf index or a .svaf.json projection
svaf codevideo analyze path/to/video.mp4 -o output/codevideo/demo --lang en
svaf codevideo analyze output/demo.svaf --lang en        # reuses the index's media path
svaf codevideo analyze "https://..." --lang en          # URL via online_reader/yt-dlp

# Compact token-saving digest of an analyze run
svaf codevideo digest output/codevideo/demo --lang en

# Dense frames + slow-motion for a fast moment (seconds)
svaf codevideo inspect-window video.mp4 --start 5.2 --end 7.0 --step 0.05 --speed 0.25 -o output/codevideo/demo

# 8-track open-source ecosystem search (offline index, or --live GitHub)
svaf codevideo search "remotion" --track engines --limit 10 --lang en
svaf codevideo search "video editing" --live --min-stars 500 --lang en
```

Options: `analyze` accepts `--cut-sensitivity` (default `0.30`), `--min-clip`
(default `0.35` s), `--lang` (`zh-CN|zh-TW|en|es|ru|ja`, default `en`),
`--timeout` (default 1800 s). `search` accepts `--track`, `--live`,
`--min-stars`, `-n/--limit`, `--lang`. Every command emits one JSON document.

Default output directory: `<SVAF_OUTPUT_DIR or repo/output>/codevideo/<source-stem>`.

## MCP tools

| Tool | Read-only | Arguments |
|---|---|---|
| `svaf_codevideo_analyze` | no | `source` (required; video path/URL, `.svaf` index or `.svaf.json`), `output_dir`, `lang` (default `en`), `cut_sensitivity` (0.30), `min_clip` (0.35) |
| `svaf_codevideo_search` | yes | `query`, `track`, `live` (default false), `min_stars`, `limit` (default 20), `lang` |

For the one-video end-to-end flow, the MCP tool `svaf_pipeline` runs
acquire → ingest-v2 → codevideo and returns one summary JSON; see
[FULL-PIPELINE.md](FULL-PIPELINE.md).

Both return JSON. `svaf_codevideo_analyze` returns `status`, `schema`
(`svaf-codevideo/1`), `source`, `media`, `output_dir`, `duration_s`, `fps`,
`width`, `height`, `has_audio`, `bpm_est`, `clip_count`, compact `clips`
(times, frame numbers, source estimate, confidence, dup ratio, flatness,
swatches, tri-frame path), `files` (dossier, viewer, contact_sheet, waveform,
analysis_data, audit_queue, audit_notes, analysis_dir), and the `digest` text.
Errors come back as `{"status": "error", "error": "...", "code": "..."}`
(`invalid_source`, `invalid_language`, `invalid_track`, `invalid_window`,
`skill_missing`, `timeout`, `invalid_output`).

## Combining with SVAF protocol

- Pass a `.svaf` index as `source`: SVAF resolves the media path from the
  index, so there is no second download for URL sources.
- Use `clips[].start_s` / `end_s` from the result to request evidence via
  `svaf_frames(spans=[[a, b]])` or `svaf_audio(spans=[[a, b]])` on the same
  index.
- The skill's `source_estimate` is a **signal heuristic** (`needs_visual_audit:
  true`); treat it as a lead, not a conclusion. Edit `audit_notes.json` and run
  the upstream `merge-audit` (or read the note in `DOSSIER.md`) for the
  visually audited label.
- The upstream skill pack (`skills/video-code-studio/SKILL.md` and `guides/`)
  documents the full workflow: source matrix (4 lineages / 11 source types /
  7 post-processing marks), fidelity replication standards, bilingual prompt
  blueprints and the pure-code director SOP.

## Limits and notes

- No model calls, no paid APIs: the report is deterministic signal analysis.
- `ffmpeg`/`ffprobe` must be on `PATH` (already required by SVAF).
- The vendored skill lives beside `python/` in the repo, not inside the wheel;
  for out-of-repo installs set `SVAF_CODEVIDEO_DIR` to the folder containing
  `scripts/video_analyzer.py` (or install from a source checkout).
- Language of the report follows `--lang`; default `en`.
- Upstream's own `README.md`/`SKILL.md` (Chinese, with 6 language translations)
  remain unmodified in `skills/video-code-studio/`.

## Verification

```bash
python -m pytest -q test/test_codevideo.py
```

The tests cover: vendored files + pinned commit, media resolution (local file,
`.svaf` index, `.svaf.json`, errors), real analyze on the 9 s fixture (3 clips,
3.0 s each, palette/swatches, viewer with language switcher), digest,
`inspect-window` grid/slow clip, offline ecosystem search, CLI JSON commands,
and the two MCP tools in-memory.

## Updating the vendored skill

1. Replace `skills/video-code-studio/{SKILL.md,README.md,LICENSE,guides,scripts,data,i18n}`
   from the new upstream commit (keep `VENDOR.md`, update commit hash/date).
2. Run `python -m pytest -q test/test_codevideo.py test/test_docs_v4.py`.
3. Bump the SVAF version in `pyproject.toml`, `package.json`,
   `dive-plugin.json`, `python/svaf_mcp_server.py` and `docker-compose.yml`,
   and add a CHANGELOG entry.
