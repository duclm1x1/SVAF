import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters
from mcp.client import Client

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "python" / "svaf_mcp_server.py"

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_stdio_server_lists_and_ingests(tmp_path, sample_video):
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER)],
        env={**os.environ, "SVAF_OUTPUT_DIR": str(tmp_path), "SVAF_MCP_TRANSPORT": "stdio", "SVAF_PREWARM": "0"},
        cwd=ROOT,
    )

    async def scenario():
        async with Client(params) as client:
            tools = await client.list_tools()
            ingest = await client.call_tool(
                "svaf_ingest_video",
                {
                    "input": str(sample_video.resolve()),
                    "skip_vision": True,
                    "output_dir": str(tmp_path),
                },
            )
            doc = json.loads(ingest.content[0].text)
            summary = await client.call_tool(
                "svaf_summarize_video", {"svaf_path": doc["svaf_path"]}
            )
            return tools, doc, summary.content[0].text

    tools, doc, summary = asyncio.run(scenario())

    assert len(tools.tools) == 24
    assert doc["status"] == "success"
    assert doc["scenes"] == 5
    assert "Duration: 00:00:09" in summary

