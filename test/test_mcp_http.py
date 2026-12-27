import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from mcp.client import Client

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "python" / "svaf_mcp_server.py"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_for_port(port: int, process: subprocess.Popen, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _, stderr = process.communicate(timeout=5)
            pytest.fail(f"MCP HTTP server exited early:\n{stderr}")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    pytest.fail(f"MCP HTTP server did not listen on port {port} within {timeout}s")


def test_streamable_http_serves_the_same_nine_tools():
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "SVAF_MCP_HOST": "127.0.0.1",
        "SVAF_MCP_TRANSPORT": "stdio",
        "SVAF_PREWARM": "0",
    }
    process = subprocess.Popen(
        [sys.executable, str(SERVER), "--http", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        _wait_for_port(port, process)

        async def scenario():
            async with Client(f"http://127.0.0.1:{port}/mcp") as client:
                return await client.list_tools()

        tools = asyncio.run(scenario()).tools
        assert len(tools) == 38
        assert {tool.name for tool in tools} == {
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
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

