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
            VadOptions(
                threshold=_env_float("SVAF_DIARIZER_VAD_THRESHOLD", 0.3),
                min_silence_duration_ms=_env_int(
                    "SVAF_DIARIZER_VAD_MIN_SILENCE_MS", 150
                ),
                speech_pad_ms=_env_int("SVAF_DIARIZER_VAD_PAD_MS", 300),
            ),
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


def fill_speech_gaps(turns: list[dict], regions: list[tuple[float, float]]) -> list[dict]:
    """Assign every VAD speech frame to the nearest diarized turn.

    Window clustering can leave short holes at speaker changes; those frames
    count as misses even when the speaker is obvious. Filling only inside VAD
    regions recovers them without labelling silence.
    """
    if not turns:
        return []
    ordered = sorted(turns, key=lambda turn: turn["t_start_ms"])
    result: list[dict] = []
    for region_start, region_end in regions:
        start = int(region_start * 1000)
        end = int(region_end * 1000)
        inside = [
            turn for turn in ordered
            if turn["t_end_ms"] > start and turn["t_start_ms"] < end
        ]
        if not inside:
            continue
        cursor = start
        for index, turn in enumerate(inside):
            turn_start = max(start, turn["t_start_ms"])
            turn_end = min(end, turn["t_end_ms"])
            if turn_start > cursor:
                speaker = (
                    inside[index - 1]["speaker"] if index else turn["speaker"]
                )
                result.append({
                    "t_start_ms": cursor,
                    "t_end_ms": turn_start,
                    "speaker": speaker,
                })
            result.append({
                "t_start_ms": turn_start,
                "t_end_ms": turn_end,
                "speaker": turn["speaker"],
            })
            cursor = max(cursor, turn_end)
        if cursor < end:
            result.append({
                "t_start_ms": cursor,
                "t_end_ms": end,
                "speaker": inside[-1]["speaker"],
            })
    merged: list[dict] = []
    for turn in sorted(result, key=lambda item: item["t_start_ms"]):
        if (
            merged
            and merged[-1]["speaker"] == turn["speaker"]
            and turn["t_start_ms"] <= merged[-1]["t_end_ms"] + 300
        ):
            merged[-1]["t_end_ms"] = max(merged[-1]["t_end_ms"], turn["t_end_ms"])
        else:
            merged.append(turn)
    return merged
    runs: list[dict] = []
    for start, end, label in sorted(windows):
        if runs and runs[-1]["label"] == label and start <= runs[-1]["t_end_ms"] + 300:
            runs[-1]["t_end_ms"] = max(runs[-1]["t_end_ms"], end)
        else:
            runs.append({"t_start_ms": start, "t_end_ms": end, "label": label})
    return runs


def refine_clusters(
    embeddings,
    labels: list[int],
    *,
    min_windows: int = 2,
    merge_distance: float = 0.30,
) -> list[int]:
    """Reassign tiny clusters and merge near-duplicate speaker centroids."""
    import numpy as np

    if not labels:
        return []
    vectors = np.asarray(embeddings, dtype="float32")
    labels = np.asarray(labels, dtype="int32")
    counts: dict[int, int] = {}
    for label in labels:
        counts[int(label)] = counts.get(int(label), 0) + 1
    large = [label for label, count in counts.items() if count >= min_windows]
    if not large:
        return [int(label) for label in labels]
    centroids = {
        label: vectors[labels == label].mean(axis=0) for label in large
    }
    for label, centroid in centroids.items():
        norm = np.linalg.norm(centroid)
        if norm:
            centroids[label] = centroid / norm
    # Merge large centroids that are closer than merge_distance.
    parent = {label: label for label in large}

    def find(label):
        while parent[label] != label:
            parent[label] = parent[parent[label]]
            label = parent[label]
        return label

    for i, left in enumerate(large):
        for right in large[i + 1:]:
            distance = 1.0 - float(np.dot(centroids[left], centroids[right]))
            if distance <= merge_distance:
                parent[find(right)] = find(left)
    merged_centroids: dict[int, list[float]] = {}
    for label in large:
        root = find(label)
        merged_centroids.setdefault(root, []).append(label)
    roots = list(merged_centroids)
    root_vectors = {}
    for root in roots:
        members = merged_centroids[root]
        vector = np.mean([centroids[label] for label in members], axis=0)
        norm = np.linalg.norm(vector)
        root_vectors[root] = vector / norm if norm else vector

    result = []
    for index, label in enumerate(labels):
        label = int(label)
        if label in centroids:
            root = find(label)
        else:
            distances = {
                root: 1.0 - float(np.dot(vectors[index], vector))
                for root, vector in root_vectors.items()
            }
            root = min(distances, key=distances.get)
        result.append(root)
    order = {root: index for index, root in enumerate(sorted(set(result)))}
    return [order[root] for root in result]
    runs: list[dict] = []
    for start, end, label in sorted(windows):
        if runs and runs[-1]["label"] == label and start <= runs[-1]["t_end_ms"] + 300:
            runs[-1]["t_end_ms"] = max(runs[-1]["t_end_ms"], end)
        else:
            runs.append({"t_start_ms": start, "t_end_ms": end, "label": label})
    return runs


def _merge_runs(windows: list[tuple[int, int, int]]) -> list[dict]:
    runs: list[dict] = []
    for start, end, label in sorted(windows):
        if runs and runs[-1]["label"] == label and start <= runs[-1]["t_end_ms"] + 300:
            runs[-1]["t_end_ms"] = max(runs[-1]["t_end_ms"], end)
        else:
            runs.append({"t_start_ms": start, "t_end_ms": end, "label": label})
    return runs


def _smooth_labels(labels: list[int], radius: int = 1) -> list[int]:
    if radius <= 0 or len(labels) < 3:
        return labels
    smoothed = []
    for index, label in enumerate(labels):
        window = labels[max(0, index - radius):index + radius + 1]
        counts: dict[int, int] = {}
        for item in window:
            counts[item] = counts.get(item, 0) + 1
        best = max(counts.items(), key=lambda pair: (pair[1], pair[0] == label))
        smoothed.append(best[0])
    return smoothed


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
    runs = _merge_runs(windows)
    # Reassign very short runs to the longer neighbour before naming speakers.
    for index, run in enumerate(runs):
        duration = run["t_end_ms"] - run["t_start_ms"]
        if duration >= min_turn_ms or len(runs) == 1:
            continue
        previous = runs[index - 1] if index > 0 else None
        following = runs[index + 1] if index + 1 < len(runs) else None
        candidates = [item for item in (previous, following) if item]
        if candidates:
            run["label"] = max(
                candidates,
                key=lambda item: item["t_end_ms"] - item["t_start_ms"],
            )["label"]
    runs = _merge_runs([
        (run["t_start_ms"], run["t_end_ms"], run["label"]) for run in runs
    ])
    runs = [
        run for run in runs
        if run["t_end_ms"] - run["t_start_ms"] >= min_turn_ms
    ]
    order: dict[int, int] = {}
    for run in runs:
        if run["label"] not in order:
            order[run["label"]] = len(order)
        run["speaker"] = f"SPEAKER_{order[run['label']]:02d}"
    return [
        {
            "t_start_ms": run["t_start_ms"],
            "t_end_ms": run["t_end_ms"],
            "speaker": run["speaker"],
        }
        for run in runs
    ]


def _diarize_speechbrain(
    path: str | Path,
    *,
    duration_ms: int | None = None,
    threshold: float | None = None,
    window_ms: int | None = None,
    hop_ms: int | None = None,
) -> DiarizationResult:
    try:
        import numpy as np
        import soundfile as sf
    except Exception as exc:
        raise ExtractorUnavailable(
            "soundfile/numpy are required for open diarization"
        ) from exc

    window_ms = (
        _env_int("SVAF_DIARIZER_WINDOW_MS", DEFAULT_WINDOW_MS)
        if window_ms is None else int(window_ms)
    )
    hop_ms = (
        _env_int("SVAF_DIARIZER_HOP_MS", DEFAULT_HOP_MS)
        if hop_ms is None else int(hop_ms)
    )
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
        labels = refine_clusters(
            embeddings, labels,
            min_windows=_env_int("SVAF_DIARIZER_MIN_CLUSTER_WINDOWS", 2),
            merge_distance=_env_float(
                "SVAF_DIARIZER_MERGE_DISTANCE", 0.30
            ),
        )
        turns = windows_to_turns(spans, labels)
        turns = fill_speech_gaps(turns, regions)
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
    window_ms: int | None = None,
    hop_ms: int | None = None,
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
            path, duration_ms=duration_ms, threshold=threshold,
            window_ms=window_ms, hop_ms=hop_ms,
        )
    except ExtractorUnavailable:
        if backend == "speechbrain":
            raise
        raise
