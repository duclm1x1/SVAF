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
import base64
import concurrent.futures
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

from mcp.server.mcpserver import MCPServer
from mcp.types import AudioContent, ImageContent, TextContent, ToolAnnotations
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
    version="4.3.0",
    subscriptions=False,
    instructions=(
        "SVAF turns video into a cited v2 evidence index. Call `svaf_ingest` "
        "(default depth='read') to build a fast skeleton index, then "
        "`svaf_read` for a compact context block. When the context lists "
        "`not_run` layers, use `svaf_look` to view actual source frames "
        "(multimodal) and `svaf_perceive_window` to extract OCR and sound for "
        "a 10-30 s span; use `svaf_ingest(depth='deep')` only when a full "
        "precomputed index is needed. Use `svaf_query_video`, `svaf_answer`, "
        "`svaf_zoom_video`, `svaf_verify_video` and `svaf_coverage` for "
        "follow-ups. For SVAF v4, use `svaf_open` then `svaf_map`, "
        "`svaf_frames`/`svaf_audio`, `svaf_record` and `svaf_verify`; "
        "coordinate external helpers with `svaf_scout_start`, "
        "`svaf_scout_claim`, `svaf_scout_finish` and `svaf_scout_status`. "
        "For shot-by-shot code-video forensics, DOSSIER/viewer reports and "
        "prompt reverse-engineering use `svaf_codevideo_analyze`; for the "
        "curated open-source video ecosystem use `svaf_codevideo_search`. "
        "For one video end to end (acquire -> ingest-v2 -> codevideo) call "
        "`svaf_pipeline`."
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
        "Run svaf_ingest first to convert this video."
    )


@contextlib.contextmanager
def _open_store(path_or_url: str):
    """Open a v2 store from .svaf, .svaf.json, or a cached source.

    A v1 projection without a sibling v2 index is imported into a temporary
    database, so every tool accepts either format.
    """
    from svaf_store import SVAFStore

    path = Path(path_or_url)
    cleanup_dir: Path | None = None
    if path.suffix == ".svaf" and path.exists():
        store = SVAFStore.open(path)
    elif path.name.endswith(".svaf.json") and path.exists():
        sibling = path.with_suffix("")
        if sibling.is_file():
            store = SVAFStore.open(sibling)
        else:
            cleanup_dir = Path(tempfile.mkdtemp(prefix="svaf_v1_"))
            from svaf_v1_compat import import_v1

            store = import_v1(path, cleanup_dir / "index.svaf")
    else:
        cached = _url_to_cache_path(path_or_url)
        if cached is None:
            raise FileNotFoundError(
                f"No SVAF index found for '{path_or_url}'. "
                "Run svaf_ingest first."
            )
        sibling = cached.with_suffix("")
        if sibling.is_file():
            store = SVAFStore.open(sibling)
        else:
            cleanup_dir = Path(tempfile.mkdtemp(prefix="svaf_v1_"))
            from svaf_v1_compat import import_v1

            store = import_v1(cached, cleanup_dir / "index.svaf")
    try:
        yield store
    finally:
        store.close()
        if cleanup_dir is not None:
            shutil.rmtree(cleanup_dir, ignore_errors=True)


_JOBS: dict[str, dict] = {}
_JOB_LOCK = threading.Lock()
_JOB_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="svaf-job"
)


def _run_ingest_job(job_id: str, kwargs: dict) -> None:
    from svaf_ingest import ingest_v2

    with _JOB_LOCK:
        _JOBS[job_id]["status"] = "running"
        _JOBS[job_id]["started_at"] = time.time()
    try:
        result = ingest_v2(**kwargs)
        with _JOB_LOCK:
            _JOBS[job_id]["status"] = "completed"
            _JOBS[job_id]["result"] = result
            _JOBS[job_id]["finished_at"] = time.time()
    except Exception as exc:  # noqa: BLE001 - reported through job status
        with _JOB_LOCK:
            _JOBS[job_id]["status"] = "failed"
            _JOBS[job_id]["error"] = str(exc)
            _JOBS[job_id]["finished_at"] = time.time()


@mcp.tool(
    name="svaf_ingest_async",
    annotations=ToolAnnotations(
        title="Start Background SVAF Ingest",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=True,
    ),
)
async def svaf_ingest_async(
    input: Annotated[
        str,
        Field(min_length=3, description="Video URL or local file path."),
    ],
    output_dir: Annotated[Optional[str], Field()] = None,
    profile: Annotated[Literal["fast", "balanced", "max"], Field()] = "balanced",
    sound: Annotated[bool, Field()] = False,
    asr_mode: Annotated[
        Literal["local", "api", "auto"], Field()
    ] = "local",
    depth: Annotated[
        Literal["read", "deep"],
        Field(
            description=(
                "read builds the fast skeleton (default); deep runs eager "
                "OCR/sound/diarization."
            ),
        ),
    ] = "read",
) -> str:
    """Start a long ingest job in the background and return a job id."""
    job_id = uuid.uuid4().hex[:12]
    with _JOB_LOCK:
        _JOBS[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "created_at": time.time(),
            "input": input,
        }
    _JOB_EXECUTOR.submit(
        _run_ingest_job,
        job_id,
        {
            "input_str": input,
            "output_dir": output_dir or str(SVAF_DIR),
            "profile": profile,
            "sound": sound,
            "asr_mode": asr_mode,
            "depth": depth,
        },
    )
    return json.dumps({"job_id": job_id, "status": "queued"})


@mcp.tool(
    name="svaf_job_status",
    annotations=ToolAnnotations(
        title="Check SVAF Ingest Job",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_job_status(
    job_id: Annotated[str, Field(min_length=1)],
) -> str:
    """Return the status/result of a background ingest job."""
    with _JOB_LOCK:
        job = dict(_JOBS.get(job_id) or {})
    if not job:
        raise FileNotFoundError(f"unknown job_id: {job_id}")
    return json.dumps(job, ensure_ascii=False)


@mcp.tool(
    name="svaf_ingest",
    annotations=ToolAnnotations(
        title="Ingest Video to SVAF",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def svaf_ingest(
    input: Annotated[
        str,
        Field(min_length=3, description="Video URL or local file path."),
    ],
    output_dir: Annotated[
        Optional[str],
        Field(description="Output directory. Defaults to the SVAF cache dir."),
    ] = None,
    profile: Annotated[
        Literal["fast", "balanced", "max"],
        Field(description="fast, balanced (audio events), or max (diarization)."),
    ] = "balanced",
    sound: Annotated[
        bool,
        Field(description="Add PANNs AudioSet sound-event tracks (slow)."),
    ] = False,
    asr_mode: Annotated[
        Literal["local", "api", "auto"],
        Field(description="local faster-whisper, API, or auto fallback."),
    ] = "local",
    vision_replay: Annotated[
        Optional[str],
        Field(description="Optional agent vision replay JSON path."),
    ] = None,
    depth: Annotated[
        Literal["read", "deep"],
        Field(
            description=(
                "read builds the fast skeleton (default); deep runs eager "
                "OCR/sound/diarization."
            ),
        ),
    ] = "read",
) -> str:
    """Ingest a video into the canonical v2 index (.svaf + v1 projection).

    This is the one ingest tool every client should call. It returns the v2
    index path, the v1 projection path, counts and coverage. The default
    depth='read' builds a fast skeleton (shots, word ASR, subtitles, audio
    activity); follow with `svaf_read` and, for layers listed as not run,
    `svaf_look` or `svaf_perceive_window`. Use depth='deep' for eager
    OCR/sound/diarization.
    """
    from svaf_ingest import ingest_v2

    result = await asyncio.to_thread(
        ingest_v2,
        input,
        output_dir or str(SVAF_DIR),
        profile=profile,
        sound=sound,
        asr_mode=asr_mode,
        vision_replay=vision_replay,
        depth=depth,
    )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_read",
    annotations=ToolAnnotations(
        title="Read SVAF Video Context",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_read(
    index: Annotated[
        str,
        Field(min_length=1, description=".svaf, .svaf.json, or a cached source."),
    ],
    question: Annotated[
        Optional[str],
        Field(description="Optional question. Omit for a video digest."),
    ] = None,
    at: Annotated[
        Optional[str],
        Field(description="Optional timestamp: 12:35, 00:12:35.250 or ms."),
    ] = None,
    token_budget: Annotated[
        int,
        Field(ge=500, le=64000, description="Approximate token budget."),
    ] = 6000,
) -> str:
    """Return one compact, cited `<video_content>` block for any LLM.

    Use this as the default tool for chat models. It includes metadata,
    coverage, cited facts (when a question is given) or a timeline, and gaps.
    A `not_run:` line names layers that were not computed and the tools
    (`svaf_look`, `svaf_perceive_window`) for deeper looks.
    """
    from svaf_context import build_context

    with _open_store(index) as store:
        result = build_context(
            store, question=question, at=at, token_budget=token_budget
        )
    return result["content"]


@mcp.tool(
    name="svaf_answer",
    annotations=ToolAnnotations(
        title="Answer at Timestamp",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_answer(
    index: Annotated[
        str,
        Field(min_length=1, description=".svaf, .svaf.json, or a cached source."),
    ],
    at: Annotated[str, Field(description="Timestamp: 12:35 or milliseconds.")],
    window_ms: Annotated[int, Field(ge=0, le=600000)] = 5000,
    question: Annotated[
        Optional[str],
        Field(description="Optional question to focus the answer."),
    ] = None,
) -> str:
    """Deterministic, cited answer around one timestamp."""
    from svaf_answer import answer_at

    with _open_store(index) as store:
        result = answer_at(
            store.db_path, at, window_ms=window_ms, question=question
        )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_look",
    annotations=ToolAnnotations(
        title="Open Source Frames at Timestamp",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
    structured_output=False,
)
async def svaf_look(
    index: Annotated[
        str,
        Field(min_length=1, description=".svaf, .svaf.json, or a cached source."),
    ],
    at: Annotated[str, Field(description="Timestamp: 12:35 or milliseconds.")],
    window_ms: Annotated[int, Field(ge=0, le=120000)] = 3000,
    frames: Annotated[int, Field(ge=1, le=12)] = 4,
    max_width: Annotated[int, Field(ge=160, le=1920)] = 1280,
    question: Annotated[
        Optional[str],
        Field(description="Optional question to focus the claims."),
    ] = None,
) -> Any:
    """Open actual source frames at a timestamp as MCP image content.

    Use this to verify or extend `svaf_read`: the text block contains the
    claims around the timestamp, followed by the JPEG frames in chronological
    order. A multimodal model can compare the caption with the pixels.
    """
    import shutil

    from svaf_look import look_frames

    out_dir = Path(tempfile.mkdtemp(prefix="svaf_look_mcp_"))
    try:
        with _open_store(index) as store:
            result = look_frames(
                store, at, window_ms=window_ms, frames=frames,
                max_width=max_width, output_dir=out_dir, question=question,
            )
        payload = {
            "status": "success",
            "at": result["at"],
            "at_ms": result["at_ms"],
            "window_ms": result["window_ms"],
            "frames": [
                {"index": i, "t_ms": frame["t_ms"]}
                for i, frame in enumerate(result["frames"])
            ],
            "claims": result["claims"],
            "coverage": result["coverage"],
            "gaps": result["gaps"],
        }
        content = [TextContent(
            type="text", text=json.dumps(payload, ensure_ascii=False)
        )]
        for frame in result["frames"]:
            path = Path(frame["path"])
            if not path.is_file():
                continue
            content.append(ImageContent(
                type="image",
                data=base64.b64encode(path.read_bytes()).decode("ascii"),
                mime_type="image/jpeg",
            ))
        return content
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)


@mcp.tool(
    name="svaf_build_tracks",
    annotations=ToolAnnotations(
        title="Build Temporal Action Tracks",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_build_tracks(
    index: Annotated[
        str,
        Field(min_length=1, description=".svaf, .svaf.json, or a cached source."),
    ],
) -> str:
    """Build lightweight action tracks from each shot's evidence."""
    from svaf_actions import build_action_tracks

    with _open_store(index) as store:
        result = build_action_tracks(store)
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_tracks",
    annotations=ToolAnnotations(
        title="Query Temporal Action Tracks",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_tracks(
    index: Annotated[
        str,
        Field(min_length=1, description=".svaf, .svaf.json, or a cached source."),
    ],
    action: Annotated[
        Optional[str],
        Field(description="Optional action filter, e.g. run, drive, launch."),
    ] = None,
    min_motion: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0,
    start_ms: Annotated[Optional[int], Field(ge=0)] = None,
    end_ms: Annotated[Optional[int], Field(ge=0)] = None,
) -> str:
    """Return merged action spans with timestamps, motion and evidence."""
    from svaf_actions import query_tracks

    with _open_store(index) as store:
        result = query_tracks(
            store, action=action, min_motion=min_motion,
            start_ms=start_ms, end_ms=end_ms,
        )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_coverage",
    annotations=ToolAnnotations(
        title="SVAF Coverage and Gaps",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_coverage(
    index: Annotated[
        str,
        Field(min_length=1, description=".svaf, .svaf.json, or a cached source."),
    ],
) -> str:
    """Return per-layer coverage plus explicit missing/error gaps."""
    with _open_store(index) as store:
        result = {
            "coverage": store.coverage_summary(),
            "gaps": {
                layer: store.coverage_gaps(layer)["gaps"]
                for layer in ("speech", "text", "visual", "audio", "speaker")
            },
        }
    return json.dumps(result, ensure_ascii=False)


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
    structured_output=False,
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
    inline_images: Annotated[
        bool,
        Field(
            description=(
                "Return the JPEG frames as MCP image content blocks instead "
                "of only local paths. Use this for hosted chat models."
            ),
        ),
    ] = False,
    max_inline_images: Annotated[
        int,
        Field(ge=1, le=24, description="Maximum images to inline."),
    ] = 12,
) -> Any:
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
        payload = {
            "status": "success",
            "manifest_path": str(manifest),
            "duration_ms": duration,
            "shots": len(shots),
            "frames": len(shots) * frames_per_shot,
            "response_schema": {
                "model": "string",
                "frames": [{
                    "t_ms": 0,
                    "description": "string",
                    "tags": ["string"],
                    "onscreen_text": ["string"],
                    "motion_intensity": 0.0,
                }],
            },
        }
        if not inline_images:
            return json.dumps(payload, ensure_ascii=False)
        data = json.loads(manifest.read_text(encoding="utf-8"))
        content = [TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))]
        for frame in data.get("frames", [])[:max_inline_images]:
            frame_path = Path(frame["path"])
            if not frame_path.is_file():
                continue
            content.append(ImageContent(
                type="image",
                data=base64.b64encode(frame_path.read_bytes()).decode("ascii"),
                mime_type="image/jpeg",
            ))
        return content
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
        Optional[str],
        Field(
            description=(
                "Path to the agent-written vision replay JSON: "
                "{frames:[{t_ms, description, tags, onscreen_text, motion_intensity}]}."
            ),
        ),
    ] = None,
    replay: Annotated[
        Optional[dict],
        Field(description="Inline replay object; alternative to replay_path."),
    ] = None,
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

    if replay is not None and replay_path is None:
        fd, temp_name = tempfile.mkstemp(suffix=".vision.json")
        os.close(fd)
        replay_path = temp_name
        Path(temp_name).write_text(
            json.dumps(replay, ensure_ascii=False), encoding="utf-8"
        )
    if not replay_path:
        raise ValueError("provide replay_path or replay")
    try:
        result = await asyncio.to_thread(
            ingest_v2,
            input,
            output_dir or str(SVAF_DIR),
            profile=profile,
            vision_replay=replay_path,
            asr_mode=asr_mode,
            depth="deep",
        )
    finally:
        if replay is not None:
            Path(replay_path).unlink(missing_ok=True)
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_apply_vision",
    annotations=ToolAnnotations(
        title="Apply Agent Vision to an Existing Index",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_apply_vision(
    index: Annotated[
        str,
        Field(min_length=1, description=".svaf, .svaf.json, or a cached source."),
    ],
    replay_path: Annotated[
        Optional[str],
        Field(description="Path to a vision replay JSON."),
    ] = None,
    replay: Annotated[
        Optional[dict],
        Field(description="Inline replay object; alternative to replay_path."),
    ] = None,
) -> str:
    """Apply agent-provided frame descriptions to an existing v2 index."""
    from svaf_agent_vision import apply_vision_replay

    if replay is None and not replay_path:
        raise ValueError("provide replay_path or replay")
    temp_path = None
    if replay is not None:
        fd, temp_path = tempfile.mkstemp(suffix=".vision.json")
        os.close(fd)
        Path(temp_path).write_text(
            json.dumps(replay, ensure_ascii=False), encoding="utf-8"
        )
        replay_path = temp_path
    try:
        with _open_store(index) as store:
            result = apply_vision_replay(store, replay_path)
    finally:
        if temp_path:
            Path(temp_path).unlink(missing_ok=True)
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
        Field(min_length=1, description="SVAF index: .svaf, .svaf.json, or a cached source."),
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

    with _open_store(svaf_path) as store:

        result = query(
            store, question, at=at, window_ms=window_ms, top_k=top_k
        )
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

    with _open_store(svaf_path) as store:

        result = zoom(
            store, at, window_ms=window_ms,
            layers=layers.split(",") if layers else None,
            max_items=max_items,
        )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_perceive_window",
    annotations=ToolAnnotations(
        title="Perceive SVAF Window",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_perceive_window(
    svaf_path: Annotated[str, Field(min_length=1)],
    at: Annotated[str, Field(description="Timestamp: 12:35 or milliseconds.")],
    window_ms: Annotated[int, Field(ge=0, le=30_000)] = 5000,
    layers: Annotated[
        Optional[str],
        Field(description="Comma-separated layers: text,sound."),
    ] = None,
    frames: Annotated[int, Field(ge=1, le=5)] = 2,
) -> str:
    """Fill not-run OCR/sound layers for a window (≤60 s) around a timestamp. Call after svaf_read when not_run lists text or sound; returns observations and coverage. Repeat calls on an already covered window are cached no-ops."""
    from svaf_perceive import perceive_window

    with _open_store(svaf_path) as store:
        result = perceive_window(
            store, at, window_ms=window_ms,
            layers=layers.split(",") if layers else None,
            frames=frames,
        )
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

    with _open_store(svaf_path) as store:
        answer = answer_at(store.db_path, at, window_ms=window_ms)
        checks = [
            {"claim": claim, "verification": verify_claim(store, claim)}
            for claim in answer["claims"]
        ]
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

    with _open_store(svaf_path) as store:

        result = clip(store, start, end, output)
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
        files = sorted(
            set(SVAF_DIR.glob("*.svaf")) | set(SVAF_DIR.glob("*.svaf.json")),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        results = []
        for f in files:
            try:
                if f.suffix == ".svaf":
                    from svaf_store import SVAFStore

                    with SVAFStore.open(f) as store:
                        media = store.media or {}
                        results.append({
                            "svaf_path": str(f),
                            "filename": f.name,
                            "source_input": media.get("path", "?"),
                            "duration": _ms_to_str(
                                int(media.get("duration_ms") or 0)
                            ),
                            "scenes": store.counts().get("intervals", 0),
                            "format": "v2",
                            "coverage": store.coverage_summary(),
                        })
                    continue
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
                    "format": "v1",
                })
            except Exception:
                results.append({"svaf_path": str(f), "error": "failed to parse"})

        if not results:
            return "No cached SVAF files found. Run svaf_ingest_video to convert a video."
        return json.dumps({"count": len(results), "files": results}, indent=2, ensure_ascii=False)

    except Exception as e:
        return f"Error listing cached files: {e}"


# ─── v4 protocol tools ─────────────────────────────────────────────────────────

_MAP_IMAGE_FIELDS = ("evidence_id", "kind", "t_start_ms", "t_end_ms", "samples")
_FRAME_ITEM_FIELDS = (
    "evidence_id", "kind", "t_start_ms", "t_end_ms", "grain", "samples",
)
_AUDIO_ITEM_FIELDS = ("evidence_id", "kind", "t_start_ms", "t_end_ms", "grain")


def _public_fields(item: dict, fields: tuple[str, ...]) -> dict:
    return {key: item.get(key) for key in fields}


def _image_content_blocks(items: list[dict]) -> list[ImageContent]:
    blocks: list[ImageContent] = []
    for item in items:
        raw_path = item.get("path")
        if not raw_path:
            continue
        path = Path(str(raw_path))
        if not path.is_file():
            continue
        blocks.append(ImageContent(
            type="image",
            data=base64.b64encode(path.read_bytes()).decode("ascii"),
            mime_type=str(item.get("mime") or "image/jpeg"),
        ))
    return blocks


def _csv_parts(value: Optional[str]) -> list[str]:
    if value is None:
        return []
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _parse_focus_range(value: Optional[str]) -> Optional[tuple[int, int]]:
    from svaf_protocol import ProtocolError, parse_ts

    if value is None:
        return None
    text = str(value).strip()
    if "-" not in text:
        raise ProtocolError("invalid", f"focus must be 'start-end': {value!r}")
    left, right = text.split("-", 1)
    return (parse_ts(left.strip()), parse_ts(right.strip()))


def _parse_span_list(value: Optional[str]) -> Optional[list[tuple[int, int]]]:
    from svaf_protocol import ProtocolError, parse_ts

    if value is None:
        return None
    spans: list[tuple[int, int]] = []
    for part in _csv_parts(value):
        if "-" not in part:
            raise ProtocolError("invalid", f"invalid span: {part!r}")
        left, right = part.split("-", 1)
        spans.append((parse_ts(left.strip()), parse_ts(right.strip())))
    return spans


@mcp.tool(
    name="svaf_open",
    annotations=ToolAnnotations(
        title="Open SVAF v4 Index",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
async def svaf_open(
    source: Annotated[
        str,
        Field(min_length=1, description="Video path/URL or existing .svaf index."),
    ],
    output_dir: Annotated[
        Optional[str],
        Field(description="Directory for the .svaf index. Defaults to SVAF_DIR."),
    ] = None,
    perceiver: Annotated[
        str,
        Field(description="Name of the perceiving model/agent recorded on the run."),
    ] = "unknown",
    skill_version: Annotated[
        Optional[str],
        Field(description="Optional scout skill version."),
    ] = None,
) -> str:
    """Open or create a v4 .svaf index and mint a protocol run."""
    from svaf_protocol import open_source

    result = open_source(
        source,
        output_dir=output_dir or str(SVAF_DIR),
        perceiver=perceiver,
        skill_version=skill_version,
    )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_map",
    annotations=ToolAnnotations(
        title="Map SVAF v4 Index",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
    structured_output=False,
)
async def svaf_map(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    run_id: Annotated[
        int,
        Field(description="Protocol run id returned by svaf_open."),
    ],
    question: Annotated[
        Optional[str],
        Field(description="Optional question to focus the dossier."),
    ] = None,
    at: Annotated[
        Optional[str],
        Field(description="Optional timestamp: 12:35, 00:12:35.250 or ms."),
    ] = None,
    focus: Annotated[
        Optional[str],
        Field(description="Optional focus range 'start-end' (timestamps or ms)."),
    ] = None,
    token_budget: Annotated[
        int,
        Field(ge=1, description="Approximate token budget for the dossier."),
    ] = 2000,
    preset: Annotated[
        Literal["brief", "rich"],
        Field(description="Dossier preset: brief (default) or rich."),
    ] = "brief",
) -> Any:
    """Return the token-budgeted dossier plus digest images for a run.

    The text block lists dossier, coverage and gaps; the accompanying image
    blocks show the overview/focus contact sheet and waveform.
    """
    from svaf_protocol import map_index

    result = map_index(
        index,
        run_id=run_id,
        question=question,
        at=at,
        focus=_parse_focus_range(focus),
        token_budget=token_budget,
        preset=preset,
    )
    images = result.get("images") or []
    payload = {
        "content": result.get("content"),
        "dossier": result.get("dossier"),
        "coverage": result.get("coverage"),
        "gaps": result.get("gaps"),
        "images": [_public_fields(img, _MAP_IMAGE_FIELDS) for img in images],
        "preset": result.get("preset"),
    }
    return [
        TextContent(type="text", text=json.dumps(payload, ensure_ascii=False)),
        *_image_content_blocks(images),
    ]


@mcp.tool(
    name="svaf_frames",
    annotations=ToolAnnotations(
        title="Serve SVAF v4 Frames",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
    structured_output=False,
)
async def svaf_frames(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    run_id: Annotated[
        int,
        Field(description="Protocol run id returned by svaf_open."),
    ],
    points: Annotated[
        Optional[str],
        Field(description="Comma-separated timestamps, e.g. '00:03,4500'."),
    ] = None,
    spans: Annotated[
        Optional[str],
        Field(description="Comma-separated ranges, e.g. '0-6000,6000-9000'."),
    ] = None,
    mode: Annotated[
        Literal["frames", "sheet"],
        Field(description="'frames' for point frames, 'sheet' for contact sheets."),
    ] = "frames",
    count: Annotated[
        int,
        Field(ge=1, description="Frames per span (default 1)."),
    ] = 1,
    long_edge: Annotated[
        int,
        Field(ge=1, description="Long edge in pixels for frame images."),
    ] = 1280,
) -> Any:
    """Serve point frames or sampled contact sheets as image content."""
    from svaf_protocol import serve_frames

    point_list = _csv_parts(points) if points is not None else None
    span_list = _parse_span_list(spans)
    result = serve_frames(
        index,
        run_id=run_id,
        points=point_list,
        spans=span_list,
        mode=mode,
        count=count,
        long_edge=long_edge,
    )
    items = result.get("items") or []
    payload = {
        "items": [_public_fields(item, _FRAME_ITEM_FIELDS) for item in items],
        "mode": result.get("mode", mode),
    }
    return [
        TextContent(type="text", text=json.dumps(payload, ensure_ascii=False)),
        *_image_content_blocks(items),
    ]


@mcp.tool(
    name="svaf_audio",
    annotations=ToolAnnotations(
        title="Serve SVAF v4 Audio",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
    structured_output=False,
)
async def svaf_audio(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    run_id: Annotated[
        int,
        Field(description="Protocol run id returned by svaf_open."),
    ],
    spans: Annotated[
        Optional[str],
        Field(description="Comma-separated ranges, e.g. '0-5000,5000-9000'."),
    ] = None,
    at: Annotated[
        Optional[str],
        Field(description="Optional center timestamp for a window."),
    ] = None,
    window_ms: Annotated[
        int,
        Field(ge=0, description="Window radius around 'at' in ms."),
    ] = 5000,
    max_seconds: Annotated[
        float,
        Field(gt=0, description="Maximum total audio seconds served."),
    ] = 30.0,
) -> Any:
    """Serve 16 kHz mono WAV clips as audio content plus item metadata."""
    from svaf_protocol import serve_audio

    span_list = _parse_span_list(spans)
    result = serve_audio(
        index,
        run_id=run_id,
        spans=span_list,
        at=at,
        window_ms=window_ms,
        max_seconds=max_seconds,
    )
    items = result.get("items") or []
    payload = {
        "items": [_public_fields(item, _AUDIO_ITEM_FIELDS) for item in items]
    }
    content: list[Any] = [TextContent(
        type="text", text=json.dumps(payload, ensure_ascii=False)
    )]
    for item in items:
        raw_path = item.get("path")
        if not raw_path:
            continue
        path = Path(str(raw_path))
        if not path.is_file():
            continue
        content.append(AudioContent(
            type="audio",
            data=base64.b64encode(path.read_bytes()).decode("ascii"),
            mime_type=str(item.get("mime") or "audio/wav"),
        ))
    return content


@mcp.tool(
    name="svaf_search",
    annotations=ToolAnnotations(
        title="Search SVAF v4 Index",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_search(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    query: Annotated[
        str,
        Field(min_length=1, description="Search query text."),
    ],
    at: Annotated[
        Optional[str],
        Field(description="Optional timestamp bias: 12:35 or milliseconds."),
    ] = None,
    top_k: Annotated[
        int,
        Field(ge=1, le=50, description="Maximum hits to return."),
    ] = 10,
) -> str:
    """Search recorded observations, claims and events in the index."""
    from svaf_protocol import search_index

    result = search_index(index, query, at=at, top_k=top_k)
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_record",
    annotations=ToolAnnotations(
        title="Record Perceiver Observations",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
async def svaf_record(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    run_id: Annotated[
        int,
        Field(description="Protocol run id returned by svaf_open."),
    ],
    observations: Annotated[
        list[dict],
        Field(
            description=(
                "Observations citing same-run served evidence ids; each has "
                "evidence_ids, kind, t_start_ms, t_end_ms and text/payload "
                "(plus modality for content or layer for cover/empty notes)."
            ),
        ),
    ],
) -> str:
    """Validate and record evidence-bound observations for a run."""
    from svaf_protocol import record_observations

    result = record_observations(
        index, run_id=run_id, observations=observations
    )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_verify",
    annotations=ToolAnnotations(
        title="Verify Recorded Observations",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_verify(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    run_id: Annotated[
        Optional[int],
        Field(description="Optional run id filter."),
    ] = None,
) -> str:
    """Verify recorded perceiver observations and their evidence links."""
    from svaf_protocol import verify_recorded

    result = verify_recorded(index, run_id=run_id)
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_scout_start",
    annotations=ToolAnnotations(
        title="Start SVAF v4 Scout Job",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
async def svaf_scout_start(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    mode: Annotated[
        Literal["external", "runner"],
        Field(description="Scout mode: external (helpers) or runner."),
    ] = "external",
    preset: Annotated[
        Literal["brief", "rich"],
        Field(description="Dossier preset for claimed segments."),
    ] = "brief",
    layers: Annotated[
        Optional[str],
        Field(description="Comma-separated layers, e.g. 'visual,audio,text'."),
    ] = None,
    segments: Annotated[
        Optional[str],
        Field(description="'all' or comma-separated 'start-end' spans."),
    ] = None,
    budget: Annotated[
        Optional[dict],
        Field(description="Optional budget override {job: {...}, segment: {...}}."),
    ] = None,
) -> str:
    """Create a persistent v4 scout job and return its planned segments."""
    from svaf_scout import start_job

    layer_list = _csv_parts(layers) if layers is not None else None
    if segments is None or segments.strip() in ("", "all"):
        planned_segments: Any = "all"
    else:
        planned_segments = _parse_span_list(segments) or []
    result = start_job(
        index,
        mode=mode,
        preset=preset,
        layers=layer_list,
        segments=planned_segments,
        budget=budget,
    )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_scout_claim",
    annotations=ToolAnnotations(
        title="Claim SVAF v4 Scout Segment",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
    structured_output=False,
)
async def svaf_scout_claim(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    job_id: Annotated[
        str,
        Field(min_length=1, description="Scout job id."),
    ],
    worker_id: Annotated[
        str,
        Field(min_length=1, description="Worker/helper identifier."),
    ],
    perceiver: Annotated[
        str,
        Field(description="Name of the perceiving model/agent."),
    ] = "unknown",
    lease_ms: Annotated[
        int,
        Field(ge=1, description="Lease duration in milliseconds."),
    ] = 120000,
) -> Any:
    """Claim the next external scout segment and return its focus map."""
    from svaf_scout import claim_segment

    result = claim_segment(
        index,
        job_id,
        worker_id=worker_id,
        perceiver=perceiver,
        lease_ms=lease_ms,
    )
    if result is None:
        return [TextContent(type="text", text="null")]
    segment_map = result.get("segment_map") or {}
    images = segment_map.get("images") or []
    public_map = {
        key: value for key, value in segment_map.items() if key != "images"
    }
    public_map["images"] = [
        _public_fields(img, _MAP_IMAGE_FIELDS) for img in images
    ]
    payload = {**result, "segment_map": public_map}
    return [
        TextContent(type="text", text=json.dumps(payload, ensure_ascii=False)),
        *_image_content_blocks(images),
    ]


@mcp.tool(
    name="svaf_scout_finish",
    annotations=ToolAnnotations(
        title="Finish SVAF v4 Scout Segment",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    ),
)
async def svaf_scout_finish(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    job_id: Annotated[
        str,
        Field(min_length=1, description="Scout job id."),
    ],
    segment_id: Annotated[
        str,
        Field(min_length=1, description="Scout segment id."),
    ],
    status: Annotated[
        Literal["done", "partial", "failed"],
        Field(description="Segment outcome; done is coerced to partial on gaps."),
    ] = "done",
    summary: Annotated[
        Optional[dict],
        Field(description="Optional JSON summary for the segment."),
    ] = None,
) -> str:
    """Finish one scout segment and update the job status."""
    from svaf_scout import finish_segment

    result = finish_segment(
        index, job_id, segment_id, status=status, summary=summary
    )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_scout_status",
    annotations=ToolAnnotations(
        title="SVAF v4 Scout Job Status",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    ),
)
async def svaf_scout_status(
    index: Annotated[
        str,
        Field(min_length=1, description="Path to a .svaf index."),
    ],
    job_id: Annotated[
        str,
        Field(min_length=1, description="Scout job id."),
    ],
) -> str:
    """Return scout job status, segments, progress and coverage."""
    from svaf_scout import job_status

    result = job_status(index, job_id)
    return json.dumps(result, ensure_ascii=False)


# ─── Code-video forensics (vendored video-code-studio skill) ───────────────────

@mcp.tool(
    name="svaf_codevideo_analyze",
    annotations=ToolAnnotations(
        title="SVAF Code-Video Forensics & Dossier",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def svaf_codevideo_analyze(
    source: Annotated[
        str,
        Field(
            min_length=3,
            description="Video path/URL, .svaf index or .svaf.json projection.",
        ),
    ],
    output_dir: Annotated[
        Optional[str],
        Field(description="Output directory. Defaults to <output>/codevideo/<name>."),
    ] = None,
    lang: Annotated[
        Optional[str],
        Field(description="Report language: zh-CN|zh-TW|en|es|ru|ja."),
    ] = "en",
    cut_sensitivity: Annotated[
        float,
        Field(ge=0.05, le=0.95, description="Scene cut threshold (default 0.30)."),
    ] = 0.30,
    min_clip: Annotated[
        float,
        Field(ge=0.1, le=10.0, description="Minimum clip duration in seconds (default 0.35)."),
    ] = 0.35,
) -> str:
    """Run shot-by-shot code-video forensics on a video.

    Writes DOSSIER.md, analysis/*.md, contact_sheet.jpg, waveform.png,
    viewer.html (6-language interactive report), prompt specs and per-clip
    signal metrics (duplicate ratio, flatness, dominant swatches, source
    estimate). Works on a video path/URL or an existing .svaf index; makes no
    model calls. Visual source labels are signal estimates until audited.
    """
    from svaf_codevideo import CodeVideoError, analyze

    try:
        result = await asyncio.to_thread(
            analyze,
            source,
            output_dir,
            lang=lang,
            cut_sensitivity=cut_sensitivity,
            min_clip=min_clip,
        )
    except CodeVideoError as exc:
        return json.dumps(
            {"status": "error", "error": str(exc), "code": exc.code},
            ensure_ascii=False,
        )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_codevideo_search",
    annotations=ToolAnnotations(
        title="SVAF Open-Source Video Ecosystem Search",
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def svaf_codevideo_search(
    query: Annotated[
        Optional[str],
        Field(description="Space-separated search keywords."),
    ] = None,
    track: Annotated[
        Optional[str],
        Field(
            description=(
                "Filter: engines, motion, promo, explainer, editing, shorts, "
                "animation, audio_avatar."
            )
        ),
    ] = None,
    live: Annotated[
        bool,
        Field(description="Also query public GitHub repositories in real time."),
    ] = False,
    min_stars: Annotated[
        int,
        Field(ge=0, description="Minimum GitHub stars for live search."),
    ] = 0,
    limit: Annotated[
        int,
        Field(ge=1, le=50, description="Maximum results (default 20)."),
    ] = 20,
    lang: Annotated[
        Optional[str],
        Field(description="UI language: zh-CN|zh-TW|en|es|ru|ja."),
    ] = "en",
) -> str:
    """Search the curated 8-track open-source video index (or GitHub live)."""
    from svaf_codevideo import CodeVideoError, search_ecosystem

    try:
        result = await asyncio.to_thread(
            search_ecosystem,
            query,
            track=track,
            live=live,
            min_stars=min_stars,
            limit=limit,
            lang=lang,
        )
    except CodeVideoError as exc:
        return json.dumps(
            {"status": "error", "error": str(exc), "code": exc.code},
            ensure_ascii=False,
        )
    return json.dumps(result, ensure_ascii=False)


@mcp.tool(
    name="svaf_pipeline",
    annotations=ToolAnnotations(
        title="SVAF End-to-End Video Pipeline",
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=True,
    ),
)
async def svaf_pipeline(
    source: Annotated[
        str,
        Field(min_length=3, description="Video path or URL."),
    ],
    output_dir: Annotated[
        Optional[str],
        Field(
            description=(
                "Run directory. Defaults to <SVAF_DIR>/pipeline/<slug>; "
                "URL media is kept in <run>/media/."
            )
        ),
    ] = None,
    lang: Annotated[
        Optional[str],
        Field(description="Code-video report language: zh-CN|zh-TW|en|es|ru|ja."),
    ] = "en",
    profile: Annotated[
        Literal["fast", "balanced", "max"],
        Field(description="ingest-v2 profile (default balanced)."),
    ] = "balanced",
    cut_sensitivity: Annotated[
        float,
        Field(ge=0.05, le=0.95, description="Scene cut threshold (default 0.30)."),
    ] = 0.30,
    min_clip: Annotated[
        float,
        Field(ge=0.1, le=10.0, description="Minimum clip duration in seconds (default 0.35)."),
    ] = 0.35,
    timeout: Annotated[
        float,
        Field(gt=0, description="Code-video analyze timeout in seconds (default 1800)."),
    ] = 1800,
) -> str:
    """Run the full one-video pipeline: acquire -> ingest-v2 -> codevideo.

    Downloads URL sources once with yt-dlp (kept under <output_dir>/media/),
    builds a v3 index (depth=read) and a code-video DOSSIER/viewer report, then
    returns one JSON summary (`schema: svaf-pipeline/1`) with per-stage status,
    timings and every artifact path. Also writes <output_dir>/pipeline.json.
    No model calls. Long 1080p videos can take minutes; raise `timeout`.
    """
    import svaf_e2e

    try:
        run_dir = output_dir or str(
            SVAF_DIR / "pipeline" / svaf_e2e.source_slug(source)
        )
        result = await asyncio.to_thread(
            svaf_e2e.run_pipeline,
            source,
            run_dir,
            lang=lang,
            profile=profile,
            cut_sensitivity=cut_sensitivity,
            min_clip=min_clip,
            codevideo_timeout=timeout,
        )
    except svaf_e2e.PipelineError as exc:
        return json.dumps(
            {"status": "error", "error": str(exc), "code": exc.code},
            ensure_ascii=False,
        )
    return json.dumps(result, ensure_ascii=False)


# ─── Entry point ───────────────────────────────────────────────────────────────

class _BearerAuthMiddleware:
    """Static bearer token and/or OAuth 2.1 resource-server JWT validation."""

    def __init__(self, app, token: str = "", oauth: dict | None = None,
                 resource_url: str = ""):
        self.app = app
        self.token = token
        self.oauth = oauth or {}
        self.resource_url = resource_url
        self._jwks = None
        if self.oauth:
            import jwt

            self._jwks = jwt.PyJWKClient(self.oauth["jwks_url"])

    def _verify_oauth(self, credential: str) -> bool:
        try:
            import jwt

            key = self._jwks.get_signing_key_from_jwt(credential).key
            audience = self.oauth.get("audience") or None
            jwt.decode(
                credential, key,
                algorithms=["RS256", "ES256"],
                issuer=self.oauth["issuer"],
                audience=audience,
                options={"verify_aud": bool(audience)},
            )
            return True
        except Exception:
            return False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            from starlette.datastructures import Headers
            from starlette.responses import JSONResponse

            path = scope.get("path", "")
            if self.oauth and path == "/.well-known/oauth-protected-resource":
                response = JSONResponse({
                    "resource": self.resource_url,
                    "authorization_servers": [self.oauth["issuer"]],
                    "bearer_methods_supported": ["header"],
                })
                await response(scope, receive, send)
                return
            headers = Headers(scope=scope)
            authorization = headers.get("authorization", "")
            ok = False
            credential = ""
            if authorization.startswith("Bearer "):
                credential = authorization[7:].strip()
                if self.token and credential == self.token:
                    ok = True
                elif self.oauth and self._verify_oauth(credential):
                    ok = True
            if self.token or self.oauth:
                if not ok:
                    challenge = "Bearer"
                    if self.oauth:
                        base = self.resource_url.rsplit("/mcp", 1)[0]
                        challenge = (
                            f'Bearer resource_metadata="{base}/'
                            '.well-known/oauth-protected-resource"'
                        )
                    response = JSONResponse(
                        {"error": "unauthorized"},
                        status_code=401,
                        headers={"WWW-Authenticate": challenge},
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def _oauth_config() -> dict | None:
    issuer = os.environ.get("SVAF_OAUTH_ISSUER", "").strip()
    jwks_url = os.environ.get("SVAF_OAUTH_JWKS_URL", "").strip()
    if not issuer or not jwks_url:
        return None
    return {
        "issuer": issuer,
        "jwks_url": jwks_url,
        "audience": os.environ.get("SVAF_OAUTH_AUDIENCE", "").strip(),
    }


def _http_port() -> int:
    argv = sys.argv
    if "--port" in argv:
        index = argv.index("--port")
        if index + 1 >= len(argv):
            raise SystemExit("--port requires a value")
        return int(argv[index + 1])
    return int(os.environ.get("SVAF_MCP_PORT", "8090"))


def main() -> None:
    if os.environ.get("SVAF_PREWARM", "1") != "0":
        from svaf_prewarm import start_prewarm

        start_prewarm()
    transport = os.environ.get("SVAF_MCP_TRANSPORT", "stdio").lower()
    if "--http" in sys.argv or transport in ("http", "streamable-http"):
        import uvicorn

        port = _http_port()
        host = os.environ.get("SVAF_MCP_HOST", "127.0.0.1")
        token = os.environ.get("SVAF_MCP_TOKEN", "").strip()
        oauth = _oauth_config()
        if (
            host not in ("127.0.0.1", "localhost", "::1")
            and not token and not oauth
            and os.environ.get("SVAF_MCP_ALLOW_INSECURE") != "1"
        ):
            raise SystemExit(
                "Refusing non-loopback HTTP without SVAF_MCP_TOKEN or OAuth. "
                "Set a token, OAuth JWKS, or SVAF_MCP_ALLOW_INSECURE=1."
            )
        resource_url = os.environ.get(
            "SVAF_OAUTH_RESOURCE", f"http://{host}:{port}/mcp"
        )
        app = mcp.streamable_http_app(host=host)
        from svaf_runner import build_v1_routes

        for route in build_v1_routes():
            app.router.routes.append(route)
        if token or oauth:
            app.add_middleware(
                _BearerAuthMiddleware,
                token=token,
                oauth=oauth,
                resource_url=resource_url,
            )
        auth_modes = []
        if token:
            auth_modes.append("bearer")
        if oauth:
            auth_modes.append("oauth")
        print(
            f"[SVAF MCP] HTTP on http://{host}:{port}/mcp "
            f"({'/'.join(auth_modes) if auth_modes else 'no auth, loopback only'})",
            file=sys.stderr,
        )
        uvicorn.run(app, host=host, port=port, log_level="info")
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
