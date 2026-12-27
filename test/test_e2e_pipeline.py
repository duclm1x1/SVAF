"""Tests for the one-command pipeline: acquire -> ingest-v2 -> codevideo."""

import asyncio
import json
import shutil
from pathlib import Path

import pytest

import svaf_e2e as e2e

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "test" / "fixtures" / "svaf_test.mp4"

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None
    or shutil.which("ffprobe") is None
    or not FIXTURE.is_file(),
    reason="ffmpeg/ffprobe or fixture missing",
)


def test_source_slug():
    assert e2e.source_slug("https://example.com/watch?v=1").startswith("url-")
    assert e2e.source_slug(str(FIXTURE)).startswith("svaf_test-")


def test_acquire_local_and_missing(tmp_path):
    out = tmp_path / "run"
    out.mkdir()
    acquired = e2e._acquire(str(FIXTURE), out)
    assert acquired["kind"] == "local"
    assert acquired["downloaded"] is False
    assert Path(acquired["media"]) == FIXTURE.resolve()
    assert isinstance(acquired["elapsed_ms"], int)

    with pytest.raises(e2e.PipelineError) as info:
        e2e._acquire(str(tmp_path / "missing.mp4"), out)
    assert info.value.code == "invalid_source"
    with pytest.raises(e2e.PipelineError) as info:
        e2e._acquire("   ", out)
    assert info.value.code == "invalid_source"


def test_acquire_url_moves_download_into_media(tmp_path, monkeypatch):
    import online_reader

    dl_dir = tmp_path / "dl_tmp"
    dl_dir.mkdir()
    downloaded = dl_dir / "video.mp4"
    downloaded.write_bytes(b"fake-video-bytes")
    monkeypatch.setattr(online_reader, "detect_type", lambda url: "social")
    monkeypatch.setattr(
        online_reader, "get_ffmpeg_input", lambda url: (str(downloaded), True)
    )
    out = tmp_path / "run"
    out.mkdir()
    acquired = e2e._acquire("https://example.com/watch?v=1", out)
    assert acquired["kind"] == "social"
    assert acquired["downloaded"] is True
    dest = Path(acquired["media"])
    assert dest == (out / "media" / "video.mp4").resolve()
    assert dest.read_bytes() == b"fake-video-bytes"
    assert not dl_dir.exists()
    assert isinstance(acquired["elapsed_ms"], int)


def test_invalid_lang_and_profile_fail_before_work(tmp_path):
    with pytest.raises(e2e.PipelineError) as info:
        e2e.run_pipeline(str(FIXTURE), tmp_path / "a", lang="xx")
    assert info.value.code == "invalid_language"
    with pytest.raises(e2e.PipelineError) as info:
        e2e.run_pipeline(str(FIXTURE), tmp_path / "b", profile="turbo")
    assert info.value.code == "invalid_profile"


@needs_ffmpeg
def test_run_pipeline_fixture_end_to_end(tmp_path):
    out = tmp_path / "run"
    result = e2e.run_pipeline(str(FIXTURE), out, lang="en")
    assert result["status"] == "success"
    assert result["schema"] == "svaf-pipeline/1"
    assert result["output_dir"] == str(out.resolve())
    steps = result["steps"]
    assert set(steps) == {"acquire", "ingest", "codevideo"}
    assert steps["acquire"]["kind"] == "local"
    assert steps["acquire"]["downloaded"] is False
    assert Path(steps["acquire"]["media"]) == FIXTURE.resolve()
    for name in steps:
        assert steps[name]["status"] == "success"
        assert isinstance(steps[name]["elapsed_ms"], int)
        assert steps[name]["elapsed_ms"] >= 0
    assert steps["ingest"]["profile"] == "balanced"
    assert steps["ingest"]["depth"] == "read"
    assert steps["ingest"]["shots"] == 3
    assert steps["ingest"]["duration_ms"] == 9000
    assert steps["codevideo"]["clip_count"] == 3
    assert steps["codevideo"]["source_estimate_counts"] == {"procedural_code": 3}
    assert "Clips:" in steps["codevideo"]["digest"]

    artifacts = result["artifacts"]
    for key in [
        "media",
        "index",
        "projection",
        "codevideo_dir",
        "dossier",
        "viewer",
        "contact_sheet",
        "analysis_data",
        "analysis_dir",
        "audit_queue",
        "audit_notes",
        "pipeline_json",
    ]:
        assert artifacts[key], key
        assert Path(artifacts[key]).exists(), key
    assert artifacts["index"].endswith(".svaf")
    assert artifacts["projection"].endswith(".svaf.json")
    assert artifacts["waveform"] is None

    saved = json.loads((out / "pipeline.json").read_text(encoding="utf-8"))
    assert saved["status"] == "success"
    assert saved["schema"] == "svaf-pipeline/1"
    assert saved["artifacts"]["dossier"] == artifacts["dossier"]
    assert (Path(artifacts["codevideo_dir"]) / "DOSSIER.md").is_file()


@needs_ffmpeg
def test_cli_pipeline_prints_json(tmp_path, capsys):
    from svaf_cli import main as cli_main

    out = tmp_path / "cli"
    code = cli_main(["pipeline", str(FIXTURE), "-o", str(out), "--lang", "en"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "success"
    assert payload["schema"] == "svaf-pipeline/1"
    assert payload["steps"]["ingest"]["shots"] == 3
    assert payload["steps"]["codevideo"]["clip_count"] == 3
    assert Path(payload["artifacts"]["viewer"]).is_file()
    assert (out / "pipeline.json").is_file()


@needs_ffmpeg
def test_mcp_svaf_pipeline_tool(tmp_path):
    from mcp.client import Client

    import svaf_mcp_server

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            listed = await client.list_tools()
            names = {tool.name for tool in listed.tools}
            result = await client.call_tool(
                "svaf_pipeline",
                {
                    "source": str(FIXTURE),
                    "output_dir": str(tmp_path / "mcp"),
                    "lang": "en",
                },
            )
            error = await client.call_tool(
                "svaf_pipeline",
                {"source": str(tmp_path / "missing.mp4")},
            )
            return names, result, error

    names, result, error = asyncio.run(scenario())
    assert "svaf_pipeline" in names
    assert len(names) == 38
    doc = json.loads(result.content[0].text)
    assert doc["status"] == "success"
    assert doc["schema"] == "svaf-pipeline/1"
    assert doc["steps"]["ingest"]["shots"] == 3
    assert doc["steps"]["codevideo"]["clip_count"] == 3
    assert Path(doc["artifacts"]["dossier"]).is_file()
    assert Path(doc["artifacts"]["viewer"]).is_file()
    assert (tmp_path / "mcp" / "pipeline.json").is_file()
    error_doc = json.loads(error.content[0].text)
    assert error_doc["status"] == "error"
    assert error_doc["code"] == "invalid_source"


def test_cli_pipeline_missing_source_returns_typed_error(tmp_path, capsys):
    from svaf_cli import main as cli_main

    code = cli_main(["pipeline", str(tmp_path / "nope.mp4")])
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "error"
    assert payload["code"] == "invalid_source"
