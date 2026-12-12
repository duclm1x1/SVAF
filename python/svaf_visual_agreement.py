"""Compare independent vision answers with the visual label fixture."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def load_answers(path: str) -> dict[int, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("answers") or data.get("items") or []
    return {int(item["q"]): str(item.get("answer") or "") for item in data}


def score(labels_path: str, answer_paths: list[str]) -> dict:
    labels = json.loads(Path(labels_path).read_text(encoding="utf-8"))["questions"]
    models = {Path(path).stem: load_answers(path) for path in answer_paths}
    rows = []
    for index, item in enumerate(labels, start=1):
        expected = [value.casefold() for value in item["expected"]]
        row = {
            "q": index,
            "at": item["at"],
            "question": item["question"],
            "expected": item["expected"],
            "models": {},
        }
        for name, answers in models.items():
            answer = answers.get(index, "")
            row["models"][name] = {
                "answer": answer,
                "matched": any(value in answer.casefold() for value in expected),
            }
        rows.append(row)
    summary = {}
    for name in models:
        matched = sum(1 for row in rows if row["models"][name]["matched"])
        summary[name] = matched / len(rows) if rows else None
    return {"summary": summary, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("labels")
    parser.add_argument("answers", nargs="+")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = score(args.labels, args.answers)
    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps(result["summary"], ensure_ascii=False))
    for row in result["rows"]:
        values = {
            name: (value["matched"], value["answer"])
            for name, value in row["models"].items()
        }
        print(row["q"], row["question"], values)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
