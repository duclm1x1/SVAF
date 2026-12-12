"""Independent ESC-50 sound benchmark for the PANNs extractor.

ESC-50 is a human-labeled 50-class environmental sound dataset. Ten clips are
downloaded from the public GitHub mirror and classified independently of the
YouTube video.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

from svaf_sound import detect_sound_events

BASE = "https://github.com/karolpiczak/ESC-50/raw/master/audio"
CLIPS = [
    ("siren", "1-31482-B-42.wav", ["siren"]),
    ("engine", "1-18527-A-44.wav", ["engine"]),
    ("dog", "1-100032-A-0.wav", ["dog", "bark"]),
    ("footsteps", "1-155858-A-25.wav", ["footstep", "walk"]),
    ("glass_breaking", "1-20133-A-39.wav", ["glass", "shatter"]),
    ("clock_alarm", "1-13613-A-37.wav", ["alarm", "clock"]),
    ("thunderstorm", "1-101296-A-19.wav", ["thunder", "rain"]),
    ("car_horn", "1-17124-A-43.wav", ["horn"]),
    ("church_bells", "1-13571-A-46.wav", ["bell"]),
    ("airplane", "1-11687-A-47.wav", ["aircraft", "airplane"]),
]


def _download(filename: str, directory: Path) -> Path:
    path = directory / filename
    if not path.is_file():
        urllib.request.urlretrieve(f"{BASE}/{filename}", path)
    return path


def run(data_dir: str | Path) -> dict:
    directory = Path(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    rows = []
    hits = 0
    for category, filename, expected in CLIPS:
        path = _download(filename, directory)
        events = detect_sound_events(path, 5000, threshold=0.05, top_k=5)
        labels = []
        for event in events:
            if event["label"] not in labels:
                labels.append(event["label"])
        top = labels[:5]
        matched = any(
            any(word.casefold() in label.casefold() for word in expected)
            for label in top
        )
        if matched:
            hits += 1
        rows.append({
            "category": category,
            "file": filename,
            "expected": expected,
            "top5": top,
            "matched": matched,
        })
    return {
        "count": len(rows),
        "accuracy": hits / len(rows) if rows else None,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="esc50")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    result = run(args.data_dir)
    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps({
        "count": result["count"],
        "accuracy": result["accuracy"],
        "misses": [row for row in result["rows"] if not row["matched"]],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
