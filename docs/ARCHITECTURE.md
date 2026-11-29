# SVAF Architecture

SVAF (Semantic Video Abstraction Format) converts a video into a compact,
queryable JSON document. The design goal is **maximum information per token**:
an agent should be able to "watch" an hour of video for the cost of a few
thousand tokens.

```
Input (URL or file)
      │
      ▼
online_reader.detect_type ──► local | social | hls | dash | direct
      │                         (social → yt-dlp download)
      ▼
ffprobe metadata (duration, codec, size)
      │
      ├──────────────┬──────────────┐   (parallel, asyncio.gather)
      ▼              ▼
 Layer 1          Layer 2
 Audio            Scene
 ffmpeg→WAV       ffprobe I-frame scan
 Whisper/API STT  (no full decode)
      │              │
      └──────┬───────┘
             ▼
      Layer 3 (per keyframe)
      ├─ Vision: AI frame description (optional, 1 call/scene)
      └─ Text:   local OCR of on-screen text/captions
             │
             ▼
      fuse_layers → SVAFEvent[]
             │
             ▼
      build_temporal_index → .svaf.json
```

## Layers

| Layer | Module | Cost | Fallback |
|---|---|---|---|
| Audio | `svaf_pipeline.run_audio_layer` | API transcription, else local | faster-whisper, then `whisper` CLI |
| Scene | `svaf_pipeline.run_scene_layer` | ffprobe I-frame scan — no decode | ffmpeg `select(scene)` filter |
| Vision | `svaf_pipeline.run_vision_layer` | 1 model call per keyframe | skipped without a key |
| Text | `svaf_pipeline.run_text_layer` | local OCR, no API | RapidOCR 3 (onnxruntime) → pytesseract → off |

Vision routing (`_call_vision_api`) prefers an OpenAI-compatible gateway
(`SVAF_VISION_BASE_URL` → `/chat/completions`), then Anthropic-native
(`/messages`), then `api.anthropic.com`.

## The document

```jsonc
{
  "svaf_version": "1.1",
  "source":   { "type", "input", "duration_ms", "width", "height", "codec" },
  "manifest": { "total_events", "scenes", "has_speech", "language_detected", "text_engine" },
  "index":    [ { "t", "type", "offset" } ],
  "events":   [
    {
      "t_start": 0, "t_end": 5000, "type": "scene",
      "visual": { "description", "tags", "motion_intensity", "onscreen_text" },
      "audio":  { "transcript" },
      "text":   { "onscreen", "observations": [ { "t_ms", "text", "confidence", "engine", "bbox" } ] }
    }
  ]
}
```

## Modules

| File | Responsibility |
|---|---|
| `python/svaf_converter.py` | CLI + Python API; orchestrates the layers, writes `.svaf.json` |
| `python/svaf_pipeline.py` | The four async layers |
| `python/svaf_reader.py` | Query interface: `seek`, `search`, `summarize`, `to_prompt` |
| `python/online_reader.py` | URL detection + yt-dlp resolution + ffprobe metadata |
| `python/svaf_cli.py` | Unified CLI emitting JSON (used by the Dive tools) |
| `python/svaf_mcp_server.py` | MCP server exposing 7 tools (MCP SDK 2.x) |

## Token economics

| Source | Raw pixels (est.) | SVAF | Reduction |
|---|---|---|---|
| Facebook Reel, 1 min | ~108k | ~3k | 97% |
| YouTube video, 10 min | ~600k | ~8k | 99% |
| Episode, 45 min `.ts` | ~2.7M | ~25k | 99%+ |
