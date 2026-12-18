"""Fast-read benchmark: read vs deep ingest, look and window perceive.

Builds a long fixture by looping a short source with ffmpeg concat (`-c copy`),
then measures wall time and ffmpeg/ffprobe launch counts for:

  - read-depth ingest (default fast skeleton)
  - deep-depth ingest
  - deep-depth ingest with PANNs sound events
  - a 4-frame `look` around the midpoint of the read index
  - `perceive_window` at 30 s (first call) and its repeat

Usage:
  python python/svaf_bench_fastread.py [--source PATH] [--output-dir DIR]
      [--fixture-ms 720000] [--skip-deep]
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import tempfile
import time
from pathlib import Path

from online_reader import get_video_info
from svaf_ingest import ingest_v2
from svaf_look import look_frames
from svaf_perceive import perceive_window
from svaf_store import SVAFStore

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "test" / "fixtures" / "svaf_test.mp4"
_FFMPEG_SUFFIXES = ("ffmpeg", "ffmpeg.exe", "ffprobe", "ffprobe.exe")


def make_long_fixture(
    directory: Path, *, source: Path, target_ms: int = 720_000
) -> Path:
    """Loop ``source`` with ffmpeg concat until it reaches ``target_ms``."""
    source = Path(source).resolve()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    info = get_video_info(str(source))
    source_ms = int(info.get("duration_ms") or 0)
    if source_ms <= 0:
        raise RuntimeError(f"could not probe source duration: {source}")
    repeats = max(1, math.ceil(target_ms / max(1, source_ms)))
    concat = directory / "concat.txt"
    quoted = source.as_posix().replace("'", "'\\''")
    concat.write_text(
        "".join(f"file '{quoted}'\n" for _ in range(repeats)),
        encoding="utf-8",
    )
    out = directory / f"long_{repeats}x.mp4"
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat),
            "-c", "copy", str(out),
        ],
        capture_output=True, text=True, timeout=600,
    )
    if result.returncode != 0 or not out.is_file():
        raise RuntimeError(
            f"ffmpeg concat failed: {result.stderr.strip()[-500:]}"
        )
    return out


def _measure(fn) -> dict:
    """Run ``fn`` and count ffmpeg/ffprobe process launches and wall time."""
    calls: list[str] = []
    real_popen = subprocess.Popen

    def counting_popen(args, *a, **kwargs):
        executable = (
            str(args[0]) if isinstance(args, (list, tuple)) and args else str(args)
        )
        if executable.lower().endswith(_FFMPEG_SUFFIXES):
            calls.append(executable)
        return real_popen(args, *a, **kwargs)

    started = time.perf_counter()
    subprocess.Popen = counting_popen
    try:
        result = fn()
    finally:
        wall_ms = int((time.perf_counter() - started) * 1000)
        subprocess.Popen = real_popen
    return {"wall_ms": wall_ms, "launches": len(calls), "result": result}


def _ratio_summary(coverage: dict) -> dict:
    return {
        layer: (value or {}).get("ratio")
        for layer, value in (coverage or {}).items()
    }


def _ingest_summary(result: dict) -> dict:
    return {
        "depth": result.get("depth"),
        "profile": result.get("profile"),
        "shots": result.get("shots"),
        "words": result.get("words"),
        "subtitles": result.get("subtitles"),
        "timings_ms": result.get("timings_ms"),
        "coverage": _ratio_summary(result.get("coverage") or {}),
        "warnings": result.get("warnings") or [],
    }


def _look_summary(result: dict) -> dict:
    return {
        "at": result.get("at"),
        "at_ms": result.get("at_ms"),
        "window_ms": result.get("window_ms"),
        "frames": [frame.get("t_ms") for frame in result.get("frames") or []],
        "claims": len(result.get("claims") or []),
        "gaps": len(result.get("gaps") or []),
    }


def _perceive_summary(result: dict) -> dict:
    return {
        "at": result.get("at"),
        "at_ms": result.get("at_ms"),
        "window": result.get("window"),
        "ran": result.get("ran"),
        "cached": result.get("cached"),
        "observations": len(result.get("observations") or []),
        "coverage": result.get("coverage"),
        "perceived_windows": len(result.get("perceived_windows") or []),
        "warnings": result.get("warnings") or [],
    }


def run_bench(
    source: Path, *, output_dir: Path, include_deep: bool = True
) -> dict:
    """Measure read, deep, deep+sound, look and perceive on ``source``."""
    source = Path(source).resolve()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    source_str = str(source)
    out: dict = {
        "source": source_str,
        "output_dir": str(output_dir),
    }

    read_raw: dict = {}

    def run_read() -> dict:
        result = ingest_v2(source_str, output_dir / "read", depth="read")
        read_raw.update(result)
        return _ingest_summary(result)

    out["read"] = _measure(run_read)

    if include_deep:
        out["deep"] = _measure(lambda: _ingest_summary(
            ingest_v2(source_str, output_dir / "deep", depth="deep")
        ))
        out["deep_sound"] = _measure(lambda: _ingest_summary(
            ingest_v2(
                source_str, output_dir / "deep_sound",
                depth="deep", sound=True,
            )
        ))

    duration = int(read_raw.get("duration") or 0)
    store = SVAFStore.open(read_raw["svaf_path"])
    try:
        out["look"] = _measure(lambda: _look_summary(look_frames(
            store, duration // 2, window_ms=3000, frames=4,
            output_dir=output_dir / "look",
        )))
        out["perceive_first"] = _measure(lambda: _perceive_summary(
            perceive_window(store, 30_000, window_ms=5000)
        ))
        out["perceive_repeat"] = _measure(lambda: _perceive_summary(
            perceive_window(store, 30_000, window_ms=5000)
        ))
    finally:
        store.close()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark SVAF fast read vs deep, look and window perceive."
        )
    )
    parser.add_argument(
        "--source", default=None,
        help=(
            "Local video to loop into the benchmark fixture "
            "(default: test/fixtures/svaf_test.mp4)."
        ),
    )
    parser.add_argument(
        "--output-dir", default=None,
        help="Directory for the fixture and indexes (default: a temp dir).",
    )
    parser.add_argument(
        "--fixture-ms", type=int, default=720_000,
        help="Target fixture duration in ms (default: 720000 = 12 min).",
    )
    parser.add_argument(
        "--skip-deep", action="store_true",
        help="Skip the deep and deep+sound ingest measurements.",
    )
    args = parser.parse_args(argv)
    output_dir = (
        Path(args.output_dir) if args.output_dir
        else Path(tempfile.mkdtemp(prefix="svaf_bench_fastread_"))
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    source_input = Path(args.source).resolve() if args.source else DEFAULT_SOURCE
    fixture = make_long_fixture(
        output_dir, source=source_input, target_ms=args.fixture_ms
    )
    result = run_bench(
        fixture, output_dir=output_dir, include_deep=not args.skip_deep
    )
    result["fixture"] = {
        "path": str(fixture),
        "source": str(source_input),
        "target_ms": args.fixture_ms,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
