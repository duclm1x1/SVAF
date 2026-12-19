"""Accuracy and citation scoring for SVAF v4 System B (runner) answers.

Scores ``svaf_runner.read_video`` results against human-authored questions.
Scoring is offline and deterministic; the only network use is the runner call
itself, which ``run_eval`` makes once per question with the configured
provider. See ``docs/EVAL-v4.md`` for the independent Q/A protocol.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import svaf_protocol
import svaf_runner


def _casefold(text) -> str:
    return str(text or "").casefold()


def _term_in(term, text: str) -> bool:
    pattern = rf"(?<!\w){re.escape(_casefold(term))}(?!\w)"
    return re.search(pattern, text) is not None


def _claim_ids(claim: dict) -> list[str]:
    ids = claim.get("evidence_ids") or []
    return [str(value) for value in ids if value]


def _overlaps(start: int, end: int, gap_start: int, gap_end: int) -> bool:
    if start == end:
        return gap_start <= start <= gap_end
    return start < gap_end and gap_start < end


def _layer_gaps(gaps) -> dict[str, list[tuple[int, int]]]:
    """Normalize gaps to ``{layer: [(start, end), ...]}``.

    Accepts the ``read_video`` shape ``{layer: [[a, b], ...]}``. A bare list of
    spans is treated as one layer named ``""``.
    """
    if isinstance(gaps, dict):
        raw = gaps
    else:
        raw = {"": list(gaps or [])}
    layers: dict[str, list[tuple[int, int]]] = {}
    for layer, entries in raw.items():
        spans: list[tuple[int, int]] = []
        for entry in entries or []:
            if isinstance(entry, dict):
                start = entry.get("start", entry.get("t_start_ms"))
                end = entry.get("end", entry.get("t_end_ms"))
            elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                start, end = entry
            else:
                continue
            if start is None or end is None:
                continue
            spans.append((int(start), int(end)))
        layers[str(layer)] = spans
    return layers


def _claim_in_gaps(claim: dict, spans: list[tuple[int, int]]) -> bool:
    start = int(claim.get("t_start_ms") or 0)
    end = int(claim.get("t_end_ms") or 0)
    return any(_overlaps(start, end, gs, ge) for gs, ge in spans)


def score_answer(result: dict, item: dict) -> dict:
    """Score one answer.

    - ``answer_hit``: any expected term appears in the answer or in any claim
      text. Matching is case-insensitive and on word boundaries, so ``"3"``
      does not match ``"3000"``.
    - ``citation_valid``: there is at least one claim, and every claim cites at
      least one evidence id that appears in ``result["citations"]``.
    - ``claims_outside_coverage``: claims that fall in a gap. If the item has a
      ``layer`` it is checked against that layer's gaps only (a missing layer
      counts as no gaps). With no ``layer``, a claim counts only when it
      overlaps gaps in every layer present in ``result["gaps"]``, i.e. no layer
      covered it. Point claims count when inside a gap; range claims count when
      they overlap a gap (touching a boundary is not overlap).
    - ``score``: 1.0 only when all three hold, otherwise 0.0.

    ``t_start_ms``/``t_end_ms``/``genre`` on the item are carried through for
    the human-authored protocol but do not gate this score.
    """
    answer = result.get("answer") or ""
    claims = [claim for claim in (result.get("claims") or []) if isinstance(claim, dict)]
    haystacks = [_casefold(answer)] + [_casefold(claim.get("text")) for claim in claims]
    matched = [
        term
        for term in item.get("expected_terms") or []
        if any(_term_in(term, text) for text in haystacks)
    ]
    answer_hit = bool(matched)

    citation_ids = {
        str(citation.get("evidence_id"))
        for citation in (result.get("citations") or [])
        if isinstance(citation, dict) and citation.get("evidence_id")
    }
    citation_valid = bool(claims) and all(
        any(evidence_id in citation_ids for evidence_id in _claim_ids(claim))
        for claim in claims
    )

    layer_gaps = _layer_gaps(result.get("gaps"))
    layer = item.get("layer")
    outside = 0
    for claim in claims:
        if layer:
            counted = _claim_in_gaps(claim, layer_gaps.get(str(layer), []))
        else:
            counted = bool(layer_gaps) and all(
                _claim_in_gaps(claim, spans) for spans in layer_gaps.values()
            )
        if counted:
            outside += 1

    passed = answer_hit and citation_valid and outside == 0
    return {
        "answer_hit": answer_hit,
        "citation_valid": citation_valid,
        "claims_outside_coverage": outside,
        "matched_terms": matched,
        "score": 1.0 if passed else 0.0,
    }


def load_qa(path: str | Path) -> list[dict]:
    """Load QA items from a JSON list or ``{"items": [...]}`` object."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("items") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError("QA file must be a list or an object with an items list")
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not str(item.get("question") or "").strip():
            raise ValueError(f"QA item {index} needs a non-empty question")
        if not isinstance(item.get("expected_terms"), list) or not item["expected_terms"]:
            raise ValueError(f"QA item {index} needs a non-empty expected_terms list")
    return items


def _error_entry(item: dict, exc: Exception) -> dict:
    return {
        "question": item["question"],
        "error": str(exc),
        "score": {
            "answer_hit": False,
            "citation_valid": False,
            "claims_outside_coverage": 0,
            "matched_terms": [],
            "score": 0.0,
        },
    }


def run_eval(
    video,
    qa: list[dict],
    *,
    output_dir=None,
    model_config: dict | None = None,
    client=None,
    preset: str = "brief",
    budget: dict | None = None,
) -> dict:
    """Ask every question through the runner and score the answers.

    A question that raises a runner, model or protocol error (for example an
    unreadable source) is recorded with ``error`` and scores 0; the remaining
    questions still run.
    """
    entries: list[dict] = []
    for item in qa:
        try:
            result = svaf_runner.read_video(
                video,
                question=item["question"],
                output_dir=output_dir,
                preset=preset,
                model_config=model_config,
                client=client,
                budget=budget,
            )
        except (
            svaf_runner.RunnerError,
            svaf_runner.ModelError,
            svaf_protocol.ProtocolError,
        ) as exc:
            entries.append(_error_entry(item, exc))
            continue
        score = score_answer(result, item)
        entries.append({
            "question": item["question"],
            "answer": result.get("answer", ""),
            "claims_n": len(result.get("claims") or []),
            "score": score,
        })

    n = len(entries)
    hits = sum(1 for entry in entries if entry["score"]["score"] == 1.0)
    valid = sum(1 for entry in entries if entry["score"]["citation_valid"])
    honesty = sum(entry["score"]["claims_outside_coverage"] for entry in entries)
    return {
        "system": "B",
        "video": str(video),
        "model": (model_config or {}).get("answer_model"),
        "n": n,
        "items": entries,
        "accuracy": float(hits / n) if n else 0.0,
        "citation_rate": float(valid / n) if n else 0.0,
        "honesty_violations": int(honesty),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Score System B (SVAF Runner) answers against a QA set."
    )
    parser.add_argument("--video", required=True, help="Video path or URL")
    parser.add_argument("--qa", required=True, help="QA JSON file")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--preset", choices=["brief", "rich"], default="brief")
    args = parser.parse_args(argv)

    config = svaf_runner.provider_config()
    if config is None:
        print(json.dumps({
            "status": "error",
            "error": svaf_runner.MODEL_NOT_CONFIGURED_MESSAGE,
            "code": "config_error",
        }, ensure_ascii=False, indent=2))
        return 2
    try:
        qa = load_qa(args.qa)
    except (OSError, ValueError) as exc:
        print(json.dumps({
            "status": "error", "error": str(exc), "code": "invalid_qa",
        }, ensure_ascii=False, indent=2))
        return 2

    is_url = re.match(r"https?://", args.video) is not None
    if not is_url and not Path(args.video).is_file():
        print(json.dumps({
            "status": "error",
            "error": f"source not found: {args.video}",
            "code": "invalid_source",
        }, ensure_ascii=False, indent=2))
        return 2

    try:
        result = run_eval(
            args.video,
            qa,
            output_dir=args.output_dir,
            model_config=config,
            preset=args.preset,
        )
    except svaf_protocol.ProtocolError as exc:
        print(json.dumps({
            "status": "error", "error": str(exc), "code": "invalid_source",
        }, ensure_ascii=False, indent=2))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
