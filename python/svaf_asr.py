"""Word-level ASR with chunking, overlap dedupe and an API path.

Local decoding uses ffmpeg slices so memory stays bounded for long files. The
API path uploads the same slices (10 minutes by default, under common 25 MB
limits), requests word timestamps, offsets them back into source time and
dedupes the overlap. ``SVAF_ASR`` selects ``local`` (default), ``api`` or
``auto``; the API must be configured explicitly and is never triggered by an
unrelated vision key alone.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ASR_CHUNK_MS = 10 * 60 * 1000
DEFAULT_ASR_OVERLAP_MS = 1500
API_MAX_CHUNK_MS = 10 * 60 * 1000


class ExtractorUnavailable(RuntimeError):
    """The optional extractor or its model is not installed/configured."""


@dataclass(frozen=True)
class Chunk:
    start_ms: int
    length_ms: int | None
    core_end_ms: int
    last: bool


def plan_asr_chunks(
    duration_ms: int,
    *,
    chunk_ms: int = DEFAULT_ASR_CHUNK_MS,
    overlap_ms: int = DEFAULT_ASR_OVERLAP_MS,
) -> list[Chunk]:
    """Split a timeline into core chunks, decoding a little overlap forward."""
    chunk_ms = max(1_000, int(chunk_ms))
    overlap_ms = max(0, min(int(overlap_ms), chunk_ms // 2))
    if duration_ms <= 0:
        return [Chunk(0, None, 0, True)]
    chunks: list[Chunk] = []
    offset = 0
    while offset < duration_ms:
        core_end = min(offset + chunk_ms, duration_ms)
        last = core_end >= duration_ms
        length = min(chunk_ms + (0 if last else overlap_ms), duration_ms - offset)
        chunks.append(Chunk(offset, length, core_end, last))
        offset = core_end
    return chunks


def probe_duration_ms(path: str | Path) -> int:
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path),
            ],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return int(float(result.stdout.strip()) * 1000)
    except Exception:
        pass
    return 0


def decode_wav(
    path: str | Path,
    out_name: str,
    *,
    start_ms: int = 0,
    length_ms: int | None = None,
) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin"]
    if start_ms:
        cmd += ["-ss", f"{start_ms / 1000:.3f}"]
    cmd += ["-i", str(path)]
    if length_ms is not None:
        cmd += ["-t", f"{length_ms / 1000:.3f}"]
    cmd += [
        "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
        "-f", "wav", out_name,
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True,
            timeout=max(120, int((length_ms or 3600_000) / 1000 * 2)),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ExtractorUnavailable(f"ffmpeg audio decode failed: {exc}") from exc
    if result.returncode != 0:
        raise ExtractorUnavailable(
            "ffmpeg could not extract audio (no audio stream?)"
        )


def dedupe_words(words: list[dict], *, tolerance_ms: int = 250) -> list[dict]:
    """Drop duplicate words from overlapping chunks; keep the stronger one."""
    kept: list[dict] = []
    for word in sorted(words, key=lambda w: (w["t_start_ms"], w["t_end_ms"])):
        norm = " ".join(str(word["text"]).casefold().split())
        if not norm:
            continue
        duplicate = None
        for index in range(len(kept) - 1, -1, -1):
            other = kept[index]
            if other["t_start_ms"] < word["t_start_ms"] - 5_000:
                break
            if " ".join(str(other["text"]).casefold().split()) != norm:
                continue
            overlap = min(word["t_end_ms"], other["t_end_ms"]) - max(
                word["t_start_ms"], other["t_start_ms"]
            )
            shorter = min(
                word["t_end_ms"] - word["t_start_ms"],
                other["t_end_ms"] - other["t_start_ms"],
            )
            if (
                abs(word["t_start_ms"] - other["t_start_ms"]) <= tolerance_ms
                or (shorter > 0 and overlap / shorter >= 0.5)
            ):
                duplicate = index
                break
        if duplicate is None:
            kept.append(word)
            continue
        other = kept[duplicate]
        new_score = (float(word.get("confidence") or 0.0), word["t_end_ms"] - word["t_start_ms"])
        old_score = (float(other.get("confidence") or 0.0), other["t_end_ms"] - other["t_start_ms"])
        if new_score > old_score:
            kept[duplicate] = word
    return kept


def api_config() -> dict | None:
    base_url = (
        os.environ.get("SVAF_ASR_BASE_URL")
        or os.environ.get("SVAF_VISION_BASE_URL")
        or ""
    ).rstrip("/")
    api_key = (
        os.environ.get("SVAF_ASR_API_KEY")
        or os.environ.get("SVAF_VISION_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    )
    if not base_url or not api_key:
        return None
    return {
        "base_url": base_url,
        "api_key": api_key,
        "model": os.environ.get("SVAF_TRANSCRIBE_MODEL", "whisper-1"),
        "language": os.environ.get("SVAF_ASR_LANGUAGE") or None,
    }


def _post_audio(
    audio: bytes,
    *,
    config: dict,
    granularities: str,
    filename: str = "audio.wav",
) -> dict:
    import httpx

    data = {
        "model": config["model"],
        "response_format": "verbose_json",
        "timestamp_granularities[]": granularities,
    }
    if config.get("language"):
        data["language"] = config["language"]
    try:
        with httpx.Client(timeout=600.0) as client:
            response = client.post(
                f"{config['base_url']}/audio/transcriptions",
                headers={"Authorization": f"Bearer {config['api_key']}"},
                files={"file": (filename, audio, "audio/wav")},
                data=data,
            )
    except Exception as exc:
        raise ExtractorUnavailable(f"transcription API request failed: {exc}") from exc
    if response.status_code != 200:
        raise ExtractorUnavailable(
            f"transcription API error {response.status_code}: "
            f"{response.text[:200]}"
        )
    try:
        return response.json()
    except ValueError as exc:
        raise ExtractorUnavailable("transcription API returned non-JSON") from exc


def _api_words(data: dict) -> list[dict]:
    words = []
    for item in data.get("words") or []:
        text = str(item.get("word") or item.get("text") or "").strip()
        if not text:
            continue
        start = int(float(item.get("start", 0)) * 1000)
        end = int(float(item.get("end", 0)) * 1000)
        words.append({
            "t_start_ms": start,
            "t_end_ms": max(start, end),
            "text": text,
            "confidence": item.get("probability", item.get("confidence")),
        })
    if words:
        return words
    raise ExtractorUnavailable(
        "transcription API returned no word timestamps; "
        "use a word-capable model such as whisper-1"
    )


def transcribe_words_api(
    path: str | Path,
    *,
    duration_ms: int | None = None,
    chunk_ms: int = API_MAX_CHUNK_MS,
    overlap_ms: int = DEFAULT_ASR_OVERLAP_MS,
    config: dict | None = None,
) -> list[dict]:
    config = config or api_config()
    if not config:
        raise ExtractorUnavailable("API transcription is not configured")
    total = duration_ms or probe_duration_ms(path)
    chunks = plan_asr_chunks(total, chunk_ms=chunk_ms, overlap_ms=overlap_ms)
    words: list[dict] = []
    language = "unknown"
    for chunk in chunks:
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_name = tmp.name
            decode_wav(
                path, tmp_name,
                start_ms=chunk.start_ms, length_ms=chunk.length_ms,
            )
            data = _post_audio(
                Path(tmp_name).read_bytes(),
                config=config,
                granularities="word",
            )
            language = data.get("language", language) or language
            for item in _api_words(data):
                start = chunk.start_ms + item["t_start_ms"]
                end = chunk.start_ms + item["t_end_ms"]
                if not chunk.last and start >= chunk.core_end_ms:
                    continue
                if total > 0:
                    start = min(start, total)
                    end = min(max(start, end), total)
                words.append({
                    "t_start_ms": start,
                    "t_end_ms": end,
                    "text": item["text"],
                    "confidence": item.get("confidence"),
                    "language": language,
                })
        finally:
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
    return dedupe_words(words)


def _read_wav_chunk(wav_path: str | Path, chunk: Chunk, np):
    with wave.open(str(wav_path), "rb") as wav:
        rate = wav.getframerate()
        total_frames = wav.getnframes()
        start = min(round(chunk.start_ms * rate / 1000), total_frames)
        if chunk.length_ms is None:
            count = total_frames - start
        else:
            count = round(chunk.length_ms * rate / 1000)
        wav.setpos(start)
        frames = wav.readframes(count)
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if chunk.length_ms is not None and len(audio) < count:
        audio = np.pad(audio, (0, count - len(audio)))
    return audio


def _decode_chunk(path: str | Path, chunk: Chunk, np):
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_name = tmp.name
        decode_wav(
            path, tmp_name,
            start_ms=chunk.start_ms, length_ms=chunk.length_ms,
        )
        with wave.open(tmp_name, "rb") as wav:
            frames = wav.readframes(wav.getnframes())
        return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    finally:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def transcribe_words_local(
    path: str | Path,
    *,
    model_size: str | None = None,
    duration_ms: int | None = None,
    chunk_ms: int = DEFAULT_ASR_CHUNK_MS,
    overlap_ms: int = DEFAULT_ASR_OVERLAP_MS,
    wav_path: str | Path | None = None,
) -> list[dict]:
    try:
        from faster_whisper import WhisperModel
        import numpy as np
    except Exception as exc:
        raise ExtractorUnavailable("faster-whisper is not installed") from exc

    size = model_size or os.environ.get("SVAF_ASR_MODEL", "tiny")
    try:
        model = WhisperModel(size, device="cpu", compute_type="int8")
    except Exception as exc:
        raise ExtractorUnavailable(f"faster-whisper model failed: {exc}") from exc

    total = duration_ms or probe_duration_ms(wav_path or path)
    chunks = plan_asr_chunks(total, chunk_ms=chunk_ms, overlap_ms=overlap_ms)
    words: list[dict] = []
    language = "unknown"
    for chunk in chunks:
        try:
            if wav_path is not None:
                audio = _read_wav_chunk(wav_path, chunk, np)
            else:
                audio = _decode_chunk(path, chunk, np)
            segments, info = model.transcribe(
                audio, word_timestamps=True, vad_filter=True, beam_size=1
            )
            language = getattr(info, "language", language) or language
            for segment in segments:
                for word in segment.words or []:
                    text = str(word.word or "").strip()
                    if not text:
                        continue
                    start = chunk.start_ms + max(0, int(word.start * 1000))
                    end = chunk.start_ms + max(0, int(word.end * 1000))
                    if not chunk.last and start >= chunk.core_end_ms:
                        continue
                    if total > 0:
                        start = min(start, total)
                        end = min(max(start, end), total)
                    words.append({
                        "t_start_ms": start,
                        "t_end_ms": end,
                        "text": text,
                        "confidence": float(
                            getattr(word, "probability", 0.0) or 0.0
                        ),
                        "language": language,
                    })
        except ExtractorUnavailable:
            raise
        except Exception as exc:
            raise ExtractorUnavailable(f"faster-whisper failed: {exc}") from exc
    return dedupe_words(words)


def transcribe_words_from_wav(
    wav_path: str | Path,
    *,
    model_size: str | None = None,
    duration_ms: int | None = None,
    chunk_ms: int = DEFAULT_ASR_CHUNK_MS,
    overlap_ms: int = DEFAULT_ASR_OVERLAP_MS,
) -> list[dict]:
    return transcribe_words_local(
        wav_path, model_size=model_size,
        duration_ms=duration_ms or probe_duration_ms(wav_path),
        chunk_ms=chunk_ms, overlap_ms=overlap_ms, wav_path=wav_path,
    )


def transcribe_words(
    path: str | Path,
    *,
    model_size: str | None = None,
    duration_ms: int | None = None,
    chunk_ms: int = DEFAULT_ASR_CHUNK_MS,
    overlap_ms: int = DEFAULT_ASR_OVERLAP_MS,
    mode: str | None = None,
    wav_path: str | Path | None = None,
) -> list[dict]:
    mode = (mode or os.environ.get("SVAF_ASR", "local")).lower()
    if mode in ("off", "0", "false"):
        raise ExtractorUnavailable("ASR disabled by SVAF_ASR")
    if mode not in ("local", "api", "auto"):
        raise ExtractorUnavailable(f"unknown SVAF_ASR mode: {mode}")

    total = duration_ms or probe_duration_ms(path)
    if mode in ("api", "auto"):
        config = api_config()
        if config:
            try:
                return transcribe_words_api(
                    path, duration_ms=total, chunk_ms=chunk_ms,
                    overlap_ms=overlap_ms, config=config,
                )
            except ExtractorUnavailable:
                if mode == "api":
                    raise
                print(
                    "[SVAF][asr] API failed; falling back to local ASR",
                    file=sys.stderr,
                )
        elif mode == "api":
            raise ExtractorUnavailable("API transcription is not configured")
    if wav_path is not None:
        return transcribe_words_from_wav(
            wav_path, model_size=model_size, duration_ms=total,
            chunk_ms=chunk_ms, overlap_ms=overlap_ms,
        )
    return transcribe_words_local(
        path, model_size=model_size, duration_ms=total,
        chunk_ms=chunk_ms, overlap_ms=overlap_ms,
    )


def transcribe_segments_api(
    path: str | Path,
    *,
    duration_ms: int | None = None,
    chunk_ms: int = API_MAX_CHUNK_MS,
    overlap_ms: int = DEFAULT_ASR_OVERLAP_MS,
    config: dict | None = None,
) -> list[dict] | None:
    """Segment-level API transcription for the v1 pipeline, chunked."""
    config = config or api_config()
    if not config:
        return None
    total = duration_ms or probe_duration_ms(path)
    chunks = plan_asr_chunks(total, chunk_ms=chunk_ms, overlap_ms=overlap_ms)
    segments: list[dict] = []
    language = "unknown"
    for chunk in chunks:
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_name = tmp.name
            decode_wav(
                path, tmp_name,
                start_ms=chunk.start_ms, length_ms=chunk.length_ms,
            )
            data = _post_audio(
                Path(tmp_name).read_bytes(),
                config=config,
                granularities="segment",
            )
            language = data.get("language", language) or language
            found = []
            for item in data.get("segments") or []:
                text = str(item.get("text") or "").strip()
                if not text:
                    continue
                found.append({
                    "t_start_ms": chunk.start_ms + int(float(item.get("start", 0)) * 1000),
                    "t_end_ms": chunk.start_ms + int(float(item.get("end", 0)) * 1000),
                    "text": text,
                })
            if not found and data.get("text"):
                found.append({
                    "t_start_ms": chunk.start_ms,
                    "t_end_ms": chunk.start_ms + (chunk.length_ms or 0),
                    "text": str(data["text"]).strip(),
                })
            for item in found:
                if not chunk.last and item["t_start_ms"] >= chunk.core_end_ms:
                    continue
                if total > 0:
                    item["t_start_ms"] = min(item["t_start_ms"], total)
                    item["t_end_ms"] = min(max(item["t_start_ms"], item["t_end_ms"]), total)
                item["language"] = language
                segments.append(item)
        finally:
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
    return _dedupe_segments(segments)


def _dedupe_segments(segments: list[dict]) -> list[dict]:
    kept: list[dict] = []
    for segment in sorted(segments, key=lambda s: (s["t_start_ms"], s["t_end_ms"])):
        norm = " ".join(segment["text"].casefold().split())
        duplicate = None
        for index in range(len(kept) - 1, -1, -1):
            other = kept[index]
            if other["t_start_ms"] < segment["t_start_ms"] - 10_000:
                break
            if " ".join(other["text"].casefold().split()) != norm:
                continue
            overlap = min(segment["t_end_ms"], other["t_end_ms"]) - max(
                segment["t_start_ms"], other["t_start_ms"]
            )
            shorter = min(
                segment["t_end_ms"] - segment["t_start_ms"],
                other["t_end_ms"] - other["t_start_ms"],
            )
            if shorter > 0 and overlap / shorter >= 0.5:
                duplicate = index
                break
        if duplicate is None:
            kept.append(segment)
        elif (
            segment["t_end_ms"] - segment["t_start_ms"]
            > kept[duplicate]["t_end_ms"] - kept[duplicate]["t_start_ms"]
        ):
            kept[duplicate] = segment
    return kept
