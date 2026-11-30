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
def test_cli_ingest_v2(tmp_path, monkeypatch, capsys, sample_video):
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
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    assert code == 0
    assert result["status"] == "success"
    assert result["profile"] == "fast"
    assert (tmp_path / "svaf_test.svaf").exists()
