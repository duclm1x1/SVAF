"""Held-out three-genre evaluation with context-budget calibration."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from svaf_context import build_context
from svaf_store import SVAFStore

DEFAULT_QUESTIONS = Path(__file__).resolve().parent.parent / "test" / "fixtures" / "heldout_10.json"


def _score_index(index: str, items: list[dict], budget: int) -> dict:
    store = SVAFStore.open(index)
    rows = []
    try:
        for item in items:
            result = build_context(
                store, question=item["question"], at=item.get("at"),
                token_budget=budget,
            )
            content = result["content"].casefold()
            expected = [str(value) for value in item["expected"]]
            found = [value for value in expected if value.casefold() in content]
            matched = bool(found)
            rows.append({
                "question": item["question"],
                "at": item.get("at"),
                "expected": expected,
                "found": found,
                "matched": matched,
                "tokens": result["token_estimate"],
                "has_timestamp": bool(re.search(r"\[\d{2}:\d{2}", content)),
            })
    finally:
        store.close()
    total = len(rows)
    return {
        "count": total,
        "accuracy": sum(row["matched"] for row in rows) / total if total else None,
        "citation_rate": (
            sum(row["has_timestamp"] for row in rows) / total if total else None
        ),
        "avg_tokens": (
            sum(row["tokens"] for row in rows) / total if total else None
        ),
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", required=True)
    parser.add_argument("--explainer", required=True)
    parser.add_argument("--briefing", required=True)
    parser.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    parser.add_argument("--budgets", default="600,1200,2500,4000")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    items = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    indexes = {
        "game": args.game,
        "explainer": args.explainer,
        "briefing": args.briefing,
    }
    grouped = {}
    for item in items:
        grouped.setdefault(item["genre"], []).append(item)

    budgets = [int(value) for value in args.budgets.split(",") if value.strip()]
    report = {"budgets": {}, "default_budget": 2500}
    for budget in budgets:
        per_genre = {
            genre: _score_index(indexes[genre], grouped.get(genre, []), budget)
            for genre in ("game", "explainer", "briefing")
        }
        total = sum(row["count"] for row in per_genre.values())
        hits = sum(row["accuracy"] * row["count"] for row in per_genre.values())
        report["budgets"][str(budget)] = {
            "genres": {
                genre: {
                    "count": row["count"],
                    "accuracy": row["accuracy"],
                    "citation_rate": row["citation_rate"],
                    "avg_tokens": row["avg_tokens"],
                }
                for genre, row in per_genre.items()
            },
            "overall_accuracy": hits / total if total else None,
        }
        if budget == 2500:
            report["default"] = per_genre
    if args.output:
        Path(args.output).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps({
        "overall_accuracy": {
            budget: round(value["overall_accuracy"] or 0, 3)
            for budget, value in report["budgets"].items()
        },
        "default": {
            genre: {
                "accuracy": report["default"][genre]["accuracy"],
                "citation_rate": report["default"][genre]["citation_rate"],
            }
            for genre in ("game", "explainer", "briefing")
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
