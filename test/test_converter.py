import shutil

import pytest

import svaf_cli
import svaf_pipeline
from svaf_converter import SVAFConverter

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def test_api_key_none_reads_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("SVAF_VISION_API_KEY", "env-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    converter = SVAFConverter("input.mp4", output_dir=tmp_path, api_key=None)

    assert converter.api_key == "env-key"


def test_empty_api_key_stays_disabled(monkeypatch, tmp_path):
    monkeypatch.setenv("SVAF_VISION_API_KEY", "env-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    converter = SVAFConverter("input.mp4", output_dir=tmp_path, api_key="")

    assert converter.api_key == ""


@needs_ffmpeg
def test_cli_skip_vision_never_calls_vision_layer(
    tmp_path, monkeypatch, capsys, sample_video
):
    monkeypatch.setenv("SVAF_VISION_API_KEY", "fake-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("vision layer called despite --skip-vision")

    monkeypatch.setattr(svaf_pipeline, "run_vision_layer", fail_if_called)

    code = svaf_cli.main(
        [
            "ingest",
            str(sample_video),
            "--skip-vision",
            "--output-dir",
            str(tmp_path),
        ]
    )

    assert code == 0
