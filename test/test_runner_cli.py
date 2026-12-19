"""Offline tests for the System B runner CLI commands (run/scout/job)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import svaf_cli
import svaf_protocol
import svaf_runner
import svaf_scout
import svaf_store

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)

_ENV_KEYS = (
    "SVAF_MODEL_BASE_URL",
    "SVAF_MODEL_API_KEY",
    "SVAF_MODEL",
    "SVAF_MODEL_SCOUT",
    "SVAF_MODEL_ANSWER",
    "SVAF_MODEL_SCOUT_AUDIO",
    "SVAF_MODEL_PRICE_IN",
    "SVAF_MODEL_PRICE_OUT",
)


def _fake_config(*_args, **_kwargs):
    return {
        "base_url": "http://unused.invalid/v1",
        "api_key": "test-key",
        "model": "m",
        "scout_model": "m",
        "answer_model": "m",
        "supports_audio": False,
        "price_in": None,
        "price_out": None,
    }


@pytest.fixture(autouse=True)
def _clean_runner_env(monkeypatch, tmp_path):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SVAF_ENV_FILE", str(tmp_path / "missing.env"))
    monkeypatch.setattr(svaf_cli, "SVAF_DIR", tmp_path / "cli-default-out")
    yield


def _run_cli(capsys, argv):
    code = svaf_cli.main(argv)
    out = capsys.readouterr().out
    return code, json.loads(out)


def test_cli_run_calls_read_video_and_emits_json(
    tmp_path, capsys, monkeypatch, sample_video
):
    fake_result = {
        "status": "answered",
        "answer": "A cat.",
        "claims": [],
        "citations": [],
        "coverage": {},
        "gaps": {},
        "warnings": [],
        "index": str(tmp_path / "x.svaf"),
    }
    recorded = {}

    def fake_read_video(source, **kwargs):
        recorded["source"] = source
        recorded["kwargs"] = kwargs
        return fake_result

    monkeypatch.setattr(svaf_runner, "read_video", fake_read_video)
    out_dir = tmp_path / "out"
    budget = tmp_path / "budget.json"
    budget.write_text(json.dumps({"job": {"rounds": 3}}), encoding="utf-8")

    code, out = _run_cli(capsys, [
        "run", str(sample_video),
        "--question", "What happens?",
        "--output-dir", str(out_dir),
        "--preset", "rich",
        "--no-scout",
        "--budget", str(budget),
        "--workers", "2",
    ])
    assert code == 0
    assert out == fake_result
    assert recorded == {
        "source": str(sample_video),
        "kwargs": {
            "question": "What happens?",
            "output_dir": str(out_dir),
            "preset": "rich",
            "scout": False,
            "budget": {"job": {"rounds": 3}},
            "workers": 2,
        },
    }


def test_cli_run_defaults_and_pretty(
    capsys, monkeypatch, sample_video
):
    recorded = []

    def fake_read_video(source, **kwargs):
        recorded.append((source, kwargs))
        return {"status": "answered"}

    monkeypatch.setattr(svaf_runner, "read_video", fake_read_video)

    code, out = _run_cli(capsys, [
        "run", str(sample_video),
        "--budget", json.dumps({"segment": {"rounds": 1}}),
    ])
    assert code == 0
    assert out == {"status": "answered"}
    assert recorded[0] == (str(sample_video), {
        "question": None,
        "output_dir": None,
        "preset": "brief",
        "scout": True,
        "budget": {"segment": {"rounds": 1}},
        "workers": 1,
    })

    code = svaf_cli.main(["--pretty", "run", str(sample_video)])
    raw = capsys.readouterr().out
    assert code == 0
    assert raw.startswith("{\n")
    assert json.loads(raw) == {"status": "answered"}


def test_cli_run_without_provider_config_exits_2_json(
    tmp_path, capsys, sample_video
):
    out_dir = tmp_path / "out"
    code, out = _run_cli(capsys, [
        "run", str(sample_video), "--output-dir", str(out_dir),
    ])
    assert code == 2
    assert out["status"] == "error"
    assert out["code"] == "config_error"
    assert "model provider not configured" in out["error"]
    assert not out_dir.exists()


@pytest.mark.parametrize(
    ("exc", "expected_code"),
    [
        (svaf_runner.RunnerConfigError("model provider not configured: set ENV"), "config_error"),
        (svaf_runner.RunnerError("runner exploded"), "runner_error"),
        (svaf_protocol.ProtocolError("invalid", "bad arg"), "invalid"),
        (svaf_protocol.BudgetExhausted("budget exhausted"), "budget_exhausted"),
        (svaf_runner.ModelError("model failed"), "model_error"),
    ],
    ids=["config", "runner", "protocol", "budget", "model"],
)
def test_cli_run_maps_errors_to_json_exit_2(
    capsys, monkeypatch, sample_video, exc, expected_code
):
    def fake_read_video(source, **kwargs):
        raise exc

    monkeypatch.setattr(svaf_runner, "read_video", fake_read_video)
    code, out = _run_cli(capsys, ["run", str(sample_video)])
    assert code == 2
    assert out == {
        "status": "error",
        "error": str(exc),
        "code": expected_code,
    }


@pytest.mark.parametrize("budget", ["{not json", "[1, 2]", "null"])
def test_cli_run_rejects_invalid_budget(
    capsys, monkeypatch, sample_video, budget
):
    called = []

    def fake_read_video(source, **kwargs):
        called.append((source, kwargs))
        return {}

    monkeypatch.setattr(svaf_runner, "read_video", fake_read_video)
    code, out = _run_cli(capsys, [
        "run", str(sample_video), "--budget", budget,
    ])
    assert code == 2
    assert out["status"] == "error"
    assert out["code"] == "invalid"
    assert not called


def test_cli_job_rejects_missing_index(tmp_path, capsys):
    code, out = _run_cli(capsys, [
        "job", "sj_missing", "--index", str(tmp_path / "missing.svaf"),
    ])
    assert code == 2
    assert out["status"] == "error"
    assert out["code"] == "not_found"
    assert out["error"]


@needs_ffmpeg
def test_cli_job_unknown_job_exits_2_json(tmp_path, capsys, sample_video):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path, perceiver="test"
    )
    code, out = _run_cli(capsys, [
        "job", "sj_unknown", "--index", opened["index"],
    ])
    assert code == 2
    assert out["status"] == "error"
    assert out["code"] == "not_found"
    assert "sj_unknown" in out["error"]


@needs_ffmpeg
def test_cli_job_emits_status(tmp_path, capsys, sample_video):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path, perceiver="test"
    )
    index = opened["index"]
    job = svaf_scout.start_job(
        index, mode="runner", preset="brief", layers=["visual"]
    )
    code, out = _run_cli(capsys, ["job", job["job_id"], "--index", index])
    assert code == 0
    assert set(out) == {"job", "segments", "progress", "coverage"}
    assert out["job"]["id"] == job["job_id"]
    assert out["job"]["mode"] == "runner"
    assert out["progress"]["queued"] == len(job["segments"])


@needs_ffmpeg
def test_cli_scout_smoke_with_source_and_index(
    tmp_path, capsys, monkeypatch, sample_video
):
    monkeypatch.setattr(svaf_runner, "provider_config", _fake_config)
    calls = []

    def fake_run_scout_job(index, job_id, **kwargs):
        calls.append({"index": index, "job_id": job_id, "kwargs": kwargs})
        return {
            "job_id": job_id,
            "status": "partial",
            "progress": {"queued": 1},
            "usage": {"rounds": 0},
            "warnings": ["fake warning"],
        }

    monkeypatch.setattr(svaf_runner, "run_scout_job", fake_run_scout_job)
    out_dir = tmp_path / "out"

    code, out = _run_cli(capsys, [
        "scout", str(sample_video),
        "--output-dir", str(out_dir),
        "--preset", "brief",
        "--layers", "visual",
        "--workers", "2",
        "--budget", json.dumps({"job": {"rounds": 2}}),
    ])
    assert code == 0
    assert set(out) == {
        "job_id", "index", "status", "progress", "usage", "warnings",
    }
    assert out["status"] == "partial"
    assert out["progress"] == {"queued": 1}
    assert out["usage"] == {"rounds": 0}
    assert out["warnings"] == ["fake warning"]
    assert out["index"].endswith(".svaf")
    assert Path(out["index"]).is_file()
    assert calls == [{
        "index": out["index"],
        "job_id": out["job_id"],
        "kwargs": {"workers": 2},
    }]

    store = svaf_store.SVAFStore.open(Path(out["index"]))
    try:
        job = store.scout_get_job(out["job_id"])
    finally:
        store.close()
    assert job["mode"] == "runner"
    assert job["layers"] == ["visual"]
    assert job["budget"]["job"]["rounds"] == 2
    assert job["segments"]

    code, out2 = _run_cli(capsys, [
        "scout", out["index"], "--preset", "rich", "--layers", "visual",
    ])
    assert code == 0
    assert out2["index"] == out["index"]
    assert calls[-1] == {
        "index": out["index"],
        "job_id": out2["job_id"],
        "kwargs": {"workers": 1},
    }


def test_cli_scout_without_provider_config_exits_2_json(
    tmp_path, capsys, sample_video
):
    out_dir = tmp_path / "out"
    code, out = _run_cli(capsys, [
        "scout", str(sample_video), "--output-dir", str(out_dir),
    ])
    assert code == 2
    assert out["status"] == "error"
    assert out["code"] == "config_error"
    assert "model provider not configured" in out["error"]
    assert not out_dir.exists()


@needs_ffmpeg
def test_cli_scout_maps_errors_and_invalid_inputs(
    tmp_path, capsys, monkeypatch, sample_video
):
    monkeypatch.setattr(svaf_runner, "provider_config", _fake_config)

    def failing_run_scout_job(index, job_id, **kwargs):
        raise svaf_runner.RunnerError("job exploded")

    monkeypatch.setattr(svaf_runner, "run_scout_job", failing_run_scout_job)
    out_dir = tmp_path / "out"
    code, out = _run_cli(capsys, [
        "scout", str(sample_video),
        "--output-dir", str(out_dir),
        "--layers", "visual",
    ])
    assert code == 2
    assert out == {
        "status": "error",
        "error": "job exploded",
        "code": "runner_error",
    }

    monkeypatch.setattr(
        svaf_runner, "run_scout_job", lambda index, job_id, **kwargs: {}
    )
    code, out = _run_cli(capsys, [
        "scout", str(sample_video),
        "--output-dir", str(out_dir),
        "--layers", "bogus",
    ])
    assert code == 2
    assert out["status"] == "error"
    assert out["code"] == "invalid"

    fresh_dir = tmp_path / "fresh"
    code, out = _run_cli(capsys, [
        "scout", str(sample_video),
        "--output-dir", str(fresh_dir),
        "--budget", "{oops",
    ])
    assert code == 2
    assert out["status"] == "error"
    assert out["code"] == "invalid"
    assert not fresh_dir.exists()
