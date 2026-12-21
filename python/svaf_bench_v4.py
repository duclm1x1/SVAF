"""SVAF v4 protocol performance benchmark (no model calls).

Measures the deterministic v4 protocol surfaces on one local video source:

  - ``open_cold`` / ``open_warm``: ``svaf_protocol.open_source`` on a fresh
    output directory, then again on the cached index;
  - ``map_brief`` / ``map_rich``: ``svaf_protocol.map_index`` with the same
    question and token budget, comparing the two dossier presets;
  - ``frames_points``: ``svaf_protocol.serve_frames`` in point mode (4 frames);
  - ``frames_sheet``: ``svaf_protocol.serve_frames`` in sampled sheet mode.

Each call records wall time, ffmpeg/ffprobe process launches, and returned
text/image sizes.  No model endpoint is configured or called.

Usage:
  python python/svaf_bench_v4.py \
      --source fixture=test/fixtures/svaf_test.mp4 \
      --source sintel="E:/.../sintel-720p.mp4" \
      --output-dir /tmp/svaf-bench-v4
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

from svaf_protocol import index_path_for, map_index, open_source, serve_frames

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "test" / "fixtures" / "svaf_test.mp4"
SCHEMA = "svaf-bench-v4/1"
_FFMPEG_NAMES = frozenset({"ffmpeg", "ffmpeg.exe"})
_FFPROBE_NAMES = frozenset({"ffprobe", "ffprobe.exe"})


def _measure(fn) -> tuple[dict, dict]:
    """Run ``fn`` and return (metrics, result) with ffmpeg/ffprobe launches counted."""
    calls = {"ffmpeg": 0, "ffprobe": 0}
    real_popen = subprocess.Popen

    def counting_popen(args, *a, **kwargs):
        executable = (
            str(args[0]) if isinstance(args, (list, tuple)) and args else str(args)
        )
        name = Path(executable).name.lower()
        if name in _FFMPEG_NAMES:
            calls["ffmpeg"] += 1
        elif name in _FFPROBE_NAMES:
            calls["ffprobe"] += 1
        return real_popen(args, *a, **kwargs)

    started = time.perf_counter()
    subprocess.Popen = counting_popen
    try:
        result = fn()
    finally:
        wall_ms = int(round((time.perf_counter() - started) * 1000))
        subprocess.Popen = real_popen
    metrics = {
        "wall_ms": wall_ms,
        "ffmpeg_launches": calls["ffmpeg"],
        "ffprobe_launches": calls["ffprobe"],
    }
    return metrics, result


def _open_summary(result: dict) -> dict:
    artifacts = ((result.get("digest") or {}).get("artifacts") or {})
    return {
        "created": bool(result.get("created")),
        "run_id": int(result.get("run_id") or 0),
        "shots": int(result.get("shots") or 0),
        "duration_ms": int(result.get("duration_ms") or 0),
        "has_audio": bool(result.get("has_audio")),
        "overview_sheets": len(artifacts.get("overview_sheets") or []),
        "has_waveform": bool(artifacts.get("waveform")),
    }


def _image_bytes(items: list[dict]) -> int:
    total = 0
    for item in items:
        path = item.get("path")
        if not path:
            continue
        try:
            total += Path(str(path)).stat().st_size
        except OSError:
            pass
    return total


def _map_summary(result: dict) -> dict:
    content = result.get("content") or ""
    images = list(result.get("images") or [])
    return {
        "text_chars": len(content),
        "text_tokens_est": len(content) // 4,
        "truncated": bool((result.get("dossier") or {}).get("truncated")),
        "images": len(images),
        "image_bytes": _image_bytes(images),
        "image_kinds": sorted({str(item.get("kind")) for item in images}),
        "gaps": len(result.get("gaps") or []),
    }


def _frames_summary(result: dict) -> dict:
    items = list(result.get("items") or [])
    return {
        "mode": result.get("mode"),
        "items": len(items),
        "tiles": sum(len(item.get("samples") or []) for item in items),
        "image_bytes": _image_bytes(items),
    }


def run_bench(
    source: str | Path,
    *,
    output_dir: str | Path,
    label: str = "source",
    question: str = "What happens?",
    token_budget: int = 2000,
    sheet_tiles: int = 8,
) -> dict:
    """Measure v4 protocol open/map/frames on one local source.

    ``output_dir`` must be a fresh directory (or one without the deterministic
    index for ``source``) so ``open_cold`` really is cold.
    """
    source_path = Path(source).resolve()
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = index_path_for(str(source_path), out_dir)
    if index_path.exists():
        raise FileExistsError(
            f"benchmark output_dir already contains an index: {index_path}; "
            "pass a fresh directory"
        )

    cold_metrics, cold_result = _measure(lambda: open_source(
        source_path, output_dir=out_dir, perceiver="bench-v4",
    ))
    warm_metrics, warm_result = _measure(lambda: open_source(
        source_path, output_dir=out_dir, perceiver="bench-v4",
    ))
    index_path = Path(warm_result["index"])
    run_id = int(warm_result["run_id"])
    duration_ms = int(warm_result["duration_ms"])

    brief_metrics, brief_result = _measure(lambda: map_index(
        index_path, run_id=run_id, question=question,
        token_budget=token_budget, preset="brief",
    ))
    rich_metrics, rich_result = _measure(lambda: map_index(
        index_path, run_id=run_id, question=question,
        token_budget=token_budget, preset="rich",
    ))

    points = [
        max(0, min(duration_ms - 1, int(duration_ms * fraction)))
        for fraction in (0.10, 0.35, 0.60, 0.85)
    ]
    points_metrics, points_result = _measure(lambda: serve_frames(
        index_path, run_id=run_id, points=points, mode="frames",
    ))
    sheet_metrics, sheet_result = _measure(lambda: serve_frames(
        index_path, run_id=run_id, spans=[(0, duration_ms)],
        mode="sheet", count=sheet_tiles,
    ))

    brief = {**brief_metrics, **_map_summary(brief_result)}
    rich = {**rich_metrics, **_map_summary(rich_result)}
    points_summary = {
        **points_metrics, **_frames_summary(points_result), "points_ms": points,
    }
    sheet_summary = {
        **sheet_metrics, **_frames_summary(sheet_result),
        "tiles_requested": sheet_tiles,
    }
    return {
        "label": label,
        "source": str(source_path),
        "duration_ms": duration_ms,
        "open_cold": {**cold_metrics, **_open_summary(cold_result)},
        "open_warm": {**warm_metrics, **_open_summary(warm_result)},
        "map_brief": brief,
        "map_rich": rich,
        "frames_points": points_summary,
        "frames_sheet": sheet_summary,
        "comparison": {
            "rich_vs_brief_text_chars_delta": rich["text_chars"] - brief["text_chars"],
            "rich_vs_brief_text_tokens_delta": (
                rich["text_tokens_est"] - brief["text_tokens_est"]
            ),
            "rich_vs_brief_images_delta": rich["images"] - brief["images"],
        },
    }


def _parse_source(value: str) -> tuple[str, Path]:
    if "=" in value:
        label, raw_path = value.split("=", 1)
        label = label.strip()
        raw_path = raw_path.strip()
    else:
        raw_path = value.strip()
        label = Path(raw_path).stem
    if not label or not raw_path:
        raise ValueError(f"bad --source value (expected LABEL=PATH): {value!r}")
    return label, Path(raw_path)


def _safe_dir_name(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", label).strip("._") or "source"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark SVAF v4 protocol open/map/frames without model calls."
    )
    parser.add_argument(
        "--source", action="append", default=None, metavar="LABEL=PATH",
        help=(
            "Local video to benchmark, repeatable. Default: "
            "fixture=test/fixtures/svaf_test.mp4."
        ),
    )
    parser.add_argument(
        "--output-dir", default=None,
        help="Directory for benchmark indexes (default: a fresh temp dir).",
    )
    parser.add_argument(
        "--question", default="What happens?",
        help="Question passed to svaf_map (default: 'What happens?').",
    )
    parser.add_argument(
        "--token-budget", type=int, default=2000,
        help="Token budget passed to svaf_map (default: 2000).",
    )
    parser.add_argument(
        "--sheet-tiles", type=int, default=8,
        help="Tiles requested for the frames sheet call (default: 8).",
    )
    args = parser.parse_args(argv)

    raw_sources = args.source or [f"fixture={DEFAULT_SOURCE}"]
    sources = [_parse_source(value) for value in raw_sources]
    output_root = (
        Path(args.output_dir) if args.output_dir
        else Path(tempfile.mkdtemp(prefix="svaf_bench_v4_"))
    )
    output_root.mkdir(parents=True, exist_ok=True)

    results = [
        run_bench(
            path,
            output_dir=output_root / _safe_dir_name(label),
            label=label,
            question=args.question,
            token_budget=args.token_budget,
            sheet_tiles=args.sheet_tiles,
        )
        for label, path in sources
    ]
    payload = {
        "schema": SCHEMA,
        "question": args.question,
        "token_budget": args.token_budget,
        "sheet_tiles": args.sheet_tiles,
        "results": results,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
