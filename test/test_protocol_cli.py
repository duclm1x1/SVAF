import json
import shutil
from pathlib import Path

import pytest

from gen_synthetic import generate
import svaf_cli

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def _run(capsys, argv):
    code = svaf_cli.main(argv)
    out = capsys.readouterr().out.strip().splitlines()
    return code, (json.loads(out[-1]) if out else None)


@needs_ffmpeg
def test_protocol_cli_open_map_frames_record_verify(
    tmp_path, capsys, sample_video
):
    code, opened = _run(capsys, [
        "protocol", "open", str(sample_video),
        "--output-dir", str(tmp_path), "--perceiver", "m1",
    ])
    assert code == 0
    assert opened["status"] == "success"
    assert opened["perceiver"] == "m1"
    index = opened["index"]
    run_id = opened["run_id"]
    assert Path(index).is_file() and index.endswith(".svaf")

    images_dir = tmp_path / "imgs"
    code, mapped = _run(capsys, [
        "protocol", "map", index, "--run-id", str(run_id),
        "--focus", "0-3000", "--images-dir", str(images_dir),
        "--token-budget", "800", "--preset", "brief",
    ])
    assert code == 0
    assert mapped["images"]
    assert all(
        Path(img["path"]).is_file()
        and Path(img["path"]).parent == images_dir
        for img in mapped["images"]
    )
    assert "focus" in mapped["content"].lower()

    frames_dir = tmp_path / "frames"
    code, frames = _run(capsys, [
        "protocol", "frames", index, "--run-id", str(run_id),
        "--points", "3000", "--output-dir", str(frames_dir),
    ])
    assert code == 0
    assert len(frames["items"]) == 1
    frame = frames["items"][0]
    assert frame["t_start_ms"] == 3000
    assert Path(frame["path"]).is_file()
    assert Path(frame["path"]).parent == frames_dir
    evidence_id = frame["evidence_id"]

    code, sheet = _run(capsys, [
        "protocol", "frames", index, "--run-id", str(run_id),
        "--spans", "0-6000", "--count", "2", "--mode", "sheet",
    ])
    assert code == 0
    assert len(sheet["items"]) == 1
    assert sheet["items"][0]["kind"] == "sheet"
    assert len(sheet["items"][0]["samples"]) == 2
    assert Path(sheet["items"][0]["path"]).is_file()

    obs_file = tmp_path / "obs.json"
    obs_file.write_text(json.dumps([{
        "evidence_ids": [evidence_id],
        "modality": "visual",
        "kind": "description",
        "t_start_ms": 3000,
        "t_end_ms": 3000,
        "text": "a slide",
    }]), encoding="utf-8")
    code, recorded = _run(capsys, [
        "protocol", "record", index, "--run-id", str(run_id),
        "--observations", str(obs_file),
    ])
    assert code == 0
    assert recorded["status"] == "success"
    assert len(recorded["observation_ids"]) == 1
    assert recorded["evidence_count"] == 1

    inline = [{
        "evidence_ids": [evidence_id],
        "modality": "visual",
        "kind": "description",
        "t_start_ms": 3000,
        "t_end_ms": 3000,
        "text": "second note",
    }]
    code, recorded_inline = _run(capsys, [
        "protocol", "record", index, "--run-id", str(run_id),
        "--observations", json.dumps(inline),
    ])
    assert code == 0
    assert len(recorded_inline["observation_ids"]) == 1

    code, verified = _run(capsys, [
        "protocol", "verify", index, "--run-id", str(run_id),
    ])
    assert code == 0
    assert verified["status"] == "ok"
    assert verified["checked"] == 2 and verified["ok"] == 2
    assert verified["problems"] == []

    code, searched = _run(capsys, [
        "protocol", "search", index, "slide",
    ])
    assert code == 0
    assert searched["query"] == "slide"
    assert isinstance(searched["hits"], list)

    code, missing = _run(capsys, [
        "protocol", "open", str(tmp_path / "missing.svaf"),
    ])
    assert code == 2
    assert missing["status"] == "error" and missing["code"] == "not_found"

    code, no_audio = _run(capsys, [
        "protocol", "audio", index, "--run-id", str(run_id), "--at", "3000",
    ])
    assert code == 2
    assert no_audio["status"] == "error" and no_audio["code"] == "no_audio"

    code, bad_focus = _run(capsys, [
        "protocol", "map", index, "--run-id", str(run_id), "--focus", "bad",
    ])
    assert code == 2
    assert bad_focus["status"] == "error" and bad_focus["code"] == "invalid"


@needs_ffmpeg
def test_protocol_cli_audio_serves_wav_files(tmp_path, capsys):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    out_dir = tmp_path / "out"
    code, opened = _run(capsys, [
        "protocol", "open", str(gen / "synthetic.mp4"),
        "--output-dir", str(out_dir), "--perceiver", "m1",
    ])
    assert code == 0
    index, run_id = opened["index"], opened["run_id"]

    audio_dir = tmp_path / "audio_out"
    code, audio = _run(capsys, [
        "protocol", "audio", index, "--run-id", str(run_id),
        "--at", "1000", "--window-ms", "500", "--output-dir", str(audio_dir),
    ])
    assert code == 0
    assert len(audio["items"]) == 1
    item = audio["items"][0]
    assert item["mime"] == "audio/wav"
    assert (item["t_start_ms"], item["t_end_ms"]) == (500, 1500)
    assert Path(item["path"]).is_file()
    assert Path(item["path"]).parent == audio_dir

    code, spans = _run(capsys, [
        "protocol", "audio", index, "--run-id", str(run_id),
        "--spans", "0-1000,2000-3000", "--max-seconds", "3",
    ])
    assert code == 0
    assert len(spans["items"]) == 2
    assert all(Path(span["path"]).is_file() for span in spans["items"])


@needs_ffmpeg
def test_protocol_cli_scout_flow_and_budget_error(
    tmp_path, capsys, sample_video
):
    code, opened = _run(capsys, [
        "protocol", "open", str(sample_video),
        "--output-dir", str(tmp_path), "--perceiver", "m1",
    ])
    assert code == 0
    index = opened["index"]

    code, started = _run(capsys, [
        "protocol", "scout-start", index,
        "--mode", "external", "--preset", "brief",
        "--layers", "visual", "--segments", "all",
        "--budget", json.dumps({"job": {"media_items": 1}}),
    ])
    assert code == 0
    assert started["status"] == "success"
    assert started["budget"]["job"]["media_items"] == 1
    job_id = started["job_id"]
    segment_id = started["segments"][0]["segment_id"]

    code, claim = _run(capsys, [
        "protocol", "scout-claim", index, job_id,
        "--worker-id", "w1", "--perceiver", "m1",
    ])
    assert code == 0
    assert claim["job_id"] == job_id
    assert claim["run_id"] >= 1
    assert claim["segment"]["segment_id"] == segment_id
    assert claim["segment_map"]["images"]
    assert all(
        Path(img["path"]).is_file() for img in claim["segment_map"]["images"]
    )

    code, status = _run(capsys, [
        "protocol", "scout-status", index, job_id,
    ])
    assert code == 0
    assert status["progress"]["claimed"] == 1

    code, finish = _run(capsys, [
        "protocol", "scout-finish", index, job_id, segment_id,
        "--status", "done", "--summary", json.dumps({"note": "checked"}),
    ])
    assert code == 0
    assert finish["status"] == "partial" and finish["coerced"] is True
    assert finish["job_status"] == "partial"

    code, empty = _run(capsys, [
        "protocol", "scout-claim", index, job_id, "--worker-id", "w2",
    ])
    assert code == 0 and empty is None

    code, exhausted = _run(capsys, [
        "protocol", "frames", index, "--run-id", str(claim["run_id"]),
        "--points", "3000",
    ])
    assert code == 2
    assert exhausted["status"] == "error"
    assert exhausted["code"] == "budget_exhausted"
