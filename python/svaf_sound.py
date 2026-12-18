"""AudioSet sound-event tracks via PANNs (optional, local).

This is semantic audio understanding (gunfire, music, engine, alarm, speech)
on top of the existing silence/activity events. It is opt-in because the model
download and inference are heavy for long videos.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

DEFAULT_WINDOW_MS = 1000
DEFAULT_HOP_MS = 500
DEFAULT_THRESHOLD = 0.15
_MODEL = None


def available() -> bool:
    import importlib.util

    return importlib.util.find_spec("panns_inference") is not None


def _load_model():
    global _MODEL
    if _MODEL is None:
        from panns_inference import AudioTagging

        _MODEL = AudioTagging(checkpoint_path=None, device="cpu")
    return _MODEL


def _decode_32k(path: str | Path) -> str:
    fd, name = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-i", str(path), "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "32000",
            "-f", "wav", name,
        ],
        capture_output=True,
        timeout=1800,
    )
    if result.returncode != 0:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise RuntimeError("ffmpeg could not extract audio for sound events")
    return name


def detect_sound_events(
    path: str | Path,
    duration_ms: int,
    *,
    window_ms: int = DEFAULT_WINDOW_MS,
    hop_ms: int = DEFAULT_HOP_MS,
    threshold: float = DEFAULT_THRESHOLD,
    top_k: int = 3,
    wav_path: str | Path | None = None,
    silences: list[dict] | None = None,
    batch_size: int = 32,
) -> list[dict]:
    """Return merged AudioSet labels with source-time spans and max scores."""
    if not available():
        raise RuntimeError("panns_inference is not installed")
    import numpy as np
    import soundfile as sf

    if os.environ.get("SVAF_SOUND", "").lower() in ("off", "0", "false"):
        raise RuntimeError("sound events disabled by SVAF_SOUND")
    model = _load_model()
    from panns_inference import labels

    wav_name = str(wav_path) if wav_path is not None else _decode_32k(path)
    try:
        audio, sample_rate = sf.read(wav_name, dtype="float32")
        if getattr(audio, "ndim", 1) > 1:
            audio = audio.mean(axis=1)
        window = max(1, int(sample_rate * window_ms / 1000))
        hop = max(1, int(sample_rate * hop_ms / 1000))
        windows: list[tuple[int, int, int]] = []
        for start in range(0, max(1, len(audio)), hop):
            t_start = int(start / sample_rate * 1000)
            t_end = min(duration_ms, t_start + window_ms)
            if any(
                s["t_start_ms"] <= t_start and t_end <= s["t_end_ms"]
                for s in silences or []
            ):
                continue
            windows.append((start, t_start, t_end))
        candidates: list[dict] = []
        for offset in range(0, len(windows), batch_size):
            batch = windows[offset:offset + batch_size]
            chunks = []
            for start, _, _ in batch:
                chunk = audio[start:start + window]
                if len(chunk) < window:
                    chunk = np.pad(chunk, (0, window - len(chunk)))
                chunks.append(chunk)
            clipwise, _ = model.inference(np.stack(chunks))
            rows = np.asarray(clipwise).reshape(len(batch), -1)
            for row, (_, t_start, t_end) in zip(rows, batch):
                top = np.argsort(row)[-top_k:][::-1]
                for index in top:
                    score = float(row[int(index)])
                    if score < threshold:
                        continue
                    candidates.append({
                        "label": labels[int(index)],
                        "score": score,
                        "t_start_ms": t_start,
                        "t_end_ms": t_end,
                    })
        candidates.sort(key=lambda item: (item["label"], item["t_start_ms"]))
        merged: list[dict] = []
        for item in candidates:
            if (
                merged
                and merged[-1]["label"] == item["label"]
                and item["t_start_ms"] <= merged[-1]["t_end_ms"] + hop_ms
            ):
                merged[-1]["t_end_ms"] = max(
                    merged[-1]["t_end_ms"], item["t_end_ms"]
                )
                merged[-1]["score"] = max(merged[-1]["score"], item["score"])
            else:
                merged.append(dict(item))
        return sorted(merged, key=lambda item: (item["t_start_ms"], -item["score"]))
    finally:
        if wav_path is None:
            try:
                os.unlink(wav_name)
            except OSError:
                pass


def apply_sound_events(store, events: list[dict], *, run_id: int | None = None) -> dict:
    from svaf_store import EvidenceRef

    resolved = store._resolve_run_id(run_id)
    written = 0
    for event in events:
        store.add_observation(
            None,
            media_id=store.media_id, run_id=resolved,
            raw_t_start_ms=event["t_start_ms"],
            raw_t_end_ms=max(event["t_end_ms"], event["t_start_ms"] + 1),
            modality="audio", kind="sound_event",
            payload={
                "label": event["label"],
                "score": event["score"],
                "provider": "panns",
            },
            confidence=max(0.0, min(float(event["score"]), 1.0)),
            confidence_kind="model_score",
            extractor="panns", extractor_version="1",
            model="Cnn14_mAP=0.431",
            evidence=[EvidenceRef(
                modality="audio", t_start_ms=event["t_start_ms"],
                t_end_ms=max(event["t_end_ms"], event["t_start_ms"] + 1),
            )],
        )
        written += 1
    store.index_search(resolved)
    return {
        "run_id": resolved,
        "sound_events": written,
        "labels": sorted({event["label"] for event in events}),
    }
