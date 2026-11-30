"""Generate a deterministic synthetic video + truth metadata for SVAF tests.

The video has three hard-cut segments. The first two carry Vietnamese on-screen
text (including đ and a price), the third is a no-text scene. No audio track is
added in this first version; audio/speech simulation is a Phase 2 extension.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def generate(out_dir: Path, *, duration_ms: int = 9000) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if duration_ms % 3 != 0:
        raise ValueError("duration_ms must be divisible by 3")

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not on PATH")

    seg_ms = duration_ms // 3
    seg_s = seg_ms / 1000.0
    duration_s = duration_ms / 1000.0

    text_files = []
    for name, text in (("text0.txt", "Tổng quan đảo"), ("text1.txt", "Giá 200.000đ")):
        path = out_dir / name
        path.write_text(text, encoding="utf-8")
        text_files.append(path)

    video = out_dir / "synthetic.mp4"
    font = "Arial"
    filter_complex = (
        f"[0:v]drawtext=font={font}:textfile={text_files[0].name}:"
        "fontcolor=white:fontsize=24:x=10:y=10[v0];"
        f"[1:v]drawtext=font={font}:textfile={text_files[1].name}:"
        "fontcolor=white:fontsize=24:x=10:y=10[v1];"
        "[2:v]null[v2];"
        "[v0][v1][v2]concat=n=3:v=1:a=0[out]"
    )
    command = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=320x180:rate=10:d={seg_s}",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=320x180:rate=10:d={seg_s}",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x303030:s=320x180:r=10:d={seg_s}",
        "-filter_complex",
        filter_complex,
        "-map",
        "[out]",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-t",
        str(duration_s),
        str(video),
    ]
    result = subprocess.run(
        command,
        cwd=out_dir,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-1000:]}")

    truth = {
        "duration_ms": duration_ms,
        "cuts": [0, seg_ms, 2 * seg_ms],
        "texts": [
            {"t_start_ms": 0, "t_end_ms": seg_ms, "text": "Tổng quan đảo"},
            {"t_start_ms": seg_ms, "t_end_ms": 2 * seg_ms, "text": "Giá 200.000đ"},
        ],
        "speech": [],
        "silence": [[2 * seg_ms, duration_ms]],
        "source": "synthetic",
        "notes": "No audio in v1 harness; audio simulation is a Phase 2 extension.",
    }
    (out_dir / "truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return truth
