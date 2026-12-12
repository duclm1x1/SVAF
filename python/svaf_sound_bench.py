"""Score SVAF sound answers against the sound-event benchmark."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from svaf_query import query
from svaf_store import SVAFStore

DEFAULT_QUESTIONS = Path(__file__).resolve().parent.parent / "test" / "fixtures" / "sound_qa_10.json"


def score(index: str, questions_path: str) -> dict:
    questions = json.loads(Path(questions_path).read_text(encoding="utf-8"))
    store = SVAFStore.open(index)
    rows = []
    hits = 0
    try:
        for item in questions:
            result = query(store, item["question"], at=item["at"], top_k=10)
            texts = [claim["text"].casefold() for claim in result["claims"]]
            texts += [hit["text"].casefold() for hit in result["retrieved"]]
            matched = any(
                any(expected.casefold() in text for expected in item["expected"])
                for text in texts
            )
            if matched:
                hits += 1
            rows.append({
                "at": item["at"],
                "question": item["question"],
                "expected": item["expected"],
                "matched": matched,
                "claims": texts[:8],
            })
    finally:
        store.close()
    return {
        "count": len(rows),
        "accuracy": hits / len(rows) if rows else None,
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
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
