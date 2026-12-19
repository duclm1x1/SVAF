"""SVAF v4 protocol primitives: open/map, coverage, dossier, serving, search.

Part 1: index opening, deterministic digest serving through map_index,
effective coverage view (recorded coverage + exposure ledger) and the
token-budgeted text dossier. Part 2: frame/sheet/audio serving with
served-evidence registration and scout budget charging, plus index search.
Part 3: evidence-bound observation recording, cover-note granularity and
recorded-observation verification.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

import cv2

from online_reader import get_ffmpeg_input, get_video_info
from svaf_asr import ExtractorUnavailable
from svaf_answer import format_timestamp, parse_timestamp
from svaf_converter import DEFAULT_OUTPUT_DIR, _auto_output_name
from svaf_digest import build_overview_sheet, make_digest, overview_times
from svaf_scan import Shot, decode_audio, iter_raw_frames, probe_fps
from svaf_store import SVAFStore, StoreError


REPORT_LAYERS = ("speech", "speaker", "text", "visual", "audio")
_STATUS_PRIORITY = {
    "error": 0,
    "missing": 1,
    "skipped": 2,
    "partial": 3,
    "complete": 4,
    "empty": 4,
}
_OVERVIEW_COLS = 8
_OVERVIEW_PER_PAGE = _OVERVIEW_COLS * _OVERVIEW_COLS
_OVERVIEW_MAX_PAGES = 2
_SAMPLED_FRAME_MS = 33
_AT_WINDOW_MS = 5_000
_FRAMES_MAX_POINTS = 24
_SHEET_MAX_TILES = 64
_AUDIO_MAX_SECONDS = 60.0
_DEFAULT_GRANULARITY = {
    "visual": "shots@1",
    "audio": "continuous",
    "text": "shots@1",
}
_COVER_KINDS = ("cover", "empty")
_COVER_LAYERS = ("visual", "audio", "text")
_CONTENT_MODALITIES = ("visual", "text", "audio", "speech")


class ProtocolError(RuntimeError):
    """Structured protocol error carrying a machine-readable ``code``."""

    def __init__(self, code: str, message: str | None = None):
        self.code = str(code)
        super().__init__(message if message is not None else self.code)


class BudgetExhausted(ProtocolError):
    """Raised when a media-serving call exceeds a scout job/segment cap."""

    def __init__(self, message: str = "budget exhausted"):
        super().__init__("budget_exhausted", message)


def parse_ts(value: str | int) -> int:
    """Parse ``12:35``, ``00:12:35.250`` or integer milliseconds."""
    try:
        return parse_timestamp(value)
    except (TypeError, ValueError) as exc:
        raise ProtocolError("invalid", f"invalid timestamp: {value!r}") from exc


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _cleanup_temp(src_path: str | None, is_temp: bool) -> None:
    if not is_temp or not src_path:
        return
    parent = Path(src_path).parent
    if parent.name.startswith("svaf_"):
        shutil.rmtree(parent, ignore_errors=True)


def index_path_for(source: str | Path, output_dir: str | Path) -> Path:
    """Return the deterministic ``.svaf`` index path for a source."""
    source_str = str(source)
    if source_str.endswith(".svaf"):
        return Path(source_str)
    out_dir = Path(output_dir)
    name = Path(_auto_output_name(source_str)).stem
    if name.endswith(".svaf"):
        name = name[: -len(".svaf")]
    return out_dir / f"{name}.svaf"


# ── Store / digest helpers ───────────────────────────────────────────────────


def _open_store(index: str | Path) -> SVAFStore:
    path = Path(index)
    if not path.is_file():
        raise ProtocolError("not_found", f"index not found: {path}")
    try:
        return SVAFStore.open(path)
    except StoreError as exc:
        raise ProtocolError(
            "invalid", f"cannot open index {path}: {exc}"
        ) from exc


def _load_digest(store: SVAFStore) -> dict:
    raw = store.meta.get("digest_json")
    if not raw:
        return {}
    try:
        digest = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return digest if isinstance(digest, dict) else {}


def _normalize_run_id(run_id: object) -> int:
    if isinstance(run_id, bool):
        raise ProtocolError("invalid", f"invalid run_id: {run_id!r}")
    if isinstance(run_id, int):
        return run_id
    if isinstance(run_id, str) and run_id.strip().lstrip("-").isdigit():
        return int(run_id)
    raise ProtocolError("invalid", f"invalid run_id: {run_id!r}")


def _ensure_run(
    store: SVAFStore,
    *,
    run_id: int | None,
    perceiver: str,
    skill_version: str | None,
) -> tuple[int, str]:
    if run_id is not None:
        target = _normalize_run_id(run_id)
        try:
            config = store.get_run_config(target)
        except StoreError:
            pass  # unknown/stale id: mint a fresh run below
        else:
            return target, str(config.get("perceiver", perceiver))
    run = store.create_run(
        profile="protocol",
        config={
            "mode": "external",
            "perceiver": perceiver,
            "skill_version": skill_version,
            "depth": "read",
        },
    )
    store.finish_run(run, "ready")
    return int(run), perceiver


def _require_run(store: SVAFStore, run_id: int) -> None:
    target = _normalize_run_id(run_id)
    try:
        store.get_run_config(target)
    except StoreError as exc:
        raise ProtocolError(
            "not_found", f"unknown run {run_id}: {exc}"
        ) from exc


def _coverage_duration(store: SVAFStore) -> int:
    duration = (store.media or {}).get("duration_ms")
    if duration is None:
        duration = _load_digest(store).get("duration_ms")
    try:
        return max(0, int(duration or 0))
    except (TypeError, ValueError):
        return 0


def _digest_shots(digest: dict) -> list[Shot]:
    items = ((digest.get("shots") or {}).get("items")) or []
    shots: list[Shot] = []
    for item in items:
        try:
            start, end = int(item[0]), int(item[1])
        except (TypeError, ValueError, IndexError):
            continue
        if end > start:
            shots.append(Shot(start, end))
    return shots


# ── open ─────────────────────────────────────────────────────────────────────


def _open_result(
    store: SVAFStore,
    index_path: Path,
    *,
    created: bool,
    run_id: int,
    perceiver: str,
    digest: dict,
) -> dict:
    meta = store.meta
    media = store.media or {}
    duration = int(
        media.get("duration_ms") or digest.get("duration_ms") or 0
    )
    probe = digest.get("probe") or {}
    shots_n = int(((digest.get("shots") or {}).get("n")) or 0)
    return {
        "status": "success",
        "index": str(index_path),
        "svaf_path": str(index_path),
        "svaf_id": meta.get("svaf_id"),
        "run_id": int(run_id),
        "created": bool(created),
        "perceiver": perceiver,
        "duration_ms": duration,
        "shots": shots_n,
        "has_audio": bool(probe.get("audio")),
        "digest": {
            "artifacts": digest.get("artifacts"),
            "signals": digest.get("signals"),
        },
        "coverage": coverage_view(store, run_id=run_id),
    }


def open_source(
    source: str | Path,
    *,
    output_dir: str | Path | None = None,
    perceiver: str = "unknown",
    skill_version: str | None = None,
    run_id: int | None = None,
) -> dict:
    """Open (or create) an index and mint/reuse a protocol run."""
    source_str = str(source)
    if source_str.endswith(".svaf"):
        index_path = Path(source_str)
        store = _open_store(index_path)
        src_path: str | None = None
        is_temp = False
        try:
            digest = _load_digest(store)
            if not digest:
                media_src = (store.media or {}).get("path") or source_str
                src_path, is_temp = get_ffmpeg_input(str(media_src))
                digest = make_digest(store, src_path)
            run, run_perceiver = _ensure_run(
                store,
                run_id=run_id,
                perceiver=perceiver,
                skill_version=skill_version,
            )
            return _open_result(
                store, index_path, created=False, run_id=run,
                perceiver=run_perceiver, digest=digest,
            )
        finally:
            store.close()
            _cleanup_temp(src_path, is_temp)

    src_path, is_temp = get_ffmpeg_input(source_str)
    store: SVAFStore | None = None
    try:
        info = get_video_info(src_path)
        duration = int(info.get("duration_ms") or 0)
        if duration <= 0:
            raise ProtocolError(
                "invalid", f"could not determine video duration: {source_str}"
            )
        out_dir = (
            Path(output_dir)
            if output_dir is not None
            else Path(DEFAULT_OUTPUT_DIR)
        )
        index_path = index_path_for(source_str, out_dir)
        created = False
        if index_path.is_file():
            store = _open_store(index_path)
        else:
            index_path.parent.mkdir(parents=True, exist_ok=True)
            source_sha = (
                _sha256_file(Path(src_path))
                if not str(src_path).startswith(("http://", "https://"))
                else None
            )
            try:
                fps = probe_fps(src_path) or None
            except Exception:  # noqa: BLE001 - fps is optional metadata
                fps = None
            try:
                store = SVAFStore.create(
                    index_path,
                    source_path=source_str,
                    duration_ms=duration,
                    duration_source="probe",
                    source_sha256=source_sha,
                    fps=fps,
                    width=info.get("width"),
                    height=info.get("height"),
                )
            except StoreError as exc:
                raise ProtocolError(
                    "invalid", f"cannot create index {index_path}: {exc}"
                ) from exc
            created = True
        digest = _load_digest(store)
        if not digest:
            digest = make_digest(store, src_path)
        run, run_perceiver = _ensure_run(
            store,
            run_id=run_id,
            perceiver=perceiver,
            skill_version=skill_version,
        )
        return _open_result(
            store, index_path, created=created, run_id=run,
            perceiver=run_perceiver, digest=digest,
        )
    finally:
        if store is not None:
            store.close()
        _cleanup_temp(src_path, is_temp)


# ── Effective coverage ───────────────────────────────────────────────────────


def _coverage_rows(store: SVAFStore, run_id: int | None) -> tuple[list, list]:
    with store._lock:
        if run_id is None:
            segments = store._conn.execute(
                """
                SELECT id, layer, t_start_ms, t_end_ms, status, sampled_ms
                FROM coverage_segments
                WHERE media_id = ?
                ORDER BY id
                """,
                (store.media_id,),
            ).fetchall()
            served = store._conn.execute(
                """
                SELECT id, kind, layer, t_start_ms, t_end_ms, grain, samples_json
                FROM served_evidence
                WHERE media_id = ?
                ORDER BY t_start_ms, id
                """,
                (store.media_id,),
            ).fetchall()
        else:
            segments = store._conn.execute(
                """
                SELECT id, layer, t_start_ms, t_end_ms, status, sampled_ms
                FROM coverage_segments
                WHERE media_id = ? AND run_id = ?
                ORDER BY id
                """,
                (store.media_id, run_id),
            ).fetchall()
            served = store._conn.execute(
                """
                SELECT id, kind, layer, t_start_ms, t_end_ms, grain, samples_json
                FROM served_evidence
                WHERE media_id = ? AND run_id = ?
                ORDER BY t_start_ms, id
                """,
                (store.media_id, run_id),
            ).fetchall()
    return list(segments), list(served)


def _exposure_pieces(row, duration: int) -> dict | None:
    """Convert one served_evidence row into a partial coverage piece."""
    kind = str(row["kind"])
    layer = str(row["layer"])
    start = max(0, int(row["t_start_ms"]))
    end = min(duration, int(row["t_end_ms"]))
    if kind == "audio" and layer == "audio" and row["grain"] == "continuous":
        if end <= start:
            return None
        return {
            "start": start,
            "end": end,
            "status": "partial",
            "sampled_ms": end - start,
            "id": 0,
        }
    if layer != "visual" or kind not in ("frame", "sheet"):
        return None
    try:
        samples = [
            int(value) for value in json.loads(row["samples_json"] or "[]")
        ]
    except (TypeError, ValueError):
        samples = []
    if samples:
        lo = max(0, min([start, *samples]))
        hi = min(duration, max([end, *samples]))
    else:
        lo, hi = start, end
    if hi <= lo:
        return None
    count = len(samples) if samples else 1
    sampled = min(hi - lo, count * _SAMPLED_FRAME_MS)
    return {
        "start": lo,
        "end": hi,
        "status": "partial",
        "sampled_ms": sampled,
        "id": 0,
    }


def coverage_view(
    store: SVAFStore, *, run_id: int | None = None
) -> dict[str, dict]:
    """Effective coverage: recorded segments merged with exposure partials."""
    duration = _coverage_duration(store)
    segments, served = _coverage_rows(store, run_id)
    pieces: dict[str, list[dict]] = {layer: [] for layer in REPORT_LAYERS}
    for row in segments:
        layer = str(row["layer"])
        if layer not in pieces:
            continue
        start = max(0, int(row["t_start_ms"]))
        end = min(duration, int(row["t_end_ms"]))
        if end <= start:
            continue
        pieces[layer].append({
            "start": start,
            "end": end,
            "status": str(row["status"]),
            "sampled_ms": int(row["sampled_ms"] or 0),
            "id": int(row["id"]),
        })
    for row in served:
        piece = _exposure_pieces(row, duration)
        layer = str(row["layer"])
        if piece is not None and layer in pieces:
            pieces[layer].append(piece)

    result: dict[str, dict] = {}
    for layer in REPORT_LAYERS:
        layer_pieces = pieces[layer]
        totals = {
            "complete": 0,
            "empty": 0,
            "partial": 0,
            "missing": 0,
            "skipped": 0,
            "error": 0,
            "credit": 0.0,
        }
        gaps: list[list[int]] = []
        if duration <= 0:
            result[layer] = {
                "total_ms": 0,
                "eligible_ms": 0,
                "ratio": 0.0,
                "complete_ms": 0,
                "partial_ms": 0,
                "missing_ms": 0,
                "skipped_ms": 0,
                "error_ms": 0,
                "empty_ms": 0,
                "gaps": [],
            }
            continue
        points = {0, duration}
        for piece in layer_pieces:
            points.add(piece["start"])
            points.add(piece["end"])
        ordered = sorted(points)
        for a, b in zip(ordered, ordered[1:]):
            if b <= a:
                continue
            active = [
                piece for piece in layer_pieces
                if piece["start"] < b and piece["end"] > a
            ]
            length = b - a
            if not active:
                status = "missing"
                sampled_effective = 0
            else:
                chosen = max(
                    active,
                    key=lambda p: (
                        _STATUS_PRIORITY.get(p["status"], 1), p["id"]
                    ),
                )
                status = chosen["status"]
                span_len = max(1, chosen["end"] - chosen["start"])
                sampled_effective = min(
                    length,
                    round(int(chosen["sampled_ms"]) * length / span_len),
                )
            if status in ("complete", "empty"):
                totals[status] += length
                continue
            if status == "partial":
                totals["partial"] += length
                totals["credit"] += round(sampled_effective * 0.9)
            elif status == "skipped":
                totals["skipped"] += length
            elif status == "error":
                totals["error"] += length
            else:
                totals["missing"] += length
            if gaps and gaps[-1][1] == a:
                gaps[-1][1] = b
            else:
                gaps.append([a, b])
        complete_ms = totals["complete"] + totals["empty"]
        eligible = max(0, duration - totals["skipped"])
        covered = complete_ms + totals["credit"]
        ratio = min(1.0, covered / eligible) if eligible > 0 else 0.0
        result[layer] = {
            "total_ms": duration,
            "eligible_ms": eligible,
            "ratio": float(ratio),
            "complete_ms": complete_ms,
            "partial_ms": totals["partial"],
            "missing_ms": totals["missing"],
            "skipped_ms": totals["skipped"],
            "error_ms": totals["error"],
            "empty_ms": totals["empty"],
            "gaps": gaps,
        }
    return result


# ── Budget helper ────────────────────────────────────────────────────────────


def _charge_media(
    store: SVAFStore,
    run_id: int,
    *,
    media_items: int = 0,
    audio_ms: int = 0,
) -> dict:
    """Charge a scout run's media usage; no-op for non-scout runs."""
    try:
        config = store.get_run_config(int(run_id))
    except StoreError as exc:
        raise ProtocolError(
            "not_found", f"unknown run {run_id}: {exc}"
        ) from exc
    job_id = config.get("scout_job_id")
    if not job_id:
        return {}
    delta: dict[str, int] = {}
    if media_items:
        delta["media_items"] = int(media_items)
    if audio_ms:
        delta["audio_ms"] = int(audio_ms)
    if not delta:
        return {}
    try:
        ok = store.scout_try_add_usage(
            str(job_id), delta, segment_id=config.get("scout_segment_id")
        )
    except StoreError as exc:
        raise ProtocolError("invalid", str(exc)) from exc
    if not ok:
        raise BudgetExhausted(
            f"media budget exhausted for job {job_id}: {delta}"
        )
    return delta


# ── Dossier ──────────────────────────────────────────────────────────────────


def _overlaps(start: int, end: int, focus: tuple[int, int] | None) -> bool:
    if focus is None:
        return True
    a, b = focus
    if end <= start:
        return a <= start <= b
    return end > a and start < b


def _clip(a: int, b: int, focus: tuple[int, int] | None, duration: int):
    if focus is not None:
        a, b = max(a, focus[0]), min(b, focus[1])
    if duration > 0:
        a, b = max(0, a), min(duration, b)
    return a, b


def _fmt_range(a: int, b: int) -> str:
    return f"{format_timestamp(a)}-{format_timestamp(b)}"


def _parse_focus(value, duration: int) -> tuple[int, int] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if "-" not in text:
            raise ProtocolError(
                "invalid", f"focus must be 'start-end': {value!r}"
            )
        left, right = text.split("-", 1)
        a, b = parse_ts(left.strip()), parse_ts(right.strip())
    elif isinstance(value, (tuple, list)) and len(value) == 2:
        a, b = parse_ts(value[0]), parse_ts(value[1])
    else:
        raise ProtocolError("invalid", f"invalid focus: {value!r}")
    if duration > 0:
        a = max(0, min(a, duration))
        b = max(0, min(b, duration))
    else:
        a = max(0, a)
    if b <= a:
        raise ProtocolError("invalid", f"invalid focus range: {a}-{b}")
    return a, b


def _all_claims(store: SVAFStore) -> list[dict]:
    with store._lock:
        rows = store._conn.execute(
            "SELECT * FROM claims WHERE media_id = ? ORDER BY t_start_ms, id",
            (store.media_id,),
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            links = store._conn.execute(
                """
                SELECT e.modality FROM claim_evidence ce
                JOIN evidence e ON e.id = ce.evidence_id
                WHERE ce.claim_id = ?
                """,
                (row["id"],),
            ).fetchall()
            item["modalities"] = sorted({
                str(link["modality"]) for link in links if link["modality"]
            })
            result.append(item)
    return result


def _obs_text(obs: dict) -> str:
    payload = obs.get("payload") or {}
    for key in ("text", "description", "label", "transcript"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _claim_line(claim: dict) -> str:
    stamp = format_timestamp(int(claim.get("t_start_ms") or 0))
    text = re.sub(
        r"^\[\d{2}:\d{2}(?::\d{2})?\]\s*", "", str(claim.get("text") or "")
    )
    text = " ".join(text.split())
    if len(text) > 240:
        text = text[:237] + "..."
    modalities = claim.get("modalities") or []
    suffix = f" [{'/'.join(modalities)}]" if modalities else ""
    return f"[{stamp}] {text}{suffix}"


def _obs_line(obs: dict) -> str:
    text = " ".join(_obs_text(obs).split())
    if len(text) > 240:
        text = text[:237] + "..."
    modality = obs.get("modality") or "unknown"
    return (
        f"obs#{obs.get('id')} [{format_timestamp(int(obs['t_start_ms']))}] "
        f"{text} [{modality}]"
    )


def _signal_line(signals_raw: dict, focus, duration: int) -> str:
    parts = []
    for key in ("black", "freeze", "silence"):
        spans: list[tuple[int, int]] = []
        for item in signals_raw.get(key) or []:
            try:
                a, b = int(item[0]), int(item[1])
            except (TypeError, ValueError, IndexError):
                continue
            a, b = _clip(a, b, focus, duration)
            if b > a:
                spans.append((a, b))
        text = f"{key}={len(spans)}"
        if spans:
            shown = ", ".join(_fmt_range(a, b) for a, b in spans[:8])
            if len(spans) > 8:
                shown += f", +{len(spans) - 8} more"
            text += f" [{shown}]"
        parts.append(text)
    loud = signals_raw.get("loudness_lufs")
    if loud is None:
        parts.append("loudness=n/a")
    else:
        try:
            parts.append(f"loudness={float(loud):.1f} LUFS")
        except (TypeError, ValueError):
            parts.append(f"loudness={loud}")
    return "signals: " + ", ".join(parts)


def _coverage_parts(coverage: dict, focus, duration: int) -> list[str]:
    parts = []
    for layer in ("visual", "audio", "speech", "speaker", "text"):
        entry = coverage.get(layer) or {}
        ratio = float(entry.get("ratio") or 0.0)
        shown: list[list[int]] = []
        for gap in entry.get("gaps") or []:
            a, b = _clip(int(gap[0]), int(gap[1]), focus, duration)
            if b > a:
                shown.append([a, b])
        if shown:
            gap_text = ", ".join(_fmt_range(a, b) for a, b in shown[:8])
            if len(shown) > 8:
                gap_text += f", +{len(shown) - 8} more"
        else:
            gap_text = "none"
        parts.append(f"{layer} {ratio:.2f} (gaps: {gap_text})")
    return parts


def _gaps_summary(coverage: dict, focus, duration: int) -> list[dict]:
    gaps: list[dict] = []
    for layer in ("visual", "audio", "speech", "speaker", "text"):
        entry = coverage.get(layer) or {}
        for gap in entry.get("gaps") or []:
            a, b = _clip(int(gap[0]), int(gap[1]), focus, duration)
            if b > a:
                gaps.append({
                    "layer": layer, "t_start_ms": a, "t_end_ms": b,
                })
    return gaps


def build_dossier(
    store: SVAFStore,
    *,
    focus: tuple[int, int] | str | None = None,
    question: str | None = None,
    at: int | str | None = None,
    token_budget: int = 2000,
    preset: str = "brief",
) -> dict:
    """Build the token-budgeted text dossier (reads store, no media I/O)."""
    if preset not in ("brief", "rich"):
        raise ProtocolError("invalid", f"invalid preset: {preset}")
    digest = _load_digest(store)
    duration = _coverage_duration(store)
    focus_range = _parse_focus(focus, duration)
    at_ms = parse_ts(at) if at is not None else None
    coverage = coverage_view(store)

    lines: list[str] = ["[SVAF map]"]
    duration_line = f"duration: {format_timestamp(duration)} ({duration} ms)"
    if focus_range is not None:
        duration_line += (
            f" focus {format_timestamp(focus_range[0])}-"
            f"{format_timestamp(focus_range[1])}"
        )
    lines.append(duration_line)

    probe = digest.get("probe") or {}
    video = probe.get("video") or []
    audio = probe.get("audio") or []
    if video:
        v = video[0] or {}
        parts = [str(v.get("codec") or "?")]
        if v.get("width") and v.get("height"):
            parts.append(f"{v.get('width')}x{v.get('height')}")
        try:
            fps = float(v.get("fps") or 0)
            if fps > 0:
                parts.append(f"{fps:.2f}fps")
        except (TypeError, ValueError):
            pass
        lines.append(f"video: {len(video)} stream(s) ({' '.join(parts)})")
    else:
        lines.append("video: 0 stream(s) (none)")
    if audio:
        a = audio[0] or {}
        parts = [str(a.get("codec") or "?")]
        if a.get("sample_rate"):
            parts.append(f"{a.get('sample_rate')}Hz")
        if a.get("channels"):
            parts.append(f"{a.get('channels')}ch")
        lines.append(f"audio: {len(audio)} stream(s) ({' '.join(parts)})")
    else:
        lines.append("audio: 0 stream(s) (none)")

    chapters = probe.get("chapters") or []
    if focus_range is not None:
        chapters = [
            ch for ch in chapters
            if int(ch.get("t_end_ms") or 0) > focus_range[0]
            and int(ch.get("t_start_ms") or 0) < focus_range[1]
        ]
    if chapters:
        lines.append(f"chapters: {len(chapters)}")
        for chapter in chapters[:12]:
            title = str(chapter.get("title") or "").strip() or "(untitled)"
            lines.append(
                f"  [{_fmt_range(int(chapter.get('t_start_ms') or 0), int(chapter.get('t_end_ms') or 0))}] "
                f"{title}"
            )
    else:
        lines.append("chapters: 0")

    shots_info = digest.get("shots") or {}
    shot_items = shots_info.get("items") or []
    if focus_range is not None:
        n_shots = sum(
            1 for item in shot_items
            if int(item[1]) > focus_range[0] and int(item[0]) < focus_range[1]
        )
        span = focus_range[1] - focus_range[0]
        cpm = round(max(0, n_shots - 1) * 60000 / span, 2) if span > 0 else 0.0
    else:
        n_shots = int(shots_info.get("n") or len(shot_items))
        try:
            cpm = float(shots_info.get("cuts_per_min") or 0.0)
        except (TypeError, ValueError):
            cpm = 0.0
    lines.append(f"shots: {n_shots}, cuts/min: {cpm:.2f}")
    pace = "fast" if cpm >= 20 else ("medium" if cpm >= 6 else "slow")
    lines.append(f"pace: {pace} ({cpm:.2f} cuts/min)")

    lines.append(
        _signal_line(digest.get("signals") or {}, focus_range, duration)
    )

    text_info = digest.get("text") or {}
    lines.append(
        f"text: subtitles={int(text_info.get('subtitles') or 0)}, "
        f"local_transcript={text_info.get('local_transcript') or 'not_run'}"
    )

    for summary in store.summaries(limit=5)[:1]:
        if focus_range is not None and not _overlaps(
            int(summary.get("t_start_ms") or 0),
            int(summary.get("t_end_ms") or 0),
            focus_range,
        ):
            continue
        summary_text = " ".join(str(summary.get("text") or "").split())
        if summary_text:
            lines.append(f"summary: {summary_text[:300]}")

    lines.append(
        "coverage: " + " | ".join(
            _coverage_parts(coverage, focus_range, duration)
        )
    )

    claims = _all_claims(store)
    observations = store.observations(limit=1000)
    if focus_range is not None:
        claims = [
            c for c in claims
            if _overlaps(int(c["t_start_ms"]), int(c["t_end_ms"]), focus_range)
        ]
        observations = [
            o for o in observations
            if _overlaps(int(o["t_start_ms"]), int(o["t_end_ms"]), focus_range)
        ]
    lines.append(
        f"known: claims={len(claims)}, observations={len(observations)}"
    )
    for claim in claims[:5]:
        lines.append(_claim_line(claim))
    text_obs = [o for o in observations if _obs_text(o)]
    primary_obs = [o for o in text_obs if o.get("extractor") == "perceiver"]
    picked_obs = (primary_obs or text_obs)[:8]
    for obs in picked_obs:
        lines.append(_obs_line(obs))

    if question:
        lines.append(f"question: {question}")
    if at_ms is not None:
        lines.append(f"at: {format_timestamp(at_ms)} (±5s)")
        near: list[tuple[int, int, int, str]] = []
        for obs in observations:
            start, end = int(obs["t_start_ms"]), int(obs["t_end_ms"])
            if end >= at_ms - _AT_WINDOW_MS and start <= at_ms + _AT_WINDOW_MS:
                near.append((
                    abs(start - at_ms), 0, int(obs["id"]), _obs_line(obs),
                ))
        for claim in claims:
            start, end = int(claim["t_start_ms"]), int(claim["t_end_ms"])
            if end >= at_ms - _AT_WINDOW_MS and start <= at_ms + _AT_WINDOW_MS:
                near.append((
                    abs(start - at_ms), 1, int(claim["id"]), _claim_line(claim),
                ))
        near.sort(key=lambda item: (item[0], item[1], item[2]))
        for *_, line in near[:5]:
            lines.append(line)

    if preset == "rich":
        speech_obs = store.observations(modality="speech", limit=1000)
        if focus_range is not None:
            speech_obs = [
                o for o in speech_obs
                if _overlaps(
                    int(o["t_start_ms"]), int(o["t_end_ms"]), focus_range
                )
            ]
        words = [_obs_text(o) for o in speech_obs if _obs_text(o)]
        if words:
            lines.append("transcript: " + " ".join(words)[:8000])
        lines.append(
            "rich: extra detail sheets available via svaf_frames(mode=sheet)"
        )

    lines.append(
        "next: svaf_frames(run_id=<run_id>, mode=sheet, spans=[[a,b]]) to look; "
        "svaf_audio(run_id=<run_id>, spans=[[a,b]]) to listen; "
        "svaf_record(run_id=<run_id>, observations=[...]) to record citations"
    )
    lines.append(f"preset: {preset}")

    try:
        limit = max(200, int(token_budget) * 4)
    except (TypeError, ValueError):
        limit = 2000 * 4
    content = "\n".join(lines)
    truncated = False
    if len(content) > limit:
        suffix = "\n... [truncated]"
        content = (
            content[: max(0, limit - len(suffix))].rstrip() + suffix
        )
        if len(content) > limit:
            content = content[:limit]
        truncated = True

    dossier = {
        "version": 1,
        "duration_ms": duration,
        "focus": list(focus_range) if focus_range is not None else None,
        "preset": preset,
        "question": question,
        "at_ms": at_ms,
        "coverage": coverage,
        "gaps": _gaps_summary(coverage, focus_range, duration),
        "shots": {"n": n_shots, "cuts_per_min": cpm},
        "signals": digest.get("signals") or {},
        "text": text_info,
        "known": {
            "claims": len(claims),
            "observations": len(observations),
            "observation_ids": [int(o["id"]) for o in picked_obs],
            "claim_ids": [int(c["id"]) for c in claims[:5]],
        },
        "truncated": truncated,
    }
    return {"content": content, "dossier": dossier}


# ── map ──────────────────────────────────────────────────────────────────────


def _page_slices(times: list[int]) -> list[list[int]]:
    slices = [
        list(times[i:i + _OVERVIEW_PER_PAGE])
        for i in range(0, len(times), _OVERVIEW_PER_PAGE)
    ]
    return [page for page in slices if page][:_OVERVIEW_MAX_PAGES]


def _sheet_entry(
    path: Path, samples: list[int], duration: int, role: str
) -> dict:
    samples = [int(t) for t in samples]
    if samples:
        lo, hi = min(samples), max(samples)
    else:
        lo, hi = 0, max(0, duration)
    if duration > 0:
        lo = max(0, min(duration, lo))
        hi = max(lo, min(duration, hi))
    return {
        "path": path,
        "kind": "sheet",
        "samples": samples,
        "t_start_ms": int(lo),
        "t_end_ms": int(hi),
        "mime": "image/jpeg",
        "role": role,
    }


def _focus_pages(
    store: SVAFStore,
    times: list[int],
    slices: list[list[int]],
    artifact_dir: Path,
    name: str,
) -> list[tuple[Path, list[int]]]:
    if not slices:
        return []
    cached: list[tuple[Path, list[int]] | None] = []
    for idx, page_times in enumerate(slices, start=1):
        path = artifact_dir / f"{name}_{idx}.jpg"
        cached.append((path, page_times) if path.is_file() else None)
    if all(item is not None for item in cached):
        return [item for item in cached if item is not None]
    media_path = str((store.media or {}).get("path") or "")
    if not media_path:
        return []
    src, is_temp = get_ffmpeg_input(media_path)
    try:
        paths = build_overview_sheet(
            src, times, artifact_dir, name=name,
            max_pages=_OVERVIEW_MAX_PAGES,
        )
    except Exception as exc:  # noqa: BLE001 - surface as protocol error
        raise ProtocolError(
            "invalid", f"focus sheet failed: {exc}"
        ) from exc
    finally:
        _cleanup_temp(src, is_temp)
    pages: list[tuple[Path, list[int]]] = []
    for path_str in paths:
        path = Path(path_str)
        try:
            idx = int(path.stem.rsplit("_", 1)[-1])
        except (TypeError, ValueError):
            idx = len(pages) + 1
        samples = slices[idx - 1] if 1 <= idx <= len(slices) else []
        pages.append((path, samples))
    return pages


def map_index(
    index: str | Path,
    *,
    run_id: int,
    question: str | None = None,
    at: str | int | None = None,
    focus: tuple[int, int] | str | None = None,
    token_budget: int = 2000,
    preset: str = "brief",
) -> dict:
    """Return the text dossier plus served digest images for a run."""
    index_path = Path(index)
    store = _open_store(index_path)
    try:
        if preset not in ("brief", "rich"):
            raise ProtocolError("invalid", f"invalid preset: {preset}")
        _require_run(store, run_id)
        duration = _coverage_duration(store)
        focus_range = _parse_focus(focus, duration)
        at_ms = parse_ts(at) if at is not None else None
        built = build_dossier(
            store,
            focus=focus_range,
            question=question,
            at=at_ms,
            token_budget=token_budget,
            preset=preset,
        )
        digest = _load_digest(store)
        artifacts = digest.get("artifacts") or {}
        artifact_dir = index_path.parent / f"{index_path.stem}.digest"
        waveform = artifacts.get("waveform")
        waveform_path = Path(str(waveform)) if waveform else None
        waveform_ok = bool(
            waveform_path is not None and waveform_path.is_file()
        )
        shots = _digest_shots(digest)
        selected: list[dict] = []

        if focus_range is not None:
            a, b = focus_range
            focus_shots = [
                shot for shot in shots
                if shot.end_ms > a and shot.start_ms < b
            ]
            if not focus_shots and not shots:
                lo, hi = max(0, a), min(duration, b)
                if hi > lo:
                    focus_shots = [Shot(lo, hi)]
            times = (
                overview_times(focus_shots, duration)
                if duration > 0 else []
            )
            slices = _page_slices(times)
            pages = _focus_pages(
                store, times, slices, artifact_dir, f"focus_{a}_{b}"
            )
            for path, page_samples in pages:
                selected.append(
                    _sheet_entry(path, page_samples, duration, role="focus")
                )
        else:
            sheet_paths = [
                Path(str(p))
                for p in (artifacts.get("overview_sheets") or [])
            ][:_OVERVIEW_MAX_PAGES]
            sheet_paths = [p for p in sheet_paths if p.is_file()]
            times = overview_times(shots, duration) if duration > 0 else []
            slices = _page_slices(times)
            for idx, path in enumerate(sheet_paths):
                page_samples = slices[idx] if idx < len(slices) else []
                selected.append(
                    _sheet_entry(
                        path, page_samples, duration, role="overview"
                    )
                )

        if waveform_ok and waveform_path is not None:
            selected.append({
                "path": waveform_path,
                "kind": "waveform",
                "samples": [],
                "t_start_ms": 0,
                "t_end_ms": max(0, duration),
                "mime": "image/png",
                "role": "waveform",
            })

        if selected:
            _charge_media(store, run_id, media_items=len(selected))

        images: list[dict] = []
        for entry in selected:
            path = Path(entry["path"])
            try:
                byte_hash = _sha256_file(path)
            except OSError as exc:
                raise ProtocolError(
                    "invalid", f"cannot hash image {path}: {exc}"
                ) from exc
            samples = list(entry["samples"])
            try:
                evidence_id = store.add_served_evidence(
                    run_id=int(run_id),
                    kind=entry["kind"],
                    layer="visual",
                    t_start_ms=int(entry["t_start_ms"]),
                    t_end_ms=int(entry["t_end_ms"]),
                    grain="sampled",
                    samples=samples,
                    params={"surface": "map", "role": entry["role"]},
                    bytes_sha256=byte_hash,
                )
            except StoreError as exc:
                raise ProtocolError(
                    "invalid", f"cannot register served evidence: {exc}"
                ) from exc
            images.append({
                "evidence_id": evidence_id,
                "kind": entry["kind"],
                "path": str(path),
                "mime": entry["mime"],
                "samples": samples,
                "t_start_ms": int(entry["t_start_ms"]),
                "t_end_ms": int(entry["t_end_ms"]),
            })

        return {
            "content": built["content"],
            "dossier": built["dossier"],
            "images": images,
            "coverage": coverage_view(store),
            "gaps": built["dossier"].get("gaps", []),
            "preset": preset,
        }
    finally:
        store.close()


# ── Frames / audio / search ──────────────────────────────────────────────────


def _served_dir(index_path: Path, run_id: int) -> Path:
    return index_path.parent / f"{index_path.stem}.served" / f"run_{int(run_id)}"


def _source_path(store: SVAFStore) -> str:
    media_path = str((store.media or {}).get("path") or "")
    if not media_path:
        raise ProtocolError("invalid", "index has no source media path")
    return media_path


def _register_served(
    store: SVAFStore,
    run_id: int,
    *,
    kind: str,
    layer: str,
    t_start_ms: int,
    t_end_ms: int,
    grain: str,
    samples: list[int] | None,
    params: dict,
    path: Path,
    bytes_sha256: str | None = None,
) -> str:
    if bytes_sha256 is None:
        try:
            bytes_sha256 = _sha256_file(path)
        except OSError as exc:
            raise ProtocolError(
                "invalid", f"cannot hash served media {path}: {exc}"
            ) from exc
    try:
        return store.add_served_evidence(
            run_id=int(run_id),
            kind=kind,
            layer=layer,
            t_start_ms=int(t_start_ms),
            t_end_ms=int(t_end_ms),
            grain=grain,
            samples=samples,
            params=params,
            bytes_sha256=bytes_sha256,
        )
    except StoreError as exc:
        raise ProtocolError(
            "invalid", f"cannot register served evidence: {exc}"
        ) from exc


def _frame_timestamps(
    *,
    points: list[str | int] | None,
    spans: list[tuple[str | int, str | int]] | None,
    count: int,
    duration: int,
    mode: str,
) -> list[int]:
    if duration <= 0:
        raise ProtocolError("invalid", "media has no duration")
    raw: list[int] = []
    if points is not None:
        for value in points:
            raw.append(max(0, min(duration - 1, parse_ts(value))))
    if spans is not None:
        try:
            per_span = int(count)
        except (TypeError, ValueError) as exc:
            raise ProtocolError("invalid", f"invalid count: {count!r}") from exc
        if per_span <= 0:
            raise ProtocolError("invalid", f"invalid count: {count!r}")
        for span in spans:
            try:
                a_raw, b_raw = span[0], span[1]
            except (TypeError, IndexError, KeyError) as exc:
                raise ProtocolError("invalid", f"invalid span: {span!r}") from exc
            start = max(0, min(duration, parse_ts(a_raw)))
            end = max(0, min(duration, parse_ts(b_raw)))
            if end <= start:
                continue
            for index in range(per_span):
                t_ms = int(
                    round(start + (end - start) * (index + 0.5) / per_span)
                )
                raw.append(max(0, min(duration - 1, t_ms)))
    if not raw:
        raise ProtocolError("invalid", "points or spans required")
    times = sorted(set(raw))
    cap = _FRAMES_MAX_POINTS if mode == "frames" else _SHEET_MAX_TILES
    if len(times) > cap:
        raise ProtocolError(
            "invalid", f"{mode} mode accepts at most {cap} timestamps per call"
        )
    return times


def serve_frames(
    index: str | Path,
    *,
    run_id: int,
    points: list[str | int] | None = None,
    spans: list[tuple[str | int, str | int]] | None = None,
    mode: str = "frames",
    count: int = 1,
    long_edge: int = 1280,
) -> dict:
    """Serve point frames or sampled contact sheets and record exposure."""
    if mode not in ("frames", "sheet"):
        raise ProtocolError("invalid", f"invalid frames mode: {mode}")
    index_path = Path(index)
    store = _open_store(index_path)
    try:
        _require_run(store, run_id)
        duration = _coverage_duration(store)
        timestamps = _frame_timestamps(
            points=points,
            spans=spans,
            count=count,
            duration=duration,
            mode=mode,
        )
        source = _source_path(store)
        served_dir = _served_dir(index_path, run_id)
        params = {"surface": "frames", "mode": mode}

        if mode == "sheet":
            with tempfile.TemporaryDirectory(prefix="svaf_sheet_") as tmp:
                try:
                    built = build_overview_sheet(
                        source,
                        timestamps,
                        tmp,
                        max_pages=1,
                        name="sheet",
                        return_samples=True,
                    )
                except Exception as exc:  # noqa: BLE001 - surface as protocol error
                    raise ProtocolError(
                        "invalid", f"sheet failed: {exc}"
                    ) from exc
                if isinstance(built, tuple) and len(built) == 2:
                    page_paths, page_samples = built
                else:
                    page_paths = list(built or [])
                    page_samples = [list(timestamps)] * len(page_paths)
                pages: list[tuple[Path, list[int]]] = []
                for path_str, samples in zip(page_paths, page_samples):
                    rendered = [int(t) for t in (samples or [])]
                    if rendered:
                        pages.append((Path(path_str), rendered))
                if not pages:
                    raise ProtocolError("invalid", "no frames decoded for sheet")
                _charge_media(store, run_id, media_items=len(pages))
                served_dir.mkdir(parents=True, exist_ok=True)
                items: list[dict] = []
                for index, (page_path, rendered) in enumerate(pages, start=1):
                    first, last = rendered[0], rendered[-1]
                    dest = served_dir / f"sheet_{first}_{last}_{index}.jpg"
                    try:
                        payload = page_path.read_bytes()
                    except OSError as exc:
                        raise ProtocolError(
                            "invalid", f"sheet page unavailable: {exc}"
                        ) from exc
                    dest.write_bytes(payload)
                    evidence_id = _register_served(
                        store,
                        run_id,
                        kind="sheet",
                        layer="visual",
                        t_start_ms=first,
                        t_end_ms=last,
                        grain="sampled",
                        samples=rendered,
                        params=params,
                        path=dest,
                        bytes_sha256=hashlib.sha256(payload).hexdigest(),
                    )
                    items.append({
                        "evidence_id": evidence_id,
                        "kind": "sheet",
                        "path": str(dest),
                        "mime": "image/jpeg",
                        "t_start_ms": first,
                        "t_end_ms": last,
                        "grain": "sampled",
                        "samples": rendered,
                    })
            return {"items": items, "mode": mode}

        frames: dict[int, object] = {}
        try:
            fps = probe_fps(source)
            for t_ms, frame in iter_raw_frames(
                source, timestamps, long_edge=long_edge, fps=fps
            ):
                frames[int(t_ms)] = frame
        except Exception as exc:  # noqa: BLE001 - surface as protocol error
            raise ProtocolError(
                "invalid", f"frame extraction failed: {exc}"
            ) from exc
        selected = [t for t in timestamps if t in frames]
        if not selected:
            raise ProtocolError("invalid", "no frames decoded")
        _charge_media(store, run_id, media_items=len(selected))
        served_dir.mkdir(parents=True, exist_ok=True)
        items = []
        for t_ms in selected:
            ok, encoded = cv2.imencode(
                ".jpg", frames[t_ms], [int(cv2.IMWRITE_JPEG_QUALITY), 85]
            )
            if not ok:
                raise ProtocolError(
                    "invalid", f"failed to encode frame at {t_ms} ms"
                )
            path = served_dir / f"frame_{t_ms}.jpg"
            path.write_bytes(encoded.tobytes())
            evidence_id = _register_served(
                store,
                run_id,
                kind="frame",
                layer="visual",
                t_start_ms=t_ms,
                t_end_ms=t_ms,
                grain="point",
                samples=[t_ms],
                params=params,
                path=path,
            )
            items.append({
                "evidence_id": evidence_id,
                "kind": "frame",
                "path": str(path),
                "mime": "image/jpeg",
                "t_start_ms": t_ms,
                "t_end_ms": t_ms,
                "grain": "point",
                "samples": [t_ms],
            })
        return {"items": items, "mode": mode}
    finally:
        store.close()


def _audio_spans(
    *,
    spans: list[tuple[str | int, str | int]] | None,
    at: str | int | None,
    window_ms: int,
    duration: int,
) -> list[tuple[int, int]]:
    parsed: list[tuple[int, int]] = []
    if spans is not None:
        for span in spans:
            try:
                a_raw, b_raw = span[0], span[1]
            except (TypeError, IndexError, KeyError) as exc:
                raise ProtocolError("invalid", f"invalid span: {span!r}") from exc
            start, end = parse_ts(a_raw), parse_ts(b_raw)
            if end <= start:
                raise ProtocolError("invalid", f"invalid span: {span!r}")
            parsed.append((start, end))
    elif at is not None:
        at_ms = parse_ts(at)
        try:
            window = max(0, int(window_ms))
        except (TypeError, ValueError) as exc:
            raise ProtocolError(
                "invalid", f"invalid window_ms: {window_ms!r}"
            ) from exc
        start = max(0, at_ms - window)
        end = min(duration, at_ms + window) if duration > 0 else at_ms + window
        if end <= start:
            raise ProtocolError("invalid", "empty audio window")
        parsed.append((start, end))
    if not parsed:
        raise ProtocolError("invalid", "spans or at required")
    clipped: list[tuple[int, int]] = []
    for start, end in parsed:
        if duration > 0:
            start = max(0, min(duration, start))
            end = max(0, min(duration, end))
        else:
            start = max(0, start)
        if end > start:
            clipped.append((start, end))
    if not clipped:
        raise ProtocolError("invalid", "spans are outside the media duration")
    return clipped


def serve_audio(
    index: str | Path,
    *,
    run_id: int,
    spans: list[tuple[str | int, str | int]] | None = None,
    at: str | int | None = None,
    window_ms: int = 5000,
    max_seconds: float = 30.0,
) -> dict:
    """Decode and serve 16 kHz mono WAV clips, recording exposure."""
    index_path = Path(index)
    store = _open_store(index_path)
    try:
        _require_run(store, run_id)
        digest = _load_digest(store)
        audio_streams = (digest.get("probe") or {}).get("audio") or []
        if not audio_streams:
            raise ProtocolError("no_audio", "source has no audio stream")
        duration = _coverage_duration(store)
        clips = _audio_spans(
            spans=spans, at=at, window_ms=window_ms, duration=duration
        )
        total_ms = sum(end - start for start, end in clips)
        try:
            max_cap_ms = min(float(max_seconds), _AUDIO_MAX_SECONDS) * 1000
        except (TypeError, ValueError) as exc:
            raise ProtocolError(
                "invalid", f"invalid max_seconds: {max_seconds!r}"
            ) from exc
        if total_ms > max_cap_ms:
            raise ProtocolError(
                "invalid",
                f"audio request {total_ms} ms exceeds cap {max_cap_ms:.0f} ms",
            )
        source = _source_path(store)
        served_dir = _served_dir(index_path, run_id)
        decoded: list[tuple[int, int, bytes]] = []
        with tempfile.TemporaryDirectory(prefix="svaf_audio_") as tmp:
            for position, (start, end) in enumerate(clips):
                workdir = Path(tmp) / f"span_{position}"
                try:
                    bundle = decode_audio(
                        source,
                        workdir=workdir,
                        start_ms=start,
                        length_ms=end - start,
                        need_16k=True,
                        need_32k=False,
                        detect_silence=False,
                    )
                except (ExtractorUnavailable, OSError) as exc:
                    raise ProtocolError(
                        "invalid", f"audio decode failed: {exc}"
                    ) from exc
                wav_path = Path(bundle.wav16)
                if not wav_path.is_file():
                    raise ProtocolError(
                        "invalid", f"audio decode produced no wav for {start}-{end}"
                    )
                decoded.append((start, end, wav_path.read_bytes()))
        _charge_media(
            store, run_id, media_items=len(clips), audio_ms=total_ms
        )
        served_dir.mkdir(parents=True, exist_ok=True)
        items: list[dict] = []
        for start, end, payload in decoded:
            path = served_dir / f"audio_{start}_{end}.wav"
            path.write_bytes(payload)
            evidence_id = _register_served(
                store,
                run_id,
                kind="audio",
                layer="audio",
                t_start_ms=start,
                t_end_ms=end,
                grain="continuous",
                samples=None,
                params={
                    "surface": "audio",
                    "sample_rate": 16000,
                    "channels": 1,
                },
                path=path,
                bytes_sha256=hashlib.sha256(payload).hexdigest(),
            )
            items.append({
                "evidence_id": evidence_id,
                "kind": "audio",
                "path": str(path),
                "mime": "audio/wav",
                "t_start_ms": start,
                "t_end_ms": end,
                "grain": "continuous",
            })
        return {"items": items}
    finally:
        store.close()


def _hit_modality(citations: list) -> str | None:
    for citation in citations or []:
        if isinstance(citation, dict) and citation.get("modality"):
            return str(citation["modality"])
    return None


def _trim_citations(citations: list) -> list[dict]:
    trimmed: list[dict] = []
    for citation in citations or []:
        if not isinstance(citation, dict):
            continue
        item = {
            "evidence_id": citation.get("evidence_id"),
            "modality": citation.get("modality"),
            "t_start_ms": citation.get("t_start_ms"),
            "t_end_ms": citation.get("t_end_ms"),
        }
        if citation.get("observation_id") is not None:
            item["observation_id"] = citation["observation_id"]
        if citation.get("claim_id") is not None:
            item["claim_id"] = citation["claim_id"]
        trimmed.append(item)
    return trimmed


def _hit_claim_id(item: dict, citations: list) -> object:
    if item.get("kind") == "claim" and item.get("ref_id") is not None:
        return item.get("ref_id")
    for citation in citations or []:
        if isinstance(citation, dict) and citation.get("claim_id") is not None:
            return citation["claim_id"]
    return None


def _search_hits(result: dict, top_k: int) -> list[dict]:
    hits: list[dict] = []
    seen: set[tuple[str, int, int]] = set()
    for claim in result.get("claims") or []:
        if len(hits) >= top_k:
            break
        text = str(claim.get("text") or "").strip()
        if not text:
            continue
        start = int(claim.get("t_start_ms") or 0)
        end = int(claim.get("t_end_ms") or 0)
        key = (text, start, end)
        if key in seen:
            continue
        seen.add(key)
        citations = claim.get("citations") or []
        hits.append({
            "text": text,
            "kind": claim.get("kind"),
            "t_start_ms": start,
            "t_end_ms": end,
            "modality": _hit_modality(citations),
            "claim_id": _hit_claim_id(claim, citations),
            "citations": _trim_citations(citations),
        })
    for hit in result.get("retrieved") or []:
        if len(hits) >= top_k:
            break
        text = str(hit.get("text") or "").strip()
        if not text:
            continue
        start = int(hit.get("t_start_ms") or 0)
        end = int(hit.get("t_end_ms") or 0)
        key = (text, start, end)
        if key in seen:
            continue
        seen.add(key)
        citations = hit.get("citations") or []
        entry = {
            "text": text,
            "kind": hit.get("kind"),
            "t_start_ms": start,
            "t_end_ms": end,
            "modality": _hit_modality(citations),
            "claim_id": _hit_claim_id(hit, citations),
            "citations": _trim_citations(citations),
        }
        if hit.get("score") is not None:
            entry["score"] = hit.get("score")
        hits.append(entry)
    return hits


def search_index(
    index: str | Path,
    query: str,
    *,
    at: str | int | None = None,
    top_k: int = 10,
) -> dict:
    """Search recorded observations/claims/events through svaf_query."""
    text = str(query or "").strip()
    if not text:
        raise ProtocolError("invalid", "query must be non-empty")
    at_ms = parse_ts(at) if at is not None else None
    try:
        limit = int(top_k)
    except (TypeError, ValueError) as exc:
        raise ProtocolError("invalid", f"invalid top_k: {top_k!r}") from exc
    if limit <= 0:
        raise ProtocolError("invalid", f"invalid top_k: {top_k!r}")
    store = _open_store(Path(index))
    try:
        from svaf_query import query as run_query

        result = run_query(store, text, at=at_ms, top_k=limit)
    finally:
        store.close()
    result_at = result.get("at_ms")
    return {
        "query": text,
        "at_ms": result_at if result_at is not None else at_ms,
        "hits": _search_hits(result, limit),
        "status": result.get("status"),
        "answer": result.get("answer"),
    }


# ── Record / verify ──────────────────────────────────────────────────────────


def _merge_intervals(
    intervals: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(
        (min(a, b), max(a, b)) for a, b in intervals
    ):
        if merged and start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def _span_in_intervals(
    intervals: list[tuple[int, int]], start: int, end: int
) -> bool:
    for lo, hi in _merge_intervals(intervals):
        if lo <= start and end <= hi:
            return True
    return False


def _shots_covered(
    cited: list[dict],
    layer: str,
    shots: list[Shot],
    start: int,
    end: int,
) -> bool:
    allowed = {"visual", "text"} if layer == "text" else {layer}
    usable = [ev for ev in cited if ev.get("layer") in allowed]
    if not usable:
        return False
    for shot in shots:
        if shot.end_ms <= start or shot.start_ms >= end:
            continue
        found = False
        for ev in usable:
            if ev.get("grain") == "continuous":
                ev_start = int(ev["t_start_ms"])
                ev_end = int(ev["t_end_ms"])
                if max(shot.start_ms, ev_start) < min(shot.end_ms, ev_end):
                    found = True
                    break
                continue
            try:
                samples = [
                    int(value) for value in (ev.get("samples") or [])
                ]
            except (TypeError, ValueError):
                samples = []
            if not samples and ev.get("grain") == "point":
                samples = [int(ev["t_start_ms"])]
            if any(shot.start_ms <= t < shot.end_ms for t in samples):
                found = True
                break
        if not found:
            return False
    return True


def _draft_int(
    value: object, field: str, *, label: str, ordinal: int
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: {field} must be an integer",
        )
    return value


def _draft_confidence(
    draft: dict, default: float, *, label: str, ordinal: int
) -> float:
    raw = draft.get("confidence")
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: invalid confidence {raw!r}",
        )
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: invalid confidence {raw!r}",
        ) from exc
    if not 0.0 <= value <= 1.0:
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: confidence out of range: {raw!r}",
        )
    return value


def _validate_record_draft(
    draft: object,
    *,
    label: str,
    ordinal: int,
    duration: int,
    served: dict[str, dict],
    config: dict,
    shots: list[Shot],
) -> dict:
    if not isinstance(draft, dict):
        raise ProtocolError(
            "invalid", f"{label}: observation {ordinal} must be an object"
        )
    evidence_ids = draft.get("evidence_ids")
    if not isinstance(evidence_ids, list) or not evidence_ids:
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: evidence_ids must be a "
            "non-empty list",
        )
    for evidence_id in evidence_ids:
        if not isinstance(evidence_id, str) or evidence_id not in served:
            raise ProtocolError(
                "invalid",
                f"{label}: observation {ordinal}: evidence "
                f"{evidence_id!r} was not served to this run",
            )
    cited = [served[evidence_id] for evidence_id in evidence_ids]
    kind = draft.get("kind")
    if not isinstance(kind, str) or not kind.strip():
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: kind must be a non-empty string",
        )
    start = _draft_int(
        draft.get("t_start_ms"), "t_start_ms", label=label, ordinal=ordinal
    )
    end = _draft_int(
        draft.get("t_end_ms"), "t_end_ms", label=label, ordinal=ordinal
    )
    if start < 0 or start > end or end > duration:
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: time span [{start}, {end}] "
            f"is outside the media duration {duration}",
        )
    raw_payload = draft.get("payload")
    if raw_payload is not None and not isinstance(raw_payload, dict):
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: payload must be an object",
        )
    text = draft.get("text")
    if text is not None and not isinstance(text, str):
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: text must be a string",
        )

    if kind in _COVER_KINDS:
        layer = draft.get("layer")
        if layer not in _COVER_LAYERS:
            raise ProtocolError(
                "invalid",
                f"{label}: observation {ordinal}: cover note requires layer "
                f"in {sorted(_COVER_LAYERS)}",
            )
        if end <= start:
            raise ProtocolError(
                "invalid",
                f"{label}: observation {ordinal}: cover note requires "
                "t_end_ms > t_start_ms",
            )
        raw_granularity = config.get("granularity")
        granularity = (
            raw_granularity if isinstance(raw_granularity, dict) else {}
        )
        grain_spec = granularity.get(layer, _DEFAULT_GRANULARITY[layer])
        if grain_spec == "continuous":
            spans = [
                (int(ev["t_start_ms"]), int(ev["t_end_ms"]))
                for ev in cited
                if ev.get("grain") == "continuous"
                and ev.get("layer") == layer
                and int(ev["t_end_ms"]) > int(ev["t_start_ms"])
            ]
            if not _span_in_intervals(spans, start, end):
                raise ProtocolError(
                    "invalid",
                    f"{label}: observation {ordinal}: {layer} cover note "
                    f"[{start}, {end}] is not continuously covered by cited "
                    "evidence",
                )
        elif grain_spec == "shots@1":
            if not _shots_covered(cited, layer, shots, start, end):
                raise ProtocolError(
                    "invalid",
                    f"{label}: observation {ordinal}: {layer} cover note "
                    f"[{start}, {end}] does not cover every intersecting "
                    "shot at shots@1 granularity",
                )
        else:
            raise ProtocolError(
                "invalid",
                f"{label}: observation {ordinal}: unsupported granularity "
                f"for {layer}: {grain_spec!r}",
            )
        payload = dict(raw_payload or {})
        if text is not None:
            payload["text"] = text
        if not payload.get("text"):
            payload["text"] = (
                "nothing perceived" if kind == "empty" else ""
            )
        payload["covers"] = [start, end]
        payload["grain"] = grain_spec
        confidence = _draft_confidence(
            draft, 0.8, label=label, ordinal=ordinal
        )
        return {
            "cover": True,
            "kind": kind,
            "layer": layer,
            "grain": grain_spec,
            "start": start,
            "end": end,
            "evidence_ids": list(evidence_ids),
            "payload": payload,
            "confidence": confidence,
        }

    modality = draft.get("modality")
    if modality not in _CONTENT_MODALITIES:
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: modality must be one of "
            f"{sorted(_CONTENT_MODALITIES)}",
        )
    extents = [
        (int(ev["t_start_ms"]), int(ev["t_end_ms"])) for ev in cited
    ]
    if not _span_in_intervals(extents, start, end):
        raise ProtocolError(
            "invalid",
            f"{label}: observation {ordinal}: span [{start}, {end}] is "
            "not contained in the cited evidence",
        )
    payload = dict(raw_payload or {})
    if text is not None:
        payload["text"] = text
    confidence = _draft_confidence(
        draft, 0.6, label=label, ordinal=ordinal
    )
    return {
        "cover": False,
        "kind": kind,
        "layer": None,
        "grain": None,
        "modality": modality,
        "start": start,
        "end": end,
        "evidence_ids": list(evidence_ids),
        "payload": payload,
        "confidence": confidence,
    }


def record_observations(
    index: str | Path,
    *,
    run_id: int,
    observations: list[dict],
) -> dict:
    """Validate all drafts, then record evidence-bound observations."""
    index_path = Path(index)
    label = str(index_path)
    store = _open_store(index_path)
    try:
        try:
            target = _normalize_run_id(run_id)
        except ProtocolError as exc:
            raise ProtocolError("invalid", f"{label}: {exc}") from exc
        try:
            config = store.get_run_config(target)
        except StoreError as exc:
            raise ProtocolError(
                "invalid", f"{label}: unknown run {run_id}: {exc}"
            ) from exc
        if not isinstance(observations, list):
            raise ProtocolError(
                "invalid", f"{label}: observations must be a list"
            )
        duration = _coverage_duration(store)
        served = {
            str(row["id"]): row
            for row in store.served_evidence_for_run(target)
        }
        shots = _digest_shots(_load_digest(store))
        if not shots and duration > 0:
            shots = [Shot(0, duration)]
        plans = [
            _validate_record_draft(
                draft,
                label=label,
                ordinal=ordinal,
                duration=duration,
                served=served,
                config=config,
                shots=shots,
            )
            for ordinal, draft in enumerate(observations, start=1)
        ]
        perceiver = str(config.get("perceiver") or "unknown")
        observation_ids: list[int] = []
        evidence_count = 0
        coverage_written: list[dict] = []
        for plan in plans:
            start = plan["start"]
            end = plan["end"]
            if plan["cover"]:
                kind = plan["kind"]
                layer = plan["layer"]
                status = "complete" if kind == "cover" else "empty"
                observation_id = store.add_observation(
                    None,
                    media_id=store.media_id,
                    run_id=target,
                    raw_t_start_ms=start,
                    raw_t_end_ms=end,
                    modality=layer,
                    kind=kind,
                    payload=plan["payload"],
                    confidence=plan["confidence"],
                    confidence_kind="model_score",
                    extractor="perceiver",
                    extractor_version="1",
                    model=perceiver,
                    time_precision="range",
                    evidence_ids=plan["evidence_ids"],
                )
                reason = (
                    f"perceiver {perceiver} "
                    f"{'cover note' if kind == 'cover' else 'empty note'}"
                )
                store.add_coverage_segment(
                    run_id=target,
                    layer=layer,
                    t_start_ms=start,
                    t_end_ms=end,
                    status=status,
                    sampled_ms=end - start,
                    observations_n=1,
                    reason=reason,
                    extractor="perceiver",
                )
                coverage_written.append({
                    "layer": layer,
                    "t_start_ms": start,
                    "t_end_ms": end,
                    "status": status,
                })
            else:
                observation_id = store.add_observation(
                    None,
                    media_id=store.media_id,
                    run_id=target,
                    raw_t_start_ms=start,
                    raw_t_end_ms=end,
                    modality=plan["modality"],
                    kind=plan["kind"],
                    payload=plan["payload"],
                    confidence=plan["confidence"],
                    confidence_kind="model_score",
                    extractor="perceiver",
                    extractor_version="1",
                    model=perceiver,
                    time_precision="point" if start == end else "range",
                    evidence_ids=plan["evidence_ids"],
                )
            observation_ids.append(observation_id)
            evidence_count += len(dict.fromkeys(plan["evidence_ids"]))
        store.index_search(target)
        return {
            "status": "success",
            "observation_ids": observation_ids,
            "evidence_count": evidence_count,
            "coverage_written": coverage_written,
        }
    finally:
        store.close()


def verify_recorded(
    index: str | Path, *, run_id: int | None = None
) -> dict:
    """Check recorded perceiver observations and their evidence links."""
    store = _open_store(Path(index))
    try:
        target: int | None = None
        if run_id is not None:
            target = _normalize_run_id(run_id)
            _require_run(store, target)
        media_id = store.media_id
        problems: list[dict] = []
        checked = 0
        ok = 0
        with store._lock:
            rows = store._conn.execute(
                """
                SELECT id, run_id, modality, kind, t_start_ms, t_end_ms
                FROM observations
                WHERE media_id = ? AND status = 'active'
                  AND extractor = 'perceiver'
                  AND (? IS NULL OR run_id = ?)
                ORDER BY id
                """,
                (media_id, target, target),
            ).fetchall()
            for row in rows:
                checked += 1
                observation_id = int(row["id"])
                issues: list[str] = []
                links = [
                    str(link["evidence_id"])
                    for link in store._conn.execute(
                        "SELECT evidence_id FROM observation_evidence "
                        "WHERE observation_id = ?",
                        (observation_id,),
                    ).fetchall()
                ]
                kind = str(row["kind"])
                if kind in _COVER_KINDS:
                    expected = "complete" if kind == "cover" else "empty"
                    segment = store._conn.execute(
                        """
                        SELECT 1 FROM coverage_segments
                        WHERE media_id = ? AND run_id = ? AND layer = ?
                          AND t_start_ms = ? AND t_end_ms = ? AND status = ?
                        LIMIT 1
                        """,
                        (
                            media_id,
                            int(row["run_id"]),
                            str(row["modality"]),
                            int(row["t_start_ms"]),
                            int(row["t_end_ms"]),
                            expected,
                        ),
                    ).fetchone()
                    if segment is None:
                        issues.append(
                            f"missing {expected} coverage segment for "
                            f"{row['modality']} "
                            f"[{row['t_start_ms']}, {row['t_end_ms']}]"
                        )
                elif not links:
                    issues.append("no linked evidence")
                for evidence_id in links:
                    served = store._conn.execute(
                        "SELECT 1 FROM served_evidence WHERE id = ?",
                        (evidence_id,),
                    ).fetchone()
                    if served is None:
                        issues.append(
                            f"linked evidence not served: {evidence_id}"
                        )
                for issue in issues:
                    problems.append({
                        "observation_id": observation_id,
                        "issue": issue,
                    })
                if not issues:
                    ok += 1
        return {
            "status": "ok" if not problems else "issues",
            "checked": checked,
            "ok": ok,
            "problems": problems,
        }
    finally:
        store.close()
