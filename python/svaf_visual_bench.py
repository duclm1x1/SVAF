"""Score SVAF visual answers against manually authored keyframe labels."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from svaf_query import query
from svaf_store import SVAFStore

DEFAULT_QUESTIONS = Path(__file__).resolve().parent.parent / "test" / "fixtures" / "visual_qa_20.json"


def score(index: str, questions_path: str) -> dict:
    questions = json.loads(Path(questions_path).read_text(encoding="utf-8"))
    store = SVAFStore.open(index)
    rows = []
    hits = 0
    reciprocal = 0.0
    try:
        for item in questions["questions"]:
            result = query(
                store, item["question"], at=item["at"], top_k=10
            )
            texts = [claim["text"].casefold() for claim in result["claims"]]
            texts += [hit["text"].casefold() for hit in result["retrieved"]]
            rank = next(
                (
                    index + 1 for index, text in enumerate(texts)
                    if any(expected.casefold() in text for expected in item["expected"])
                ),
                None,
            )
            if rank is not None:
                hits += 1
                reciprocal += 1.0 / rank
            rows.append({
                "at": item["at"],
                "question": item["question"],
                "expected": item["expected"],
                "rank": rank,
                "matched": rank is not None,
                "answer": result["answer"][:300],
            })
    finally:
        store.close()
    total = len(rows)
    return {
        "count": total,
        "accuracy": hits / total if total else None,
        "mrr": reciprocal / total if total else None,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("index")
    parser.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = score(args.index, args.questions)
    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps({
        "count": result["count"],
        "accuracy": result["accuracy"],
        "mrr": result["mrr"],
        "misses": [
            row for row in result["rows"] if not row["matched"]
        ],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
