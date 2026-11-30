import json
import shutil

import pytest

import svaf_cli
import svaf_ingest

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_cli_ingest_v2_stdout_is_one_json_document(
    tmp_path, monkeypatch, capsys, sample_video
):
    monkeypatch.setattr(
        svaf_ingest, "transcribe_words",
        lambda *_a, **_k: [{
            "t_start_ms": 1000, "t_end_ms": 1500, "text": "xin chào",
            "confidence": 0.9, "language": "vi",
        }],
    )
    monkeypatch.setattr(
        svaf_ingest, "ocr_shot",
        lambda _path, shot, frames=1: [{
            "t_ms": shot.start_ms + 100, "text": "SCENE", "confidence": 0.9,
            "engine": "fake", "bbox": None,
        }],
    )

    code = svaf_cli.main([
        "ingest-v2", str(sample_video), "--output-dir", str(tmp_path),
        "--profile", "fast", "--skip-vision",
    ])
    captured = capsys.readouterr()

    assert code == 0
    result = json.loads(captured.out)  # whole stdout, not the last line
    assert result["status"] == "success"
    assert result["profile"] == "fast"
    assert result["json_path"]
    assert captured.err == ""
    assert (tmp_path / "svaf_test.svaf").exists()
