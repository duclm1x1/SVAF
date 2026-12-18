"""One-call, token-budgeted video context for any LLM.

This is the model-agnostic product surface: one call returns the video's
metadata, coverage, cited facts and gaps, instead of making every chat model
orchestrate query/zoom/verify by hand.
"""

from __future__ import annotations

import re

from svaf_answer import format_timestamp
from svaf_query import query
from svaf_store import SVAFStore


def _merged_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _sound_perceived_fully(windows: list[dict], duration: int) -> bool:
    if duration <= 0:
        return False
    spans = _merged_spans([
        (
            max(0, int(window["start_ms"])),
            min(duration, int(window["end_ms"])),
        )
        for window in windows
        if "sound" in (window.get("layers") or [])
    ])
    return len(spans) == 1 and spans[0][0] <= 0 and spans[0][1] >= duration


def _not_run_line(store: SVAFStore) -> str | None:
    config = store.get_run_config() or {}
    if "depth" not in config:
        return None
    duration = int((store.media or {}).get("duration_ms") or 0)
    coverage = store.coverage_summary()
    not_run: list[str] = []
    if int((coverage.get("text") or {}).get("skipped_ms") or 0) > 0:
        not_run.append("text(ocr)")
    if (
        config.get("depth") == "read"
        and config.get("sound") is not True
        and config.get("has_audio", True)
        and duration > 0
        and not _sound_perceived_fully(
            config.get("perceived_windows") or [], duration
        )
    ):
        not_run.append("audio(sound)")
    speaker = coverage.get("speaker") or {}
    if duration > 0 and int(speaker.get("skipped_ms") or 0) == duration:
        not_run.append("speaker")
    if not not_run:
        return None
    return (
        "not_run: " + ", ".join(not_run)
        + " — use svaf_look (source pixels) or svaf_perceive_window "
          "(OCR+sound for a span) to fill gaps"
    )


def _coverage_lines(store: SVAFStore) -> list[str]:
    coverage = store.coverage_summary()
    parts = []
    for layer in ("speech", "text", "visual", "audio", "speaker"):
        value = coverage.get(layer) or {}
        ratio = value.get("ratio")
        if ratio is None:
            continue
        parts.append(f"{layer}={ratio:.2f}")
    return ["coverage: " + ", ".join(parts)] if parts else []


def _claim_line(claim: dict) -> str:
    stamp = format_timestamp(claim["t_start_ms"])
    text = re.sub(r"^\[\d{2}:\d{2}(?::\d{2})?\]\s*", "", claim["text"])
    modalities = sorted({
        citation.get("modality")
        for citation in claim.get("citations", [])
        if citation.get("modality")
    })
    suffix = f" [{','.join(modalities)}]" if modalities else ""
    return f"[{stamp}] {text}{suffix}"


def build_context(
    store: SVAFStore,
    *,
    question: str | None = None,
    at: str | int | None = None,
    token_budget: int = 6000,
) -> dict:
    """Return a compact `<video_content>` block plus structured metadata."""
    budget_chars = max(500, int(token_budget) * 4)
    lines = ["<video_content>"]
    media = store.media or {}
    lines.append(f"source: {media.get('path', 'unknown')}")
    if media.get("duration_ms"):
        lines.append(f"duration: {format_timestamp(media['duration_ms'])}")
    lines.extend(_coverage_lines(store))
    not_run_line = _not_run_line(store)
    if not_run_line:
        lines.append(not_run_line)

    claims = []
    if question:
        result = query(store, question, at=at, top_k=20)
        claims = [
            claim for claim in result["claims"]
            if claim.get("kind") != "observation"
            or len(str(claim.get("text") or "")) >= 60
        ] or result["claims"]
        lines.append(f"question: {question}")
        if result.get("at_ms") is not None:
            lines.append(f"at: {format_timestamp(result['at_ms'])}")
    else:
        for summary in store.summaries(level="macro")[:1]:
            lines.append(f"summary: {summary['text'][:800]}")
        for event in store.events()[:40]:
            text = str(event.get("summary") or "").strip()
            if text:
                lines.append(
                    f"[{format_timestamp(event['t_start_ms'])}] {text[:300]}"
                )

    if claims:
        lines.append("facts:")
        seen = set()
        for claim in claims:
            key = claim["text"].strip()[:160]
            if key in seen:
                continue
            seen.add(key)
            lines.append(_claim_line(claim))

    gaps = []
    for layer in ("speech", "text", "visual", "audio", "speaker"):
        for gap in store.coverage_gaps(layer)["gaps"][:8]:
            if gap["status"] in ("missing", "error"):
                gaps.append(
                    f"{gap['layer']} {format_timestamp(gap['t_start_ms'])}-"
                    f"{format_timestamp(gap['t_end_ms'])} {gap['status']}"
                )
    if gaps:
        lines.append("gaps:")
        lines.extend(gaps[:20])

    content = "\n".join(lines)
    if len(content) > budget_chars:
        content = content[:budget_chars].rstrip() + "\n... [truncated]"
    content += "\n</video_content>"
    return {
        "content": content,
        "token_estimate": len(content) // 4,
        "coverage": store.coverage_summary(),
        "question": question,
        "at": at,
    }
