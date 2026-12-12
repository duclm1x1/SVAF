"""Speaker diarization: pyannote when available, open SpeechBrain otherwise.

The open path uses SpeechBrain's ECAPA speaker embeddings plus agglomerative
clustering over VAD-bounded windows. It needs no Hugging Face token, which
makes the ``max`` profile usable on a clean machine. If pyannote and an
``HF_TOKEN`` are present, pyannote is preferred for its stronger segmentation.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from svaf_asr import ExtractorUnavailable, decode_wav

DEFAULT_WINDOW_MS = 1_500
DEFAULT_HOP_MS = 750
DEFAULT_THRESHOLD = 0.85


@dataclass
class DiarizationResult:
    turns: list[dict]
    extractor: str
    model: str
    speakers: int


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _speech_regions(audio, sampling_rate: int) -> list[tuple[float, float]]:
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
    except Exception as exc:
        raise ExtractorUnavailable("faster-whisper VAD is unavailable") from exc
    try:
        spans = get_speech_timestamps(
            audio,
            VadOptions(min_silence_duration_ms=300, speech_pad_ms=100),
            sampling_rate=sampling_rate,
        )
    except Exception as exc:
        raise ExtractorUnavailable(f"VAD failed: {exc}") from exc
    return [
        (item["start"] / sampling_rate, item["end"] / sampling_rate)
        for item in spans
    ]


def _window_spans(
    regions: list[tuple[float, float]],
    *,
    window_ms: int,
    hop_ms: int,
) -> list[tuple[float, float]]:
    window = window_ms / 1000
    hop = hop_ms / 1000
    spans: list[tuple[float, float]] = []
    for start, end in regions:
        cursor = start
        while cursor < end:
            stop = min(cursor + window, end)
            if stop - cursor >= 0.6:
                spans.append((cursor, stop))
            if stop >= end:
                break
            cursor += hop
    return spans


def _load_ecapa():
    try:
        import torch  # noqa: F401
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy
    except Exception as exc:
        raise ExtractorUnavailable(
            "speechbrain is not installed (uv pip install torch torchaudio "
            "speechbrain scikit-learn soundfile)"
        ) from exc
    savedir = Path(
        os.environ.get(
            "SVAF_SPEECHBRAIN_DIR",
            str(Path.home() / ".cache" / "svaf" / "speechbrain"),
        )
    )
    savedir.mkdir(parents=True, exist_ok=True)
    try:
        return EncoderClassifier.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            savedir=str(savedir),
            local_strategy=LocalStrategy.COPY,
        )
    except Exception as exc:
        raise ExtractorUnavailable(f"could not load ECAPA model: {exc}") from exc


def _embed_windows(model, audio, spans, sampling_rate: int, window_ms: int):
    import numpy as np
    import torch

    target = int(sampling_rate * window_ms / 1000)
    embeddings = []
    batch_size = 16
    for offset in range(0, len(spans), batch_size):
        batch = []
        for start, end in spans[offset:offset + batch_size]:
            chunk = audio[int(start * sampling_rate):int(end * sampling_rate)]
            if len(chunk) < target:
                chunk = np.pad(chunk, (0, target - len(chunk)))
            else:
                chunk = chunk[:target]
            batch.append(chunk)
        tensor = torch.from_numpy(np.stack(batch)).float()
        with torch.no_grad():
            out = model.encode_batch(tensor).squeeze(1).cpu().numpy()
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        embeddings.append(out / np.maximum(norms, 1e-8))
    if not embeddings:
        return np.zeros((0, 192), dtype="float32")
    return np.concatenate(embeddings, axis=0)


def cluster_embeddings(
    embeddings, *, threshold: float = DEFAULT_THRESHOLD
) -> list[int]:
    import numpy as np
    try:
        from sklearn.cluster import AgglomerativeClustering
    except Exception as exc:
        raise ExtractorUnavailable(
            "scikit-learn is not installed (uv pip install scikit-learn)"
        ) from exc

    if len(embeddings) == 0:
        return []
    if len(embeddings) == 1:
        return [0]
    model = AgglomerativeClustering(
        n_clusters=None,
        distance_threshold=threshold,
        metric="cosine",
        linkage="average",
    )
    labels = model.fit_predict(np.asarray(embeddings))
    return [int(label) for label in labels]


def windows_to_turns(
    spans: list[tuple[float, float]],
    labels: list[int],
    *,
    min_turn_ms: int = 350,
) -> list[dict]:
    if not spans or not labels:
        return []
    windows = [
        (int(start * 1000), int(end * 1000), int(label))
        for (start, end), label in zip(spans, labels)
    ]
    windows.sort()
    turns: list[dict] = []
    for start, end, label in windows:
        if turns and turns[-1]["label"] == label and start <= turns[-1]["t_end_ms"] + 300:
            turns[-1]["t_end_ms"] = max(turns[-1]["t_end_ms"], end)
        else:
            turns.append({"t_start_ms": start, "t_end_ms": end, "label": label})
    turns = [turn for turn in turns if turn["t_end_ms"] - turn["t_start_ms"] >= min_turn_ms]
    order: dict[int, int] = {}
    for turn in turns:
        if turn["label"] not in order:
            order[turn["label"]] = len(order)
        turn["speaker"] = f"SPEAKER_{order[turn['label']]:02d}"
    return [
        {
            "t_start_ms": turn["t_start_ms"],
            "t_end_ms": turn["t_end_ms"],
            "speaker": turn["speaker"],
        }
        for turn in turns
    ]


def _diarize_speechbrain(
    path: str | Path,
    *,
    duration_ms: int | None = None,
    threshold: float | None = None,
) -> DiarizationResult:
    try:
        import numpy as np
        import soundfile as sf
    except Exception as exc:
        raise ExtractorUnavailable(
            "soundfile/numpy are required for open diarization"
        ) from exc

    window_ms = _env_int("SVAF_DIARIZER_WINDOW_MS", DEFAULT_WINDOW_MS)
    hop_ms = _env_int("SVAF_DIARIZER_HOP_MS", DEFAULT_HOP_MS)
    threshold = (
        _env_float("SVAF_DIARIZER_THRESHOLD", DEFAULT_THRESHOLD)
        if threshold is None else float(threshold)
    )
    fd, wav_name = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        decode_wav(path, wav_name)
        audio, sampling_rate = sf.read(wav_name, dtype="float32")
        if getattr(audio, "ndim", 1) > 1:
            audio = audio.mean(axis=1)
        regions = _speech_regions(audio, sampling_rate)
        if not regions:
            return DiarizationResult([], "speechbrain-ecapa", "ecapa-voxceleb", 0)
        spans = _window_spans(regions, window_ms=window_ms, hop_ms=hop_ms)
        model = _load_ecapa()
        embeddings = _embed_windows(model, audio, spans, sampling_rate, window_ms)
        labels = cluster_embeddings(embeddings, threshold=threshold)
        turns = windows_to_turns(spans, labels)
        speakers = len({turn["speaker"] for turn in turns})
        if duration_ms:
            for turn in turns:
                turn["t_start_ms"] = min(turn["t_start_ms"], duration_ms)
                turn["t_end_ms"] = min(max(turn["t_start_ms"], turn["t_end_ms"]), duration_ms)
        return DiarizationResult(
            turns, "speechbrain-ecapa", "speechbrain/spkrec-ecapa-voxceleb", speakers
        )
    finally:
        try:
            os.unlink(wav_name)
        except OSError:
            pass


def _diarize_pyannote(path: str | Path) -> DiarizationResult:
    try:
        from pyannote.audio import Pipeline
    except Exception as exc:
        raise ExtractorUnavailable("pyannote.audio is not installed") from exc
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN")
    if not token:
        raise ExtractorUnavailable("HF_TOKEN is required for pyannote")
    model_name = os.environ.get(
        "SVAF_PYANNOTE_MODEL", "pyannote/speaker-diarization-community-1"
    )
    try:
        pipeline = Pipeline.from_pretrained(model_name, token=token)
        output = pipeline(str(path))
        annotation = getattr(output, "speaker_diarization", output)
        turns = [
            {
                "t_start_ms": int(turn.start * 1000),
                "t_end_ms": int(turn.end * 1000),
                "speaker": str(speaker),
            }
            for turn, _, speaker in annotation.itertracks(yield_label=True)
        ]
        speakers = len({turn["speaker"] for turn in turns})
        return DiarizationResult(turns, "pyannote", model_name, speakers)
    except Exception as exc:
        raise ExtractorUnavailable(f"diarization failed: {exc}") from exc


def diarize_speakers(
    path: str | Path,
    *,
    backend: str | None = None,
    duration_ms: int | None = None,
    threshold: float | None = None,
) -> DiarizationResult:
    backend = (backend or os.environ.get("SVAF_DIARIZER", "auto")).lower()
    if backend in ("off", "none", "0", "false"):
        raise ExtractorUnavailable("diarization disabled by SVAF_DIARIZER")
    if backend not in ("auto", "pyannote", "speechbrain"):
        raise ExtractorUnavailable(f"unknown SVAF_DIARIZER: {backend}")

    if backend in ("auto", "pyannote"):
        try:
            return _diarize_pyannote(path)
        except ExtractorUnavailable:
            if backend == "pyannote":
                raise
    try:
        return _diarize_speechbrain(
            path, duration_ms=duration_ms, threshold=threshold
        )
    except ExtractorUnavailable:
        if backend == "speechbrain":
            raise
        raise
