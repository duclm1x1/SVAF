import json
import shutil

import pytest

import svaf_cli
import svaf_ingest
from svaf_extract import OcrTaskResult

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
        svaf_ingest, "ocr_shots",
        lambda _path, tasks, **_k: [
            OcrTaskResult([{
                "t_ms": shot.start_ms + 100, "text": "SCENE", "confidence": 0.9,
                "engine": "fake", "bbox": None,
            }]) for shot, _frames in tasks
        ],
    )

    code = svaf_cli.main([
        "ingest-v2", str(sample_video), "--output-dir", str(tmp_path),
        "--profile", "fast", "--skip-vision", "--deep",
    ])
    captured = capsys.readouterr()

    assert code == 0
    result = json.loads(captured.out)  # whole stdout, not the last line
    assert result["status"] == "success"
    assert result["profile"] == "fast"
    assert result["json_path"]
    assert captured.err == ""
    assert (tmp_path / "svaf_test.svaf").exists()


@needs_ffmpeg
def test_cli_vision_manifest_and_replay(
    tmp_path, monkeypatch, capsys, sample_video
):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(
        svaf_ingest, "ocr_shots",
        lambda _path, tasks, **_k: [
            OcrTaskResult([{
                "t_ms": shot.start_ms + 100, "text": "OCR", "confidence": 0.9,
                "engine": "fake", "bbox": None,
            }]) for shot, _frames in tasks
        ],
    )

    code = svaf_cli.main([
        "vision-manifest", str(sample_video), "--output-dir", str(tmp_path),
        "--frames-per-shot", "1",
    ])
    manifest_result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert manifest_result["frames"] == manifest_result["shots"]
    manifest = json.loads(
        open(manifest_result["manifest_path"], encoding="utf-8").read()
    )

    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({
        "model": "agent-test",
        "frames": [{
            "t_ms": manifest["frames"][0]["t_ms"],
            "description": "a frame from the agent",
            "tags": ["test"],
            "onscreen_text": [],
            "motion_intensity": 0.1,
        }],
    }), encoding="utf-8")

    code = svaf_cli.main([
        "ingest-v2", str(sample_video), "--output-dir", str(tmp_path),
        "--profile", "fast", "--vision-replay", str(replay), "--deep",
    ])
    result = json.loads(capsys.readouterr().out)

    assert code == 0
    assert result["vision_provider"] == "agent-replay"
    assert result["vision_frames"] == 1


@needs_ffmpeg
def test_cli_ingest_v2_defaults_to_read_depth(
    tmp_path, monkeypatch, capsys, sample_video
):
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    code = svaf_cli.main([
        "ingest-v2", str(sample_video), "--output-dir", str(tmp_path),
        "--skip-vision",
    ])
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["depth"] == "read"
