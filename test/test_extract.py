import shutil
import subprocess
import sys
import types

import pytest

from gen_synthetic import generate
from svaf_extract import (
    ExtractorUnavailable,
    Shot,
    detect_audio_events,
    detect_shots,
    diarize_words,
    extract_subtitles,
    ocr_shot,
    parse_subtitle_text,
    transcribe_words,
)

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)

SRT = """1
00:00:00,500 --> 00:00:02,500
<i>Xin chào</i> đảo

2
00:00:03.000 --> 00:00:04.750
Dòng thứ hai
"""


def test_parse_subtitle_text_handles_srt_and_vtt_styles():
    cues = parse_subtitle_text(SRT, source="sidecar:a.srt")

    assert [(c["t_start_ms"], c["t_end_ms"]) for c in cues] == [
        (500, 2500), (3000, 4750)
    ]
    assert cues[0]["text"] == "Xin chào đảo"
    assert cues[1]["source"] == "sidecar:a.srt"

    vtt = "WEBVTT\n\n00:01.000 --> 00:02.500\nHello"
    assert parse_subtitle_text(vtt)[0]["t_start_ms"] == 1000


@needs_ffmpeg
def test_detect_shots_finds_synthetic_cuts(tmp_path):
    generate(tmp_path, duration_ms=9000)
    shots = detect_shots(tmp_path / "synthetic.mp4", 9000)

    assert [shot.start_ms for shot in shots] == [0, 3000, 6000]
    assert [shot.end_ms for shot in shots] == [3000, 6000, 9000]


@needs_ffmpeg
def test_detect_audio_events_finds_tone_silence(tmp_path):
    generate(tmp_path, duration_ms=9000)
    events = detect_audio_events(tmp_path / "synthetic.mp4", 9000)

    silences = [e for e in events if e["kind"] == "silence"]
    assert any(
        abs(e["t_start_ms"] - 3000) < 250 and abs(e["t_end_ms"] - 6000) < 250
        for e in silences
    )
    assert any(e["kind"] == "audio_activity" for e in events)


@needs_ffmpeg
def test_audio_events_reject_missing_audio_stream(tmp_path):
    generate(tmp_path, duration_ms=9000)
    path = tmp_path / "synthetic.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(path),
         "-an", "-c:v", "copy", str(tmp_path / "silent.mp4")],
        check=True,
    )
    silent = tmp_path / "silent.mp4"

    with pytest.raises(ExtractorUnavailable, match="no audio stream"):
        detect_audio_events(silent, 9000, has_audio=False)
    with pytest.raises(ExtractorUnavailable):
        detect_audio_events(silent, 9000)


@needs_ffmpeg
def test_extract_subtitles_reads_sidecar_and_dedupes(tmp_path):
    generate(tmp_path, duration_ms=9000)
    video = tmp_path / "synthetic.mp4"
    (tmp_path / "synthetic.srt").write_text(SRT, encoding="utf-8")
    (tmp_path / "synthetic.vtt").write_text(
        "WEBVTT\n\n00:00:00.500 --> 00:00:02.500\nXin chào đảo\n",
        encoding="utf-8",
    )

    cues = extract_subtitles(video, duration_ms=9000)

    assert len(cues) == 2
    assert cues[0]["source"].startswith("sidecar:")
    assert cues[0]["text"] == "Xin chào đảo"


@needs_ffmpeg
def test_extract_subtitles_reads_embedded_stream(tmp_path):
    generate(tmp_path, duration_ms=9000)
    (tmp_path / "synthetic.srt").write_text(SRT, encoding="utf-8")
    muxed = tmp_path / "muxed.mp4"
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(tmp_path / "synthetic.mp4"),
            "-i", str(tmp_path / "synthetic.srt"),
            "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text",
            str(muxed),
        ],
        capture_output=True,
    )
    if result.returncode != 0:
        pytest.skip("this ffmpeg build cannot mux mov_text subtitles")

    cues = extract_subtitles(muxed, duration_ms=9000)

    assert len(cues) == 2
    assert cues[0]["source"].startswith("embedded:")


@needs_ffmpeg
def test_ocr_shot_returns_observations(tmp_path):
    generate(tmp_path, duration_ms=9000)
    observations = ocr_shot(
        tmp_path / "synthetic.mp4", Shot(0, 3000), frames=1
    )
    assert observations
    assert all(o["text"] for o in observations)


@needs_ffmpeg
def test_chunked_asr_offsets_words_into_source_time(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    calls = []

    class FakeWord:
        start = 0.1
        end = 0.2
        word = "tiếng"
        probability = 0.8

    class FakeSegment:
        words = [FakeWord()]

    class FakeInfo:
        language = "vi"

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, audio, **kwargs):
            calls.append(len(audio))
            return [FakeSegment()], FakeInfo()

    module = types.SimpleNamespace(WhisperModel=FakeModel)
    monkeypatch.setitem(sys.modules, "faster_whisper", module)

    words = transcribe_words(
        tmp_path / "synthetic.mp4", duration_ms=9000,
        chunk_ms=3000, overlap_ms=0,
    )

    assert [w["t_start_ms"] for w in words] == [100, 3100, 6100]
    assert all(w["text"] == "tiếng" for w in words)
    assert len(calls) == 3
    assert all(abs(samples - 48_000) < 2_000 for samples in calls)


@needs_ffmpeg
def test_ocr_shot_raises_when_no_frame_can_be_extracted(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    import svaf_pipeline

    monkeypatch.setattr(svaf_pipeline, "_extract_frame_file", lambda *_a, **_k: None)

    with pytest.raises(ExtractorUnavailable, match="OCR frame"):
        ocr_shot(tmp_path / "synthetic.mp4", Shot(0, 3000), frames=2)


def test_missing_asr_is_explicit(monkeypatch):
    monkeypatch.setenv("SVAF_ASR", "off")
    with pytest.raises(ExtractorUnavailable):
        transcribe_words("whatever.mp4")


def test_missing_diarization_is_explicit(monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGINGFACE_TOKEN", raising=False)
    with pytest.raises(ExtractorUnavailable):
        diarize_words("whatever.mp4")


@needs_ffmpeg
def test_language_sidecars_select_one_track(tmp_path):
    generate(tmp_path, duration_ms=9000)
    video = tmp_path / "synthetic.mp4"
    (tmp_path / "synthetic.en.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nEnglish line\n", encoding="utf-8"
    )
    (tmp_path / "synthetic.vi.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nDòng tiếng Việt\n", encoding="utf-8"
    )

    cues = extract_subtitles(video, duration_ms=9000)
    english = extract_subtitles(
        video, duration_ms=9000, preferred_language="en"
    )

    assert [c["text"] for c in cues] == ["Dòng tiếng Việt"]
    assert cues[0]["language"] == "vi"
    assert [c["text"] for c in english] == ["English line"]
    assert english[0]["language"] == "en"
