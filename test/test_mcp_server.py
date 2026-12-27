import asyncio
import json
import shutil

import pytest
from mcp.client import Client

import svaf_mcp_server

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def _run(coro):
    return asyncio.run(coro)


def _text(result) -> str:
    assert result.is_error is False
    return result.content[0].text


def test_lists_flat_tool_schemas():
    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            return await client.list_tools()

    tools = _run(scenario()).tools
    names = {tool.name for tool in tools}

    assert names == {
        "svaf_ingest",
        "svaf_ingest_async",
        "svaf_job_status",
        "svaf_look",
        "svaf_build_tracks",
        "svaf_tracks",
        "svaf_read",
        "svaf_answer",
        "svaf_coverage",
        "svaf_ingest_video",
        "svaf_summarize_video",
        "svaf_search_video",
        "svaf_seek_video",
        "svaf_list_scenes",
        "svaf_to_prompt",
        "svaf_list_cached",
        "svaf_vision_manifest",
        "svaf_ingest_agent_vision",
        "svaf_apply_vision",
        "svaf_query_video",
        "svaf_zoom_video",
        "svaf_perceive_window",
        "svaf_verify_video",
        "svaf_clip_video",
        "svaf_open",
        "svaf_map",
        "svaf_frames",
        "svaf_audio",
        "svaf_search",
        "svaf_record",
        "svaf_verify",
        "svaf_scout_start",
        "svaf_scout_claim",
        "svaf_scout_finish",
        "svaf_scout_status",
        "svaf_codevideo_analyze",
        "svaf_codevideo_search",
        "svaf_pipeline",
    }

    by_name = {tool.name: tool for tool in tools}
    assert set(by_name["svaf_ingest_video"].input_schema["properties"]) == {
        "input",
        "output_dir",
        "skip_vision",
        "force_reingest",
    }
    assert set(by_name["svaf_search_video"].input_schema["properties"]) == {
        "svaf_path",
        "query",
        "search_type",
        "max_results",
    }
    assert "params" not in by_name["svaf_ingest_video"].input_schema["properties"]
    assert by_name["svaf_ingest_video"].input_schema["required"] == ["input"]
    assert set(by_name["svaf_vision_manifest"].input_schema["properties"]) == {
        "input", "output_dir", "frames_per_shot",
        "inline_images", "max_inline_images",
    }
    assert set(by_name["svaf_ingest_agent_vision"].input_schema["properties"]) == {
        "input", "replay_path", "replay", "profile", "output_dir", "asr_mode",
    }
    assert set(by_name["svaf_query_video"].input_schema["properties"]) == {
        "svaf_path", "question", "at", "window_ms", "top_k",
    }
    assert set(by_name["svaf_zoom_video"].input_schema["properties"]) == {
        "svaf_path", "at", "window_ms", "layers", "max_items",
    }
    assert set(by_name["svaf_verify_video"].input_schema["properties"]) == {
        "svaf_path", "at", "window_ms",
    }
    assert set(by_name["svaf_clip_video"].input_schema["properties"]) == {
        "svaf_path", "start", "end", "output",
    }
    assert set(by_name["svaf_perceive_window"].input_schema["properties"]) == {
        "svaf_path", "at", "window_ms", "layers", "frames",
    }
    assert set(by_name["svaf_ingest"].input_schema["properties"]) == {
        "input", "output_dir", "profile", "sound", "asr_mode",
        "vision_replay", "depth",
    }
    assert set(by_name["svaf_open"].input_schema["properties"]) == {
        "source", "output_dir", "perceiver", "skill_version",
    }
    assert set(by_name["svaf_map"].input_schema["properties"]) == {
        "index", "run_id", "question", "at", "focus", "token_budget", "preset",
    }
    assert set(by_name["svaf_frames"].input_schema["properties"]) == {
        "index", "run_id", "points", "spans", "mode", "count", "long_edge",
    }
    assert set(by_name["svaf_audio"].input_schema["properties"]) == {
        "index", "run_id", "spans", "at", "window_ms", "max_seconds",
    }
    assert set(by_name["svaf_search"].input_schema["properties"]) == {
        "index", "query", "at", "top_k",
    }
    assert set(by_name["svaf_record"].input_schema["properties"]) == {
        "index", "run_id", "observations",
    }
    assert set(by_name["svaf_verify"].input_schema["properties"]) == {
        "index", "run_id",
    }
    assert set(by_name["svaf_scout_start"].input_schema["properties"]) == {
        "index", "mode", "preset", "layers", "segments", "budget",
    }
    assert set(by_name["svaf_scout_claim"].input_schema["properties"]) == {
        "index", "job_id", "worker_id", "perceiver", "lease_ms",
    }
    assert set(by_name["svaf_scout_finish"].input_schema["properties"]) == {
        "index", "job_id", "segment_id", "status", "summary",
    }
    assert set(by_name["svaf_scout_status"].input_schema["properties"]) == {
        "index", "job_id",
    }
    for tool in tools:
        assert "params (" not in (tool.description or "")


def test_mcp_perceive_window_cached_short_circuit(tmp_path):
    from svaf_store import SVAFStore

    store = SVAFStore.create(
        tmp_path / "p.svaf", source_path="p.mp4", duration_ms=9000
    )
    try:
        run = store.create_run(
            profile="deep",
            config={"depth": "deep", "sound": True, "perceived_windows": []},
        )
        store.add_interval(0, 9000, run_id=run, kind="shot")
        for layer in ("text", "audio"):
            store.add_coverage_segment(
                run_id=run, layer=layer, t_start_ms=0, t_end_ms=9000,
                status="complete",
            )
        store.finish_run(run, "ready")
    finally:
        store.close()

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            result = await client.call_tool(
                "svaf_perceive_window",
                {
                    "svaf_path": str(tmp_path / "p.svaf"),
                    "at": "00:03",
                    "window_ms": 2000,
                },
            )
            return json.loads(_text(result))

    doc = _run(scenario())
    assert doc["status"] == "success"
    assert doc["ran"] == {"text": False, "sound": False}
    assert doc["cached"] is True


@needs_ffmpeg
def test_mcp_ingest_and_query_round_trip(tmp_path, monkeypatch, sample_video):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            ingest = await client.call_tool(
                "svaf_ingest_video",
                {
                    "input": str(sample_video.resolve()),
                    "output_dir": str(tmp_path),
                    "skip_vision": True,
                },
            )
            ingest_doc = json.loads(_text(ingest))
            svaf_path = ingest_doc["svaf_path"]

            summary = _text(await client.call_tool(
                "svaf_summarize_video", {"svaf_path": svaf_path}
            ))
            seek = _text(await client.call_tool(
                "svaf_seek_video", {"svaf_path": svaf_path, "timestamp_ms": 4500}
            ))
            scenes = _text(await client.call_tool(
                "svaf_list_scenes", {"svaf_path": svaf_path}
            ))
            prompt = _text(await client.call_tool(
                "svaf_to_prompt", {"svaf_path": svaf_path}
            ))
            cached = _text(await client.call_tool("svaf_list_cached", {}))
            return ingest_doc, summary, seek, scenes, prompt, cached

    ingest_doc, summary, seek, scenes, prompt, cached = _run(scenario())

    assert ingest_doc["status"] == "success"
    assert ingest_doc["scenes"] == 5
    assert "Duration: 00:00:09" in summary
    assert "Active event: #2" in seek
    assert "Total scenes: 5" in scenes
    assert prompt.startswith("<video_content>")
    cached_doc = json.loads(cached)
    assert cached_doc["count"] == 1
    assert cached_doc["files"][0]["source_input"] == str(sample_video.resolve())

@needs_ffmpeg
def test_ingest_keeps_stdout_clean_for_stdio_transport(
    tmp_path, monkeypatch, capsys, sample_video
):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            result = await client.call_tool(
                "svaf_ingest_video",
                {
                    "input": str(sample_video.resolve()),
                    "output_dir": str(tmp_path),
                    "skip_vision": True,
                },
            )
            return _text(result)

    payload = _run(scenario())
    captured = capsys.readouterr()

    assert json.loads(payload)["status"] == "success"
    assert captured.out == ""


@needs_ffmpeg
def test_mcp_agent_vision_manifest_and_ingest(
    tmp_path, monkeypatch, sample_video
):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            manifest_result = await client.call_tool(
                "svaf_vision_manifest",
                {
                    "input": str(sample_video.resolve()),
                    "output_dir": str(tmp_path),
                    "frames_per_shot": 1,
                },
            )
            manifest = json.loads(_text(manifest_result))
            doc = json.loads(
                open(manifest["manifest_path"], encoding="utf-8").read()
            )
            replay = tmp_path / "replay.json"
            replay.write_text(json.dumps({
                "model": "agent-test",
                "frames": [{
                    "t_ms": doc["frames"][0]["t_ms"],
                    "description": "agent frame",
                    "tags": ["test"],
                    "onscreen_text": [],
                    "motion_intensity": 0.0,
                }],
            }), encoding="utf-8")
            ingest_result = await client.call_tool(
                "svaf_ingest_agent_vision",
                {
                    "input": str(sample_video.resolve()),
                    "replay_path": str(replay),
                    "profile": "fast",
                    "output_dir": str(tmp_path),
                },
            )
            return manifest, json.loads(_text(ingest_result))

    manifest, result = _run(scenario())

    assert manifest["frames"] == manifest["shots"]
    assert result["vision_provider"] == "agent-replay"
    assert result["vision_frames"] == 1
    assert (tmp_path / "svaf_test.svaf").exists()


def test_mcp_instructions_describe_read_loop_and_ingest_depth():
    text = svaf_mcp_server.mcp.instructions or ""
    assert "svaf_read" in text and "svaf_look" in text
    assert "svaf_perceive_window" in text
    assert "depth" in text
    for name in (
        "svaf_open", "svaf_map", "svaf_frames", "svaf_audio",
        "svaf_record", "svaf_verify", "svaf_scout_start",
        "svaf_scout_claim", "svaf_scout_finish",
    ):
        assert name in text

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            return {t.name: t for t in (await client.list_tools()).tools}

    tools = _run(scenario())
    assert "depth" in tools["svaf_ingest"].input_schema["properties"]
    assert "depth" in tools["svaf_ingest_async"].input_schema["properties"]
    assert "svaf_perceive_window" in tools

