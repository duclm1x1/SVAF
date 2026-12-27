import asyncio
import base64
import json
import shutil

import pytest
from mcp.client import Client

from gen_synthetic import generate
import svaf_mcp_server

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)

NEW_TOOLS = {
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
}


def _run(coro):
    return asyncio.run(coro)


def _text_doc(result) -> dict:
    assert result.is_error is False
    return json.loads(result.content[0].text)


def test_lists_five_thirty_five_tools_with_v4_protocol():
    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            return await client.list_tools()

    tools = _run(scenario()).tools
    names = {tool.name for tool in tools}
    assert len(tools) == 38
    assert NEW_TOOLS <= names


@needs_ffmpeg
def test_mcp_open_map_frames_record_verify(tmp_path, monkeypatch, sample_video):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            opened = await client.call_tool(
                "svaf_open",
                {
                    "source": str(sample_video.resolve()),
                    "output_dir": str(tmp_path),
                    "perceiver": "m1",
                },
            )
            open_doc = _text_doc(opened)
            index = open_doc["index"]
            run_id = open_doc["run_id"]

            mapped = await client.call_tool(
                "svaf_map",
                {
                    "index": index,
                    "run_id": run_id,
                    "focus": "0-3000",
                    "token_budget": 800,
                },
            )
            framed = await client.call_tool(
                "svaf_frames",
                {"index": index, "run_id": run_id, "points": "3000"},
            )
            frames_doc = _text_doc(framed)
            evidence_id = frames_doc["items"][0]["evidence_id"]

            recorded = await client.call_tool(
                "svaf_record",
                {
                    "index": index,
                    "run_id": run_id,
                    "observations": [{
                        "evidence_ids": [evidence_id],
                        "modality": "visual",
                        "kind": "description",
                        "t_start_ms": 3000,
                        "t_end_ms": 3000,
                        "text": "a slide",
                    }],
                },
            )
            verified = await client.call_tool(
                "svaf_verify", {"index": index, "run_id": run_id}
            )
            searched = await client.call_tool(
                "svaf_search", {"index": index, "query": "slide"}
            )
            return {
                "open": open_doc,
                "map": mapped,
                "frames": framed,
                "frames_doc": frames_doc,
                "record": recorded,
                "verify": verified,
                "search": searched,
            }

    out = _run(scenario())
    open_doc = out["open"]
    assert open_doc["status"] == "success"
    assert open_doc["index"].endswith(".svaf")
    assert open_doc["run_id"] >= 1
    assert (tmp_path / "svaf_test.svaf").is_file()

    mapped = out["map"]
    map_doc = _text_doc(mapped)
    for key in ("content", "dossier", "coverage", "gaps", "images", "preset"):
        assert key in map_doc
    assert map_doc["preset"] == "brief"
    assert map_doc["images"]
    for image in map_doc["images"]:
        assert set(image) == {
            "evidence_id", "kind", "t_start_ms", "t_end_ms", "samples",
        }
    image_blocks = [block for block in mapped.content[1:]]
    assert len(image_blocks) == len(map_doc["images"])
    assert all(block.type == "image" for block in image_blocks)
    assert all(block.mime_type.startswith("image/") for block in image_blocks)
    assert all(len(base64.b64decode(block.data)) > 0 for block in image_blocks)

    framed = out["frames"]
    frames_doc = out["frames_doc"]
    assert len(frames_doc["items"]) == 1
    item = frames_doc["items"][0]
    assert set(item) == {
        "evidence_id", "kind", "t_start_ms", "t_end_ms", "grain", "samples",
    }
    assert item["kind"] == "frame" and item["t_start_ms"] == 3000
    frame_blocks = framed.content[1:]
    assert len(frame_blocks) == 1
    assert frame_blocks[0].type == "image"
    assert len(base64.b64decode(frame_blocks[0].data)) > 0

    record_doc = _text_doc(out["record"])
    assert record_doc["status"] == "success"
    assert len(record_doc["observation_ids"]) == 1
    assert record_doc["evidence_count"] == 1

    verify_doc = _text_doc(out["verify"])
    assert verify_doc["status"] == "ok"
    assert verify_doc["checked"] == 1 and verify_doc["ok"] == 1
    assert verify_doc["problems"] == []

    search_doc = _text_doc(out["search"])
    assert search_doc["query"] == "slide"
    assert isinstance(search_doc["hits"], list)


@needs_ffmpeg
def test_mcp_audio_returns_audio_content(tmp_path, monkeypatch):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    out_dir = tmp_path / "out"

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            opened = await client.call_tool(
                "svaf_open",
                {
                    "source": str(gen / "synthetic.mp4"),
                    "output_dir": str(out_dir),
                    "perceiver": "m1",
                },
            )
            open_doc = _text_doc(opened)
            audio = await client.call_tool(
                "svaf_audio",
                {
                    "index": open_doc["index"],
                    "run_id": open_doc["run_id"],
                    "at": "1000",
                    "window_ms": 500,
                },
            )
            return open_doc, audio

    open_doc, audio = _run(scenario())
    assert open_doc["has_audio"] is True
    assert audio.is_error is False
    audio_doc = json.loads(audio.content[0].text)
    assert len(audio_doc["items"]) == 1
    item = audio_doc["items"][0]
    assert set(item) == {
        "evidence_id", "kind", "t_start_ms", "t_end_ms", "grain",
    }
    assert item["kind"] == "audio" and item["grain"] == "continuous"
    assert (item["t_start_ms"], item["t_end_ms"]) == (500, 1500)
    blocks = audio.content[1:]
    assert len(blocks) == 1
    assert blocks[0].type == "audio"
    assert blocks[0].mime_type == "audio/wav"
    assert base64.b64decode(blocks[0].data).startswith(b"RIFF")


@needs_ffmpeg
def test_mcp_scout_start_claim_finish_status(
    tmp_path, monkeypatch, sample_video
):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            opened = await client.call_tool(
                "svaf_open",
                {
                    "source": str(sample_video.resolve()),
                    "output_dir": str(tmp_path),
                    "perceiver": "m1",
                },
            )
            open_doc = _text_doc(opened)
            index = open_doc["index"]
            started = await client.call_tool(
                "svaf_scout_start",
                {"index": index, "mode": "external", "preset": "brief"},
            )
            start_doc = _text_doc(started)
            job_id = start_doc["job_id"]
            segment_id = start_doc["segments"][0]["segment_id"]

            claimed = await client.call_tool(
                "svaf_scout_claim",
                {
                    "index": index,
                    "job_id": job_id,
                    "worker_id": "w1",
                    "perceiver": "m1",
                },
            )
            claim_doc = _text_doc(claimed)
            status_before = _text_doc(await client.call_tool(
                "svaf_scout_status", {"index": index, "job_id": job_id}
            ))
            finished = _text_doc(await client.call_tool(
                "svaf_scout_finish",
                {
                    "index": index,
                    "job_id": job_id,
                    "segment_id": segment_id,
                    "status": "done",
                },
            ))
            empty_claim = await client.call_tool(
                "svaf_scout_claim",
                {
                    "index": index,
                    "job_id": job_id,
                    "worker_id": "w2",
                },
            )
            status_after = _text_doc(await client.call_tool(
                "svaf_scout_status", {"index": index, "job_id": job_id}
            ))
            return {
                "start": start_doc,
                "claim": claimed,
                "claim_doc": claim_doc,
                "status_before": status_before,
                "finish": finished,
                "empty_claim": empty_claim,
                "status_after": status_after,
            }

    out = _run(scenario())
    assert out["start"]["status"] == "success"
    assert out["start"]["segments"]
    claim_doc = out["claim_doc"]
    segment_map = claim_doc["segment_map"]
    assert claim_doc["run_id"] >= 1
    assert segment_map["content"]
    assert segment_map["images"]
    for image in segment_map["images"]:
        assert set(image) == {
            "evidence_id", "kind", "t_start_ms", "t_end_ms", "samples",
        }
    claim_blocks = out["claim"].content[1:]
    assert len(claim_blocks) == len(segment_map["images"])
    assert all(block.type == "image" for block in claim_blocks)
    assert out["status_before"]["progress"]["claimed"] == 1

    finish_doc = out["finish"]
    assert finish_doc["segment_id"] == out["start"]["segments"][0]["segment_id"]
    assert finish_doc["status"] == "partial"
    assert finish_doc["coerced"] is True
    assert finish_doc["job_status"] == "partial"

    empty = out["empty_claim"]
    assert empty.is_error is False
    assert empty.content[0].text == "null"
    assert len(empty.content) == 1
    assert out["status_after"]["progress"]["partial"] == 1
    assert out["status_after"]["job"]["status"] == "partial"
