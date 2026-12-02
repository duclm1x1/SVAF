import http.server
import json
import shutil
import threading

import pytest

from gen_synthetic import generate
import svaf_asr
from svaf_asr import (
    ExtractorUnavailable,
    dedupe_words,
    plan_asr_chunks,
    transcribe_words,
)

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def test_plan_asr_chunks_covers_45_minutes():
    chunks = plan_asr_chunks(
        45 * 60 * 1000, chunk_ms=600_000, overlap_ms=1_500
    )

    assert len(chunks) == 5
    assert [c.start_ms for c in chunks] == [
        0, 600_000, 1_200_000, 1_800_000, 2_400_000
    ]
    assert [c.core_end_ms for c in chunks] == [
        600_000, 1_200_000, 1_800_000, 2_400_000, 2_700_000
    ]
    assert [c.length_ms for c in chunks[:4]] == [601_500] * 4
    assert chunks[-1].length_ms == 300_000
    assert chunks[-1].last


def test_dedupe_words_keeps_the_stronger_boundary_word():
    words = [
        {"t_start_ms": 2_950, "t_end_ms": 3_050, "text": "biên",
         "confidence": 0.4},
        {"t_start_ms": 3_000, "t_end_ms": 3_120, "text": "biên",
         "confidence": 0.9},
        {"t_start_ms": 4_000, "t_end_ms": 4_100, "text": "kết",
         "confidence": 0.8},
    ]

    kept = dedupe_words(words)

    assert [w["text"] for w in kept] == ["biên", "kết"]
    assert kept[0]["confidence"] == 0.9


class _ApiHandler(http.server.BaseHTTPRequestHandler):
    calls: list[dict] = []

    def do_POST(self):  # noqa: N802 - stdlib handler name
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        _ApiHandler.calls.append({
            "auth": self.headers.get("Authorization"),
            "content_type": self.headers.get("Content-Type"),
            "body": body,
        })
        index = len(_ApiHandler.calls)
        if index == 1:
            words = [{"word": "biên", "start": 2.9, "end": 3.0}]
        else:
            words = [{"word": "biên", "start": 0.0, "end": 0.1}]
        payload = json.dumps({"language": "vi", "words": words}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


@needs_ffmpeg
def test_api_transcription_chunks_offsets_and_dedupes(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    _ApiHandler.calls = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ApiHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv(
            "SVAF_ASR_BASE_URL", f"http://127.0.0.1:{server.server_port}"
        )
        monkeypatch.setenv("SVAF_ASR_API_KEY", "test-key")
        monkeypatch.setenv("SVAF_TRANSCRIBE_MODEL", "whisper-1")

        words = transcribe_words(
            tmp_path / "synthetic.mp4",
            duration_ms=9000,
            chunk_ms=3000,
            overlap_ms=1000,
            mode="api",
        )
    finally:
        server.shutdown()
        server.server_close()

    assert len(_ApiHandler.calls) == 3
    assert all(
        call["auth"] == "Bearer test-key" for call in _ApiHandler.calls
    )
    assert all(
        "multipart/form-data" in call["content_type"]
        for call in _ApiHandler.calls
    )
    assert all(b"RIFF" in call["body"] for call in _ApiHandler.calls)
    assert [(w["t_start_ms"], w["text"]) for w in words] == [
        (2900, "biên"), (6000, "biên")
    ]


def test_api_mode_without_config_is_explicit(monkeypatch):
    for name in (
        "SVAF_ASR_BASE_URL", "SVAF_VISION_BASE_URL", "SVAF_ASR_API_KEY",
        "SVAF_VISION_API_KEY", "OPENAI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(ExtractorUnavailable, match="not configured"):
        transcribe_words("whatever.mp4", duration_ms=1000, mode="api")
