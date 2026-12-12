"""Three-genre, one-call read benchmark for `svaf_read`.

Each question is answered by a single token-budgeted `<video_content>` block.
Scoring checks whether the expected fact appears and whether the block carries
a timestamp citation. Fixtures are frozen before running the benchmark.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from svaf_context import build_context
from svaf_store import SVAFStore

DEFAULT_BUDGET = 2500


def _expected(item: dict) -> list[str]:
    if "expected" in item:
        return [str(value) for value in item["expected"]]
    values = []
    for required in item.get("required", []):
        values.extend(str(value) for value in required.get("any", []))
    return values


def score(index: str, questions_path: str, *, budget: int = DEFAULT_BUDGET) -> dict:
    data = json.loads(Path(questions_path).read_text(encoding="utf-8"))
    items = data["questions"] if isinstance(data, dict) else data
    store = SVAFStore.open(index)
    rows = []
    hits = 0
    cited = 0
    try:
        for item in items:
            result = build_context(
                store,
                question=item["question"],
                at=item.get("at"),
                token_budget=budget,
            )
            content = result["content"].casefold()
            expected = _expected(item)
            found = [value for value in expected if value.casefold() in content]
            has_stamp = bool(re.search(r"\[\d{2}:\d{2}", content))
            matched = bool(found)
            if matched:
                hits += 1
            if has_stamp:
                cited += 1
            rows.append({
                "at": item.get("at"),
                "question": item["question"],
                "expected": expected,
                "found": found,
                "matched": matched,
                "has_timestamp": has_stamp,
                "tokens": result["token_estimate"],
            })
    finally:
        store.close()
    total = len(rows)
    return {
        "count": total,
        "accuracy": hits / total if total else None,
        "citation_rate": cited / total if total else None,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", required=True)
    parser.add_argument("--explainer", required=True)
    parser.add_argument("--briefing", required=True)
    parser.add_argument(
        "--game-questions",
        default="test/fixtures/fusion_qa_10.json",
    )
    parser.add_argument(
        "--explainer-questions",
        default="test/fixtures/fusion_nasa_10.json",
    )
    parser.add_argument(
        "--briefing-questions",
        default="test/fixtures/read_briefing_10.json",
    )
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    results = {
        "game": score(args.game, args.game_questions, budget=args.budget),
        "explainer": score(
            args.explainer, args.explainer_questions, budget=args.budget
        ),
        "briefing": score(
            args.briefing, args.briefing_questions, budget=args.budget
        ),
    }
    total = sum(row["count"] for row in results.values())
    hits = sum(round(row["accuracy"] * row["count"]) for row in results.values())
    cited = sum(round(row["citation_rate"] * row["count"]) for row in results.values())
    results["overall"] = {
        "count": total,
        "accuracy": hits / total if total else None,
        "citation_rate": cited / total if total else None,
    }
    if args.output:
        Path(args.output).write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps({
        "genres": {
            name: {
                "count": row["count"],
                "accuracy": row["accuracy"],
                "citation_rate": row["citation_rate"],
            }
            for name, row in results.items()
        }
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
