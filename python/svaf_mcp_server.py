"""
SVAF MCP Server — Semantic Video Abstraction Format
Exposes SVAF video reading capabilities as MCP tools for any AI agent.

Transport:
  stdio  (default) — for Claude Desktop, local integrations
  http   — streamable HTTP for remote deployment

Usage:
  python svaf_mcp_server.py                  # stdio mode
  python svaf_mcp_server.py --http           # HTTP mode on port 8090
  python svaf_mcp_server.py --http --port 9000

Env vars:
  ANTHROPIC_API_KEY / SVAF_VISION_API_KEY   Vision + transcription key
  SVAF_VISION_BASE_URL                       OpenAI-compat gateway override
  SVAF_VISION_MODEL                          Vision model override
  SVAF_OUTPUT_DIR                            Where .svaf.json files are cached
  SVAF_MCP_TRANSPORT                         stdio | http
  SVAF_MCP_HOST                              HTTP bind host (default 127.0.0.1)
  SVAF_MCP_PORT                              HTTP port (default 8090)
"""

import contextlib
import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Annotated, Literal, Optional

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

# ─── Config ────────────────────────────────────────────────────────────────────

SVAF_DIR = Path(
    os.environ.get(
        "SVAF_OUTPUT_DIR",
        str(Path(__file__).resolve().parent.parent / "output"),
    )
)
SVAF_DIR.mkdir(parents=True, exist_ok=True)

API_KEY = os.environ.get("SVAF_VISION_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
VISION_MODEL = os.environ.get("SVAF_VISION_MODEL", "claude-haiku-4-5-20251001")

# ─── Server ────────────────────────────────────────────────────────────────────

mcp = MCPServer(
    "svaf_mcp",
    version="1.0.1",
    subscriptions=False,
    instructions=(
        "SVAF MCP turns any video URL or local file into a compact, "
        "AI-queryable semantic document. Use svaf_ingest_video first to convert "
        "a video, then use the other tools to search, seek, or summarize its content."
    ),
)

# ─── Shared helpers ────────────────────────────────────────────────────────────

def _ms_to_str(ms: int) -> str:
    s = ms // 1000
    return f"{s//3600:02d}:{(s%3600)//60:02d}:{s%60:02d}"


def _url_to_cache_path(input_str: str, output_dir: str | Path | None = None) -> Optional[Path]:
    """Find existing .svaf.json in cache for a given input string."""
    if str(Path(__file__).parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).parent))
    from svaf_converter import find_cached_svaf

    return find_cached_svaf(input_str, output_dir or SVAF_DIR)


def _load_svaf(path_or_url: str) -> tuple[dict, Path]:
    """Load SVAF document. path_or_url can be a .svaf.json path or a video URL/path."""
    p = Path(path_or_url)
    if p.suffix == ".json" and p.exists():
        doc = json.loads(p.read_text(encoding="utf-8"))
        return doc, p

    cached = _url_to_cache_path(path_or_url)
    if cached:
        doc = json.loads(cached.read_text(encoding="utf-8"))
        return doc, cached

    raise FileNotFoundError(
        f"No SVAF file found for '{path_or_url}'. "
        "Run svaf_ingest_video first to convert this video."
    )


def _format_event(evt: dict, index: int) -> str:
    t = _ms_to_str(evt.get("t_start", 0))
    t_end = _ms_to_str(evt.get("t_end", 0))
    visual = evt.get("visual") or {}
    audio = evt.get("audio") or {}
    text = evt.get("text") or {}
    lines = [f"[{t} → {t_end}] event #{index}  type={evt.get('type','?')}"]
    if visual.get("description"):
        lines.append(f"  visual: {visual['description']}")
    if visual.get("tags"):
        lines.append(f"  tags: {', '.join(visual['tags'])}")
    if visual.get("motion_intensity") is not None:
        lines.append(f"  motion: {visual['motion_intensity']:.2f}")
    if audio.get("transcript"):
        snippet = audio["transcript"][:200]
        lines.append(f"  audio: \"{snippet}\"")
    if text.get("onscreen"):
        snippet = text["onscreen"][:220]
        lines.append(f"  text: \"{snippet}\"")
    return "\n".join(lines)


# ─── v2 resources ─────────────────────────────────────────────────────────────

_INDEX_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _resolve_index(index_id: str) -> Path:
    if not _INDEX_ID_RE.fullmatch(index_id):
        raise ValueError(f"invalid index_id: {index_id!r}")
    if index_id != index_id.rstrip(" .") or ":" in index_id:
        raise ValueError(f"invalid index_id: {index_id!r}")
    if index_id.split(".")[0].upper() in _RESERVED_NAMES:
        raise ValueError(f"reserved index_id: {index_id!r}")
    base = Path(SVAF_DIR).resolve()
    path = (base / f"{index_id}.svaf").resolve()
    if not path.is_relative_to(base):
        raise ValueError(f"index_id escapes SVAF_DIR: {index_id!r}")
    if not path.exists():
        raise FileNotFoundError(f"no v2 index named {index_id!r}")
    return path


@mcp.resource("svaf://{index_id}/manifest", mime_type="application/json")
def resource_manifest(index_id: str) -> str:
    from svaf_store import SVAFStore

    with SVAFStore.open(_resolve_index(index_id)) as store:
        return json.dumps({
            "schema_version": store.schema_version,
            "svaf_id": store.meta.get("svaf_id"),
            "media": store.media,
            "counts": store.counts(),
            "coverage": store.coverage_summary(),
        }, ensure_ascii=False)


@mcp.resource("svaf://{index_id}/coverage", mime_type="application/json")
def resource_coverage(index_id: str) -> str:
    from svaf_store import SVAFStore

    with SVAFStore.open(_resolve_index(index_id)) as store:
        return json.dumps(store.coverage_summary(), ensure_ascii=False)


@mcp.resource("svaf://{index_id}/timeline/{from_ms}-{to_ms}", mime_type="application/json")
def resource_timeline(index_id: str, from_ms: str, to_ms: str) -> str:
    from svaf_store import SVAFStore

    start, end = int(from_ms), int(to_ms)
    with SVAFStore.open(_resolve_index(index_id)) as store:
        return json.dumps(store.timeline(start, end, limit=100), ensure_ascii=False)


# ─── Input Models ──────────────────────────────────────────────────────────────

# ─── Tools ─────────────────────────────────────────────────────────────────────

@mcp.tool(
    name="svaf_ingest_video",
    annotations=ToolAnnotations(
        title="Ingest Video → SVAF",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def svaf_ingest_video(
    input: Annotated[
        str,
        Field(
            min_length=3,
            description=(
                "Video URL or local file path to ingest. "
                "Supports YouTube, Facebook, TikTok, Instagram, Twitter/X, Vimeo, "
                "HLS (.m3u8), DASH (.mpd), direct HTTP URLs, "
                "and local files: .mp4 .ts .mkv .mov .avi .webm .flv .mxf .m2ts"
            ),
        ),
    ],
    output_dir: Annotated[
        Optional[str],
        Field(description="Directory to save .svaf.json output. Defaults to the SVAF cache dir."),
    ] = None,
    skip_vision: Annotated[
        bool,
        Field(description="Skip AI vision analysis of keyframes (faster, transcript-only)."),
    ] = False,
    force_reingest: Annotated[
        bool,
        Field(description="Re-convert even if a cached .svaf.json already exists for this input."),
    ] = False,
) -> str:
    """Convert any video URL or local file into a SVAF semantic document.

    This is the entry point — run this first before using other SVAF tools.
    Processes the video through 3 parallel layers:
      1. Audio (Whisper transcription)
      2. Scene detection (FFmpeg I-frame scan)
      3. Vision (AI keyframe analysis — Claude Haiku)

    Token economics:
      - Facebook Reel 1min: ~108k raw → ~3k SVAF (97% reduction)
      - Episode 45min:    ~2.7M raw → ~25k SVAF (99%+ reduction)

    Args:
        input (str): Video URL or local file path to ingest.
        output_dir (str, optional): Output directory for .svaf.json.
        skip_vision (bool): Skip vision layer for speed (default: False).
        force_reingest (bool): Re-convert even if cached (default: False).

    Returns:
        str: JSON with svaf_path, token_count, duration, scene_count, and a brief summary.
    """
    try:
        out_dir = output_dir or str(SVAF_DIR)

        # Check cache first
        if not force_reingest:
            cached = _url_to_cache_path(input, out_dir)
            if cached:
                doc = json.loads(cached.read_text(encoding="utf-8"))
                mf = doc.get("manifest", {})
                src = doc.get("source", {})
                dur_ms = src.get("duration_ms", 0)
                token_est = len(json.dumps(doc, ensure_ascii=False)) // 4
                return json.dumps({
                    "status": "cached",
                    "svaf_path": str(cached),
                    "token_count": token_est,
                    "duration": _ms_to_str(dur_ms),
                    "total_events": mf.get("total_events", 0),
                    "scenes": mf.get("scenes", 0),
                    "language": mf.get("language_detected", "unknown"),
                    "has_transcript": mf.get("has_speech", False),
                    "has_visual": mf.get("has_visual_descriptions", False),
                    "message": "Using cached SVAF file. Set force_reingest=true to re-process.",
                }, indent=2, ensure_ascii=False)

        # Run conversion
        api_key = "" if skip_vision else API_KEY

        # Import inside function to avoid startup cost
        sys.path.insert(0, str(Path(__file__).parent))
        from svaf_converter import SVAFConverter

        converter = SVAFConverter(
            input_str=input,
            output_dir=out_dir,
            vision_model=VISION_MODEL,
            api_key=api_key,
        )
        with contextlib.redirect_stdout(sys.stderr):
            out_path = await converter.convert()
        doc = json.loads(out_path.read_text(encoding="utf-8"))
        mf = doc.get("manifest", {})
        src = doc.get("source", {})
        dur_ms = src.get("duration_ms", 0)
        token_est = len(json.dumps(doc, ensure_ascii=False)) // 4

        return json.dumps({
            "status": "success",
            "svaf_path": str(out_path),
            "token_count": token_est,
            "duration": _ms_to_str(dur_ms),
            "total_events": mf.get("total_events", 0),
            "scenes": mf.get("scenes", 0),
            "language": mf.get("language_detected", "unknown"),
            "has_transcript": mf.get("has_speech", False),
            "has_visual": mf.get("has_visual_descriptions", False),
            "message": f"Video ingested. Use svaf_path with other tools to query content.",
        }, indent=2, ensure_ascii=False)

    except Exception as e:
        return json.dumps({"status": "error", "error": str(e)}, indent=2)


@mcp.tool(
    name="svaf_vision_manifest",
    annotations=ToolAnnotations(
        title="SVAF Agent Vision Manifest",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def svaf_vision_manifest(
    input: Annotated[
        str,
        Field(
            min_length=3,
            description="Video URL or local file path to extract agent frames from.",
        ),
    ],
    output_dir: Annotated[
        Optional[str],
        Field(description="Directory for the manifest and JPEG frames. Defaults to the SVAF cache dir."),
    ] = None,
    frames_per_shot: Annotated[
        int,
        Field(
            ge=1,
            le=4,
            description="Frames to request per shot (default: 1).",
        ),
    ] = 1,
) -> str:
    """Write an agent-facing vision manifest: one JPEG per shot plus timestamps.

    The calling AI agent reads the listed frames with its own vision model and
    writes a replay JSON with ``t_ms`` and ``description`` for each frame. Pass
    that file to ``svaf_ingest_agent_vision``. This keeps vision on the model
    the agent already has, with no separate API key.
    """
    from online_reader import get_ffmpeg_input, get_video_info
    from svaf_agent_vision import write_vision_manifest
    from svaf_extract import detect_shots

    out_dir = Path(output_dir or SVAF_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    src_path, is_temp = await asyncio.to_thread(get_ffmpeg_input, input)
    try:
        info = await asyncio.to_thread(get_video_info, src_path)
        duration = int(info.get("duration_ms") or 0)
        if duration <= 0:
            raise ValueError("could not determine video duration")
        shots = await asyncio.to_thread(detect_shots, src_path, duration)
        manifest = await asyncio.to_thread(
            write_vision_manifest,
            src_path,
            [(shot.start_ms, shot.end_ms) for shot in shots],
            out_dir,
            duration_ms=duration,
            frames_per_shot=frames_per_shot,
        )
        return json.dumps({
            "status": "success",
            "manifest_path": str(manifest),
            "duration_ms": duration,
            "shots": len(shots),
            "frames": len(shots) * frames_per_shot,
        }, ensure_ascii=False)
    finally:
        if is_temp:
            parent = os.path.dirname(src_path)
            if os.path.basename(parent).startswith("svaf_"):
                shutil.rmtree(parent, ignore_errors=True)


@mcp.tool(
    name="svaf_ingest_agent_vision",
    annotations=ToolAnnotations(
        title="SVAF Ingest with Agent Vision",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def svaf_ingest_agent_vision(
    input: Annotated[
        str,
        Field(min_length=3, description="Video URL or local file path to ingest."),
    ],
    replay_path: Annotated[
        str,
        Field(
            min_length=1,
            description=(
                "Path to the agent-written vision replay JSON: "
                "{frames:[{t_ms, description, tags, onscreen_text, motion_intensity}]}."
            ),
        ),
    ],
    profile: Annotated[
        Literal["fast", "balanced", "max"],
        Field(description="Ingest profile. max also attempts diarization."),
    ] = "max",
    output_dir: Annotated[
        Optional[str],
        Field(description="Directory for the .svaf index. Defaults to the SVAF cache dir."),
    ] = None,
    asr_mode: Annotated[
        Literal["local", "api", "auto"],
        Field(description="local faster-whisper (default), API, or auto fallback."),
    ] = "local",
) -> str:
    """Ingest a video into a v2 .svaf index using an agent vision replay.

    Call ``svaf_vision_manifest`` first, read the frames with your own vision,
    write the replay JSON, then call this tool. Visual observations, evidence
    and sampled coverage are written exactly like the API vision provider.
    """
    from svaf_ingest import ingest_v2

    result = await asyncio.to_thread(
        ingest_v2,
        input,
        output_dir or str(SVAF_DIR),
        profile=profile,
        vision_replay=replay_path,
        asr_mode=asr_mode,
    )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_query_video",
    annotations=ToolAnnotations(
        title="Query SVAF Video",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_query_video(
    svaf_path: Annotated[
        str,
        Field(min_length=1, description="Path to a v2 .svaf index."),
    ],
    question: Annotated[
        str,
        Field(min_length=1, description="Natural-language question."),
    ],
    at: Annotated[
        Optional[str],
        Field(description="Optional timestamp: 12:35, 00:12:35.250 or ms."),
    ] = None,
    window_ms: Annotated[int, Field(ge=0, le=600000)] = 5000,
    top_k: Annotated[int, Field(ge=1, le=50)] = 10,
) -> str:
    """Hybrid search + cited extractive claims from a v2 store."""
    from svaf_query import query
    from svaf_store import SVAFStore

    store = SVAFStore.open(svaf_path)
    try:
        result = query(
            store, question, at=at, window_ms=window_ms, top_k=top_k
        )
    finally:
        store.close()
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_zoom_video",
    annotations=ToolAnnotations(
        title="Zoom SVAF Timestamp",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_zoom_video(
    svaf_path: Annotated[str, Field(min_length=1)],
    at: Annotated[str, Field(description="Timestamp: 12:35 or milliseconds.")],
    window_ms: Annotated[int, Field(ge=0, le=600000)] = 5000,
    layers: Annotated[
        Optional[str],
        Field(description="Comma-separated modalities, e.g. speech,text,visual."),
    ] = None,
    max_items: Annotated[int, Field(ge=1, le=200)] = 50,
) -> str:
    """Return observations, claims and coverage around one timestamp."""
    from svaf_query import zoom
    from svaf_store import SVAFStore

    store = SVAFStore.open(svaf_path)
    try:
        result = zoom(
            store, at, window_ms=window_ms,
            layers=layers.split(",") if layers else None,
            max_items=max_items,
        )
    finally:
        store.close()
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_verify_video",
    annotations=ToolAnnotations(
        title="Verify SVAF Claims",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_verify_video(
    svaf_path: Annotated[str, Field(min_length=1)],
    at: Annotated[str, Field(description="Timestamp: 12:35 or milliseconds.")],
    window_ms: Annotated[int, Field(ge=0, le=600000)] = 5000,
) -> str:
    """Answer at a timestamp, then verify every claim's evidence."""
    from svaf_answer import answer_at
    from svaf_query import verify_claim
    from svaf_store import SVAFStore

    store = SVAFStore.open(svaf_path)
    try:
        answer = answer_at(store.db_path, at, window_ms=window_ms)
        checks = [
            {"claim": claim, "verification": verify_claim(store, claim)}
            for claim in answer["claims"]
        ]
    finally:
        store.close()
    return json.dumps({
        "status": answer["status"],
        "at_ms": answer["at_ms"],
        "checks": checks,
        "coverage": answer["coverage"],
    }, ensure_ascii=False)


@mcp.tool(
    name="svaf_clip_video",
    annotations=ToolAnnotations(
        title="Clip SVAF Video",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=True,
    ),
)
async def svaf_clip_video(
    svaf_path: Annotated[str, Field(min_length=1)],
    start: Annotated[str, Field(description="Clip start: 12:35 or milliseconds.")],
    end: Annotated[str, Field(description="Clip end: 12:45 or milliseconds.")],
    output: Annotated[str, Field(min_length=1, description="Output media path.")],
) -> str:
    """Cut the source video to a timestamp range with ffmpeg."""
    from svaf_query import clip
    from svaf_store import SVAFStore

    store = SVAFStore.open(svaf_path)
    try:
        result = clip(store, start, end, output)
    finally:
        store.close()
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_summarize_video",
    annotations=ToolAnnotations(
        title="Summarize SVAF Video",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_summarize_video(
    svaf_path: Annotated[
        str,
        Field(
            min_length=2,
            description=(
                "Path to a .svaf.json file, OR a video URL/path that was previously ingested. "
                "If a URL/path is given, the cached SVAF file is used automatically."
            ),
        ),
    ],
) -> str:
    """Get a full structured summary of a SVAF video document.

    Returns all scenes with timestamps, visual descriptions, tags, and transcript
    snippets — formatted as a compact text block under ~2k tokens.

    Args:
        svaf_path (str): Path to .svaf.json or previously-ingested video URL/path

    Returns:
        str: Scene-by-scene summary with timestamps, descriptions, tags, and audio excerpts.
    """
    try:
        doc, path = _load_svaf(svaf_path)
        src = doc.get("source", {})
        mf = doc.get("manifest", {})
        events = doc.get("events", [])
        dur_ms = src.get("duration_ms", 0)

        lines = [
            f"=== SVAF SUMMARY ===",
            f"Source: {src.get('input', '?')}",
            f"Duration: {_ms_to_str(dur_ms)} | Language: {mf.get('language_detected', '?')}",
            f"Events: {mf.get('total_events', 0)} (scenes: {mf.get('scenes', 0)}) "
            f"| Transcript: {'yes' if mf.get('has_speech') else 'no'} "
            f"| Vision: {'yes' if mf.get('has_visual_descriptions') else 'no'}",
            f"Token estimate: ~{len(json.dumps(doc, ensure_ascii=False)) // 4:,}",
            "",
            "=== SCENES ===",
        ]

        scene_count = 0
        for i, evt in enumerate(events):
            if evt.get("type") != "scene":
                continue
            scene_count += 1
            lines.append(_format_event(evt, i))

        if scene_count == 0:
            lines.append("(no scene-type events found)")

        return "\n".join(lines)

    except FileNotFoundError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error reading SVAF file: {e}"


@mcp.tool(
    name="svaf_search_video",
    annotations=ToolAnnotations(
        title="Search SVAF Video",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_search_video(
    svaf_path: Annotated[
        str,
        Field(
            min_length=2,
            description="Path to .svaf.json, or previously-ingested video URL/path.",
        ),
    ],
    query: Annotated[
        str,
        Field(
            min_length=1,
            max_length=200,
            description="Search keyword. Matched against visual tags, audio transcript, and on-screen text.",
        ),
    ],
    search_type: Annotated[
        Literal["all", "visual", "transcript", "text"],
        Field(
            description=(
                "Where to search: 'all' (visual + transcript + text, default), "
                "'visual' (tags/description), 'transcript' (speech), 'text' (on-screen)."
            )
        ),
    ] = "all",
    max_results: Annotated[
        int,
        Field(ge=1, le=50, description="Maximum number of matching events to return."),
    ] = 10,
) -> str:
    """Search for events in a SVAF video by keyword — visual tags or transcript.

    Searches both visual tags (e.g. 'combat', 'food', 'outdoor') and audio
    transcript text (e.g. 'calo', 'giá tiền', 'hero') depending on search_type.

    Args:
        svaf_path (str): Path to .svaf.json or previously-ingested video URL/path.
        query (str): Keyword to search for.
        search_type (str): 'all' | 'visual' | 'transcript' | 'text' (default: 'all').
        max_results (int): Max events to return (default: 10, max: 50).

    Returns:
        str: Matching events with timestamps, descriptions, and matching context.
    """
    try:
        doc, path = _load_svaf(svaf_path)
        events = doc.get("events", [])
        query = query.lower()
        matches = []

        for i, evt in enumerate(events):
            hit_visual = False
            hit_transcript = False
            hit_text = False
            visual = evt.get("visual") or {}
            audio = evt.get("audio") or {}
            text = evt.get("text") or {}

            if search_type in ("all", "visual"):
                tags = [t.lower() for t in visual.get("tags", [])]
                desc = visual.get("description", "").lower()
                if query in desc or any(query in t for t in tags):
                    hit_visual = True

            if search_type in ("all", "transcript"):
                transcript = audio.get("transcript", "").lower()
                if query in transcript:
                    hit_transcript = True

            if search_type in ("all", "text"):
                onscreen = text.get("onscreen", "").lower()
                visual_text = " ".join(visual.get("onscreen_text", [])).lower()
                if query in onscreen or query in visual_text:
                    hit_text = True

            if hit_visual or hit_transcript or hit_text:
                matches.append((i, evt, hit_visual, hit_transcript, hit_text))
                if len(matches) >= max_results:
                    break

        if not matches:
            return (
                f"No events found matching '{query}' "
                f"(search_type={search_type}) in {Path(path).name}.\n"
                f"Try a different keyword or search_type='all'."
            )

        src = doc.get("source", {})
        lines = [
            f"Found {len(matches)} event(s) matching '{query}' "
            f"in {Path(path).name} [{_ms_to_str(doc['source'].get('duration_ms', 0))}]",
            "",
        ]

        for i, evt, hit_v, hit_t, hit_x in matches:
            lines.append(_format_event(evt, i))
            match_src = []
            if hit_v:
                match_src.append("visual")
            if hit_t:
                match_src.append("transcript")
            if hit_x:
                match_src.append("text")
            lines.append(f"  match: [{', '.join(match_src)}]")
            lines.append("")

        return "\n".join(lines)

    except FileNotFoundError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error searching SVAF: {e}"


@mcp.tool(
    name="svaf_seek_video",
    annotations=ToolAnnotations(
        title="Seek SVAF Video Timestamp",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_seek_video(
    svaf_path: Annotated[
        str,
        Field(
            min_length=2,
            description="Path to .svaf.json, or previously-ingested video URL/path.",
        ),
    ],
    timestamp_ms: Annotated[
        int,
        Field(
            ge=0,
            description=(
                "Timestamp in milliseconds from video start. "
                "Example: 60000 = 1 minute, 300000 = 5 minutes."
            ),
        ),
    ],
) -> str:
    """Get the SVAF event active at a specific timestamp in the video.

    Returns the scene description, tags, and transcript at that moment.
    Also includes neighboring events for context.

    Args:
        svaf_path (str): Path to .svaf.json or previously-ingested video URL/path.
        timestamp_ms (int): Timestamp in milliseconds (e.g. 60000 = 1 minute).

    Returns:
        str: Event at the given timestamp plus 1 event before and after for context.
    """
    try:
        import bisect
        doc, path = _load_svaf(svaf_path)
        events = doc.get("events", [])
        dur_ms = doc.get("source", {}).get("duration_ms", 0)

        if not events:
            return "Error: SVAF file has no events."

        t = timestamp_ms
        if dur_ms > 0 and t > dur_ms:
            return (
                f"Error: timestamp {_ms_to_str(t)} exceeds video duration {_ms_to_str(dur_ms)}."
            )

        index_times = [e.get("t_start", 0) for e in events]
        i = bisect.bisect_right(index_times, t) - 1
        i = max(0, min(i, len(events) - 1))

        # Return target + neighbours
        start = max(0, i - 1)
        end = min(len(events), i + 2)
        context_events = events[start:end]

        lines = [
            f"=== SEEK: {_ms_to_str(t)} in {Path(path).name} ===",
            f"Active event: #{i}",
            "",
        ]
        for j, evt in enumerate(context_events, start=start):
            marker = " ← YOU ARE HERE" if j == i else ""
            lines.append(_format_event(evt, j) + marker)
            lines.append("")

        return "\n".join(lines)

    except FileNotFoundError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error seeking SVAF: {e}"


@mcp.tool(
    name="svaf_list_scenes",
    annotations=ToolAnnotations(
        title="List All SVAF Scenes",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_list_scenes(
    svaf_path: Annotated[
        str,
        Field(
            min_length=2,
            description="Path to .svaf.json, or previously-ingested video URL/path.",
        ),
    ],
) -> str:
    """List all scenes in a SVAF video with timestamps and one-line descriptions.

    Returns a compact scene index — useful for navigation, chapter generation,
    or deciding which part of a video to seek into.

    Args:
        svaf_path (str): Path to .svaf.json or previously-ingested video URL/path.

    Returns:
        str: Numbered list of scenes with timestamps, tags, and short descriptions.
    """
    try:
        doc, path = _load_svaf(svaf_path)
        events = doc.get("events", [])
        dur_ms = doc.get("source", {}).get("duration_ms", 0)

        scenes = [(i, e) for i, e in enumerate(events) if e.get("type") == "scene"]

        lines = [
            f"=== SCENE INDEX: {Path(path).name} [{_ms_to_str(dur_ms)}] ===",
            f"Total scenes: {len(scenes)}",
            "",
        ]

        for n, (i, evt) in enumerate(scenes, start=1):
            t = _ms_to_str(evt.get("t_start", 0))
            t_end = _ms_to_str(evt.get("t_end", 0))
            visual = evt.get("visual") or {}
            audio = evt.get("audio") or {}
            desc = visual.get("description", "")
            tags = visual.get("tags", [])
            has_audio = bool(audio.get("transcript", ""))

            tag_str = f" [{', '.join(tags[:3])}]" if tags else ""
            audio_marker = " 🔊" if has_audio else ""
            desc_str = f" — {desc[:80]}" if desc else ""
            lines.append(f"{n:3d}. [{t}→{t_end}]{tag_str}{audio_marker}{desc_str}")

        if not scenes:
            lines.append("(no scene-type events found in this SVAF file)")

        return "\n".join(lines)

    except FileNotFoundError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error listing scenes: {e}"


@mcp.tool(
    name="svaf_to_prompt",
    annotations=ToolAnnotations(
        title="Export SVAF as AI Prompt Block",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_to_prompt(
    svaf_path: Annotated[
        str,
        Field(
            min_length=2,
            description="Path to .svaf.json, or previously-ingested video URL/path.",
        ),
    ],
) -> str:
    """Export a SVAF video as a structured <video_content> block for AI prompts.

    The output is a compact, AI-ready XML-style text block that can be pasted
    directly into any LLM prompt. Designed for maximum information density
    at minimum token cost.

    Args:
        svaf_path (str): Path to .svaf.json or previously-ingested video URL/path.

    Returns:
        str: <video_content>...</video_content> block ready to embed in prompts.
    """
    try:
        doc, path = _load_svaf(svaf_path)
        src = doc.get("source", {})
        mf = doc.get("manifest", {})
        events = doc.get("events", [])
        dur_ms = src.get("duration_ms", 0)

        lines = [
            "<video_content>",
            f"  source: {src.get('input', '?')}",
            f"  duration: {_ms_to_str(dur_ms)}",
            f"  language: {mf.get('language_detected', '?')}",
            f"  total_events: {mf.get('total_events', 0)}",
            "  events:",
        ]

        for evt in events:
            t = _ms_to_str(evt.get("t_start", 0))
            visual = evt.get("visual") or {}
            audio = evt.get("audio") or {}
            text = evt.get("text") or {}
            desc = visual.get("description", "")
            tags = visual.get("tags", [])
            transcript = audio.get("transcript", "")
            onscreen = text.get("onscreen", "")

            entry = f"    [{t}] type={evt.get('type', '?')}"
            if desc:
                entry += f" | {desc[:100]}"
            if tags:
                entry += f" | tags: {', '.join(tags)}"
            if transcript:
                entry += f' | audio: "{transcript[:120]}"'
            if onscreen:
                entry += f' | text: "{onscreen[:140]}"'
            lines.append(entry)

        lines.append("</video_content>")
        token_est = len("\n".join(lines)) // 4
        lines.append(f"\n<!-- token estimate: ~{token_est:,} -->")

        return "\n".join(lines)

    except FileNotFoundError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error exporting to prompt: {e}"


@mcp.tool(
    name="svaf_list_cached",
    annotations=ToolAnnotations(
        title="List Cached SVAF Files",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_list_cached() -> str:
    """List all cached .svaf.json files available for querying.

    Returns:
        str: JSON list of cached SVAF files with metadata.
    """
    try:
        files = sorted(SVAF_DIR.glob("*.svaf.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        results = []
        for f in files:
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
                src = doc.get("source", {})
                mf = doc.get("manifest", {})
                dur_ms = src.get("duration_ms", 0)
                token_est = len(json.dumps(doc, ensure_ascii=False)) // 4
                results.append({
                    "svaf_path": str(f),
                    "filename": f.name,
                    "source_input": src.get("input", "?"),
                    "duration": _ms_to_str(dur_ms),
                    "scenes": mf.get("scenes", 0),
                    "token_count": token_est,
                    "has_transcript": mf.get("has_speech", False),
                    "has_visual": mf.get("has_visual_descriptions", False),
                    "language": mf.get("language_detected", "unknown"),
                })
            except Exception:
                results.append({"svaf_path": str(f), "error": "failed to parse"})

        if not results:
            return "No cached SVAF files found. Run svaf_ingest_video to convert a video."
        return json.dumps({"count": len(results), "files": results}, indent=2, ensure_ascii=False)

    except Exception as e:
        return f"Error listing cached files: {e}"


# ─── Entry point ───────────────────────────────────────────────────────────────

def _http_port() -> int:
    argv = sys.argv
    if "--port" in argv:
        index = argv.index("--port")
        if index + 1 >= len(argv):
            raise SystemExit("--port requires a value")
        return int(argv[index + 1])
    return int(os.environ.get("SVAF_MCP_PORT", "8090"))


if __name__ == "__main__":
    transport = os.environ.get("SVAF_MCP_TRANSPORT", "stdio").lower()
    if "--http" in sys.argv or transport in ("http", "streamable-http"):
        port = _http_port()
        host = os.environ.get("SVAF_MCP_HOST", "127.0.0.1")
        print(f"[SVAF MCP] Starting HTTP server on {host}:{port}", file=sys.stderr)
        mcp.run(transport="streamable-http", host=host, port=port)
    else:
        mcp.run(transport="stdio")
