"""Tests for online_reader yt-dlp discovery."""

import os
import sys
import tempfile
from pathlib import Path

import pytest

import online_reader


def test_yt_dlp_command_prefers_path(monkeypatch):
    monkeypatch.setattr(
        online_reader.shutil,
        "which",
        lambda name: "C:/tools/yt-dlp.exe" if name == "yt-dlp" else None,
    )
    assert online_reader._yt_dlp_command() == ["C:/tools/yt-dlp.exe"]


def test_yt_dlp_command_falls_back_to_venv_executable(monkeypatch):
    monkeypatch.setattr(online_reader.shutil, "which", lambda name: None)
    exe_name = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
    expected = os.path.join(os.path.dirname(sys.executable), exe_name)
    seen = []
    monkeypatch.setattr(
        online_reader.os.path,
        "exists",
        lambda path: seen.append(path) or path == expected,
    )
    assert online_reader._yt_dlp_command() == [expected]
    assert seen == [expected]


def test_yt_dlp_command_falls_back_to_module(monkeypatch):
    monkeypatch.setattr(online_reader.shutil, "which", lambda name: None)
    monkeypatch.setattr(online_reader.os.path, "exists", lambda path: False)
    monkeypatch.setattr(
        online_reader.importlib.util,
        "find_spec",
        lambda name: object() if name == "yt_dlp" else None,
    )
    assert online_reader._yt_dlp_command() == [sys.executable, "-m", "yt_dlp"]


def test_yt_dlp_command_missing_raises(monkeypatch):
    monkeypatch.setattr(online_reader.shutil, "which", lambda name: None)
    monkeypatch.setattr(online_reader.os.path, "exists", lambda path: False)
    monkeypatch.setattr(online_reader.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(RuntimeError, match="yt-dlp not found"):
        online_reader._yt_dlp_command()


def test_download_social_uses_resolved_command(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        out = cmd[cmd.index("-o") + 1]
        with open(out, "wb") as handle:
            handle.write(b"video")

        class Result:
            returncode = 0
            stderr = ""

        return Result()

    monkeypatch.setattr(online_reader, "_yt_dlp_command", lambda: ["C:/tools/yt-dlp.exe"])
    monkeypatch.setattr(
        online_reader.shutil,
        "which",
        lambda name: "C:/Program Files/nodejs/node.exe" if name == "node" else None,
    )
    monkeypatch.setattr(
        online_reader, "cookies_file_for", lambda url: Path("C:/fake/cookies.txt")
    )
    monkeypatch.setattr(online_reader.subprocess, "run", fake_run)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(tmp_path))

    path, is_temp = online_reader._download_social("https://example.com/watch?v=1")

    assert is_temp is True
    assert path == str(tmp_path / "video.mp4")
    assert seen["cmd"][0] == "C:/tools/yt-dlp.exe"
    assert seen["cmd"][-1] == "https://example.com/watch?v=1"
    assert "--merge-output-format" in seen["cmd"]
    assert "--js-runtimes" in seen["cmd"]
    assert seen["cmd"][seen["cmd"].index("--js-runtimes") + 1] == "node"
    assert "--cookies" in seen["cmd"]
    assert seen["cmd"][seen["cmd"].index("--cookies") + 1] == "C:\\fake\\cookies.txt" or seen["cmd"][seen["cmd"].index("--cookies") + 1] == "C:/fake/cookies.txt"


def test_download_social_omits_cookies_without_file(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        out = cmd[cmd.index("-o") + 1]
        with open(out, "wb") as handle:
            handle.write(b"video")

        class Result:
            returncode = 0
            stderr = ""

        return Result()

    monkeypatch.setattr(online_reader, "_yt_dlp_command", lambda: ["C:/tools/yt-dlp.exe"])
    monkeypatch.setattr(online_reader.shutil, "which", lambda name: None)
    monkeypatch.setattr(online_reader, "cookies_file_for", lambda url: None)
    monkeypatch.setattr(online_reader.subprocess, "run", fake_run)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(tmp_path))

    online_reader._download_social("https://example.com/watch?v=3")
    assert "--cookies" not in seen["cmd"]


def test_cookies_file_for_env_platform_and_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(online_reader, "COOKIES_DIR", tmp_path)
    for name in ("SVAF_COOKIES_FILE", "SVAF_COOKIES_YOUTUBE"):
        monkeypatch.delenv(name, raising=False)

    assert online_reader.platform_for_url("https://www.youtube.com/watch?v=1") == "youtube"
    assert online_reader.platform_for_url("https://x.com/NASA") == "twitter"
    assert online_reader.cookies_file_for("https://www.youtube.com/watch?v=1") is None

    yt = tmp_path / "youtube.txt"
    yt.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    assert online_reader.cookies_file_for("https://www.youtube.com/watch?v=1") == yt.resolve()

    generic = tmp_path / "cookies.txt"
    generic.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    assert online_reader.cookies_file_for("https://vimeo.com/1") == generic.resolve()

    explicit = tmp_path / "explicit.txt"
    explicit.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    monkeypatch.setenv("SVAF_COOKIES_YOUTUBE", str(explicit))
    assert online_reader.cookies_file_for("https://youtu.be/abc") == explicit.resolve()

    monkeypatch.setenv("SVAF_COOKIES_FILE", str(explicit))
    assert online_reader.cookies_file_for("https://vimeo.com/1") == explicit.resolve()

    with pytest.raises(RuntimeError, match="not found"):
        online_reader.cookies_file_for(
            "https://www.youtube.com/watch?v=1", explicit=str(tmp_path / "missing.txt")
        )
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError, match="empty"):
        online_reader.cookies_file_for("https://www.youtube.com/watch?v=1", explicit=str(empty))


def test_download_social_omits_js_runtime_without_node(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        out = cmd[cmd.index("-o") + 1]
        with open(out, "wb") as handle:
            handle.write(b"video")

        class Result:
            returncode = 0
            stderr = ""

        return Result()

    monkeypatch.setattr(online_reader, "_yt_dlp_command", lambda: ["C:/tools/yt-dlp.exe"])
    monkeypatch.setattr(online_reader.shutil, "which", lambda name: None)
    monkeypatch.setattr(online_reader, "cookies_file_for", lambda url: None)
    monkeypatch.setattr(online_reader.subprocess, "run", fake_run)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(tmp_path))

    online_reader._download_social("https://example.com/watch?v=2")
    assert "--js-runtimes" not in seen["cmd"]
