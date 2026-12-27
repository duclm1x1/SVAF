"""Tests for the vendored video-code-studio bridge (svaf_codevideo)."""

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import svaf_codevideo as cv

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "test" / "fixtures" / "svaf_test.mp4"
SKILL = ROOT / "skills" / "video-code-studio"

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None
    or shutil.which("ffprobe") is None
    or not FIXTURE.is_file(),
    reason="ffmpeg/ffprobe or fixture missing",
)


def test_vendored_skill_is_pinned_and_complete():
    for rel in [
        "SKILL.md",
        "README.md",
        "LICENSE",
        "VENDOR.md",
        "scripts/video_analyzer.py",
        "scripts/analyzer_forensics.py",
        "scripts/analyzer_render.py",
        "scripts/skill_finder.py",
        "data/ecosystem_index.json",
        "data/analyzer_i18n.json",
        "guides/01-video-forensics-pipeline.md",
        "guides/07-open-source-video-ecosystem.md",
    ]:
        assert (SKILL / rel).is_file(), rel
    vendor = (SKILL / "VENDOR.md").read_text(encoding="utf-8")
    assert cv.UPSTREAM_COMMIT in vendor
    assert "https://github.com/zhenbai123/GPT-code-video-skills" in vendor
    assert "MIT" in vendor
    assert cv.UPSTREAM_COMMIT in (SKILL / "VENDOR.md").read_text(encoding="utf-8")


def test_resolve_media_local_projection_and_errors(tmp_path):
    media, cleanup = cv.resolve_media(str(FIXTURE))
    assert Path(media).resolve() == FIXTURE.resolve()
    assert cleanup is None

    projection = tmp_path / "sample.svaf.json"
    projection.write_text(
        json.dumps({"source": {"input": str(FIXTURE)}}), encoding="utf-8"
    )
    media, cleanup = cv.resolve_media(str(projection))
    assert Path(media).resolve() == FIXTURE.resolve()

    with pytest.raises(cv.CodeVideoError) as info:
        cv.resolve_media(str(tmp_path / "missing.mp4"))
    assert info.value.code == "invalid_source"

    empty = tmp_path / "empty.svaf.json"
    empty.write_text("{}", encoding="utf-8")
    with pytest.raises(cv.CodeVideoError) as info:
        cv.resolve_media(str(empty))
    assert info.value.code == "invalid_source"


def test_invalid_language_and_track():
    with pytest.raises(cv.CodeVideoError) as info:
        cv.analyze(str(FIXTURE), lang="xx")
    assert info.value.code == "invalid_language"
    with pytest.raises(cv.CodeVideoError) as info:
        cv.search_ecosystem(track="not-a-track")
    assert info.value.code == "invalid_track"


@needs_ffmpeg
def test_analyze_writes_dossier_viewer_and_metrics(tmp_path):
    result = cv.analyze(str(FIXTURE), tmp_path / "report", lang="en")
    assert result["status"] == "success"
    assert result["schema"] == cv.SCHEMA
    assert result["engine"] == "video-code-studio"
    assert result["clip_count"] == 3
    assert result["duration_s"] == pytest.approx(9.0, abs=0.6)
    assert result["fps"] == pytest.approx(25.0, abs=0.5)
    assert len(result["clips"]) == 3

    first = result["clips"][0]
    for key in (
        "id",
        "start_s",
        "end_s",
        "dur_s",
        "in_frame",
        "out_frame",
        "source_estimate",
        "swatches",
        "tri_frame",
    ):
        assert key in first
    assert first["swatches"] and first["swatches"][0].startswith("#")

    files = result["files"]
    for key in ("dossier", "viewer", "contact_sheet", "analysis_data", "audit_queue"):
        assert files[key], key
        assert Path(files[key]).is_file(), key
    viewer = Path(files["viewer"]).read_text(encoding="utf-8")
    for lang in ("zh-CN", "zh-TW", "English"):
        assert lang in viewer
    dossier = Path(files["dossier"]).read_text(encoding="utf-8")
    assert "svaf_test.mp4" in dossier
    assert "Clips:" in result["digest"]
    assert "svaf_test.mp4" in result["digest"]


@needs_ffmpeg
def test_analyze_accepts_svaf_index(tmp_path):
    import svaf_protocol

    opened = svaf_protocol.open_source(
        FIXTURE, output_dir=tmp_path / "index", perceiver="codevideo-test"
    )
    result = cv.analyze(opened["index"], tmp_path / "report", lang="en")
    assert result["status"] == "success"
    assert Path(result["media"]).resolve() == FIXTURE.resolve()
    assert result["clip_count"] == 3
    assert Path(result["output_dir"]) == (tmp_path / "report").resolve()


def test_resolve_media_index_with_url_resolves_via_online_reader(tmp_path, monkeypatch):
    import sqlite3

    import online_reader
    import svaf_protocol

    opened = svaf_protocol.open_source(
        FIXTURE, output_dir=tmp_path / "idx", perceiver="codevideo-test"
    )
    index = Path(opened["index"])
    with sqlite3.connect(index) as conn:
        conn.execute(
            "update media set path = ? where id = 1",
            ("https://example.com/video.mp4",),
        )
    seen = {}

    def fake_get_ffmpeg_input(url):
        seen["url"] = url
        return str(FIXTURE), False

    monkeypatch.setattr(online_reader, "get_ffmpeg_input", fake_get_ffmpeg_input)
    media, cleanup = cv.resolve_media(str(index))
    assert Path(media).resolve() == FIXTURE.resolve()
    assert cleanup is None
    assert seen["url"] == "https://example.com/video.mp4"


@needs_ffmpeg
def test_inspect_window_creates_grid_and_slow_clip(tmp_path):
    result = cv.inspect_window(
        str(FIXTURE), 1.0, 3.0, output_dir=tmp_path / "out", step=0.5, speed=0.25
    )
    assert result["status"] == "success"
    assert Path(result["grid"]).is_file()
    assert Path(result["grid"]).name == "win_1p0s_3p0s_grid.jpg"
    assert Path(result["slow_motion"]).is_file()
    assert Path(result["highlights"]).is_file()
    with pytest.raises(cv.CodeVideoError) as info:
        cv.inspect_window(str(FIXTURE), 3.0, 1.0, output_dir=tmp_path / "out")
    assert info.value.code == "invalid_window"


def test_compact_digest_shortens_long_pending_audit_list():
    short = "Audit state: auditors=['signal_probe'] | pending=[1, 2, 3]"
    assert cv._compact_digest(short) == short
    long_line = "Audit state: auditors=['signal_probe'] | pending=[" + ", ".join(
        str(i) for i in range(1, 556)
    ) + "]\nClips:"
    compact = cv._compact_digest(long_line)
    assert "pending=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, ... 555 total]" in compact
    assert "555, 554" not in compact
    assert len(compact) < 200
    assert compact.endswith("\nClips:")


def test_search_ecosystem_offline_track():
    result = cv.search_ecosystem("video", track="engines", limit=3, lang="en")
    assert result["status"] == "success"
    index = result["index"]
    assert index["mode"] == "offline"
    assert 1 <= len(index["results"]) <= 3
    assert all(item["track"] == "engines" for item in index["results"])


@needs_ffmpeg
def test_cli_codevideo_analyze_and_search(tmp_path, capsys):
    from svaf_cli import main as cli_main

    out = tmp_path / "cli-report"
    code = cli_main(["codevideo", "analyze", str(FIXTURE), "-o", str(out), "--lang", "en"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "success"
    assert payload["clip_count"] == 3
    assert (out / "DOSSIER.md").is_file()
    assert (out / "viewer.html").is_file()

    code = cli_main(["codevideo", "digest", str(out), "--lang", "en"])
    assert code == 0
    digest_payload = json.loads(capsys.readouterr().out)
    assert "Clips:" in digest_payload["digest"]

    code = cli_main(["codevideo", "search", "video", "--track", "engines", "-n", "2", "--lang", "en"])
    assert code == 0
    search_payload = json.loads(capsys.readouterr().out)
    assert search_payload["status"] == "success"
    assert len(search_payload["index"]["results"]) == 2

    code = cli_main(["codevideo", "analyze", str(tmp_path / "nope.mp4")])
    assert code == 2
    error_payload = json.loads(capsys.readouterr().out)
    assert error_payload["status"] == "error"
    assert error_payload["code"] == "invalid_source"


@needs_ffmpeg
def test_mcp_codevideo_tools(tmp_path):
    from mcp.client import Client

    import svaf_mcp_server

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            listed = await client.list_tools()
            names = {tool.name for tool in listed.tools}
            searched = await client.call_tool(
                "svaf_codevideo_search",
                {"query": "video", "track": "engines", "limit": 2, "lang": "en"},
            )
            analyzed = await client.call_tool(
                "svaf_codevideo_analyze",
                {"source": str(FIXTURE), "output_dir": str(tmp_path / "mcp"), "lang": "en"},
            )
            return names, searched, analyzed

    names, searched, analyzed = asyncio.run(scenario())
    assert "svaf_codevideo_analyze" in names
    assert "svaf_codevideo_search" in names
    assert len(names) == 37
    search_doc = json.loads(searched.content[0].text)
    assert search_doc["status"] == "success"
    assert search_doc["index"]["mode"] == "offline"
    analyze_doc = json.loads(analyzed.content[0].text)
    assert analyze_doc["status"] == "success"
    assert analyze_doc["clip_count"] == 3
    assert analyze_doc["files"]["dossier"]
