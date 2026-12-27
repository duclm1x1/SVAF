"""SVAF bridge to the vendored Video Code Studio skill (GPT-code-video-skills).

Upstream: https://github.com/zhenbai123/GPT-code-video-skills (MIT), pinned in
``skills/video-code-studio/VENDOR.md``. The skill's analyzer is stdlib-only
(plus ffmpeg/ffprobe); this module resolves SVAF sources (video path, URL,
``.svaf`` index or ``.svaf.json`` projection) and exposes its CLI results as
plain dicts for ``svaf codevideo ...`` and the MCP tools.

No model calls are made here.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = Path(
    os.environ.get("SVAF_CODEVIDEO_DIR") or (ROOT / "skills" / "video-code-studio")
)
ANALYZER = SKILL_DIR / "scripts" / "video_analyzer.py"
FINDER = SKILL_DIR / "scripts" / "skill_finder.py"
UPSTREAM_REPO = "https://github.com/zhenbai123/GPT-code-video-skills"
UPSTREAM_COMMIT = "7121f95bd0263069c0042e6fc35d5059f602c75e"
DEFAULT_LANG = "en"
SCHEMA = "svaf-codevideo/1"
TRACKS = (
    "engines",
    "motion",
    "promo",
    "explainer",
    "editing",
    "shorts",
    "animation",
    "audio_avatar",
)
LANGS = ("zh-CN", "zh-TW", "en", "es", "ru", "ja")


class CodeVideoError(RuntimeError):
    """Raised when the vendored analyzer fails or a source cannot be resolved."""

    def __init__(self, message: str, code: str = "codevideo_error") -> None:
        super().__init__(message)
        self.code = code


def _default_output_root() -> Path:
    override = os.environ.get("SVAF_OUTPUT_DIR")
    return Path(override) if override else ROOT / "output"


def default_output_dir(source: str) -> Path:
    raw = str(source).split("?", 1)[0]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(raw).stem).strip("._") or "source"
    return _default_output_root() / "codevideo" / stem


def resolve_media(source: str) -> tuple[str, str | None]:
    """Return ``(media_path, temp_dir_to_clean)`` for a SVAF-style source.

    Accepts a local video, an http(s) URL (resolved by ``online_reader``), a
    ``.svaf`` SQLite index (uses its stored media path) or a ``.svaf.json``
    projection (uses ``source.input``).
    """
    text = str(source or "").strip()
    if not text:
        raise CodeVideoError("source is empty", "invalid_source")
    if text.startswith(("http://", "https://")):
        try:
            from online_reader import get_ffmpeg_input

            media, is_temp = get_ffmpeg_input(text)
        except Exception as exc:  # noqa: BLE001 - surface as typed error
            raise CodeVideoError(f"could not resolve URL: {exc}", "invalid_source") from exc
        return str(media), (str(Path(media).parent) if is_temp else None)

    path = Path(text).expanduser()
    if not path.is_file():
        raise CodeVideoError(f"source not found: {path}", "invalid_source")
    suffix = path.suffix.lower()
    if suffix == ".svaf":
        try:
            from svaf_store import SVAFStore

            with SVAFStore.open(path) as store:
                media = str((store.media or {}).get("path") or "")
        except Exception as exc:  # noqa: BLE001
            raise CodeVideoError(
                f"could not read .svaf index {path}: {exc}", "invalid_source"
            ) from exc
        if not media:
            raise CodeVideoError(
                f".svaf index has no media path: {path}", "invalid_source"
            )
        if media.startswith(("http://", "https://")):
            return resolve_media(media)
        if not Path(media).is_file():
            raise CodeVideoError(
                f".svaf index has no readable media path: {path}", "invalid_source"
            )
        return media, None
    if suffix == ".json":
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CodeVideoError(
                f"could not read projection {path}: {exc}", "invalid_source"
            ) from exc
        input_value = ((doc.get("source") or {}).get("input")) if isinstance(doc, dict) else None
        if not input_value:
            raise CodeVideoError(
                f"projection has no source.input: {path}", "invalid_source"
            )
        return resolve_media(str(input_value))
    return str(path.resolve()), None


def _lang(lang: str | None) -> str:
    value = (lang or os.environ.get("SVAF_CODEVIDEO_LANG") or DEFAULT_LANG).strip()
    if value not in LANGS:
        raise CodeVideoError(
            f"unsupported lang {value!r}; expected one of {', '.join(LANGS)}",
            "invalid_language",
        )
    return value


def _run_script(script: Path, args: list[str], *, timeout: float) -> subprocess.CompletedProcess:
    if not script.is_file():
        raise CodeVideoError(
            f"vendored skill script missing: {script}", "skill_missing"
        )
    command = [sys.executable, str(script), *args]
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=str(SKILL_DIR),
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise CodeVideoError(
            f"video-code-studio timed out after {timeout:g}s", "timeout"
        ) from exc


def _detail(proc: subprocess.CompletedProcess) -> str:
    return ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()[-600:]


def _require_ok(proc: subprocess.CompletedProcess, what: str) -> None:
    if proc.returncode != 0:
        raise CodeVideoError(f"{what} failed ({proc.returncode}): {_detail(proc)}")


def _file_or_none(path: Path) -> str | None:
    return str(path) if path.is_file() else None


_PENDING_RE = re.compile(r"(pending=\[)([^\]]*)(\])")


def _compact_digest(text: str) -> str:
    """Shorten the upstream ``pending=[1, 2, ...]`` audit list on long videos."""
    def repl(match: re.Match) -> str:
        items = [item.strip() for item in match.group(2).split(",") if item.strip()]
        if len(items) <= 12:
            return match.group(0)
        head = ", ".join(items[:10])
        return f"{match.group(1)}{head}, ... {len(items)} total{match.group(3)}"

    return _PENDING_RE.sub(repl, text)


def digest(output_dir: str | Path, *, lang: str | None = None) -> str:
    """Run the vendored analyzer's compact ``digest`` on an analyze output dir."""
    out = Path(output_dir).expanduser()
    if not (out / "analysis_data.json").is_file():
        raise CodeVideoError(
            f"analysis_data.json not found in {out}; run analyze first",
            "invalid_output",
        )
    proc = _run_script(
        ANALYZER, ["digest", str(out), "--lang", _lang(lang)], timeout=120
    )
    _require_ok(proc, "video-code-studio digest")
    return proc.stdout.strip()


def _summarize(
    data: dict,
    out: Path,
    *,
    digest_text: str,
    lang: str,
    source: str,
    media: str,
) -> dict:
    meta = data.get("meta") or {}
    audio = data.get("audio") or {}
    clips: list[dict] = []
    for clip in data.get("clips") or []:
        estimate = clip.get("estimate") or {}
        metrics = clip.get("metrics") or {}
        frames = clip.get("frames") or {}
        clips.append({
            "id": clip.get("id"),
            "start_s": clip.get("start"),
            "end_s": clip.get("end"),
            "dur_s": clip.get("dur"),
            "in_frame": clip.get("in_frame"),
            "out_frame": clip.get("out_frame"),
            "source_estimate": estimate.get("source"),
            "confidence": estimate.get("confidence"),
            "needs_visual_audit": estimate.get("needs_visual_audit"),
            "dup_ratio": metrics.get("dup_ratio"),
            "flatness": metrics.get("flatness"),
            "palette_count": metrics.get("palette_count"),
            "swatches": metrics.get("swatches"),
            "tri_frame": frames.get("tri"),
        })
    files = {
        "dossier": _file_or_none(out / "DOSSIER.md"),
        "viewer": _file_or_none(out / "viewer.html"),
        "contact_sheet": _file_or_none(out / "contact_sheet.jpg"),
        "waveform": _file_or_none(out / "waveform.png"),
        "analysis_data": _file_or_none(out / "analysis_data.json"),
        "audit_queue": _file_or_none(out / "audit_queue.json"),
        "audit_notes": _file_or_none(out / "audit_notes.json"),
        "analysis_dir": str(out / "analysis") if (out / "analysis").is_dir() else None,
    }
    return {
        "status": "success",
        "schema": SCHEMA,
        "engine": "video-code-studio",
        "upstream": {"repo": UPSTREAM_REPO, "commit": UPSTREAM_COMMIT},
        "lang": lang,
        "source": str(source),
        "media": media,
        "output_dir": str(out),
        "duration_s": meta.get("duration"),
        "fps": meta.get("fps"),
        "width": meta.get("width"),
        "height": meta.get("height"),
        "has_audio": meta.get("has_audio"),
        "bpm_est": audio.get("bpm_est"),
        "clip_count": len(clips),
        "clips": clips,
        "files": files,
        "digest": _compact_digest(digest_text),
    }


def analyze(
    source: str,
    output_dir: str | Path | None = None,
    *,
    lang: str | None = None,
    cut_sensitivity: float = 0.30,
    min_clip: float = 0.35,
    timeout: float = 1800,
) -> dict:
    """Run shot-by-shot code-video forensics and write DOSSIER/viewer report."""
    language = _lang(lang)
    media, cleanup = resolve_media(source)
    try:
        out = (
            Path(output_dir).expanduser().resolve()
            if output_dir
            else default_output_dir(source).resolve()
        )
        out.mkdir(parents=True, exist_ok=True)
        proc = _run_script(
            ANALYZER,
            [
                "analyze",
                media,
                "-o",
                str(out),
                "--lang",
                language,
                "--cut-sensitivity",
                str(float(cut_sensitivity)),
                "--min-clip",
                str(float(min_clip)),
            ],
            timeout=timeout,
        )
        _require_ok(proc, "video-code-studio analyze")
    finally:
        if cleanup:
            shutil.rmtree(cleanup, ignore_errors=True)
    data_path = out / "analysis_data.json"
    try:
        data = json.loads(data_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CodeVideoError(
            f"analyzer did not write analysis_data.json: {exc}", "invalid_output"
        ) from exc
    return _summarize(
        data,
        out,
        digest_text=digest(out, lang=language),
        lang=language,
        source=source,
        media=media,
    )


def inspect_window(
    source: str,
    start: float,
    end: float,
    *,
    output_dir: str | Path | None = None,
    step: float = 0.1,
    speed: float = 0.25,
    lang: str | None = None,
    timeout: float = 300,
) -> dict:
    """Extract a dense frame grid and slow-motion clip for ``[start, end]``."""
    if end <= start:
        raise CodeVideoError("end must be greater than start", "invalid_window")
    language = _lang(lang)
    media, cleanup = resolve_media(source)
    try:
        out = (
            Path(output_dir).expanduser().resolve()
            if output_dir
            else default_output_dir(source).resolve()
        )
        out.mkdir(parents=True, exist_ok=True)
        proc = _run_script(
            ANALYZER,
            [
                "inspect-window",
                media,
                "-o",
                str(out),
                "--start",
                str(float(start)),
                "--end",
                str(float(end)),
                "--step",
                str(float(step)),
                "--speed",
                str(float(speed)),
            ],
            timeout=timeout,
        )
        _require_ok(proc, "video-code-studio inspect-window")
    finally:
        if cleanup:
            shutil.rmtree(cleanup, ignore_errors=True)
    tag = f"{start:.1f}s_{end:.1f}s".replace(".", "p")
    window_dir = out / "window_clips"
    return {
        "status": "success",
        "schema": SCHEMA,
        "engine": "video-code-studio",
        "source": str(source),
        "output_dir": str(out),
        "start_s": float(start),
        "end_s": float(end),
        "step_s": float(step),
        "speed": float(speed),
        "grid": _file_or_none(window_dir / f"win_{tag}_grid.jpg"),
        "slow_motion": _file_or_none(window_dir / f"win_{tag}_slow.mp4"),
        "highlights": _file_or_none(out / "analysis" / "highlights.md"),
        "stdout": proc.stdout.strip(),
    }


def search_ecosystem(
    query: str | None = None,
    *,
    track: str | None = None,
    live: bool = False,
    min_stars: int = 0,
    limit: int = 20,
    lang: str | None = None,
    timeout: float = 120,
) -> dict:
    """Search the skill's curated 8-track open-source video index (optionally GitHub live)."""
    language = _lang(lang)
    if track and track not in TRACKS:
        raise CodeVideoError(
            f"unknown track {track!r}; expected one of {', '.join(TRACKS)}",
            "invalid_track",
        )
    args = ["--format", "json", "--lang", language, "-n", str(int(limit))]
    if track:
        args += ["-t", track]
    if query:
        args += ["-q", str(query)]
    if live:
        args += ["--live", "--min-stars", str(int(min_stars))]
    proc = _run_script(FINDER, args, timeout=timeout)
    _require_ok(proc, "video-code-studio search")
    try:
        parsed = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise CodeVideoError(
            f"skill_finder returned non-JSON output: {proc.stdout.strip()[-300:]}",
            "invalid_output",
        ) from exc
    return {
        "status": "success",
        "schema": SCHEMA,
        "engine": "video-code-studio",
        "lang": language,
        "track": track,
        "query": query or "",
        "live": bool(live),
        "index": parsed,
    }
