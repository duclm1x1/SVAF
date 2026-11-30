import json
import shutil
import subprocess

import pytest

from gen_synthetic import generate

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_synthetic_truth_covers_duration(tmp_path):
    truth = generate(tmp_path, duration_ms=9000)

    assert (tmp_path / "synthetic.mp4").exists()
    assert truth["duration_ms"] == 9000
    assert truth["cuts"] == [0, 3000, 6000]
    assert [item["text"] for item in truth["texts"]] == [
        "Tổng quan đảo",
        "Giá 200.000đ\nma má mà",
    ]
    assert truth["texts"][0]["t_start_ms"] == 0
    assert truth["texts"][1]["t_start_ms"] == 3000
    assert truth["silence"] == [[3000, 6000]]


@needs_ffmpeg
def test_synthetic_video_is_nine_seconds(tmp_path):
    generate(tmp_path, duration_ms=9000)

    result = subprocess.run(
        [
            shutil.which("ffprobe"),
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type",
            "-of",
            "json",
            str(tmp_path / "synthetic.mp4"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert float(data["format"]["duration"]) == pytest.approx(9.0)
    assert any(stream["codec_type"] == "audio" for stream in data["streams"])

