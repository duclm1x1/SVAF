"""Generate a deterministic synthetic video + truth metadata for SVAF tests.

Three hard-cut segments, Vietnamese on-screen text (đ and tone pairs), a
tone/silence audio track, and a truth JSON. No speech model is required.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


def _font_arg() -> str:
    if os.name == "nt":
        return "font=Arial"
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ):
        if Path(candidate).exists():
            return f"fontfile={candidate}"
    return "font=sans"


def _run(command: list, cwd: Path) -> None:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr[-1000:]}")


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
    for name, text in (
        ("text0.txt", "Tổng quan đảo"),
        ("text1.txt", "Giá 200.000đ\nma má mà"),
    ):
        path = out_dir / name
        path.write_text(text, encoding="utf-8")
        text_files.append(path)

    video = out_dir / "synthetic.mp4"
    font = _font_arg()
    filter_complex = (
        f"[0:v]drawtext={font}:textfile={text_files[0].name}:"
        "fontcolor=white:fontsize=24:x=10:y=10[v0];"
        f"[1:v]drawtext={font}:textfile={text_files[1].name}:"
        "fontcolor=white:fontsize=22:x=10:y=10[v1];"
        "[2:v]null[v2];"
        "[v0][v1][v2]concat=n=3:v=1:a=0[out]"
    )
    _run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=0x1E3A8A:s=320x180:r=10:d={seg_s}",
            "-f", "lavfi", "-i", f"color=c=0x9A3412:s=320x180:r=10:d={seg_s}",
            "-f", "lavfi", "-i", f"color=c=0x303030:s=320x180:r=10:d={seg_s}",
            "-filter_complex", filter_complex,
            "-map", "[out]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-t", str(duration_s), str(video),
        ],
        out_dir,
    )

    wav = out_dir / "synthetic.wav"
    _run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seg_s}:sample_rate=16000",
            "-f", "lavfi", "-i", f"anullsrc=r=16000:cl=mono:d={seg_s}",
            "-f", "lavfi", "-i", f"sine=frequency=660:duration={seg_s}:sample_rate=16000",
            "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[a]",
            "-map", "[a]", "-c:a", "pcm_s16le", str(wav),
        ],
        out_dir,
    )

    final = out_dir / "synthetic_final.mp4"
    _run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video), "-i", str(wav),
            "-c:v", "copy", "-c:a", "aac", "-shortest", str(final),
        ],
        out_dir,
    )
    os.replace(final, video)

    truth = {
        "duration_ms": duration_ms,
        "cuts": [0, seg_ms, 2 * seg_ms],
        "texts": [
            {"t_start_ms": 0, "t_end_ms": seg_ms, "text": "Tổng quan đảo"},
            {"t_start_ms": seg_ms, "t_end_ms": 2 * seg_ms,
             "text": "Giá 200.000đ\nma má mà"},
        ],
        "speech": [],
        "audio_tones": [[0, seg_ms], [2 * seg_ms, duration_ms]],
        "silence": [[seg_ms, 2 * seg_ms]],
        "source": "synthetic",
        "notes": "Tone/silence audio; speech-like ASR is a Phase 2 extension.",
    }
    (out_dir / "truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return truth

