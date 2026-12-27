#!/usr/bin/env python3
"""
SVAF CLI — one entry point for every SVAF operation.

This is the surface both humans and the Dive-Agent T4 tool call. Every
sub-command prints a single JSON object on stdout (use ``--pretty`` for
indented output) so it can be piped straight into an agent. ``to-prompt``
defaults to the plain ``<video_content>`` block; pass ``--json`` for JSON.

Usage:
  python svaf_cli.py ingest <url-or-path> [--output-dir DIR] [--skip-vision] [--force]
  python svaf_cli.py ingest-v2 <source> [--profile fast|balanced|max] [--vision-replay FILE]
  python svaf_cli.py vision-manifest <source> [--output-dir DIR] [--frames-per-shot N]
  python svaf_cli.py motion-manifest <source> [--output-dir DIR] [--per-shot N]
  python svaf_cli.py vision-apply <index.svaf> <replay.json>
  python svaf_cli.py ocr-densify <index.svaf> <video> [--frames 8]
  python svaf_cli.py answer <index> <12:35> [--window-ms 5000] [--question TEXT]
  python svaf_cli.py graph-build <index.svaf>
  python svaf_cli.py graph-query <index.svaf> <12:35>
  python svaf_cli.py graph-enrich-manifest <index.svaf>
  python svaf_cli.py query <index.svaf> "what ships?" [--at 12:35]
  python svaf_cli.py zoom <index.svaf> 12:35 [--layers speech,text]
  python svaf_cli.py perceive <index.svaf> 12:35 [--window-ms 5000] [--layers text,sound] [--frames 2]
  python svaf_cli.py verify <index.svaf> 12:35
  python svaf_cli.py chapters <index.svaf>
  python svaf_cli.py clip <index.svaf> 12:35 12:45 --output clip.mp4
  python svaf_cli.py summarize <svaf.json|source>
  python svaf_cli.py search <svaf.json|source> <query> [--type all|visual|transcript|text] [--max 10]
  python svaf_cli.py seek <svaf.json|source> <timestamp_ms>
  python svaf_cli.py scenes <svaf.json|source>
  python svaf_cli.py to-prompt <svaf.json|source>
  python svaf_cli.py list
  python svaf_cli.py info <svaf.json|source>

Env:
  SVAF_OUTPUT_DIR     Where .svaf.json files are written/read (default: <repo>/output)
  SVAF_VISION_API_KEY / ANTHROPIC_API_KEY   Vision + transcription key
  SVAF_VISION_BASE_URL   OpenAI-compatible gateway override
  SVAF_VISION_MODEL      Vision model override
"""

import argparse
import asyncio
import contextlib
import io
import json
import os
import sys
from pathlib import Path

# Force UTF-8 output on Windows so non-ASCII transcripts/filenames don't crash.
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# Make sibling modules (svaf_converter, svaf_reader, ...) importable.
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

SVAF_DIR = Path(
    os.environ.get("SVAF_OUTPUT_DIR", str(_HERE.parent / "output"))
)
SVAF_DIR.mkdir(parents=True, exist_ok=True)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _ms_to_str(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def _cache_path(input_str: str, output_dir: str | Path | None = None) -> Path | None:
    """Find an existing .svaf.json for an input string, if any."""
    from svaf_converter import find_cached_svaf

    return find_cached_svaf(input_str, output_dir or SVAF_DIR)


def _load(path_or_source: str) -> tuple[dict, Path]:
    """Load a SVAF document from an explicit .json path or a cached source."""
    p = Path(path_or_source)
    if p.suffix == ".json" and p.exists():
        return json.loads(p.read_text(encoding="utf-8")), p
    cached = _cache_path(path_or_source)
    if cached:
        return json.loads(cached.read_text(encoding="utf-8")), cached
    raise FileNotFoundError(
        f"No SVAF file found for '{path_or_source}'. Run `ingest` first."
    )


def _emit(obj, pretty: bool) -> None:
    print(json.dumps(obj, indent=2 if pretty else None, ensure_ascii=False))


# ─── Sub-commands ─────────────────────────────────────────────────────────────

def cmd_ingest(args) -> int:
    from svaf_converter import SVAFConverter

    api_key = "" if args.skip_vision else (
        os.environ.get("SVAF_VISION_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
    )
    out_dir = args.output_dir or str(SVAF_DIR)

    if not args.force:
        cached = _cache_path(args.input, out_dir)
        if cached:
            doc = json.loads(cached.read_text(encoding="utf-8"))
            mf, src = doc.get("manifest", {}), doc.get("source", {})
            _emit({
                "status": "cached",
                "svaf_path": str(cached),
                "token_count": len(json.dumps(doc, ensure_ascii=False)) // 4,
                "duration": _ms_to_str(src.get("duration_ms", 0)),
                "total_events": mf.get("total_events", 0),
                "scenes": mf.get("scenes", 0),
                "language": mf.get("language_detected", "unknown"),
                "has_transcript": mf.get("has_speech", False),
                "has_visual": mf.get("has_visual_descriptions", False),
            }, args.pretty)
            return 0

    converter = SVAFConverter(
        input_str=args.input,
        output_dir=out_dir,
        api_key=api_key,
    )
    # The converter logs progress to stdout; keep stdout pure JSON for agents.
    with contextlib.redirect_stdout(sys.stderr):
        out_path = asyncio.run(converter.convert())
    doc = json.loads(out_path.read_text(encoding="utf-8"))
    mf, src = doc.get("manifest", {}), doc.get("source", {})
    _emit({
        "status": "success",
        "svaf_path": str(out_path),
        "token_count": len(json.dumps(doc, ensure_ascii=False)) // 4,
        "duration": _ms_to_str(src.get("duration_ms", 0)),
        "total_events": mf.get("total_events", 0),
        "scenes": mf.get("scenes", 0),
        "language": mf.get("language_detected", "unknown"),
        "has_transcript": mf.get("has_speech", False),
        "has_visual": mf.get("has_visual_descriptions", False),
    }, args.pretty)
    return 0


def _format_event(evt: dict, index: int) -> str:
    t, t_end = _ms_to_str(evt.get("t_start", 0)), _ms_to_str(evt.get("t_end", 0))
    visual, audio, text = evt.get("visual") or {}, evt.get("audio") or {}, evt.get("text") or {}
    lines = [f"[{t} → {t_end}] event #{index}  type={evt.get('type', '?')}"]
    if visual.get("description"):
        lines.append(f"  visual: {visual['description']}")
    if visual.get("tags"):
        lines.append(f"  tags: {', '.join(visual['tags'])}")
    if audio.get("transcript"):
        lines.append(f'  audio: "{audio["transcript"][:200]}"')
    if text.get("onscreen"):
        lines.append(f'  text: "{text["onscreen"][:220]}"')
    return "\n".join(lines)


def cmd_summarize(args) -> int:
    doc, path = _load(args.svaf_path)
    src, mf, events = doc.get("source", {}), doc.get("manifest", {}), doc.get("events", [])
    scenes = [(i, e) for i, e in enumerate(events) if e.get("type") == "scene"]
    _emit({
        "svaf_path": str(path),
        "source": src.get("input", "?"),
        "duration": _ms_to_str(src.get("duration_ms", 0)),
        "language": mf.get("language_detected", "?"),
        "total_events": mf.get("total_events", 0),
        "token_count": len(json.dumps(doc, ensure_ascii=False)) // 4,
        "scenes": [{"index": i, "t_start": e.get("t_start"), "text": _format_event(e, i)} for i, e in scenes],
    }, args.pretty)
    return 0


def cmd_search(args) -> int:
    doc, path = _load(args.svaf_path)
    events, query = doc.get("events", []), args.query.lower()
    matches = []
    for i, evt in enumerate(events):
        visual, audio, text = evt.get("visual") or {}, evt.get("audio") or {}, evt.get("text") or {}
        hits = []
        if args.type in ("all", "visual"):
            tags = [t.lower() for t in visual.get("tags", [])]
            if query in visual.get("description", "").lower() or any(query in t for t in tags):
                hits.append("visual")
        if args.type in ("all", "transcript"):
            if query in audio.get("transcript", "").lower():
                hits.append("transcript")
        if args.type in ("all", "text"):
            onscreen = text.get("onscreen", "").lower()
            visual_text = " ".join(visual.get("onscreen_text", [])).lower()
            if query in onscreen or query in visual_text:
                hits.append("text")
        if hits:
            matches.append({"index": i, "match": hits, "event": evt})
            if len(matches) >= args.max:
                break
    _emit({
        "svaf_path": str(path),
        "query": args.query,
        "search_type": args.type,
        "count": len(matches),
        "matches": matches,
    }, args.pretty)
    return 0


def cmd_seek(args) -> int:
    import bisect

    doc, path = _load(args.svaf_path)
    events = doc.get("events", [])
    if not events:
        _emit({"error": "SVAF file has no events."}, args.pretty)
        return 2
    index_times = [e.get("t_start", 0) for e in events]
    i = max(0, min(bisect.bisect_right(index_times, args.timestamp_ms) - 1, len(events) - 1))
    start, end = max(0, i - 1), min(len(events), i + 2)
    _emit({
        "svaf_path": str(path),
        "timestamp": _ms_to_str(args.timestamp_ms),
        "active_index": i,
        "events": [{"index": j, "event": events[j], "active": j == i} for j in range(start, end)],
    }, args.pretty)
    return 0


def cmd_scenes(args) -> int:
    doc, path = _load(args.svaf_path)
    events = doc.get("events", [])
    scenes = [
        {"n": n, "index": i, "t_start": e.get("t_start"), "t_end": e.get("t_end"),
         "description": (e.get("visual") or {}).get("description", ""),
         "tags": (e.get("visual") or {}).get("tags", []),
         "has_audio": bool((e.get("audio") or {}).get("transcript", ""))}
        for n, (i, e) in enumerate([(i, e) for i, e in enumerate(events) if e.get("type") == "scene"], start=1)
    ]
    _emit({"svaf_path": str(path), "count": len(scenes), "scenes": scenes}, args.pretty)
    return 0


def cmd_to_prompt(args) -> int:
    """Emit the AI-ready <video_content> block (plain text, not JSON)."""
    from svaf_reader import SVAFReader

    doc, path = _load(args.svaf_path)
    reader = SVAFReader(str(path))
    block = reader.to_prompt()
    if args.json:
        _emit({"svaf_path": str(path), "prompt_block": block}, args.pretty)
    else:
        print(block)
    return 0


def cmd_list(args) -> int:
    files = sorted(SVAF_DIR.glob("*.svaf.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    out = []
    for f in files:
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
            src, mf = doc.get("source", {}), doc.get("manifest", {})
            out.append({
                "svaf_path": str(f),
                "filename": f.name,
                "source_input": src.get("input", "?"),
                "duration": _ms_to_str(src.get("duration_ms", 0)),
                "scenes": mf.get("scenes", 0),
                "token_count": len(json.dumps(doc, ensure_ascii=False)) // 4,
                "language": mf.get("language_detected", "unknown"),
            })
        except Exception:
            out.append({"svaf_path": str(f), "error": "failed to parse"})
    _emit({"output_dir": str(SVAF_DIR), "count": len(out), "files": out}, args.pretty)
    return 0


def cmd_info(args) -> int:
    doc, path = _load(args.svaf_path)
    _emit({"svaf_path": str(path), "source": doc.get("source", {}), "manifest": doc.get("manifest", {})}, args.pretty)
    return 0


# ─── v2 store commands ─────────────────────────────────────────────────────────

def cmd_store_info(args) -> int:
    from svaf_store import SVAFStore

    store = SVAFStore.open(Path(args.db_path))
    try:
        _emit({
            "schema_version": store.schema_version,
            "svaf_id": store.meta.get("svaf_id"),
            "media": store.media,
            "counts": store.counts(),
            "coverage": store.coverage_summary(),
        }, args.pretty)
    finally:
        store.close()
    return 0


def cmd_store_coverage(args) -> int:
    from svaf_store import SVAFStore

    store = SVAFStore.open(Path(args.db_path))
    try:
        _emit({
            "summary": store.coverage_summary(),
            "gaps": store.coverage_gaps(args.layer, limit=args.limit, cursor=args.cursor),
        }, args.pretty)
    finally:
        store.close()
    return 0


def cmd_store_export(args) -> int:
    from svaf_store import SVAFStore

    store = SVAFStore.open(Path(args.db_path))
    try:
        out = store.export_v1_json(Path(args.json_path))
        doc = json.loads(out.read_text(encoding="utf-8"))
        _emit({
            "status": "success",
            "path": str(out),
            "omitted_intervals": int(doc.get("x_svaf_v2", {}).get("omitted_intervals", 0)),
        }, args.pretty)
    finally:
        store.close()
    return 0


def cmd_store_import(args) -> int:
    from svaf_v1_compat import import_v1

    store = import_v1(Path(args.json_path), Path(args.db_path))
    try:
        warnings = json.loads(store.meta.get("v1_import_warnings", "[]"))
        _emit({
            "status": "success",
            "path": str(store.db_path),
            "schema_version": store.schema_version,
            "warnings": warnings,
        }, args.pretty)
    finally:
        store.close()
    return 0


def cmd_ingest_v2(args) -> int:
    from svaf_ingest import ingest_v2

    result = ingest_v2(
        args.input,
        args.output_dir,
        profile=args.profile,
        skip_vision=args.skip_vision,
        vision=args.vision,
        vision_max_frames=args.vision_max_frames,
        asr_model=args.asr_model,
        asr_mode=args.asr_mode,
        asr_overlap_ms=args.asr_overlap_ms,
        vision_replay=args.vision_replay,
        sound=args.sound,
        depth="deep" if args.deep else "read",
    )
    _emit(result, args.pretty)
    return 0


def cmd_answer(args) -> int:
    from svaf_answer import answer_at

    result = answer_at(
        args.index,
        args.at,
        window_ms=args.window_ms,
        question=args.question,
    )
    _emit(result, args.pretty)
    return 0


def cmd_query(args) -> int:
    from svaf_query import query_path

    result = query_path(
        args.index, args.question, at=args.at,
        window_ms=args.window_ms, top_k=args.top_k,
    )
    _emit(result, args.pretty)
    return 0


def cmd_look(args) -> int:
    from svaf_look import look_frames
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = look_frames(
            store, args.at,
            window_ms=args.window_ms, frames=args.frames,
            max_width=args.max_width, output_dir=args.output_dir,
            question=args.question,
        )
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_perceive(args) -> int:
    from svaf_perceive import perceive_window
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = perceive_window(
            store, args.at, window_ms=args.window_ms,
            layers=[s.strip() for s in args.layers.split(",") if s.strip()],
            frames=args.frames, run_id=args.run_id,
        )
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_web(args) -> int:
    from svaf_web import run

    run(args.index, host=args.host, port=args.port)
    return 0


def cmd_actions_build(args) -> int:
    from svaf_actions import build_action_tracks
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = build_action_tracks(store, run_id=args.run_id)
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_tracks(args) -> int:
    from svaf_actions import query_tracks
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = query_tracks(
            store, action=args.action, min_motion=args.min_motion,
            start_ms=args.start_ms, end_ms=args.end_ms, run_id=args.run_id,
        )
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_zoom(args) -> int:
    from svaf_query import zoom
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = zoom(
            store, args.at, window_ms=args.window_ms,
            layers=args.layers.split(",") if args.layers else None,
            max_items=args.max_items,
        )
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_verify(args) -> int:
    from svaf_answer import answer_at
    from svaf_query import verify_claim
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        answer = answer_at(store, args.at, window_ms=args.window_ms)
        checks = [
            {"claim": claim, "verification": verify_claim(store, claim)}
            for claim in answer["claims"]
        ]
    finally:
        store.close()
    _emit({
        "status": answer["status"],
        "at_ms": answer["at_ms"],
        "checks": checks,
        "coverage": answer["coverage"],
    }, args.pretty)
    return 0


def cmd_chapters(args) -> int:
    from svaf_query import chapters
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = chapters(store)
    finally:
        store.close()
    _emit({"chapters": result}, args.pretty)
    return 0


def cmd_graph_enrich_manifest(args) -> int:
    from svaf_graph_enrich import enrich_from_files

    result = enrich_from_files(args.index)
    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    _emit(result, args.pretty)
    return 0


def cmd_graph_enrich_apply(args) -> int:
    from svaf_graph_enrich import enrich_from_files

    _emit(enrich_from_files(args.index, args.payload), args.pretty)
    return 0


def cmd_clip(args) -> int:
    from svaf_query import clip
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = clip(store, args.start, args.end, args.output)
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_vision_apply(args) -> int:
    from svaf_agent_vision import apply_vision_replay
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = apply_vision_replay(store, args.replay)
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_motion_manifest(args) -> int:
    from svaf_converter import DEFAULT_OUTPUT_DIR
    from svaf_motion import manifest_for_path

    output_dir = args.output_dir or DEFAULT_OUTPUT_DIR
    manifest = manifest_for_path(
        args.input, output_dir,
        per_shot=args.per_shot, fps=args.fps,
        min_score=args.min_score, skip_ui=not args.keep_ui,
    )
    _emit({
        "status": "success",
        "manifest_path": str(manifest),
    }, args.pretty)
    return 0


def cmd_ocr_densify(args) -> int:
    from svaf_ocr_densify import densify

    result = densify(
        args.index, args.video, frames=args.frames, run_id=args.run_id
    )
    _emit(result, args.pretty)
    return 0


def cmd_graph_build(args) -> int:
    from svaf_graph import build_graph_for_path

    result = build_graph_for_path(args.index, run_id=args.run_id)
    _emit(result, args.pretty)
    return 0


def cmd_graph_query(args) -> int:
    from svaf_answer import parse_timestamp
    from svaf_graph import query_graph
    from svaf_store import SVAFStore

    store = SVAFStore.open(args.index)
    try:
        result = query_graph(
            store, parse_timestamp(args.at), window_ms=args.window_ms
        )
    finally:
        store.close()
    _emit(result, args.pretty)
    return 0


def cmd_vision_manifest(args) -> int:
    import os
    import shutil

    from online_reader import get_ffmpeg_input, get_video_info
    from svaf_agent_vision import write_vision_manifest
    from svaf_converter import DEFAULT_OUTPUT_DIR
    from svaf_extract import detect_shots

    out_dir = Path(args.output_dir or DEFAULT_OUTPUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    src_path, is_temp = get_ffmpeg_input(args.input)
    try:
        info = get_video_info(src_path)
        duration = int(info.get("duration_ms") or 0)
        if duration <= 0:
            raise ValueError("could not determine video duration")
        warnings: list[str] = []
        shots = detect_shots(src_path, duration, warnings=warnings)
        manifest = write_vision_manifest(
            src_path,
            [(shot.start_ms, shot.end_ms) for shot in shots],
            out_dir,
            duration_ms=duration,
            frames_per_shot=args.frames_per_shot,
            width=args.width,
        )
        _emit({
            "status": "success",
            "manifest_path": str(manifest),
            "duration_ms": duration,
            "shots": len(shots),
            "frames": len(shots) * max(1, args.frames_per_shot),
            "warnings": warnings,
        }, args.pretty)
    finally:
        if is_temp:
            parent = os.path.dirname(src_path)
            if os.path.basename(parent).startswith("svaf_"):
                shutil.rmtree(parent, ignore_errors=True)
    return 0



# ─── v4 protocol commands ──────────────────────────────────────────────────────

def _protocol_csv(value):
    if value is None:
        return None
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _protocol_spans(value):
    from svaf_protocol import ProtocolError, parse_ts

    if value is None:
        return None
    spans = []
    for part in _protocol_csv(value) or []:
        if "-" not in part:
            raise ProtocolError("invalid", f"invalid span: {part!r}")
        left, right = part.split("-", 1)
        spans.append((parse_ts(left.strip()), parse_ts(right.strip())))
    return spans


def _protocol_json_arg(value, label):
    from svaf_protocol import ProtocolError

    if value is None:
        return None
    text = str(value).strip()
    path = Path(text)
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProtocolError(
                "invalid", f"cannot parse {label} file {text}: {exc}"
            ) from exc
    try:
        return json.loads(text)
    except ValueError as exc:
        raise ProtocolError(
            "invalid", f"{label} must be a JSON file or inline JSON: {exc}"
        ) from exc


def _copy_items(items, output_dir):
    import shutil

    dest_dir = Path(output_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    for item in items:
        raw = item.get("path")
        if not raw:
            continue
        src = Path(str(raw))
        if not src.is_file():
            continue
        dest = dest_dir / src.name
        if dest.resolve() != src.resolve():
            shutil.copy2(src, dest)
        item["path"] = str(dest)


def _protocol_open(args) -> dict:
    from svaf_protocol import open_source

    return open_source(
        args.source,
        output_dir=args.output_dir or str(SVAF_DIR),
        perceiver=args.perceiver,
        skill_version=args.skill_version,
    )


def _protocol_map(args) -> dict:
    from svaf_protocol import map_index

    result = map_index(
        args.index,
        run_id=args.run_id,
        question=args.question,
        at=args.at,
        focus=args.focus,
        token_budget=args.token_budget,
        preset=args.preset,
    )
    if args.images_dir:
        _copy_items(result.get("images") or [], args.images_dir)
    return result


def _protocol_frames(args) -> dict:
    from svaf_protocol import serve_frames

    result = serve_frames(
        args.index,
        run_id=args.run_id,
        points=_protocol_csv(args.points),
        spans=_protocol_spans(args.spans),
        mode=args.mode,
        count=args.count,
        long_edge=args.long_edge,
    )
    if args.output_dir:
        _copy_items(result.get("items") or [], args.output_dir)
    return result


def _protocol_audio(args) -> dict:
    from svaf_protocol import serve_audio

    result = serve_audio(
        args.index,
        run_id=args.run_id,
        spans=_protocol_spans(args.spans),
        at=args.at,
        window_ms=args.window_ms,
        max_seconds=args.max_seconds,
    )
    if args.output_dir:
        _copy_items(result.get("items") or [], args.output_dir)
    return result


def _protocol_search(args) -> dict:
    from svaf_protocol import search_index

    return search_index(args.index, args.query, at=args.at, top_k=args.top_k)


def _protocol_record(args) -> dict:
    from svaf_protocol import record_observations

    observations = _protocol_json_arg(args.observations, "observations")
    return record_observations(
        args.index, run_id=args.run_id, observations=observations
    )


def _protocol_verify(args) -> dict:
    from svaf_protocol import verify_recorded

    return verify_recorded(args.index, run_id=args.run_id)


def _protocol_scout_start(args) -> dict:
    from svaf_scout import start_job

    layers = _protocol_csv(args.layers) if args.layers is not None else None
    if args.segments is None or args.segments.strip() in ("", "all"):
        segments = "all"
    else:
        segments = _protocol_spans(args.segments) or []
    budget = _protocol_json_arg(args.budget, "budget")
    return start_job(
        args.index,
        mode=args.mode,
        preset=args.preset,
        layers=layers,
        segments=segments,
        budget=budget,
    )


def _protocol_scout_claim(args):
    from svaf_scout import claim_segment

    return claim_segment(
        args.index,
        args.job_id,
        worker_id=args.worker_id,
        perceiver=args.perceiver,
        lease_ms=args.lease_ms,
    )


def _protocol_scout_finish(args) -> dict:
    from svaf_scout import finish_segment

    summary = _protocol_json_arg(args.summary, "summary")
    return finish_segment(
        args.index, args.job_id, args.segment_id,
        status=args.status, summary=summary,
    )


def _protocol_scout_status(args) -> dict:
    from svaf_scout import job_status

    return job_status(args.index, args.job_id)


_PROTOCOL_HANDLERS = {
    "open": _protocol_open,
    "map": _protocol_map,
    "frames": _protocol_frames,
    "audio": _protocol_audio,
    "search": _protocol_search,
    "record": _protocol_record,
    "verify": _protocol_verify,
    "scout-start": _protocol_scout_start,
    "scout-claim": _protocol_scout_claim,
    "scout-finish": _protocol_scout_finish,
    "scout-status": _protocol_scout_status,
}


def cmd_protocol(args) -> int:
    from svaf_protocol import BudgetExhausted, ProtocolError

    try:
        result = _PROTOCOL_HANDLERS[args.protocol_command](args)
    except (ProtocolError, BudgetExhausted) as exc:
        _emit({
            "status": "error",
            "error": str(exc),
            "code": getattr(exc, "code", "error"),
        }, getattr(args, "pretty", False))
        return 2
    _emit(result, getattr(args, "pretty", False))
    return 0


# ─── v4 runner commands ────────────────────────────────────────────────────────

def _runner_emit_error(args, exc) -> int:
    from svaf_model import ModelError
    from svaf_protocol import ProtocolError
    from svaf_runner import RunnerConfigError, RunnerError

    if isinstance(exc, ProtocolError):
        code = exc.code
    elif isinstance(exc, RunnerConfigError):
        code = "config_error"
    elif isinstance(exc, ModelError):
        code = "model_error"
    elif isinstance(exc, RunnerError):
        code = "runner_error"
    else:
        code = "error"
    _emit({
        "status": "error",
        "error": str(exc),
        "code": code,
    }, getattr(args, "pretty", False))
    return 2


def _runner_budget(value):
    from svaf_protocol import ProtocolError

    if value is None:
        return None
    budget = _protocol_json_arg(value, "budget")
    if not isinstance(budget, dict):
        raise ProtocolError("invalid", "budget must be a JSON object")
    return budget


def _runner_require_config() -> None:
    import svaf_runner

    if svaf_runner.provider_config() is None:
        raise svaf_runner.RunnerConfigError(
            svaf_runner.MODEL_NOT_CONFIGURED_MESSAGE
        )


def cmd_runner_run(args) -> int:
    import svaf_runner
    from svaf_model import ModelError
    from svaf_protocol import ProtocolError

    try:
        budget = _runner_budget(args.budget)
        result = svaf_runner.read_video(
            args.source,
            question=args.question,
            output_dir=args.output_dir,
            preset=args.preset,
            scout=not args.no_scout,
            budget=budget,
            workers=args.workers,
        )
    except (svaf_runner.RunnerError, ProtocolError, ModelError) as exc:
        return _runner_emit_error(args, exc)
    _emit(result, args.pretty)
    return 0


def cmd_runner_scout(args) -> int:
    import svaf_protocol
    import svaf_runner
    import svaf_scout
    from svaf_model import ModelError
    from svaf_protocol import ProtocolError

    try:
        budget = _runner_budget(args.budget)
        layers = _protocol_csv(args.layers) if args.layers is not None else None
        _runner_require_config()
        target = str(args.target)
        if target.endswith(".svaf"):
            index = target
        else:
            opened = svaf_protocol.open_source(
                target,
                output_dir=args.output_dir or str(SVAF_DIR),
                perceiver="runner-scout",
                skill_version="svaf-runner-1",
            )
            index = str(opened["index"])
        job = svaf_scout.start_job(
            index,
            mode="runner",
            preset=args.preset,
            layers=layers,
            budget=budget,
        )
        job_id = job["job_id"]
        result = svaf_runner.run_scout_job(index, job_id, workers=args.workers)
    except (svaf_runner.RunnerError, ProtocolError, ModelError) as exc:
        return _runner_emit_error(args, exc)
    _emit({
        "job_id": job_id,
        "index": index,
        "status": result.get("status"),
        "progress": result.get("progress") or {},
        "usage": result.get("usage") or {},
        "warnings": list(result.get("warnings") or []),
    }, args.pretty)
    return 0


def cmd_runner_job(args) -> int:
    import svaf_scout
    from svaf_model import ModelError
    from svaf_protocol import ProtocolError
    from svaf_runner import RunnerError

    try:
        result = svaf_scout.job_status(args.index, args.job_id)
    except (RunnerError, ProtocolError, ModelError) as exc:
        return _runner_emit_error(args, exc)
    _emit(result, args.pretty)
    return 0


# ─── Code-video forensics (vendored video-code-studio skill) ───────────────────

def cmd_codevideo(args) -> int:
    import svaf_codevideo as cv

    try:
        if args.codevideo_command == "analyze":
            result = cv.analyze(
                args.source,
                args.output_dir,
                lang=args.lang,
                cut_sensitivity=args.cut_sensitivity,
                min_clip=args.min_clip,
                timeout=args.timeout,
            )
        elif args.codevideo_command == "digest":
            result = {
                "status": "success",
                "schema": cv.SCHEMA,
                "output_dir": str(Path(args.output_dir).resolve()),
                "digest": cv.digest(args.output_dir, lang=args.lang),
            }
        elif args.codevideo_command == "inspect-window":
            result = cv.inspect_window(
                args.source,
                args.start,
                args.end,
                output_dir=args.output_dir,
                step=args.step,
                speed=args.speed,
                lang=args.lang,
                timeout=args.timeout,
            )
        else:
            result = cv.search_ecosystem(
                args.query,
                track=args.track,
                live=args.live,
                min_stars=args.min_stars,
                limit=args.limit,
                lang=args.lang,
            )
    except cv.CodeVideoError as exc:
        _emit(
            {"status": "error", "error": str(exc), "code": exc.code},
            getattr(args, "pretty", False),
        )
        return 2
    _emit(result, getattr(args, "pretty", False))
    return 0


# ─── End-to-end pipeline (acquire -> ingest -> codevideo) ─────────────────────

def cmd_pipeline(args) -> int:
    import svaf_e2e

    try:
        result = svaf_e2e.run_pipeline(
            args.source,
            args.output_dir,
            lang=args.lang,
            profile=args.profile,
            cut_sensitivity=args.cut_sensitivity,
            min_clip=args.min_clip,
            codevideo_timeout=args.timeout,
        )
    except svaf_e2e.PipelineError as exc:
        _emit(
            {"status": "error", "error": str(exc), "code": exc.code},
            getattr(args, "pretty", False),
        )
        return 2
    _emit(result, getattr(args, "pretty", False))
    return 0


# ─── Argument parsing ─────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="svaf", description="SVAF — Semantic Video Abstraction Format CLI")
    p.add_argument("--pretty", action="store_true", help="Indent JSON output")
    sub = p.add_subparsers(dest="command", required=True)

    ing = sub.add_parser("ingest", help="Convert a video URL/path into .svaf.json")
    ing.add_argument("input")
    ing.add_argument("--output-dir", default=None)
    ing.add_argument("--skip-vision", action="store_true", help="Skip AI vision (transcript-only)")
    ing.add_argument("--force", action="store_true", help="Re-convert even if cached")
    ing.set_defaults(func=cmd_ingest)

    for name, fn, extra in (
        ("summarize", cmd_summarize, False),
        ("scenes", cmd_scenes, False),
        ("info", cmd_info, False),
    ):
        sp = sub.add_parser(name)
        sp.add_argument("svaf_path")
        sp.set_defaults(func=fn)

    sp = sub.add_parser("search")
    sp.add_argument("svaf_path")
    sp.add_argument("query")
    sp.add_argument("--type", choices=["all", "visual", "transcript", "text"], default="all")
    sp.add_argument("--max", type=int, default=10)
    sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("seek")
    sp.add_argument("svaf_path")
    sp.add_argument("timestamp_ms", type=int)
    sp.set_defaults(func=cmd_seek)

    sp = sub.add_parser("to-prompt")
    sp.add_argument("svaf_path")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_to_prompt)

    sp = sub.add_parser("list")
    sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("store-info")
    sp.add_argument("db_path")
    sp.set_defaults(func=cmd_store_info)

    sp = sub.add_parser("store-coverage")
    sp.add_argument("db_path")
    sp.add_argument("--layer", choices=["speech", "text", "visual", "audio", "metadata", "graph"], default=None)
    sp.add_argument("--limit", type=int, default=100)
    sp.add_argument("--cursor", default=None)
    sp.set_defaults(func=cmd_store_coverage)

    sp = sub.add_parser("store-export")
    sp.add_argument("db_path")
    sp.add_argument("json_path")
    sp.set_defaults(func=cmd_store_export)

    sp = sub.add_parser("store-import")
    sp.add_argument("json_path")
    sp.add_argument("db_path")
    sp.set_defaults(func=cmd_store_import)

    sp = sub.add_parser("ingest-v2")
    sp.add_argument("input")
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--profile", choices=["fast", "balanced", "max"], default="fast")
    sp.add_argument("--skip-vision", action="store_true")
    sp.add_argument("--vision", action="store_true",
                    help="enable paid vision calls (balanced/max); off by default")
    sp.add_argument("--vision-max-frames", type=int, default=20)
    sp.add_argument("--asr-model", default=None)
    sp.add_argument("--asr-mode", choices=["local", "api", "auto"], default=None)
    sp.add_argument("--asr-overlap-ms", type=int, default=None)
    sp.add_argument("--vision-replay", default=None,
                    help="agent-generated vision replay JSON")
    sp.add_argument("--sound", action="store_true",
                    help="PANNs AudioSet sound-event tracks (slow, optional)")
    sp.add_argument("--deep", action="store_true",
                    help="run eager OCR/sound/diarization layers (default: fast read skeleton)")
    sp.set_defaults(func=cmd_ingest_v2)

    sp = sub.add_parser("vision-manifest")
    sp.add_argument("input")
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--frames-per-shot", type=int, default=1)
    sp.add_argument("--width", type=int, default=1280)
    sp.set_defaults(func=cmd_vision_manifest)

    sp = sub.add_parser("vision-apply")
    sp.add_argument("index")
    sp.add_argument("replay")
    sp.set_defaults(func=cmd_vision_apply)

    sp = sub.add_parser("motion-manifest")
    sp.add_argument("input")
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--per-shot", type=int, default=1)
    sp.add_argument("--fps", type=float, default=2.0)
    sp.add_argument("--min-score", type=float, default=0.05)
    sp.add_argument("--keep-ui", action="store_true",
                    help="keep map/pause frames instead of skipping them")
    sp.set_defaults(func=cmd_motion_manifest)

    sp = sub.add_parser("ocr-densify")
    sp.add_argument("index")
    sp.add_argument("video")
    sp.add_argument("--frames", type=int, default=8)
    sp.add_argument("--run-id", type=int, default=None)
    sp.set_defaults(func=cmd_ocr_densify)

    sp = sub.add_parser("answer")
    sp.add_argument("index")
    sp.add_argument("at", help="timestamp: 12:35, 00:12:35.250, or milliseconds")
    sp.add_argument("--window-ms", type=int, default=5000)
    sp.add_argument("--question", default=None)
    sp.set_defaults(func=cmd_answer)

    sp = sub.add_parser("graph-build")
    sp.add_argument("index")
    sp.add_argument("--run-id", type=int, default=None)
    sp.set_defaults(func=cmd_graph_build)

    sp = sub.add_parser("query")
    sp.add_argument("index")
    sp.add_argument("question")
    sp.add_argument("--at", default=None)
    sp.add_argument("--window-ms", type=int, default=5000)
    sp.add_argument("--top-k", type=int, default=10)
    sp.set_defaults(func=cmd_query)

    sp = sub.add_parser("zoom")
    sp.add_argument("index")
    sp.add_argument("at")
    sp.add_argument("--window-ms", type=int, default=5000)
    sp.add_argument("--layers", default=None,
                    help="comma-separated modalities")
    sp.add_argument("--max-items", type=int, default=50)
    sp.set_defaults(func=cmd_zoom)

    sp = sub.add_parser("look")
    sp.add_argument("index")
    sp.add_argument("at")
    sp.add_argument("--window-ms", type=int, default=3000)
    sp.add_argument("--frames", type=int, default=4)
    sp.add_argument("--max-width", type=int, default=1280)
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--question", default=None)
    sp.set_defaults(func=cmd_look)

    sp = sub.add_parser("perceive")
    sp.add_argument("index")
    sp.add_argument("at", help="timestamp: 12:35, 00:12:35.250, or milliseconds")
    sp.add_argument("--window-ms", type=int, default=5000)
    sp.add_argument("--layers", default="text,sound")
    sp.add_argument("--frames", type=int, default=2)
    sp.add_argument("--run-id", type=int, default=None)
    sp.set_defaults(func=cmd_perceive)

    sp = sub.add_parser("web")
    sp.add_argument("index")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.set_defaults(func=cmd_web)

    sp = sub.add_parser("actions-build")
    sp.add_argument("index")
    sp.add_argument("--run-id", type=int, default=None)
    sp.set_defaults(func=cmd_actions_build)

    sp = sub.add_parser("tracks")
    sp.add_argument("index")
    sp.add_argument("--action", default=None)
    sp.add_argument("--min-motion", type=float, default=0.0)
    sp.add_argument("--start-ms", type=int, default=None)
    sp.add_argument("--end-ms", type=int, default=None)
    sp.add_argument("--run-id", type=int, default=None)
    sp.set_defaults(func=cmd_tracks)

    sp = sub.add_parser("verify")
    sp.add_argument("index")
    sp.add_argument("at")
    sp.add_argument("--window-ms", type=int, default=5000)
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("chapters")
    sp.add_argument("index")
    sp.set_defaults(func=cmd_chapters)

    sp = sub.add_parser("clip")
    sp.add_argument("index")
    sp.add_argument("start")
    sp.add_argument("end")
    sp.add_argument("--output", required=True)
    sp.set_defaults(func=cmd_clip)

    sp = sub.add_parser("graph-query")
    sp.add_argument("index")
    sp.add_argument("at")
    sp.add_argument("--window-ms", type=int, default=5000)
    sp.set_defaults(func=cmd_graph_query)

    sp = sub.add_parser("graph-enrich-manifest")
    sp.add_argument("index")
    sp.add_argument("--output", default=None)
    sp.set_defaults(func=cmd_graph_enrich_manifest)

    sp = sub.add_parser("graph-enrich-apply")
    sp.add_argument("index")
    sp.add_argument("payload")
    sp.set_defaults(func=cmd_graph_enrich_apply)

    proto = sub.add_parser("protocol", help="SVAF v4 protocol and scout commands")
    proto_sub = proto.add_subparsers(dest="protocol_command", required=True)

    sp = proto_sub.add_parser("open", help="Open/create a v4 index and mint a run")
    sp.add_argument("source")
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--perceiver", default="unknown")
    sp.add_argument("--skill-version", default=None)
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("map", help="Build the dossier and serve digest images")
    sp.add_argument("index")
    sp.add_argument("--run-id", type=int, required=True)
    sp.add_argument("--question", default=None)
    sp.add_argument("--at", default=None)
    sp.add_argument("--focus", default=None)
    sp.add_argument("--token-budget", type=int, default=2000)
    sp.add_argument("--preset", choices=["brief", "rich"], default="brief")
    sp.add_argument("--images-dir", default=None)
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("frames", help="Serve point frames or contact sheets")
    sp.add_argument("index")
    sp.add_argument("--run-id", type=int, required=True)
    sp.add_argument("--points", default=None)
    sp.add_argument("--spans", default=None)
    sp.add_argument("--mode", choices=["frames", "sheet"], default="frames")
    sp.add_argument("--count", type=int, default=1)
    sp.add_argument("--long-edge", type=int, default=1280)
    sp.add_argument("--output-dir", default=None)
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("audio", help="Serve WAV clips")
    sp.add_argument("index")
    sp.add_argument("--run-id", type=int, required=True)
    sp.add_argument("--spans", default=None)
    sp.add_argument("--at", default=None)
    sp.add_argument("--window-ms", type=int, default=5000)
    sp.add_argument("--max-seconds", type=float, default=30.0)
    sp.add_argument("--output-dir", default=None)
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("search", help="Search recorded claims/observations")
    sp.add_argument("index")
    sp.add_argument("query")
    sp.add_argument("--at", default=None)
    sp.add_argument("--top-k", type=int, default=10)
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("record", help="Record evidence-bound observations")
    sp.add_argument("index")
    sp.add_argument("--run-id", type=int, required=True)
    sp.add_argument("--observations", required=True,
                    help="JSON file or inline JSON list")
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("verify", help="Verify recorded observations")
    sp.add_argument("index")
    sp.add_argument("--run-id", type=int, default=None)
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("scout-start", help="Create a scout job")
    sp.add_argument("index")
    sp.add_argument("--mode", choices=["external", "runner"], default="external")
    sp.add_argument("--preset", choices=["brief", "rich"], default="brief")
    sp.add_argument("--layers", default=None)
    sp.add_argument("--segments", default=None)
    sp.add_argument("--budget", default=None, help="JSON object or file")
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("scout-claim", help="Claim the next external segment")
    sp.add_argument("index")
    sp.add_argument("job_id")
    sp.add_argument("--worker-id", required=True)
    sp.add_argument("--perceiver", default="unknown")
    sp.add_argument("--lease-ms", type=int, default=120000)
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("scout-finish", help="Finish a claimed segment")
    sp.add_argument("index")
    sp.add_argument("job_id")
    sp.add_argument("segment_id")
    sp.add_argument("--status", choices=["done", "partial", "failed"], default="done")
    sp.add_argument("--summary", default=None, help="JSON object or file")
    sp.set_defaults(func=cmd_protocol)

    sp = proto_sub.add_parser("scout-status", help="Show scout job status")
    sp.add_argument("index")
    sp.add_argument("job_id")
    sp.set_defaults(func=cmd_protocol)

    sp = sub.add_parser("run", help="Read a video with the configured model")
    sp.add_argument("source")
    sp.add_argument("--question", default=None)
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--preset", choices=["brief", "rich"], default="brief")
    sp.add_argument("--no-scout", action="store_true",
                    help="Skip scouting and answer from the existing index")
    sp.add_argument("--budget", default=None, help="Budget JSON object or file")
    sp.add_argument("--workers", type=int, default=1)
    sp.set_defaults(func=cmd_runner_run)

    sp = sub.add_parser("scout", help="Run a model-driven scout job")
    sp.add_argument("target", help="Video source path/URL or existing .svaf index")
    sp.add_argument("--output-dir", default=None)
    sp.add_argument("--preset", choices=["brief", "rich"], default="brief")
    sp.add_argument("--budget", default=None, help="Budget JSON object or file")
    sp.add_argument("--layers", default=None, help="Comma-separated layers")
    sp.add_argument("--workers", type=int, default=1)
    sp.set_defaults(func=cmd_runner_scout)

    sp = sub.add_parser("job", help="Show a persistent scout job's status")
    sp.add_argument("job_id")
    sp.add_argument("--index", required=True, help="Path to the .svaf index")
    sp.set_defaults(func=cmd_runner_job)

    cv = sub.add_parser(
        "codevideo",
        help="Video Code Studio forensics: DOSSIER/viewer report, slow-motion windows, ecosystem search",
    )
    cv_sub = cv.add_subparsers(dest="codevideo_command", required=True)

    sp = cv_sub.add_parser(
        "analyze",
        help="Shot-by-shot signal forensics, DOSSIER.md, 6-language viewer.html and prompt specs",
    )
    sp.add_argument("source", help="Video path/URL, .svaf index or .svaf.json projection")
    sp.add_argument("-o", "--output-dir", default=None)
    sp.add_argument("--lang", default=None, help="Report language: zh-CN|zh-TW|en|es|ru|ja")
    sp.add_argument("--cut-sensitivity", type=float, default=0.30)
    sp.add_argument("--min-clip", type=float, default=0.35)
    sp.add_argument("--timeout", type=float, default=1800)
    sp.set_defaults(func=cmd_codevideo)

    sp = cv_sub.add_parser("digest", help="Print the compact summary for an analyze output dir")
    sp.add_argument("output_dir")
    sp.add_argument("--lang", default=None)
    sp.set_defaults(func=cmd_codevideo)

    sp = cv_sub.add_parser(
        "inspect-window", help="Dense frame grid + slow-motion clip for a moment"
    )
    sp.add_argument("source")
    sp.add_argument("--start", type=float, required=True, help="Start time in seconds")
    sp.add_argument("--end", type=float, required=True, help="End time in seconds")
    sp.add_argument("--step", type=float, default=0.1, help="Frame step in seconds")
    sp.add_argument("--speed", type=float, default=0.25, help="Slow-motion speed factor")
    sp.add_argument("-o", "--output-dir", default=None)
    sp.add_argument("--lang", default=None)
    sp.add_argument("--timeout", type=float, default=300)
    sp.set_defaults(func=cmd_codevideo)

    sp = cv_sub.add_parser(
        "search", help="Search the curated 8-track open-source video index (or --live GitHub)"
    )
    sp.add_argument("query", nargs="?", default=None)
    sp.add_argument(
        "--track",
        default=None,
        help="engines|motion|promo|explainer|editing|shorts|animation|audio_avatar",
    )
    sp.add_argument("--live", action="store_true", help="Query public GitHub repositories")
    sp.add_argument("--min-stars", type=int, default=0)
    sp.add_argument("-n", "--limit", type=int, default=20)
    sp.add_argument("--lang", default=None)
    sp.set_defaults(func=cmd_codevideo)

    pl = sub.add_parser(
        "pipeline",
        help="End-to-end: acquire -> ingest-v2 (read) -> codevideo analyze (one JSON summary)",
    )
    pl.add_argument("source", help="Video path or URL")
    pl.add_argument(
        "-o",
        "--output-dir",
        default=None,
        help="Output directory (default: <output>/pipeline/<slug>)",
    )
    pl.add_argument("--lang", default="en", help="Code-video report language: zh-CN|zh-TW|en|es|ru|ja")
    pl.add_argument("--profile", choices=["fast", "balanced", "max"], default="balanced")
    pl.add_argument("--cut-sensitivity", type=float, default=0.30)
    pl.add_argument("--min-clip", type=float, default=0.35)
    pl.add_argument("--timeout", type=float, default=1800, help="Code-video analyze timeout in seconds")
    pl.set_defaults(func=cmd_pipeline)

    return p


def main(argv=None) -> int:
    from svaf_env import load_env

    load_env()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as e:
        _emit({"status": "error", "error": str(e)}, getattr(args, "pretty", False))
        return 2
    except Exception as e:  # noqa: BLE001 - surface a typed JSON error for agents
        _emit({"status": "error", "error": f"{type(e).__name__}: {e}"}, getattr(args, "pretty", False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
