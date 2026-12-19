"""Offline tests for the SVAF runner core (read/scout/answer loops)."""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

import pytest

from gen_synthetic import generate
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


@pytest.fixture(autouse=True)
def _clean_model_env(monkeypatch):
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _cfg(**overrides):
    cfg = {
        "base_url": "http://unused.invalid/v1",
        "api_key": "test-key",
        "model": "base-m",
        "scout_model": "scout-m",
        "answer_model": "answer-m",
        "supports_audio": False,
        "price_in": None,
        "price_out": None,
    }
    cfg.update(overrides)
    return cfg


class ScriptedClient:
    """Offline fake ModelClient: scripted replies, records calls, no HTTP."""

    def __init__(self, responder, *, cost=None):
        self.responder = responder
        self.cost = cost
        self.calls = []

    def chat(self, messages, *, model=None, max_tokens=None):
        self.calls.append({
            "messages": messages,
            "model": model,
            "max_tokens": max_tokens,
        })
        reply = self.responder(messages, model, len(self.calls))
        if isinstance(reply, dict):
            content = reply.get("content", "")
            usage = reply.get("usage") or {
                "prompt_tokens": 20,
                "completion_tokens": 10,
                "total_tokens": 30,
            }
        else:
            content = reply
            usage = {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}
        return {
            "content": content,
            "model": model or "scripted",
            "usage": dict(usage),
        }

    def estimate_cost(self, usage):
        return self.cost


def _text(message):
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text") or "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return ""


def _has_images(message):
    content = message.get("content")
    return isinstance(content, list) and any(
        isinstance(part, dict) and part.get("type") == "image_url"
        for part in content
    )


def _visual_cover_responder(*, final_status="done", final_summary=None):
    """Scout script: 3 frames -> descriptions + visual cover -> finish."""
    state = {"step": 0}

    def respond(messages, model, call_no):
        if model == "answer-m":
            last = _text(messages[-1])
            obs_ids = [int(value) for value in re.findall(r"obs#(\d+)", last)]
            assert obs_ids, "answer input must list recorded observations"
            return json.dumps({
                "answer": "The video shows three distinct shots.",
                "claims": [{
                    "text": "Three shots are shown in sequence.",
                    "t_start_ms": 0,
                    "t_end_ms": 9000,
                    "observation_ids": obs_ids,
                    "evidence_ids": [],
                }],
                "not_covered": [],
            })
        assert model == "scout-m"
        state["step"] += 1
        step = state["step"]
        last = _text(messages[-1])
        if step == 1:
            assert messages[0]["content"].startswith("svaf-scout-v1:")
            assert "planned layers" in last
            return json.dumps({
                "action": "frames",
                "spans": [[0, 9000]],
                "mode": "frames",
                "count": 3,
            })
        if step == 2:
            payload = json.loads(last)
            items = payload["items"]
            assert len(items) == 3
            ids = [item["evidence_id"] for item in items]
            observations = []
            for item in items:
                t_ms = item["t_start_ms"]
                observations.append({
                    "evidence_ids": [item["evidence_id"]],
                    "modality": "visual",
                    "kind": "description",
                    "t_start_ms": t_ms,
                    "t_end_ms": t_ms,
                    "text": f"shot frame at {t_ms} ms",
                })
            observations.append({
                "evidence_ids": ids,
                "modality": "visual",
                "kind": "cover",
                "layer": "visual",
                "t_start_ms": 0,
                "t_end_ms": 9000,
                "text": "all three shots inspected",
            })
            return json.dumps({"action": "record", "observations": observations})
        if step == 3:
            payload = json.loads(last)
            assert payload["status"] == "success"
            state["observation_ids"] = payload["observation_ids"]
            action = {"action": "finish", "status": final_status}
            if final_summary is not None:
                action["summary"] = final_summary
            return json.dumps(action)
        raise AssertionError(f"unexpected scout step {step}: {last[:200]}")

    return respond, state


def test_runner_constants_and_budget_merge():
    assert svaf_runner.SCOUT_PROMPT.startswith("svaf-scout-v1:")
    assert svaf_runner.ANSWER_PROMPT.startswith("svaf-answer-v1:")
    assert issubclass(svaf_runner.RunnerConfigError, svaf_runner.RunnerError)
    assert issubclass(svaf_runner.RunnerError, RuntimeError)
    assert svaf_runner.DEFAULT_READ_BUDGET == {
        "job": svaf_scout.DEFAULT_JOB_BUDGET,
        "segment": svaf_scout.DEFAULT_SEGMENT_BUDGET,
    }
    merged = svaf_runner._merge_budget({
        "job": {"rounds": 5},
        "segment": {"tokens": 120},
    })
    assert merged["job"]["rounds"] == 5
    assert merged["job"]["media_items"] == svaf_scout.DEFAULT_JOB_BUDGET["media_items"]
    assert merged["segment"]["tokens"] == 120
    assert merged["segment"]["rounds"] == svaf_scout.DEFAULT_SEGMENT_BUDGET["rounds"]
    # defaults are not mutated by overrides
    assert svaf_scout.DEFAULT_JOB_BUDGET["rounds"] != 5


@needs_ffmpeg
def test_read_video_end_to_end_with_scripted_model(tmp_path, sample_video):
    respond, state = _visual_cover_responder()
    client = ScriptedClient(respond)
    out_dir = tmp_path / "out"
    result = svaf_runner.read_video(
        str(sample_video),
        question="What happens in the video?",
        output_dir=out_dir,
        model_config=_cfg(),
        client=client,
    )

    assert result["status"] == "answered", result
    assert result["answer"]
    assert result["claims"], result
    claim = result["claims"][0]
    assert claim["observation_id"] > 0
    assert claim["text"]
    assert claim["t_start_ms"] == 0 and claim["t_end_ms"] == 9000
    assert claim["evidence_ids"]
    assert result["citations"]
    assert result["citations"][0]["kind"] == "frame"
    assert result["citations"][0]["evidence_id"]
    assert result["coverage"]["visual"]["ratio"] == pytest.approx(1.0)
    assert result["coverage"]["visual"]["gaps"] == []
    assert result["gaps"]["visual"] == []
    assert Path(result["index"]).is_file()
    assert result["job_id"].startswith("sj_")
    assert result["answer_run_id"] > 0
    assert result["models"] == {"scout": "scout-m", "answer": "answer-m"}
    assert result["usage"]["scout"]["rounds"] == 3
    assert result["usage"]["answer"]["tokens"] > 0
    assert result["warnings"] == []

    # model roles: 3 scout rounds then the single answer call
    assert [call["model"] for call in client.calls] == [
        "scout-m", "scout-m", "scout-m", "answer-m",
    ]
    first_user = client.calls[0]["messages"][1]
    assert "focus" in _text(first_user) or "known:" in _text(first_user)
    assert _has_images(first_user)
    answer_user = client.calls[3]["messages"][1]
    assert client.calls[3]["messages"][0]["content"].startswith("svaf-answer-v1:")
    assert "What happens in the video?" in _text(answer_user)
    assert _has_images(answer_user)

    # persisted claim observation is evidence-linked
    store = svaf_store.SVAFStore.open(Path(result["index"]))
    try:
        obs = store.observation(claim["observation_id"])
        assert obs is not None
        assert obs["kind"] == "answer_claim"
        assert obs["modality"] == "claim"
        assert obs["run_id"] == result["answer_run_id"]
        linked = {ev["id"] for ev in store.evidence_for(claim["observation_id"])}
        assert linked == set(claim["evidence_ids"])
    finally:
        store.close()
    assert len(state.get("observation_ids", [])) == 4


@needs_ffmpeg
def test_runner_refuses_without_config(tmp_path, sample_video):
    with pytest.raises(svaf_runner.RunnerConfigError):
        svaf_runner.read_video(
            str(sample_video), output_dir=tmp_path / "out"
        )
    assert not (tmp_path / "out").exists()

    client = ScriptedClient(lambda *_: "{}")
    with pytest.raises(svaf_runner.RunnerConfigError):
        svaf_runner.read_video(
            str(sample_video),
            output_dir=tmp_path / "out",
            client=client,
        )
    assert client.calls == []


@needs_ffmpeg
def test_scout_budget_exhaustion_leaves_partial(tmp_path, sample_video):
    action = json.dumps({
        "action": "frames",
        "spans": [[0, 9000]],
        "mode": "frames",
        "count": 3,
    })
    client = ScriptedClient(lambda messages, model, n: action)
    budget = {"job": {"rounds": 1}, "segment": {"rounds": 1}}
    result = svaf_runner.read_video(
        str(sample_video),
        output_dir=tmp_path / "out",
        budget=budget,
        model_config=_cfg(),
        client=client,
    )

    assert result["status"] == "partial"
    assert result["usage"]["scout"]["rounds"] == 1
    assert result["coverage"]["visual"]["ratio"] < 1.0
    assert any(result["gaps"].values())
    assert result["gaps"]["visual"]
    status = svaf_scout.job_status(result["index"], result["job_id"])
    assert status["job"]["status"] == "partial"
    segment = status["segments"][0]
    assert segment["status"] == "partial"
    assert segment["stats"]["reason"] == "budget_exhausted"
    # one scout round then one answer call returning the same non-answer JSON
    assert [call["model"] for call in client.calls] == ["scout-m", "answer-m"]


@needs_ffmpeg
def test_scout_audio_layer_without_audio_support_is_not_done(tmp_path):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    respond, _ = _visual_cover_responder(final_status="done")
    client = ScriptedClient(respond)
    result = svaf_runner.read_video(
        str(gen / "synthetic.mp4"),
        output_dir=tmp_path / "out",
        model_config=_cfg(supports_audio=False),
        client=client,
    )

    status = svaf_scout.job_status(result["index"], result["job_id"])
    assert status["job"]["layers"] == ["visual", "audio"]
    assert status["job"]["status"] == "partial"
    segment = status["segments"][0]
    assert segment["status"] == "partial"
    assert "audio" in segment["stats"]["reason"]
    assert result["coverage"]["audio"]["ratio"] < 1.0
    assert result["gaps"]["audio"]
    assert any("audio" in warning for warning in result["warnings"])


@needs_ffmpeg
def test_scout_audio_action_without_audio_support_is_rejected(tmp_path):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    state = {"step": 0}

    def respond(messages, model, call_no):
        if model == "answer-m":
            return json.dumps({
                "answer": "No audio analysis is available.",
                "claims": [],
                "not_covered": ["audio"],
            })
        state["step"] += 1
        last = _text(messages[-1])
        if state["step"] == 1:
            return json.dumps({"action": "audio", "spans": [[0, 9000]]})
        if state["step"] == 2:
            payload = json.loads(last)
            assert payload["error"] == "audio_not_supported"
            return json.dumps({
                "action": "finish",
                "status": "partial",
                "summary": {"reason": "no_audio_input"},
            })
        raise AssertionError(f"unexpected scout step {state['step']}")

    client = ScriptedClient(respond)
    result = svaf_runner.read_video(
        str(gen / "synthetic.mp4"),
        output_dir=tmp_path / "out",
        model_config=_cfg(supports_audio=False),
        client=client,
    )

    assert state["step"] == 2
    assert result["coverage"]["audio"]["partial_ms"] == 0
    assert result["coverage"]["audio"]["ratio"] == 0.0
    assert result["gaps"]["audio"]
    assert result["usage"]["scout"].get("audio_ms", 0) == 0
    assert [call["model"] for call in client.calls] == ["scout-m", "scout-m", "answer-m"]


@needs_ffmpeg
def test_runner_job_mode_external_rejected(tmp_path, sample_video):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path / "out"
    )
    external = svaf_scout.start_job(opened["index"], mode="external")
    client = ScriptedClient(lambda *_: "{}")
    with pytest.raises(svaf_runner.RunnerError):
        svaf_runner.run_scout_job(
            opened["index"],
            external["job_id"],
            model_config=_cfg(),
            client=client,
        )
    assert client.calls == []
    assert svaf_scout.job_status(
        opened["index"], external["job_id"]
    )["job"]["status"] == "queued"


@needs_ffmpeg
def test_scout_segment_loop_respects_max_rounds(tmp_path, sample_video):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path / "out"
    )
    job = svaf_scout.start_job(opened["index"], mode="runner")
    store = svaf_store.SVAFStore.open(Path(opened["index"]))
    try:
        claim = store.scout_claim_segment(
            job["job_id"], worker_id="test-worker", mode="runner"
        )
    finally:
        store.close()
    assert claim is not None
    action = json.dumps({
        "action": "frames",
        "spans": [[0, 9000]],
        "mode": "frames",
        "count": 1,
    })
    client = ScriptedClient(lambda *_: action)
    result = svaf_runner.scout_segment_loop(
        opened["index"],
        job_id=job["job_id"],
        segment_id=claim["segment"]["segment_id"],
        run_id=claim["run_id"],
        model_config=_cfg(),
        client=client,
        budget=job["budget"],
        max_rounds=1,
    )
    assert result["status"] == "partial"
    assert result["rounds"] == 1
    assert result["reason"] == "max_rounds"
    assert result["coerced"] is False
    assert result["usage"]["rounds"] == 1
    assert len(client.calls) == 1


@needs_ffmpeg
def test_read_video_drops_invalid_claims(tmp_path, sample_video):
    base, _ = _visual_cover_responder()

    def respond(messages, model, call_no):
        if model == "answer-m":
            last = _text(messages[-1])
            obs_ids = [int(value) for value in re.findall(r"obs#(\d+)", last)]
            return json.dumps({
                "answer": "One supported claim.",
                "claims": [
                    {
                        "text": "valid claim",
                        "t_start_ms": 0, "t_end_ms": 9000,
                        "observation_ids": obs_ids[:1],
                    },
                    {
                        "text": "", "t_start_ms": 0, "t_end_ms": 100,
                        "observation_ids": obs_ids[:1],
                    },
                    {
                        "text": "bad range", "t_start_ms": 0, "t_end_ms": 999999,
                        "observation_ids": obs_ids[:1],
                    },
                    {
                        "text": "bad obs", "t_start_ms": 0, "t_end_ms": 100,
                        "observation_ids": [999999],
                    },
                    {
                        "text": "no evidence", "t_start_ms": 0, "t_end_ms": 100,
                        "observation_ids": [],
                        "evidence_ids": ["se_missing"],
                    },
                ],
                "not_covered": [],
            })
        return base(messages, model, call_no)

    result = svaf_runner.read_video(
        str(sample_video),
        output_dir=tmp_path / "out",
        model_config=_cfg(),
        client=ScriptedClient(respond),
    )
    assert result["status"] == "answered"
    assert [claim["text"] for claim in result["claims"]] == ["valid claim"]
    assert result["claims"][0]["evidence_ids"]
    dropped = [w for w in result["warnings"] if "dropped" in w]
    assert len(dropped) == 4


@needs_ffmpeg
def test_answer_retries_once_on_invalid_json(tmp_path, sample_video):
    base, _ = _visual_cover_responder()
    state = {"answer_calls": 0}

    def respond(messages, model, call_no):
        if model == "answer-m":
            state["answer_calls"] += 1
            if state["answer_calls"] == 1:
                return "not json at all"
            last = _text(messages[-1])
            # correction retry message is last; map text lives earlier
            joined = "\n".join(_text(m) for m in messages if m["role"] == "user")
            obs_ids = [int(v) for v in re.findall(r"obs#(\d+)", joined)]
            return json.dumps({
                "answer": "Recovered after retry.",
                "claims": [{
                    "text": "Recovered claim",
                    "t_start_ms": 0, "t_end_ms": 9000,
                    "observation_ids": obs_ids[:1],
                }],
                "not_covered": [],
            })
        return base(messages, model, call_no)

    result = svaf_runner.read_video(
        str(sample_video),
        output_dir=tmp_path / "out",
        model_config=_cfg(),
        client=ScriptedClient(respond),
    )
    assert state["answer_calls"] == 2
    assert result["status"] == "answered"
    assert result["answer"] == "Recovered after retry."
    assert result["claims"]
    assert any("invalid model output" in w.lower() for w in result["warnings"])


@needs_ffmpeg
def test_owner_lease_heartbeat_keeps_ownership_during_slow_model(
    tmp_path, sample_video
):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path / "out"
    )
    job = svaf_scout.start_job(opened["index"], mode="runner")
    state = {"calls": 0}

    def respond(messages, model, call_no):
        state["calls"] += 1
        assert model == "scout-m"
        time.sleep(0.8)
        return json.dumps({
            "action": "finish",
            "status": "partial",
            "summary": {"reason": "slow_finish"},
        })

    client = ScriptedClient(respond)
    started = time.monotonic()
    result = svaf_runner.run_scout_job(
        opened["index"],
        job["job_id"],
        model_config=_cfg(),
        client=client,
        owner_ttl_ms=300,
    )
    elapsed = time.monotonic() - started

    assert elapsed >= 0.75
    assert state["calls"] == 1
    assert result["status"] == "partial"
    assert result["progress"]["partial"] == 1
    assert not any(
        "lease lost" in warning.lower() or "renewal failed" in warning.lower()
        for warning in result["warnings"]
    ), result["warnings"]

    store = svaf_store.SVAFStore.open(Path(opened["index"]))
    try:
        fresh = store.scout_get_job(job["job_id"])
        assert fresh["finished_at"] is not None
        assert fresh["status"] == "partial"
        assert fresh["owner_id"] is None
        assert fresh["segments"][0]["status"] == "partial"
    finally:
        store.close()


@needs_ffmpeg
def test_owner_lease_lost_skips_finalization(tmp_path, sample_video, monkeypatch):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path / "out"
    )
    job = svaf_scout.start_job(opened["index"], mode="runner")
    fail_renew = {"on": False}
    update_calls = []

    original_claim = svaf_store.SVAFStore.scout_claim_segment
    original_renew = svaf_store.SVAFStore.scout_renew_owner
    original_update = svaf_store.SVAFStore.scout_update_job

    def claim_wrapper(self, job_id, **kwargs):
        claim = original_claim(self, job_id, **kwargs)
        if claim is not None:
            fail_renew["on"] = True
        return claim

    def renew_wrapper(self, job_id, owner_id, ttl_ms=60_000):
        if fail_renew["on"]:
            return False
        return original_renew(self, job_id, owner_id, ttl_ms=ttl_ms)

    def update_wrapper(self, job_id, **kwargs):
        update_calls.append({"job_id": job_id, **kwargs})
        return original_update(self, job_id, **kwargs)

    monkeypatch.setattr(
        svaf_store.SVAFStore, "scout_claim_segment", claim_wrapper
    )
    monkeypatch.setattr(
        svaf_store.SVAFStore, "scout_renew_owner", renew_wrapper
    )
    monkeypatch.setattr(
        svaf_store.SVAFStore, "scout_update_job", update_wrapper
    )

    client = ScriptedClient(
        lambda *_: json.dumps({"action": "finish", "status": "partial"})
    )
    result = svaf_runner.run_scout_job(
        opened["index"],
        job["job_id"],
        model_config=_cfg(),
        client=client,
        owner_ttl_ms=60_000,
    )

    assert any("lease" in warning.lower() for warning in result["warnings"])
    assert not any(call.get("finished") for call in update_calls), update_calls
    assert result["status"] != "done"
    store = svaf_store.SVAFStore.open(Path(opened["index"]))
    try:
        fresh = store.scout_get_job(job["job_id"])
        assert fresh["finished_at"] is None
        assert fresh["status"] in ("queued", "running")
        assert fresh["status"] != "partial"
        assert fresh["segments"][0]["status"] != "partial"
    finally:
        store.close()


@needs_ffmpeg
def test_run_scout_job_requires_config_before_work(tmp_path, sample_video):
    opened = svaf_protocol.open_source(
        str(sample_video), output_dir=tmp_path / "out"
    )
    job = svaf_scout.start_job(opened["index"], mode="runner")

    # no explicit config, no env config
    with pytest.raises(svaf_runner.RunnerConfigError):
        svaf_runner.run_scout_job(opened["index"], job["job_id"])

    # explicit config missing endpoint credentials/models fails before work
    for bad_cfg in (
        _cfg(base_url=""),
        _cfg(api_key="   "),
        _cfg(model="", scout_model="", answer_model=""),
        _cfg(base_url="", api_key=""),
    ):
        with pytest.raises(svaf_runner.RunnerConfigError):
            svaf_runner.run_scout_job(
                opened["index"], job["job_id"], model_config=bad_cfg
            )

    store = svaf_store.SVAFStore.open(Path(opened["index"]))
    try:
        fresh = store.scout_get_job(job["job_id"])
        assert fresh["status"] == "queued"
        assert fresh["finished_at"] is None
        assert fresh["owner_id"] is None
        assert fresh["segments"][0]["status"] == "queued"
        assert fresh["stats"].get("usage", {}) == {}
    finally:
        store.close()


@needs_ffmpeg
def test_malformed_tool_actions_continue_to_finish(tmp_path, sample_video):
    state = {"step": 0, "errors": []}

    def respond(messages, model, call_no):
        if model == "answer-m":
            return json.dumps({
                "answer": "Finished despite malformed actions.",
                "claims": [],
                "not_covered": [],
            })
        state["step"] += 1
        last = _text(messages[-1])
        if state["step"] == 1:
            return json.dumps({"action": "dance"})
        if state["step"] == 2:
            payload = json.loads(last)
            state["errors"].append(payload.get("error"))
            return json.dumps({
                "action": "frames",
                "spans": [[0, 9000]],
                "mode": "frames",
                "count": 100000,
            })
        if state["step"] == 3:
            payload = json.loads(last)
            state["errors"].append(payload.get("error"))
            return json.dumps({
                "action": "frames",
                "points": list(range(0, 9000, 100)),
                "mode": "frames",
            })
        if state["step"] == 4:
            payload = json.loads(last)
            state["errors"].append(payload.get("error"))
            return json.dumps({
                "action": "finish",
                "status": "partial",
                "summary": {"reason": "malformed handled"},
            })
        raise AssertionError(f"unexpected scout step {state['step']}")

    client = ScriptedClient(respond)
    result = svaf_runner.read_video(
        str(sample_video),
        output_dir=tmp_path / "out",
        model_config=_cfg(),
        client=client,
    )

    assert state["step"] == 4
    assert state["errors"] == ["invalid_action", "invalid", "invalid"]
    assert [call["model"] for call in client.calls] == [
        "scout-m", "scout-m", "scout-m", "scout-m", "answer-m",
    ]
    assert result["status"] == "answered"
    assert result["usage"]["scout"]["rounds"] == 4
    status = svaf_scout.job_status(result["index"], result["job_id"])
    assert status["job"]["status"] == "partial"
    assert status["segments"][0]["status"] == "partial"
    assert status["segments"][0]["stats"]["reason"] == "malformed handled"


@needs_ffmpeg
def test_runner_malformed_model_output(tmp_path, sample_video):
    def respond(messages, model, call_no):
        return "not json"

    client = ScriptedClient(respond)
    result = svaf_runner.read_video(
        str(sample_video),
        output_dir=tmp_path / "out",
        model_config=_cfg(),
        client=client,
    )

    assert result["status"] == "partial"
    assert result["answer"] == ""
    assert result["claims"] == []
    assert result["citations"] == []
    assert any(
        "invalid model output" in warning.lower()
        for warning in result["warnings"]
    )
    assert result["usage"]["scout"]["rounds"] == 2
    status = svaf_scout.job_status(result["index"], result["job_id"])
    assert status["job"]["status"] == "partial"
    assert status["segments"][0]["status"] == "partial"
    assert status["segments"][0]["stats"]["reason"] == "invalid_model_output"
    # 2 invalid scout rounds + 1 answer call + 1 correction retry
    assert [call["model"] for call in client.calls] == [
        "scout-m", "scout-m", "answer-m", "answer-m",
    ]
