"""Densify OCR on an existing index without re-running ASR or sound.

The default ingest samples two frames per shot. This pass replaces the OCR
observations and text coverage with a denser frame grid (default: 8 frames per
shot), keeping subtitles and every other layer untouched.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from online_reader import get_ffmpeg_input
from svaf_extract import Shot, ocr_shot
from svaf_ingest import _FRAME_MS, _write_ocr_observations, _write_text_coverage
from svaf_store import SVAFStore


def densify(
    index: str | Path,
    video: str | Path,
    *,
    frames: int = 8,
    run_id: int | None = None,
) -> dict:
    store = SVAFStore.open(Path(index))
    try:
        resolved = store._resolve_run_id(run_id)
        intervals = store.intervals(run_id=resolved)
        if not intervals:
            raise ValueError("index has no shot intervals")

        with store._lock, store._conn:
            old_ids = [
                int(row["id"]) for row in store._conn.execute(
                    "SELECT id FROM observations WHERE media_id = ? AND run_id = ?"
                    " AND modality = 'text' AND extractor NOT LIKE 'subtitle%'",
                    (store.media_id, resolved),
                ).fetchall()
            ]
            for observation_id in old_ids:
                store._conn.execute(
                    "DELETE FROM observation_evidence WHERE observation_id = ?",
                    (observation_id,),
                )
                store._conn.execute(
                    "DELETE FROM event_observations WHERE observation_id = ?",
                    (observation_id,),
                )
                store._conn.execute(
                    "DELETE FROM observations WHERE id = ?", (observation_id,)
                )
            store._conn.execute(
                "DELETE FROM coverage_segments WHERE run_id = ? AND layer = 'text'",
                (resolved,),
            )

        src, is_temp = get_ffmpeg_input(str(video))
        written = 0
        try:
            for interval in intervals:
                shot = Shot(
                    start_ms=int(interval["start_ms"]),
                    end_ms=int(interval["end_ms"]),
                )
                ocr = ocr_shot(src, shot, frames=frames)
                count = _write_ocr_observations(
                    store, resolved, interval.get("id"), shot, [], ocr
                )
                _write_text_coverage(
                    store, resolved, shot,
                    cues=[], count=count,
                    ocr_attempted=True,
                    ocr_sampled_ms=min(
                        shot.end_ms - shot.start_ms, frames * _FRAME_MS
                    ),
                )
                written += count
        finally:
            if is_temp:
                import os
                import shutil

                parent = os.path.dirname(src)
                if os.path.basename(parent).startswith("svaf_"):
                    shutil.rmtree(parent, ignore_errors=True)
        store.index_search(resolved)
        return {
            "run_id": resolved,
            "shots": len(intervals),
            "frames_per_shot": frames,
            "text_observations": written,
            "coverage": store.coverage_summary()["text"],
        }
    finally:
        store.close()


def main() -> int:
    import json

    parser = argparse.ArgumentParser()
    parser.add_argument("index")
    parser.add_argument("video")
    parser.add_argument("--frames", type=int, default=8)
    parser.add_argument("--run-id", type=int, default=None)
    args = parser.parse_args()
    print(json.dumps(densify(
        args.index, args.video, frames=args.frames, run_id=args.run_id
    ), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
