import json
import shutil

import pytest

from svaf_bench_v4 import main, run_bench

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_run_bench_measures_protocol_on_fixture(tmp_path, sample_video):
    result = run_bench(sample_video, output_dir=tmp_path / "bench", label="fixture")

    assert result["label"] == "fixture"
    assert result["duration_ms"] > 0
    assert result["source"].endswith("svaf_test.mp4")

    cold = result["open_cold"]
    warm = result["open_warm"]
    assert cold["created"] is True
    assert warm["created"] is False
    assert cold["wall_ms"] >= 0 and warm["wall_ms"] >= 0
    assert cold["ffprobe_launches"] >= 1
    assert cold["ffmpeg_launches"] >= 1
    assert cold["shots"] > 0 and warm["run_id"] > cold["run_id"]

    brief = result["map_brief"]
    rich = result["map_rich"]
    for measured in (brief, rich):
        assert measured["wall_ms"] >= 0
        assert measured["ffmpeg_launches"] == 0
        assert measured["ffprobe_launches"] == 0
        assert measured["text_chars"] > 0
        assert measured["text_tokens_est"] == measured["text_chars"] // 4
        assert measured["images"] >= 1
        assert measured["image_bytes"] > 0
    assert rich["text_chars"] >= brief["text_chars"]

    points = result["frames_points"]
    assert points["mode"] == "frames"
    assert points["items"] == 4
    assert len(points["points_ms"]) == 4
    assert points["ffmpeg_launches"] >= 1
    assert points["image_bytes"] > 0

    sheet = result["frames_sheet"]
    assert sheet["mode"] == "sheet"
    assert sheet["items"] >= 1
    assert sheet["ffmpeg_launches"] >= 1
    assert sheet["image_bytes"] > 0


@needs_ffmpeg
def test_cli_emits_json_for_one_source(tmp_path, sample_video, capsys):
    code = main([
        "--source", f"fixture={sample_video}",
        "--output-dir", str(tmp_path / "cli"),
        "--question", "What happens?",
    ])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == "svaf-bench-v4/1"
    assert len(payload["results"]) == 1
    assert payload["results"][0]["label"] == "fixture"
