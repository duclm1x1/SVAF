"""End-to-end one-command pipeline: acquire -> ingest-v2 (read) -> codevideo.

``svaf pipeline <source>`` runs the three stages on one video and returns a
single JSON summary (schema ``svaf-pipeline/1``) listing every artifact path.
The same document is written to ``<output_dir>/pipeline.json``.

Stage output locations (default root ``<SVAF_OUTPUT_DIR or repo/output>/pipeline/<slug>``):

- ``media/`` — downloaded media for URL sources (local sources are used in place)
- ``<name>.svaf`` + ``<name>.svaf.json`` — v3 ingest-v2 (depth=read) index
- ``codevideo/`` — DOSSIER.md, viewer.html, contact_sheet.jpg, analysis/*, frames/*

No model calls are made by this pipeline.
"""

from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "svaf-pipeline/1"
DEFAULT_PROFILE = "balanced"
DEFAULT_LANG = "en"


class PipelineError(RuntimeError):
    """Raised when a pipeline stage cannot run or fails."""

    def __init__(self, message: str, code: str = "pipeline_error") -> None:
        super().__init__(message)
        self.code = code


def _default_root() -> Path:
    env = os.environ.get("SVAF_OUTPUT_DIR")
    return (Path(env) if env else ROOT / "output") / "pipeline"


def source_slug(source: str) -> str:
    digest = hashlib.sha1(str(source).encode("utf-8")).hexdigest()[:8]
    if str(source).startswith(("http://", "https://")):
        return f"url-{digest}"
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(str(source)).stem).strip("._") or "source"
    return f"{stem}-{digest}"


def _acquire(source: str, out_dir: Path) -> dict:
    """Resolve ``source`` to a local media file (URLs are downloaded once)."""
    started = time.perf_counter()
    text = str(source or "").strip()
    if not text:
        raise PipelineError("source is empty", "invalid_source")
    if text.startswith(("http://", "https://")):
        from online_reader import detect_type, get_ffmpeg_input

        try:
            kind = detect_type(text)
            media, is_temp = get_ffmpeg_input(text)
        except Exception as exc:  # noqa: BLE001 - typed pipeline error
            raise PipelineError(f"could not acquire URL: {exc}", "acquire_failed") from exc
        media_path = Path(media)
        downloaded = False
        if is_temp:
            dest_dir = out_dir / "media"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"video{media_path.suffix or '.mp4'}"
            try:
                if dest.exists():
                    dest.unlink()
                shutil.move(str(media_path), str(dest))
            finally:
                shutil.rmtree(str(media_path.parent), ignore_errors=True)
            media_path = dest
            downloaded = True
        return {
            "kind": kind,
            "media": str(media_path.resolve()),
            "downloaded": downloaded,
            "elapsed_ms": int(round((time.perf_counter() - started) * 1000)),
        }
    path = Path(text).expanduser()
    if not path.is_file():
        raise PipelineError(f"source not found: {path}", "invalid_source")
    return {
        "kind": "local",
        "media": str(path.resolve()),
        "downloaded": False,
        "elapsed_ms": int(round((time.perf_counter() - started) * 1000)),
    }


def run_pipeline(
    source: str,
    output_dir: str | Path | None = None,
    *,
    lang: str | None = DEFAULT_LANG,
    profile: str = DEFAULT_PROFILE,
    cut_sensitivity: float = 0.30,
    min_clip: float = 0.35,
    codevideo_timeout: float = 1800,
) -> dict:
    """Run acquire -> ingest-v2 (read) -> codevideo analyze on one video."""
    import svaf_codevideo
    from svaf_codevideo import CodeVideoError

    try:
        language = svaf_codevideo._lang(lang)
    except CodeVideoError as exc:
        raise PipelineError(str(exc), exc.code) from exc
    if profile not in ("fast", "balanced", "max"):
        raise PipelineError(f"unknown profile: {profile}", "invalid_profile")

    out = (
        Path(output_dir).expanduser().resolve()
        if output_dir
        else (_default_root() / source_slug(source)).resolve()
    )
    out.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "status": "error",
        "schema": SCHEMA,
        "source": str(source),
        "output_dir": str(out),
        "steps": {},
        "artifacts": {},
    }

    # 1. Acquire
    acquired = _acquire(source, out)
    media = acquired["media"]
    result["steps"]["acquire"] = {"status": "success", **acquired}
    result["artifacts"]["media"] = media

    # 2. Ingest-v2 (depth=read)
    from svaf_ingest import ingest_v2

    started = time.perf_counter()
    try:
        ing = ingest_v2(
            media,
            out,
            profile=profile,
            depth="read",
            asr_mode="local",
            sound=False,
        )
    except Exception as exc:  # noqa: BLE001
        raise PipelineError(f"ingest step failed: {exc}", "ingest_failed") from exc
    if ing.get("status") != "success":
        raise PipelineError(
            f"ingest step failed: {ing.get('error') or ing.get('status')}",
            "ingest_failed",
        )
    index = ing.get("svaf_path")
    projection = ing.get("json_path")
    result["steps"]["ingest"] = {
        "status": "success",
        "elapsed_ms": int(round((time.perf_counter() - started) * 1000)),
        "profile": profile,
        "depth": "read",
        "shots": ing.get("shots"),
        "words": ing.get("words"),
        "duration_ms": ing.get("duration"),
        "coverage": ing.get("coverage"),
        "warnings": ing.get("warnings") or [],
        "index": index,
        "projection": projection,
    }
    result["artifacts"]["index"] = index
    result["artifacts"]["projection"] = projection

    # 3. Code-video forensics (vendored video-code-studio skill)
    started = time.perf_counter()
    try:
        codevideo = svaf_codevideo.analyze(
            index,
            out / "codevideo",
            lang=language,
            cut_sensitivity=cut_sensitivity,
            min_clip=min_clip,
            timeout=codevideo_timeout,
        )
    except CodeVideoError as exc:
        raise PipelineError(
            f"codevideo step failed: {exc}", exc.code or "codevideo_failed"
        ) from exc
    files = codevideo.get("files") or {}
    estimates = collections.Counter(
        clip.get("source_estimate") for clip in codevideo.get("clips") or []
    )
    result["steps"]["codevideo"] = {
        "status": "success",
        "elapsed_ms": int(round((time.perf_counter() - started) * 1000)),
        "clip_count": codevideo.get("clip_count"),
        "duration_s": codevideo.get("duration_s"),
        "fps": codevideo.get("fps"),
        "width": codevideo.get("width"),
        "height": codevideo.get("height"),
        "has_audio": codevideo.get("has_audio"),
        "bpm_est": codevideo.get("bpm_est"),
        "lang": codevideo.get("lang"),
        "source_estimate_counts": dict(estimates),
        "digest": codevideo.get("digest"),
    }
    result["artifacts"].update({
        "codevideo_dir": codevideo.get("output_dir"),
        "dossier": files.get("dossier"),
        "viewer": files.get("viewer"),
        "contact_sheet": files.get("contact_sheet"),
        "waveform": files.get("waveform"),
        "analysis_data": files.get("analysis_data"),
        "analysis_dir": files.get("analysis_dir"),
        "audit_queue": files.get("audit_queue"),
        "audit_notes": files.get("audit_notes"),
        "pipeline_json": str(out / "pipeline.json"),
    })
    result["status"] = "success"
    (out / "pipeline.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result
