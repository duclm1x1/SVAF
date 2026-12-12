"""Benchmark open diarization against an RTTM reference and tune a threshold."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from svaf_asr import probe_duration_ms
from svaf_der import diarization_error_rate, filter_turns, load_rttm
from svaf_diarize import diarize_speakers


def _score(reference, hypothesis, duration_ms, start_ms, end_ms):
    ref = filter_turns(reference, start_ms, end_ms)
    hyp = filter_turns(hypothesis, start_ms, end_ms)
    return diarization_error_rate(
        ref, hyp, duration_ms=duration_ms, start_ms=start_ms, end_ms=end_ms
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", required=True)
    parser.add_argument("--rttm", required=True)
    parser.add_argument("--tune-start", type=int, default=0)
    parser.add_argument("--tune-end", type=int, default=150_000)
    parser.add_argument("--eval-start", type=int, default=150_000)
    parser.add_argument("--eval-end", type=int, default=300_000)
    parser.add_argument(
        "--thresholds", default="0.55,0.60,0.65,0.70,0.75,0.80"
    )
    parser.add_argument("--window-ms", type=int, default=None)
    parser.add_argument("--hop-ms", type=int, default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    audio = Path(args.audio)
    duration = probe_duration_ms(audio)
    reference = load_rttm(args.rttm)
    rows = []
    for value in args.thresholds.split(","):
        threshold = float(value)
        started = time.time()
        result = diarize_speakers(
            audio, duration_ms=duration, threshold=threshold,
            window_ms=args.window_ms, hop_ms=args.hop_ms,
        )
        elapsed = round(time.time() - started, 1)
        tune = _score(
            reference, result.turns, duration,
            args.tune_start, args.tune_end,
        )
        evaluation = _score(
            reference, result.turns, duration,
            args.eval_start, args.eval_end,
        )
        rows.append({
            "threshold": threshold,
            "seconds": elapsed,
            "tune_der": tune["der"],
            "eval_der": evaluation["der"],
            "tune": tune,
            "eval": evaluation,
            "speakers": result.speakers,
            "turns": len(result.turns),
        })
        print(
            f"threshold={threshold:.2f} tune_der={tune['der']:.3f} "
            f"eval_der={evaluation['der']:.3f} speakers={result.speakers} "
            f"turns={len(result.turns)} time={elapsed}s",
            flush=True,
        )

    best = min(
        rows, key=lambda row: row["tune_der"]
        if row["tune_der"] is not None else 9
    )
    payload = {
        "audio": str(audio),
        "rttm": str(args.rttm),
        "duration_ms": duration,
        "tune_range_ms": [args.tune_start, args.tune_end],
        "eval_range_ms": [args.eval_start, args.eval_end],
        "window_ms": args.window_ms,
        "hop_ms": args.hop_ms,
        "rows": rows,
        "best": best,
    }
    if args.output:
        Path(args.output).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps({
        "best_threshold": best["threshold"],
        "tune_der": best["tune_der"],
        "eval_der": best["eval_der"],
        "speakers": best["speakers"],
        "turns": best["turns"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
