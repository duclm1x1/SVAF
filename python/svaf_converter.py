"""
SVAF Converter — Semantic Video Abstraction Format
Converts any video (local or online URL) into AI-readable .svaf.json.

Usage:
  python svaf_converter.py <input> [output_dir]

Examples:
  python svaf_converter.py "./videos/episode.ts"
  python svaf_converter.py "https://www.facebook.com/reel/1251969479701713"
  python svaf_converter.py "https://example.com/stream.m3u8"
"""

import asyncio
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile

# Force UTF-8 output on Windows so Vietnamese filenames don't crash print()
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

# Output defaults to $SVAF_OUTPUT_DIR, else <repo>/output (portable).
DEFAULT_OUTPUT_DIR = os.environ.get(
    "SVAF_OUTPUT_DIR",
    str(Path(__file__).resolve().parent.parent / "output"),
)
DEFAULT_VISION_MODEL = "claude-haiku-4-5-20251001"
DEFAULT_TRANSCRIBE_MODEL = "whisper-1"


def _slug(text: str) -> str:
    """Convert arbitrary string to safe filename slug."""
    text = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE)
    text = re.sub(r"\s+", "_", text.strip())
    text = re.sub(r"[_-]{2,}", "_", text)
    return text[:80]


def _auto_output_name(input_str: str) -> str:
    if input_str.startswith(("http://", "https://")):
        parsed = urlparse(input_str)
        domain = parsed.netloc.removeprefix("www.").split(".")[0]
        path_part = parsed.path.strip("/").replace("/", "_")
        name = f"{domain}_{path_part}" if path_part else domain
    else:
        name = Path(input_str).stem
    return _slug(name) + ".svaf.json"


def _normalize_source(value: str) -> str:
    """Identity for cache matching: URLs verbatim, local paths absolute."""
    if value.startswith(("http://", "https://")):
        return value.rstrip("/")
    try:
        return os.path.normcase(os.path.abspath(value))
    except OSError:
        return value


def _read_source(path: Path) -> Optional[str]:
    """Return source.input for a valid SVAF document, else None."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    source = doc.get("source")
    if not isinstance(source, dict):
        return None
    value = source.get("input")
    return value if isinstance(value, str) and value else None


def find_cached_svaf(input_str: str, output_dir: str | Path | None = None) -> Optional[Path]:
    """Return an existing .svaf.json for this source, if one is cached."""
    base = Path(output_dir) if output_dir else Path(DEFAULT_OUTPUT_DIR)
    wanted = _normalize_source(input_str)

    direct = base / _auto_output_name(input_str)
    if direct.exists():
        stored = _read_source(direct)
        if stored and _normalize_source(stored) == wanted:
            return direct

    try:
        candidates = sorted(base.glob("*.svaf.json"))
    except OSError:
        return None
    for candidate in candidates:
        stored = _read_source(candidate)
        if stored and _normalize_source(stored) == wanted:
            return candidate
    return None


def _collision_free_path(out_path: Path, input_str: str) -> Path:
    """Keep two different videos with the same stem from overwriting each other."""
    if not out_path.exists():
        return out_path
    stored = _read_source(out_path)
    if stored and _normalize_source(stored) == _normalize_source(input_str):
        return out_path
    digest = hashlib.sha1(input_str.encode("utf-8")).hexdigest()[:8]
    base = out_path.name.removesuffix(".svaf.json")
    return out_path.with_name(f"{base}_{digest}.svaf.json")


def _write_text_atomic(path: Path, text: str) -> None:
    """Write JSON through a same-directory temp file, then replace atomically."""
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class SVAFConverter:
    def __init__(
        self,
        input_str: str,
        output_dir: str = DEFAULT_OUTPUT_DIR,
        vision_model: str = DEFAULT_VISION_MODEL,
        api_key: Optional[str] = None,
    ):
        self.input_str = input_str
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.vision_model = vision_model
        if api_key is None:
            api_key = os.environ.get("SVAF_VISION_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
        self.api_key = api_key

    async def convert(self) -> Path:
        from svaf_env import load_env

        load_env()
        from online_reader import detect_type, get_ffmpeg_input, get_video_info
        from svaf_pipeline import (
            run_audio_layer, run_scene_layer, run_vision_layer,
            run_text_layer, build_temporal_index, fuse_layers,
        )

        print(f"[SVAF] Input: {self.input_str}")
        src_type = detect_type(self.input_str)
        print(f"[SVAF] Source type: {src_type}")

        # Resolve to FFmpeg-compatible source
        ffmpeg_src, is_temp = get_ffmpeg_input(self.input_str)
        print(f"[SVAF] FFmpeg source: {ffmpeg_src[:80]}...")

        # Probe video info
        info = get_video_info(ffmpeg_src)
        duration_ms = info.get("duration_ms", 0)
        print(f"[SVAF] Duration: {duration_ms/1000:.1f}s  |  Format: {info.get('format_name','?')}")

        if duration_ms == 0:
            print("[SVAF] WARNING: Could not determine duration. Proceeding with fallback.")
            duration_ms = 300_000  # assume 5min

        # Run 3 layers in parallel (audio + scene detection), then vision after
        print("[SVAF] Running audio and scene layers in parallel...")
        audio_chunks, scene_timestamps = await asyncio.gather(
            run_audio_layer(ffmpeg_src, duration_ms),
            run_scene_layer(ffmpeg_src, duration_ms),
        )
        print(f"[SVAF] Audio: {len(audio_chunks)} chunks | Scenes: {len(scene_timestamps)} timestamps")

        # Vision layer (sequential-ish but async — Claude API calls)
        print(f"[SVAF] Running text layer ({len(scene_timestamps)} frames)...")
        print(f"[SVAF] Running vision layer ({len(scene_timestamps)} frames)...")
        if self.api_key:
            frame_analyses, text_observations = await asyncio.gather(
                run_vision_layer(ffmpeg_src, scene_timestamps, self.api_key, self.vision_model),
                run_text_layer(ffmpeg_src, scene_timestamps),
            )
        else:
            print("[SVAF] No API key — skipping vision layer (set ANTHROPIC_API_KEY to enable)")
            frame_analyses = []
            text_observations = await run_text_layer(ffmpeg_src, scene_timestamps)

        # Fuse all layers into events
        events = fuse_layers(scene_timestamps, audio_chunks, frame_analyses, text_observations, duration_ms)
        index = build_temporal_index(events)

        # Detect language from transcript
        lang_detected = "unknown"
        if audio_chunks:
            lang_detected = audio_chunks[0].language

        # Build SVAF document
        svaf_doc = {
            "svaf_version": "1.1",
            "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "source": {
                "type": src_type,
                "input": self.input_str,
                "ffmpeg_src": ffmpeg_src if src_type == "local" else "[stream_url]",
                "format": info.get("format_name", ""),
                "duration_ms": duration_ms,
                "size_bytes": info.get("size_bytes"),
                "width": info.get("width"),
                "height": info.get("height"),
                "codec": info.get("codec"),
            },
            "manifest": {
                "total_events": len(events),
                "scenes": len([e for e in events if e.type == "scene"]),
                "deltas": len([e for e in events if e.type == "delta"]),
                "has_speech": bool(audio_chunks),
                "has_visual_descriptions": bool(frame_analyses) and any(
                    fa.description for fa in frame_analyses
                ),
                "has_onscreen_text": bool(text_observations),
                "text_engine": text_observations[0].engine if text_observations else None,
                "text_observations": len(text_observations),
                "language_detected": lang_detected,
                "vision_model": self.vision_model if self.api_key else None,
            },
            "index": index,
            "events": [_event_to_dict(e) for e in events],
        }

        # Write output
        out_name = _auto_output_name(self.input_str)
        out_path = _collision_free_path(self.output_dir / out_name, self.input_str)
        _write_text_atomic(
            out_path,
            json.dumps(svaf_doc, ensure_ascii=False, indent=2),
        )

        token_estimate = len(json.dumps(svaf_doc, ensure_ascii=False)) // 4
        print(f"[SVAF] Output: {out_path}")
        print(f"[SVAF] Token estimate: ~{token_estimate:,} tokens")
        print(f"[SVAF] Events: {len(events)} | Scenes: {svaf_doc['manifest']['scenes']}")

        if is_temp:
            try:
                shutil.rmtree(os.path.dirname(ffmpeg_src), ignore_errors=True)
            except Exception:
                pass

        return out_path


def _event_to_dict(event) -> dict:
    d = {
        "t_start": event.t_start,
        "t_end": event.t_end,
        "type": event.type,
    }
    if event.visual:
        d["visual"] = event.visual
    if event.audio:
        d["audio"] = event.audio
    if event.text:
        d["text"] = event.text
    if event.delta:
        d["delta"] = event.delta
    return d


async def _main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    input_str = sys.argv[1]
    output_dir = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUTPUT_DIR

    converter = SVAFConverter(input_str=input_str, output_dir=output_dir)
    out_path = await converter.convert()
    print(f"\nDone. SVAF file: {out_path}")


if __name__ == "__main__":
    asyncio.run(_main())
