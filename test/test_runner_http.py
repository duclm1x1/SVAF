"""Offline tests for the System B HTTP surface (``/v1`` routes)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

import svaf_mcp_server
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

MODEL_NOT_CONFIGURED = (
    "model provider not configured: set "
    "SVAF_MODEL_BASE_URL/SVAF_MODEL_API_KEY/SVAF_MODEL"
)


@pytest.fixture(autouse=True)
def _clean_runner_state(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    svaf_runner._RUNNER_JOBS.clear()
    yield
    for entry in list(svaf_runner._RUNNER_JOBS.values()):
        thread = entry.get("thread")
        if thread is not None:
            thread.join(timeout=5)
    svaf_runner._RUNNER_JOBS.clear()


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


def _client():
    return TestClient(Starlette(routes=svaf_runner.build_v1_routes()))


def test_build_v1_routes_exposes_system_b_paths():
    routes = svaf_runner.build_v1_routes()
    by_path = {
        getattr(route, "path", None): set(getattr(route, "methods", None) or ())
        for route in routes
    }
    assert set(by_path) == {"/v1/read", "/v1/scout", "/v1/jobs/{job_id}"}
    assert by_path["/v1/read"] >= {"POST"}
    assert by_path["/v1/scout"] >= {"POST"}
    assert by_path["/v1/jobs/{job_id}"] >= {"GET"}


def test_v1_read_passes_body_and_returns_result(monkeypatch):
    fake_result = {
        "status": "answered",
        "answer": "A cat jumps.",
        "claims": [],
        "citations": [],
        "coverage": {},
        "gaps": {},
        "index": "/tmp/x.svaf",
        "warnings": [],
    }
    recorded: list[tuple[str, dict]] = []

    def fake_read_video(source, **kwargs):
        recorded.append((source, kwargs))
        return fake_result

    monkeypatch.setattr(svaf_runner, "read_video", fake_read_video)
    client = _client()

    resp = client.post("/v1/read", json={
        "source": "video.mp4",
        "question": "What?",
        "output_dir": "out",
        "preset": "rich",
        "scout": False,
        "budget": {"job": {"rounds": 2}},
    })
    assert resp.status_code == 200
    assert resp.json() == fake_result
    assert recorded == [("video.mp4", {
        "question": "What?",
        "output_dir": "out",
        "preset": "rich",
        "scout": False,
        "budget": {"job": {"rounds": 2}},
    })]

    resp = client.post("/v1/read", json={"source": "other.mp4"})
    assert resp.status_code == 200
    assert recorded[1] == ("other.mp4", {
        "question": None,
        "output_dir": None,
        "preset": "brief",
        "scout": True,
        "budget": None,
    })


@pytest.mark.parametrize("payload", [
    {},
    {"source": ""},
    {"source": "   "},
    {"source": 42},
    {"source": "v.mp4", "preset": "huge"},
    {"source": "v.mp4", "scout": "yes"},
    {"source": "v.mp4", "budget": [1, 2]},
    {"source": "v.mp4", "question": 7},
    {"source": "v.mp4", "output_dir": 9},
])
def test_v1_read_rejects_invalid_body(payload):
    resp = _client().post("/v1/read", json=payload)
    assert resp.status_code == 400
    body = resp.json()
    assert body["status"] == "error" and body["error"]


@pytest.mark.parametrize("content", ["not json", "[]", ""])
def test_v1_read_rejects_non_object_json(content):
    resp = _client().post(
        "/v1/read",
        content=content,
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["status"] == "error" and body["error"]


def test_v1_read_without_provider_config_returns_400(tmp_path, monkeypatch):
    monkeypatch.setattr(svaf_runner, "provider_config", lambda: None)
    out_dir = tmp_path / "out"
    resp = _client().post("/v1/read", json={
        "source": "does-not-matter.mp4",
        "output_dir": str(out_dir),
    })
    assert resp.status_code == 400
    body = resp.json()
    assert body == {"status": "error", "error": MODEL_NOT_CONFIGURED}
    assert not out_dir.exists()


def test_v1_read_maps_runner_errors(monkeypatch):
    client = _client()

    def raises(exc):
        def fake(source, **kwargs):
            raise exc
        return fake

    monkeypatch.setattr(svaf_runner, "read_video", raises(
        svaf_runner.RunnerConfigError(
            "model provider not configured: set SVAF_MODEL_BASE_URL, "
            "SVAF_MODEL_API_KEY, SVAF_MODEL"
        )
    ))
    resp = client.post("/v1/read", json={"source": "v.mp4"})
    assert resp.status_code == 400
    assert resp.json() == {"status": "error", "error": MODEL_NOT_CONFIGURED}

    monkeypatch.setattr(svaf_runner, "read_video", raises(
        svaf_runner.RunnerConfigError("budget must be an object")
    ))
    resp = client.post("/v1/read", json={"source": "v.mp4"})
    assert resp.status_code == 400
    assert resp.json() == {"status": "error", "error": "budget must be an object"}

    monkeypatch.setattr(svaf_runner, "read_video", raises(
        svaf_protocol.ProtocolError("invalid", "bad source")
    ))
    resp = client.post("/v1/read", json={"source": "v.mp4"})
    assert resp.status_code == 400
    assert resp.json() == {"status": "error", "error": "bad source"}

    monkeypatch.setattr(svaf_runner, "read_video", raises(
        svaf_runner.ModelError("provider returned 503")
    ))
    resp = client.post("/v1/read", json={"source": "v.mp4"})
    assert resp.status_code == 502
    assert resp.json() == {"status": "error", "error": "provider returned 503"}

    monkeypatch.setattr(svaf_runner, "read_video", raises(
        svaf_runner.RunnerError("job failed")
    ))
    resp = client.post("/v1/read", json={"source": "v.mp4"})
    assert resp.status_code == 400
    assert resp.json() == {"status": "error", "error": "job failed"}

    monkeypatch.setattr(svaf_runner, "read_video", raises(RuntimeError("boom")))
    resp = client.post("/v1/read", json={"source": "v.mp4"})
    assert resp.status_code == 500
    assert resp.json()["status"] == "error"
    assert "boom" in resp.json()["error"]


@needs_ffmpeg
def test_v1_scout_runs_background_job_and_status(
    tmp_path, sample_video, monkeypatch
):
    out_dir = tmp_path / "out"
    monkeypatch.setattr(svaf_runner, "provider_config", _fake_config)
    calls = []

    def fake_run_scout_job(index, job_id, **kwargs):
        calls.append({"index": index, "job_id": job_id, "kwargs": kwargs})
        return {
            "job_id": job_id,
            "status": "partial",
            "progress": {"queued": 0},
            "usage": {"rounds": 0},
            "warnings": ["fake"],
        }

    monkeypatch.setattr(svaf_runner, "run_scout_job", fake_run_scout_job)
    client = _client()

    resp = client.post("/v1/scout", json={
        "source": str(sample_video),
        "output_dir": str(out_dir),
        "preset": "brief",
        "layers": "visual",
        "workers": 2,
        "budget": {"job": {"rounds": 3}},
    })
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "running"
    assert set(body) == {"job_id", "index", "status"}
    job_id = body["job_id"]
    index = body["index"]
    assert job_id and index.endswith(".svaf") and Path(index).is_file()

    entry = svaf_runner._RUNNER_JOBS[job_id]
    assert entry["index"] == index
    entry["thread"].join(timeout=10)
    assert not entry["thread"].is_alive()
    assert entry["error"] is None
    assert entry["result"]["status"] == "partial"
    assert calls == [{"index": index, "job_id": job_id, "kwargs": {"workers": 2}}]

    store = svaf_store.SVAFStore.open(Path(index))
    try:
        job = store.scout_get_job(job_id)
    finally:
        store.close()
    assert job["mode"] == "runner"
    assert job["layers"] == ["visual"]
    assert job["budget"]["job"]["rounds"] == 3
    assert job["segments"]

    resp = client.get(f"/v1/jobs/{job_id}")
    assert resp.status_code == 200
    status = resp.json()
    assert status["job"]["id"] == job_id
    assert status["job"]["mode"] == "runner"
    assert status["progress"]["queued"] == len(job["segments"])
    assert status["runner"] == {
        "alive": False,
        "error": None,
        "result_status": "partial",
    }

    resp = client.get(f"/v1/jobs/{job_id}", params={"index": index})
    assert resp.status_code == 200
    assert resp.json()["job"]["id"] == job_id


@needs_ffmpeg
def test_v1_scout_records_background_error(tmp_path, sample_video, monkeypatch):
    monkeypatch.setattr(svaf_runner, "provider_config", _fake_config)

    def failing_run_scout_job(index, job_id, **kwargs):
        raise svaf_runner.RunnerError("boom")

    monkeypatch.setattr(svaf_runner, "run_scout_job", failing_run_scout_job)
    client = _client()

    resp = client.post("/v1/scout", json={
        "source": str(sample_video),
        "output_dir": str(tmp_path / "out"),
        "layers": ["visual"],
    })
    assert resp.status_code == 202
    job_id = resp.json()["job_id"]
    entry = svaf_runner._RUNNER_JOBS[job_id]
    entry["thread"].join(timeout=10)
    assert entry["result"] is None
    assert entry["error"] == "RunnerError: boom"

    status = client.get(f"/v1/jobs/{job_id}").json()
    assert status["runner"] == {
        "alive": False,
        "error": "RunnerError: boom",
        "result_status": None,
    }


def test_v1_scout_requires_provider_config_before_creating_job(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(svaf_runner, "provider_config", lambda: None)
    out_dir = tmp_path / "out"
    resp = _client().post("/v1/scout", json={
        "source": "irrelevant.mp4",
        "output_dir": str(out_dir),
    })
    assert resp.status_code == 400
    assert resp.json() == {"status": "error", "error": MODEL_NOT_CONFIGURED}
    assert not out_dir.exists()
    assert svaf_runner._RUNNER_JOBS == {}


@needs_ffmpeg
def test_v1_scout_validates_body_and_index(
    tmp_path, sample_video, monkeypatch
):
    monkeypatch.setattr(svaf_runner, "provider_config", _fake_config)
    started = []

    def fake_run_scout_job(index, job_id, **kwargs):
        started.append(job_id)
        return {
            "job_id": job_id,
            "status": "partial",
            "progress": {},
            "usage": {},
            "warnings": [],
        }

    monkeypatch.setattr(svaf_runner, "run_scout_job", fake_run_scout_job)
    client = _client()

    resp = client.post("/v1/scout", json={})
    assert resp.status_code == 400
    assert resp.json()["status"] == "error"
    assert svaf_runner._RUNNER_JOBS == {}

    resp = client.post("/v1/scout", json={
        "index": str(tmp_path / "missing.svaf"),
    })
    assert resp.status_code == 400
    assert "not found" in resp.json()["error"]
    assert svaf_runner._RUNNER_JOBS == {}

    resp = client.post(
        "/v1/scout",
        content="{bad",
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 400
    assert resp.json()["status"] == "error"

    fresh = tmp_path / "fresh"
    resp = client.post("/v1/scout", json={
        "source": str(sample_video),
        "workers": 0,
        "output_dir": str(fresh),
    })
    assert resp.status_code == 400
    assert not fresh.exists()

    resp = client.post("/v1/scout", json={
        "source": str(sample_video),
        "layers": 5,
        "output_dir": str(fresh),
    })
    assert resp.status_code == 400
    assert not fresh.exists()

    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path, perceiver="test"
    )
    index = opened["index"]
    resp = client.post("/v1/scout", json={
        "index": index,
        "layers": ["visual"],
    })
    assert resp.status_code == 202
    body = resp.json()
    assert body["index"] == index
    entry = svaf_runner._RUNNER_JOBS[body["job_id"]]
    entry["thread"].join(timeout=10)
    assert started == [body["job_id"]]


def test_v1_job_requires_index_for_unknown_job(tmp_path):
    client = _client()

    resp = client.get("/v1/jobs/nope")
    assert resp.status_code == 400
    body = resp.json()
    assert body["status"] == "error" and "index" in body["error"]

    resp = client.get(
        "/v1/jobs/nope", params={"index": str(tmp_path / "missing.svaf")}
    )
    assert resp.status_code == 400
    assert resp.json()["status"] == "error"


@needs_ffmpeg
def test_v1_job_unknown_job_returns_404_and_does_not_resume(
    tmp_path, sample_video, monkeypatch
):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path, perceiver="test"
    )
    index = opened["index"]
    client = _client()

    resp = client.get("/v1/jobs/no-such-job", params={"index": index})
    assert resp.status_code == 404
    body = resp.json()
    assert body["status"] == "error" and body["error"]

    def forbidden_run_scout_job(*args, **kwargs):
        raise AssertionError("GET must not start or resume a runner job")

    monkeypatch.setattr(svaf_runner, "run_scout_job", forbidden_run_scout_job)

    job = svaf_scout.start_job(
        index, mode="runner", preset="brief", layers=["visual"]
    )
    job_id = job["job_id"]
    resp = client.get(f"/v1/jobs/{job_id}", params={"index": index})
    assert resp.status_code == 200
    status = resp.json()
    assert status["job"]["id"] == job_id
    assert status["job"]["status"] == "queued"
    assert "runner" not in status
    assert status["progress"]["queued"] == len(job["segments"])

    store = svaf_store.SVAFStore.open(Path(index))
    try:
        fresh = store.scout_get_job(job_id)
    finally:
        store.close()
    assert fresh["status"] == "queued"
    assert all(
        seg["status"] == "queued" and seg["lease_owner"] is None
        for seg in fresh["segments"]
    )


def test_v1_routes_use_existing_bearer_auth(monkeypatch):
    fake_result = {
        "status": "answered",
        "answer": "ok",
        "claims": [],
        "citations": [],
        "coverage": {},
        "gaps": {},
        "warnings": [],
    }
    monkeypatch.setattr(
        svaf_runner, "read_video", lambda source, **kwargs: fake_result
    )
    app = Starlette(routes=svaf_runner.build_v1_routes())
    client = TestClient(svaf_mcp_server._BearerAuthMiddleware(app, token="secret"))

    for method, path, kwargs in (
        ("post", "/v1/read", {"json": {"source": "v.mp4"}}),
        ("post", "/v1/scout", {"json": {"source": "v.mp4"}}),
        ("get", "/v1/jobs/nope", {}),
    ):
        resp = getattr(client, method)(path, **kwargs)
        assert resp.status_code == 401
        assert resp.headers["www-authenticate"] == "Bearer"
        assert resp.json() == {"error": "unauthorized"}

    resp = client.post(
        "/v1/read",
        json={"source": "v.mp4"},
        headers={"Authorization": "Bearer wrong"},
    )
    assert resp.status_code == 401

    resp = client.post(
        "/v1/read",
        json={"source": "v.mp4"},
        headers={"Authorization": "Bearer secret"},
    )
    assert resp.status_code == 200
    assert resp.json() == fake_result

    resp = client.post(
        "/v1/read",
        json={},
        headers={"Authorization": "Bearer secret"},
    )
    assert resp.status_code == 400
    assert resp.json()["status"] == "error"

    resp = client.get(
        "/v1/jobs/nope", headers={"Authorization": "Bearer secret"}
    )
    assert resp.status_code == 400
    assert resp.json()["status"] == "error"


def test_fastmcp_http_app_exposes_v1_routes_behind_auth():
    app = svaf_mcp_server.mcp.streamable_http_app(host="127.0.0.1")
    app.router.routes.extend(svaf_runner.build_v1_routes())
    app.add_middleware(svaf_mcp_server._BearerAuthMiddleware, token="secret")
    client = TestClient(app)

    denied = client.post("/v1/read", json={})
    assert denied.status_code == 401
    allowed = client.post(
        "/v1/read", json={}, headers={"Authorization": "Bearer secret"}
    )
    assert allowed.status_code == 400
    assert allowed.json()["status"] == "error"


def test_http_main_wires_v1_routes_behind_auth(monkeypatch):
    import sys

    import uvicorn

    captured = {}
    monkeypatch.setenv("SVAF_PREWARM", "0")
    monkeypatch.setenv("SVAF_MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("SVAF_MCP_TOKEN", "secret")
    monkeypatch.delenv("SVAF_OAUTH_ISSUER", raising=False)
    monkeypatch.delenv("SVAF_OAUTH_JWKS_URL", raising=False)
    monkeypatch.setattr(
        sys, "argv", ["svaf_mcp_server.py", "--http", "--port", "8099"]
    )
    monkeypatch.setattr(
        uvicorn, "run", lambda app, **kwargs: captured.setdefault("app", app)
    )

    svaf_mcp_server.main()

    app = captured["app"]
    assert any(
        getattr(route, "path", None) == "/v1/read"
        for route in app.router.routes
    )
    client = TestClient(app)
    assert client.post("/v1/read", json={}).status_code == 401
    allowed = client.post(
        "/v1/read", json={}, headers={"Authorization": "Bearer secret"}
    )
    assert allowed.status_code == 400
    assert allowed.json()["status"] == "error"
