"""Score cross-modal fusion answers: one answer must cite every required channel."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from svaf_query import query
from svaf_store import SVAFStore

DEFAULT_QUESTIONS = (
    Path(__file__).resolve().parent.parent
    / "test" / "fixtures" / "fusion_qa_10.json"
)


def _rows(result: dict) -> list[dict]:
    rows = []
    for claim in result.get("claims", []):
        modalities = {
            citation.get("modality")
            for citation in claim.get("citations", [])
            if citation.get("modality")
        }
        rows.append({
            "text": claim["text"],
            "kind": claim.get("kind"),
            "modalities": modalities,
        })
    for hit in result.get("retrieved", []):
        modalities = {
            citation.get("modality")
            for citation in hit.get("citations", [])
            if citation.get("modality")
        }
        rows.append({
            "text": hit["text"],
            "kind": hit.get("kind"),
            "modalities": modalities,
        })
    return rows


def _match(rows: list[dict], required: dict) -> dict | None:
    channel = required["channel"]
    keywords = [str(item).casefold() for item in required["any"]]
    for row in rows:
        if channel not in row["modalities"]:
            continue
        text = row["text"].casefold()
        if any(keyword in text for keyword in keywords):
            return row
    return None


def score(index: str, questions_path: str) -> dict:
    data = json.loads(Path(questions_path).read_text(encoding="utf-8"))
    items = data["questions"] if isinstance(data, dict) else data
    store = SVAFStore.open(index)
    rows = []
    complete = 0
    matched_groups = 0
    total_groups = 0
    try:
        for item in items:
            result = query(
                store, item["question"], at=item["at"],
                window_ms=item.get("window_ms", 10000), top_k=30,
            )
            evidence_rows = _rows(result)
            channels = {}
            for required in item["required"]:
                found = _match(evidence_rows, required)
                channels[required["channel"]] = {
                    "matched": found is not None,
                    "expected": required["any"],
                    "text": found["text"] if found else None,
                }
                total_groups += 1
                if found is not None:
                    matched_groups += 1
            all_matched = all(value["matched"] for value in channels.values())
            if all_matched:
                complete += 1
            rows.append({
                "at": item["at"],
                "question": item["question"],
                "complete": all_matched,
                "channels": channels,
                "missing": [
                    name for name, value in channels.items()
                    if not value["matched"]
                ],
                "answer": result["answer"][:500],
            })
    finally:
        store.close()
    total = len(rows)
    return {
        "count": total,
        "accuracy": complete / total if total else None,
        "channel_recall": matched_groups / total_groups if total_groups else None,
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
        "channel_recall": result["channel_recall"],
        "misses": [row for row in result["rows"] if not row["complete"]],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
