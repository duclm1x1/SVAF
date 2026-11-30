import importlib.util
import json
import shutil
from pathlib import Path

import pytest

import svaf_cli

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)
needs_ocr = pytest.mark.skipif(
    importlib.util.find_spec("rapidocr") is None, reason="rapidocr not installed"
)


def _run(capsys, argv):
    assert svaf_cli.main(argv) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


@needs_ffmpeg
def test_ingest_cache_and_all_queries(tmp_path, monkeypatch, capsys, sample_video):
    monkeypatch.setattr(svaf_cli, "SVAF_DIR", tmp_path)
    ingest_args = [
        "ingest",
        str(sample_video),
        "--skip-vision",
        "--output-dir",
        str(tmp_path),
    ]

    first = _run(capsys, ingest_args)
    assert first["status"] == "success"
    assert first["scenes"] == 5
    assert first["duration"] == "00:00:09"
    assert first["token_count"] > 0
    assert (tmp_path / "svaf_test.svaf.json").exists()

    second = _run(capsys, ingest_args)
    assert second["status"] == "cached"
    assert second["svaf_path"] == first["svaf_path"]

    svaf_path = first["svaf_path"]
    summary = _run(capsys, ["summarize", svaf_path])
    assert len(summary["scenes"]) == 5
    assert summary["total_events"] == 5

    seek = _run(capsys, ["seek", svaf_path, "4500"])
    assert seek["active_index"] == 2
    assert [event["active"] for event in seek["events"]] == [False, True, False]

    scenes = _run(capsys, ["scenes", svaf_path])
    assert scenes["count"] == 5

    info = _run(capsys, ["info", svaf_path])
    assert info["manifest"]["scenes"] == 5
    assert info["source"]["duration_ms"] == 9000

    prompt = _run(capsys, ["to-prompt", svaf_path, "--json"])
    assert prompt["prompt_block"].startswith("<video_content>")
    assert prompt["prompt_block"].rstrip().endswith("</video_content>")

    listed = _run(capsys, ["list"])
    assert listed["count"] == 1
    assert listed["output_dir"] == str(tmp_path)


@needs_ffmpeg
@needs_ocr
def test_ingest_includes_ocr_text_and_search(tmp_path, monkeypatch, capsys, sample_video):
    monkeypatch.setattr(svaf_cli, "SVAF_DIR", tmp_path)
    result = _run(
        capsys,
        ["ingest", str(sample_video), "--skip-vision", "--output-dir", str(tmp_path)],
    )
    doc = json.loads(Path(result["svaf_path"]).read_text(encoding="utf-8"))

    assert doc["manifest"]["has_onscreen_text"] is True
    assert doc["manifest"]["text_engine"] == "rapidocr"
    assert any(
        "SCENE ONE" in (event.get("text") or {}).get("onscreen", "")
        for event in doc["events"]
    )

    found = _run(capsys, ["search", result["svaf_path"], "SCENE", "--type", "text"])
    assert found["count"] >= 1
    assert all("text" in match["match"] for match in found["matches"])


@needs_ffmpeg
def test_two_videos_with_the_same_stem_do_not_overwrite(tmp_path, monkeypatch, capsys, sample_video):
    monkeypatch.setattr(svaf_cli, "SVAF_DIR", tmp_path)
    first_dir = tmp_path / "a"
    second_dir = tmp_path / "b"
    first_dir.mkdir()
    second_dir.mkdir()
    first_video = first_dir / "same.mp4"
    second_video = second_dir / "same.mp4"
    shutil.copy(sample_video, first_video)
    shutil.copy(sample_video, second_video)

    first = _run(
        capsys,
        ["ingest", str(first_video), "--skip-vision", "--output-dir", str(tmp_path)],
    )
    second = _run(
        capsys,
        ["ingest", str(second_video), "--skip-vision", "--output-dir", str(tmp_path)],
    )

    assert first["status"] == "success"
    assert second["status"] == "success"
    assert first["svaf_path"] != second["svaf_path"]
    assert len(list(tmp_path.glob("*.svaf.json"))) == 2
