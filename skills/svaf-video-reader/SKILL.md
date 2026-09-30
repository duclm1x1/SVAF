---
name: svaf-video-reader
description: Read any video as AI text. Convert a YouTube/Facebook/TikTok/Instagram/X/Vimeo/HLS/DASH URL or a local file into a compact .svaf.json (97-99% fewer tokens than raw pixels), then summarize, search, seek, list scenes, or export a prompt block. Use whenever the task involves understanding or querying video content, transcripts, subtitles, or on-screen text.
---

# SVAF — Semantic Video Abstraction Format

SVAF turns a video into a small, structured, machine-readable document — a
`.svaf.json` — that fuses three layers:

1. **Audio** — speech-to-text transcript with timestamps.
2. **Scene** — keyframe/I-frame scan (no full decode).
3. **Text/vision** — on-screen text (local OCR) and optional AI frame descriptions.

A 45-minute episode collapses from ~2.7M raw pixel tokens to ~25k SVAF tokens.
The result is a timeline you can search, seek, and quote without ever decoding
pixels again.

## When to use this skill

Use it when the goal is to **understand or query a video**: "what happens in
this clip", "find the part where X is said", "summarize this reel", "what text
appears on screen", "give me the transcript", or "feed this video to an LLM".

Do not use it for audio-only files, static images, or for editing/transcoding
video (SVAF reads, it does not cut).

## Workflow

1. **Ingest first.** Call `dive.svaf_ingest` with the video URL or local path.
   - Set `skip_vision: true` for a fast, cheap transcript + OCR pass.
   - Leave vision on when the task needs visual understanding of scenes.
   - The tool returns `svaf_path` (the `.svaf.json`), plus duration, language,
     scene count, and token estimate.
2. **Query the result** with `svaf_path`:
   - `dive.svaf_summarize` — scene-by-scene summary under ~2k tokens.
   - `dive.svaf_search` — keyword over `visual` tags, `transcript`, or `text`.
   - `dive.svaf_seek` — the event active at `timestamp_ms`.
   - `dive.svaf_scenes` — compact navigation index.
   - `dive.svaf_to_prompt` — a `<video_content>` block ready to embed.
   - `dive.svaf_list` / `dive.svaf_info` — cache inventory / metadata.

## Rules

- **Never invent video content.** Quote only what the tools returned. If a
  scene has no description, say so.
- **Re-ingest is expensive.** `svaf_ingest` reuses a cached `.svaf.json` unless
  `force: true`. Prefer a cached ingest; add vision only if it is needed.
- **Timestamps are authoritative.** SVAF events are in milliseconds; present
  `HH:MM:SS` when answering.
- **Language is detected, not assumed.** Check `language` in the ingest result.

## Standalone (without Dive)

The same engine runs as a plain CLI and as an MCP server:

```bash
python python/svaf_cli.py ingest "https://www.youtube.com/watch?v=..."
python python/svaf_cli.py summarize output/<file>.svaf.json
python python/svaf_mcp_server.py          # stdio MCP for Claude Desktop / any MCP client
```

Requires `ffmpeg`/`ffprobe` on PATH and `pip install -r requirements.txt`
(`requirements_mcp.txt` for the MCP server).
