"""
SVAF Online Video Reader
Detects URL type and resolves to FFmpeg-compatible input source.
Supports: Facebook, YouTube, TikTok, Twitter, HLS, DASH, direct HTTP.
"""

import importlib.util
import os
import re
import subprocess
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import urlparse
from typing import Literal


COOKIES_DIR = Path(__file__).resolve().parent.parent / "cookies"

PLATFORM_HOSTS = {
    "youtube": ("youtube.com", "youtu.be", "m.youtube.com"),
    "facebook": ("facebook.com", "fb.watch", "m.facebook.com"),
    "instagram": ("instagram.com", "instagr.am"),
    "reddit": ("reddit.com", "v.redd.it"),
    "twitter": ("twitter.com", "x.com", "t.co"),
    "tiktok": ("tiktok.com", "vm.tiktok.com"),
    "pinterest": ("pinterest.com", "pin.it"),
}

SOCIAL_DOMAINS = {
    "facebook.com", "fb.watch", "m.facebook.com",
    "youtube.com", "youtu.be", "m.youtube.com",
    "tiktok.com", "vm.tiktok.com",
    "twitter.com", "x.com", "t.co",
    "instagram.com", "instagr.am",
    "reddit.com", "v.redd.it",
    "twitch.tv",
    "vimeo.com",
    "dailymotion.com",
}

SourceType = Literal["local", "social", "hls", "dash", "direct"]


def detect_type(url: str) -> SourceType:
    if not url.startswith(("http://", "https://")):
        return "local"
    parsed = urlparse(url)
    domain = parsed.netloc.lstrip("www.").lower()
    if domain in SOCIAL_DOMAINS:
        return "social"
    path = parsed.path.lower()
    if path.endswith(".m3u8"):
        return "hls"
    if path.endswith(".mpd"):
        return "dash"
    return "direct"


def get_ffmpeg_input(url: str) -> tuple[str, bool]:
    """Resolve URL to FFmpeg-compatible input.
    Returns (path_or_url, is_temp_file).
    Caller must delete temp file when is_temp_file=True.
    """
    src_type = detect_type(url)
    if src_type == "local":
        return url, False
    if src_type == "social":
        return _download_social(url)
    # HLS, DASH, direct — FFmpeg handles natively
    return url, False


def _yt_dlp_command() -> list[str]:
    """Return the command prefix for yt-dlp.

    Prefers an executable on PATH, then the one installed next to the running
    interpreter (venv Scripts/bin), then the importable ``yt_dlp`` module.
    """
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    candidate = os.path.join(
        os.path.dirname(sys.executable),
        "yt-dlp.exe" if os.name == "nt" else "yt-dlp",
    )
    if os.path.exists(candidate):
        return [candidate]
    if importlib.util.find_spec("yt_dlp") is not None:
        return [sys.executable, "-m", "yt_dlp"]
    raise RuntimeError("yt-dlp not found. Run: pip install yt-dlp")


def platform_for_url(url: str) -> str | None:
    """Return the cookie-platform name for a URL (``youtube``, ``reddit``...)."""
    host = urlparse(url).netloc.lower().removeprefix("www.")
    for platform, hosts in PLATFORM_HOSTS.items():
        if any(host == item or host.endswith("." + item) for item in hosts):
            return platform
    return None


def _checked_cookie_path(path: Path) -> Path:
    if not path.is_file():
        raise RuntimeError(f"cookie file not found: {path}")
    if path.stat().st_size == 0:
        raise RuntimeError(f"cookie file is empty: {path}")
    return path.resolve()


def cookies_file_for(url: str, *, explicit: str | None = None) -> Path | None:
    """Resolve a Netscape cookie file for ``url`` (path only; never logs values).

    Order: ``explicit`` → ``SVAF_COOKIES_<PLATFORM>`` → ``SVAF_COOKIES_FILE`` →
    ``<repo>/cookies/<platform>.txt`` → ``<repo>/cookies/cookies.txt``.
    Missing/empty explicit or env paths raise ``RuntimeError``; auto-discovered
    files are used only when present.
    """
    platform = platform_for_url(url)
    chosen = explicit
    if not chosen and platform:
        chosen = os.environ.get(f"SVAF_COOKIES_{platform.upper()}")
    if not chosen:
        chosen = os.environ.get("SVAF_COOKIES_FILE")
    if chosen:
        return _checked_cookie_path(Path(chosen).expanduser())
    candidates = []
    if platform:
        candidates.append(COOKIES_DIR / f"{platform}.txt")
    candidates.append(COOKIES_DIR / "cookies.txt")
    for candidate in candidates:
        if candidate.is_file():
            return _checked_cookie_path(candidate)
    return None


def _download_social(url: str) -> tuple[str, bool]:
    """Download social media video to temp file with merged audio+video."""
    import tempfile
    command = _yt_dlp_command()

    tmp_dir = tempfile.mkdtemp(prefix="svaf_")
    tmp_path = os.path.join(tmp_dir, "video.mp4")

    cmd = [
        *command,
        "-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
        "--merge-output-format", "mp4",
        "--no-playlist",
        "-o", tmp_path,
    ]
    # YouTube now needs a JavaScript runtime to solve its challenges (yt-dlp EJS).
    if shutil.which("node"):
        cmd += ["--js-runtimes", "node"]
    cookie_file = cookies_file_for(url)
    if cookie_file is not None:
        cmd += ["--cookies", str(cookie_file)]
    cmd.append(url)
    print(f"[SVAF][online] Downloading via yt-dlp...", file=sys.stderr)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp failed: {result.stderr.strip()[-300:]}")

    if not os.path.exists(tmp_path):
        # yt-dlp may have named it differently
        files = [f for f in os.listdir(tmp_dir) if f.endswith((".mp4", ".mkv", ".webm"))]
        if not files:
            raise RuntimeError(f"yt-dlp produced no output file in {tmp_dir}")
        tmp_path = os.path.join(tmp_dir, files[0])

    size_mb = os.path.getsize(tmp_path) / 1_048_576
    print(f"[SVAF][online] Downloaded: {size_mb:.1f}MB → {tmp_path}", file=sys.stderr)
    return tmp_path, True


def get_duration_ms(ffmpeg_input: str) -> int:
    """Probe video duration using ffprobe. Returns milliseconds."""
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe not found. Install FFmpeg.")

    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        ffmpeg_input,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        return 0
    data = json.loads(result.stdout)
    duration_s = float(data.get("format", {}).get("duration", 0))
    return int(duration_s * 1000)


def get_video_info(ffmpeg_input: str) -> dict:
    """Return basic video metadata."""
    if not shutil.which("ffprobe"):
        return {}
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        ffmpeg_input,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        return {}
    data = json.loads(result.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), {})
    return {
        "duration_ms": int(float(fmt.get("duration", 0)) * 1000),
        "size_bytes": int(fmt.get("size", 0)) or None,
        "format_name": fmt.get("format_name", ""),
        "has_audio": bool(audio_stream),
        "has_video": bool(video_stream),
        "width": video_stream.get("width"),
        "height": video_stream.get("height"),
        "codec": video_stream.get("codec_name"),
    }
