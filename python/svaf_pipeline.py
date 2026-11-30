"""
SVAF Pipeline — 4 async layers
Layer 1: Audio extraction + transcription (API-first, local fallback)
Layer 2: I-frame keyframe scan via ffprobe (no video decode)
Layer 3: Keyframe vision analysis via any OpenAI-compat or Anthropic endpoint
Layer 4: Temporal index construction

Env vars:
  SVAF_VISION_BASE_URL     OpenAI-compat gateway (e.g. https://v98store.com/v1)
  SVAF_VISION_API_KEY      API key for both vision + transcription
  SVAF_VISION_MODEL        Vision model (default: claude-haiku-4-5-20251001)
  SVAF_TRANSCRIBE_MODEL    Transcription model (default: gpt-4o-mini-transcribe)
  ANTHROPIC_BASE_URL       Anthropic-native endpoint override
"""

import asyncio
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Optional
from pathlib import Path


def _log(message: str) -> None:
    print(message, file=sys.stderr)


@dataclass
class TranscriptChunk:
    t_start: int   # ms
    t_end: int     # ms
    text: str
    language: str = "unknown"


@dataclass
class FrameAnalysis:
    t_ms: int
    description: str
    tags: list[str]
    motion_intensity: float = 0.5
    onscreen_text: list[str] = None


@dataclass
class TextObservation:
    t_ms: int
    text: str
    confidence: float = 0.0
    engine: str = "unknown"
    bbox: list[list[float]] = None


@dataclass
class SVAFEvent:
    t_start: int
    t_end: int
    type: str       # "scene" or "delta"
    visual: Optional[dict] = None
    audio: Optional[dict] = None
    text: Optional[dict] = None
    delta: Optional[dict] = None


# ─── Layer 1: Audio ───────────────────────────────────────────────────────────

async def run_audio_layer(ffmpeg_input: str, duration_ms: int) -> list[TranscriptChunk]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _transcribe_sync, ffmpeg_input)


def _transcribe_sync(ffmpeg_input: str) -> list[TranscriptChunk]:
    """Extract audio WAV then transcribe — API first, local whisper fallback."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = tmp.name

    try:
        cmd = [
            "ffmpeg", "-y", "-i", ffmpeg_input,
            "-vn", "-ac", "1", "-ar", "16000",
            "-f", "wav", tmp_path,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=300)
        if result.returncode != 0:
            _log(f"[SVAF][audio] FFmpeg extract failed: {result.stderr[-300:].decode(errors='replace')}")
            return []

        wav_size = os.path.getsize(tmp_path) if os.path.exists(tmp_path) else 0
        _log(f"[SVAF][audio] WAV extracted: {wav_size // 1024}KB")

        # API path — uses SVAF_VISION_BASE_URL + SVAF_VISION_API_KEY
        api_chunks = _transcribe_via_api(tmp_path)
        if api_chunks is not None:
            return api_chunks

        # Local fallback — faster-whisper
        try:
            from faster_whisper import WhisperModel
            model = WhisperModel("tiny", device="cpu", compute_type="int8")
            segments, info = model.transcribe(tmp_path, beam_size=5, word_timestamps=False)
            chunks = []
            for seg in segments:
                chunks.append(TranscriptChunk(
                    t_start=int(seg.start * 1000),
                    t_end=int(seg.end * 1000),
                    text=seg.text.strip(),
                    language=info.language,
                ))
            _log(f"[SVAF][audio] faster-whisper: {len(chunks)} segments, lang={info.language}")
            return chunks
        except ImportError:
            pass

        # Last resort — openai-whisper CLI
        return _transcribe_cli_fallback(tmp_path)

    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _transcribe_via_api(wav_path: str) -> Optional[list[TranscriptChunk]]:
    """POST WAV to /audio/transcriptions endpoint. Returns None if not configured."""
    base_url = os.environ.get("SVAF_VISION_BASE_URL", "").rstrip("/")
    api_key = os.environ.get("SVAF_VISION_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
    model = os.environ.get("SVAF_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe")

    if not base_url or not api_key:
        return None

    import httpx

    endpoint = f"{base_url}/audio/transcriptions"
    wav_data = Path(wav_path).read_bytes()
    wav_size_mb = len(wav_data) / 1_048_576

    _log(f"[SVAF][audio] Transcribing via API: {model} ({wav_size_mb:.1f}MB)")

    transport = httpx.HTTPTransport(local_address="0.0.0.0")
    try:
        with httpx.Client(transport=transport, timeout=120.0) as client:
            r = client.post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}"},
                files={"file": ("audio.wav", wav_data, "audio/wav")},
                data={
                    "model": model,
                    "response_format": "verbose_json",
                    "timestamp_granularities[]": "segment",
                },
            )
    except Exception as e:
        _log(f"[SVAF][audio] API request failed: {e}")
        return None

    if r.status_code != 200:
        _log(f"[SVAF][audio] API error {r.status_code}: {r.text[:200]}")
        return None

    try:
        data = r.json()
    except Exception:
        _log(f"[SVAF][audio] API returned non-JSON: {r.text[:200]}")
        return None

    language = data.get("language", "unknown")
    chunks = []
    for seg in data.get("segments", []):
        text = seg.get("text", "").strip()
        if not text:
            continue
        chunks.append(TranscriptChunk(
            t_start=int(float(seg.get("start", 0)) * 1000),
            t_end=int(float(seg.get("end", 0)) * 1000),
            text=text,
            language=language,
        ))

    # Some endpoints return flat text + words instead of segments
    if not chunks and data.get("text"):
        chunks.append(TranscriptChunk(
            t_start=0, t_end=0,
            text=data["text"].strip(),
            language=language,
        ))

    _log(f"[SVAF][audio] API transcription: {len(chunks)} segments, lang={language}")
    return chunks


def _transcribe_cli_fallback(wav_path: str) -> list[TranscriptChunk]:
    if not shutil.which("whisper"):
        _log("[SVAF][audio] No transcription available (no faster-whisper, no whisper CLI, no API)")
        return []
    with tempfile.TemporaryDirectory() as tmpdir:
        cmd = ["whisper", wav_path, "--output_format", "json", "--output_dir", tmpdir, "--model", "tiny"]
        subprocess.run(cmd, capture_output=True, timeout=300)
        json_files = list(Path(tmpdir).glob("*.json"))
        if not json_files:
            return []
        data = json.loads(json_files[0].read_text(encoding="utf-8"))
        chunks = []
        for seg in data.get("segments", []):
            chunks.append(TranscriptChunk(
                t_start=int(seg["start"] * 1000),
                t_end=int(seg["end"] * 1000),
                text=seg["text"].strip(),
            ))
        return chunks


# ─── Layer 2: Scene Detection (I-frame scan — no video decode) ────────────────

async def run_scene_layer(ffmpeg_input: str, duration_ms: int) -> list[int]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _detect_scenes_sync, ffmpeg_input, duration_ms)


def _detect_scenes_sync(ffmpeg_input: str, duration_ms: int) -> list[int]:
    timestamps = _scan_keyframes(ffmpeg_input, duration_ms)
    if not timestamps:
        interval_ms = max(30_000, duration_ms // 20)
        timestamps = list(range(0, duration_ms, interval_ms))
        _log(f"[SVAF][scene] Keyframe scan empty — sampling every {interval_ms // 1000}s")
    if not timestamps or timestamps[0] != 0:
        timestamps.insert(0, 0)
    return sorted(set(timestamps))


def _scan_keyframes(ffmpeg_input: str, duration_ms: int) -> list[int]:
    """Read I-frame timestamps from container index — no video decode."""
    cmd = [
        "ffprobe", "-v", "quiet",
        "-select_streams", "v:0",
        "-show_packets",
        "-show_entries", "packet=pts_time,flags",
        "-of", "csv=p=0",
        ffmpeg_input,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        _log("[SVAF][scene] ffprobe keyframe scan timed out — falling back to scene filter")
        return _detect_via_scene_filter(ffmpeg_input, 0.35, duration_ms)

    timestamps = []
    for line in result.stdout.decode(errors="replace").splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2:
            continue
        pts_str, flags = parts[0], parts[1] if len(parts) > 1 else ""
        if "K" not in flags.upper():
            continue
        try:
            t_ms = int(float(pts_str) * 1000)
            if 0 <= t_ms <= duration_ms + 5000:
                timestamps.append(t_ms)
        except ValueError:
            pass

    _log(f"[SVAF][scene] I-frame scan: {len(timestamps)} keyframes")

    if not timestamps:
        return _detect_via_scene_filter(ffmpeg_input, 0.35, duration_ms)

    # Subsample: keep max 150 keyframes evenly spread
    if len(timestamps) > 150:
        step = len(timestamps) // 150
        timestamps = timestamps[::step]
        _log(f"[SVAF][scene] Subsampled to {len(timestamps)} keyframes")

    return timestamps


def _detect_via_scene_filter(ffmpeg_input: str, threshold: float, duration_ms: int) -> list[int]:
    """Fallback: ffmpeg scene change filter (full video decode)."""
    cmd = [
        "ffmpeg", "-i", ffmpeg_input,
        "-vf", f"select=gt(scene\\,{threshold}),showinfo",
        "-vsync", "vfr",
        "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=600)
    stderr = result.stderr.decode(errors="replace")
    timestamps = []
    for m in re.finditer(r"pts_time:([\d.]+)", stderr):
        try:
            timestamps.append(int(float(m.group(1)) * 1000))
        except ValueError:
            pass
    _log(f"[SVAF][scene] Scene filter fallback: {len(timestamps)} changes")
    if not timestamps and duration_ms > 0:
        interval_ms = max(30_000, duration_ms // 20)
        timestamps = list(range(0, duration_ms, interval_ms))
    if len(timestamps) > 150:
        step = len(timestamps) // 150
        timestamps = timestamps[::step]
    return timestamps


# ─── Layer 3: Frame Vision ─────────────────────────────────────────────────────

# ─── Layer 3: On-Screen Text OCR ─────────────────────────────────────────────

async def run_text_layer(ffmpeg_input: str, scene_timestamps: list[int]) -> list[TextObservation]:
    """Read text visible on sampled keyframes. Optional local OCR, no API needed."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _read_text_sync, ffmpeg_input, scene_timestamps)


def _read_text_sync(ffmpeg_input: str, scene_timestamps: list[int]) -> list[TextObservation]:
    if not scene_timestamps:
        return []

    max_frames = int(os.environ.get("SVAF_TEXT_MAX_FRAMES", "80"))
    timestamps = scene_timestamps
    if len(timestamps) > max_frames:
        step = max(1, len(timestamps) // max_frames)
        timestamps = timestamps[::step]
        _log(f"[SVAF][text] Subsampled OCR frames to {len(timestamps)}")

    engine = _get_ocr_engine()
    if engine is None:
        _log("[SVAF][text] No local OCR engine found. Install rapidocr (requirements.txt) or pytesseract+tesseract.")
        return []

    observations: list[TextObservation] = []
    for t_ms in timestamps:
        frame_path = _extract_frame_file(ffmpeg_input, t_ms, width=1280)
        if not frame_path:
            continue
        try:
            observations.extend(_ocr_frame(frame_path, t_ms, engine))
        finally:
            try:
                os.unlink(frame_path)
            except OSError:
                pass

    deduped: list[TextObservation] = []
    last_key = ("", -999999)
    for obs in observations:
        key_text = _normalize_ocr_text(obs.text)
        if not key_text:
            continue
        if key_text == last_key[0] and obs.t_ms - last_key[1] < 1500:
            continue
        deduped.append(obs)
        last_key = (key_text, obs.t_ms)

    _log(f"[SVAF][text] OCR observations: {len(deduped)}")
    return deduped


_OCR_ENGINE_CACHE = None


def _get_ocr_engine():
    global _OCR_ENGINE_CACHE
    if _OCR_ENGINE_CACHE is not None:
        return _OCR_ENGINE_CACHE

    try:
        from rapidocr import RapidOCR
        _OCR_ENGINE_CACHE = ("rapidocr", RapidOCR())
        return _OCR_ENGINE_CACHE
    except Exception:
        pass

    try:
        import pytesseract  # type: ignore
        _OCR_ENGINE_CACHE = ("pytesseract", pytesseract)
        return _OCR_ENGINE_CACHE
    except Exception:
        return None


def _ocr_frame(frame_path: str, t_ms: int, engine, *, raise_on_error: bool = False) -> list[TextObservation]:
    engine_name, engine_obj = engine
    observations: list[TextObservation] = []

    if engine_name == "rapidocr":
        try:
            result = engine_obj(frame_path)
        except Exception as e:
            if raise_on_error:
                raise
            _log(f"[SVAF][text] RapidOCR failed at {t_ms}ms: {e}")
            return []
        if result is None:
            return []

        try:
            texts = getattr(result, "txts", None) or ()
            scores = getattr(result, "scores", None) or ()
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                box_rows = []
            elif hasattr(boxes, "tolist"):
                box_rows = boxes.tolist()
            else:
                box_rows = list(boxes)

            for i, raw_text in enumerate(texts):
                text = str(raw_text).strip()
                try:
                    confidence = float(scores[i])
                except (TypeError, ValueError, IndexError):
                    confidence = 0.0
                if not _should_keep_ocr_text(text, confidence):
                    continue
                bbox = box_rows[i] if i < len(box_rows) else None
                if hasattr(bbox, "tolist"):
                    bbox = bbox.tolist()
                observations.append(TextObservation(
                    t_ms=t_ms,
                    text=text,
                    confidence=confidence,
                    engine=engine_name,
                    bbox=bbox,
                ))
            return observations
        except Exception as e:
            _log(f"[SVAF][text] Malformed RapidOCR output at {t_ms}ms: {e}")
            return []

    if engine_name == "pytesseract":
        try:
            from PIL import Image
            data = engine_obj.image_to_data(
                Image.open(frame_path),
                lang=os.environ.get("SVAF_TESSERACT_LANG", "vie+eng"),
                output_type=engine_obj.Output.DICT,
            )
        except Exception as e:
            _log(f"[SVAF][text] pytesseract failed at {t_ms}ms: {e}")
            return []
        for i, text in enumerate(data.get("text", [])):
            text = str(text).strip()
            try:
                confidence = float(data.get("conf", [0])[i]) / 100.0
            except (TypeError, ValueError, IndexError):
                confidence = 0.0
            if not _should_keep_ocr_text(text, confidence):
                continue
            x = data.get("left", [0])[i]
            y = data.get("top", [0])[i]
            w = data.get("width", [0])[i]
            h = data.get("height", [0])[i]
            observations.append(TextObservation(
                t_ms=t_ms,
                text=text,
                confidence=confidence,
                engine=engine_name,
                bbox=[[x, y], [x + w, y], [x + w, y + h], [x, y + h]],
            ))
        return observations

    return []


def _normalize_ocr_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _should_keep_ocr_text(text: str, confidence: float) -> bool:
    text = text.strip()
    if confidence < float(os.environ.get("SVAF_TEXT_MIN_CONFIDENCE", "0.45")):
        return False
    if len(text) < 2:
        return False
    if not re.search(r"[\wÀ-ỹ]", text, flags=re.UNICODE):
        return False
    return True


async def run_vision_layer(
    ffmpeg_input: str,
    scene_timestamps: list[int],
    api_key: str,
    vision_model: str = "claude-haiku-4-5-20251001",
) -> list[FrameAnalysis]:
    if not api_key:
        return [_dummy_frame(t) for t in scene_timestamps]

    probe = await _analyze_frame(ffmpeg_input, scene_timestamps[0], api_key, vision_model)
    if not probe.description and len(scene_timestamps) > 1:
        _log("[SVAF][vision] First frame empty — skipping remaining vision calls.")
        return [_dummy_frame(t) for t in scene_timestamps]

    tasks = [
        _analyze_frame(ffmpeg_input, t_ms, api_key, vision_model)
        for t_ms in scene_timestamps[1:]
    ]
    rest = await asyncio.gather(*tasks, return_exceptions=True)
    out = [probe]
    for t_ms, r in zip(scene_timestamps[1:], rest):
        out.append(_dummy_frame(t_ms) if isinstance(r, Exception) else r)
    return out


async def _analyze_frame(
    ffmpeg_input: str, t_ms: int, api_key: str, model: str
) -> FrameAnalysis:
    loop = asyncio.get_event_loop()
    jpeg_b64 = await loop.run_in_executor(None, _extract_frame_b64, ffmpeg_input, t_ms)
    if not jpeg_b64:
        return _dummy_frame(t_ms)

    raw_text = await loop.run_in_executor(None, _call_vision_api, api_key, model, jpeg_b64)
    if not raw_text:
        return _dummy_frame(t_ms)

    start = raw_text.find("{")
    end = raw_text.rfind("}") + 1
    if start >= 0 and end > start:
        try:
            data = json.loads(raw_text[start:end])
            return FrameAnalysis(
                t_ms=t_ms,
                description=data.get("description", ""),
                tags=data.get("tags", []),
                motion_intensity=float(data.get("motion_intensity", 0.5)),
                onscreen_text=data.get("onscreen_text", []) or [],
            )
        except (json.JSONDecodeError, ValueError):
            pass
    return _dummy_frame(t_ms)


def _call_vision_api(api_key: str, model: str, jpeg_b64: str) -> Optional[str]:
    """
    Routing priority:
      1. SVAF_VISION_BASE_URL set → OpenAI-compat (/chat/completions, Bearer)
      2. ANTHROPIC_BASE_URL set  → Anthropic native (/messages, x-api-key)
      3. Default                 → api.anthropic.com/v1/messages
    """
    import httpx

    vision_base = os.environ.get("SVAF_VISION_BASE_URL", "").rstrip("/")
    anthropic_base = os.environ.get("ANTHROPIC_BASE_URL", "").rstrip("/")

    prompt_text = (
        "Describe this video frame in 1-2 sentences. "
        "Read any visible on-screen text, captions, UI labels, or title cards exactly when legible. "
        "List 3-5 content tags (scene type, action, objects). "
        "Estimate motion intensity 0.0-1.0. "
        'Reply ONLY JSON: {"description":"...","onscreen_text":["..."],"tags":["..."],"motion_intensity":0.0}'
    )

    transport = httpx.HTTPTransport(local_address="0.0.0.0")

    if vision_base:
        endpoint = f"{vision_base}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "content-type": "application/json"}
        payload = {
            "model": model,
            "max_tokens": 300,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}},
                {"type": "text", "text": prompt_text},
            ]}],
        }
    else:
        base = anthropic_base or "https://api.anthropic.com/v1"
        endpoint = f"{base}/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": model,
            "max_tokens": 300,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": jpeg_b64}},
                {"type": "text", "text": prompt_text},
            ]}],
        }

    with httpx.Client(transport=transport, timeout=60.0) as client:
        r = client.post(endpoint, headers=headers, content=json.dumps(payload))

    if r.status_code != 200:
        _log(f"[SVAF][vision] API error {r.status_code}: {r.text[:150]}")
        return None

    text = r.text

    # OpenAI-compat: choices[0].message.content
    try:
        obj = json.loads(text)
        if "choices" in obj:
            content = obj["choices"][0]["message"]["content"]
            if "image attachments are unavailable" in content or "openvision" in content:
                _log("[SVAF][vision] Gateway blocks image input — vision layer disabled.")
                return None
            return content.strip()
    except (json.JSONDecodeError, KeyError, IndexError):
        pass

    # Anthropic SSE stream
    if text.startswith("event:") or "data:" in text[:50]:
        parts = []
        for line in text.splitlines():
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if chunk in ("", "[DONE]"):
                continue
            try:
                obj = json.loads(chunk)
                if obj.get("type") == "content_block_delta":
                    parts.append(obj.get("delta", {}).get("text", ""))
            except json.JSONDecodeError:
                pass
        result = "".join(parts).strip()
        if "image attachments are unavailable" in result or "openvision" in result:
            _log("[SVAF][vision] Gateway blocks image input — vision layer disabled.")
            return None
        return result

    # Anthropic plain JSON
    try:
        obj = json.loads(text)
        return obj["content"][0]["text"].strip()
    except (json.JSONDecodeError, KeyError, IndexError):
        return None


def _extract_frame_file(ffmpeg_input: str, t_ms: int, width: int = 768) -> Optional[str]:
    t_s = t_ms / 1000.0
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(t_s),
            "-i", ffmpeg_input,
            "-vframes", "1",
            "-vf", f"scale={width}:-2",
            "-q:v", "5",
            tmp_path,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if result.returncode != 0 or not Path(tmp_path).exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            return None
        return tmp_path
    except Exception:
        return None
    finally:
        if not Path(tmp_path).exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _extract_frame_b64(ffmpeg_input: str, t_ms: int) -> Optional[str]:
    tmp_path = _extract_frame_file(ffmpeg_input, t_ms, width=768)
    if not tmp_path:
        return None
    try:
        return base64.b64encode(Path(tmp_path).read_bytes()).decode()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _dummy_frame(t_ms: int) -> FrameAnalysis:
    return FrameAnalysis(t_ms=t_ms, description="", tags=[], motion_intensity=0.0, onscreen_text=[])


# ─── Layer 4: Temporal Index ───────────────────────────────────────────────────

def build_temporal_index(events: list[SVAFEvent]) -> list[dict]:
    return [{"t": evt.t_start, "type": evt.type, "offset": i} for i, evt in enumerate(events)]


# ─── Fusion ────────────────────────────────────────────────────────────────────

def fuse_layers(
    scene_timestamps: list[int],
    transcript_chunks: list[TranscriptChunk],
    frame_analyses: list[FrameAnalysis],
    text_observations: list[TextObservation],
    duration_ms: int,
) -> list[SVAFEvent]:
    events = []
    frame_by_t = {fa.t_ms: fa for fa in frame_analyses}

    for i, t_start in enumerate(scene_timestamps):
        t_end = scene_timestamps[i + 1] if i + 1 < len(scene_timestamps) else duration_ms
        fa = frame_by_t.get(t_start)

        scene_audio = [c for c in transcript_chunks if t_start <= c.t_start < t_end]
        combined_text = " ".join(c.text for c in scene_audio).strip()

        visual_data = None
        if fa and fa.description:
            visual_data = {
                "description": fa.description,
                "tags": fa.tags,
                "motion_intensity": fa.motion_intensity,
            }
            if fa.onscreen_text:
                visual_data["onscreen_text"] = fa.onscreen_text

        scene_text = [
            obs for obs in text_observations
            if t_start <= obs.t_ms < t_end and obs.text.strip()
        ]
        combined_onscreen = " | ".join(obs.text.strip() for obs in scene_text)
        text_data = None
        if scene_text:
            text_data = {
                "onscreen": combined_onscreen,
                "observations": [
                    {
                        "t_ms": obs.t_ms,
                        "text": obs.text,
                        "confidence": obs.confidence,
                        "engine": obs.engine,
                        "bbox": obs.bbox,
                    }
                    for obs in scene_text
                ],
            }

        events.append(SVAFEvent(
            t_start=t_start,
            t_end=t_end,
            type="scene",
            visual=visual_data,
            audio={"transcript": combined_text} if combined_text else None,
            text=text_data,
        ))

    return events
