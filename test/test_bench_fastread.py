import shutil

import pytest

from svaf_bench_fastread import make_long_fixture, run_bench

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_make_long_fixture_reaches_target_duration(tmp_path, sample_video):
    out = make_long_fixture(tmp_path, source=sample_video, target_ms=18_000)
    from online_reader import get_video_info

    duration = get_video_info(str(out))["duration_ms"]
    assert 17_000 <= duration <= 19_500
