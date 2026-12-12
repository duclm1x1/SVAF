import asyncio

from svaf_graph import build_graph
from svaf_mcp_server import _open_store, mcp
from test_graph import _store


def test_canonical_tool_surface():
    tools = asyncio.run(mcp.list_tools())
    names = {tool.name for tool in tools}

    assert {
        "svaf_ingest", "svaf_read", "svaf_answer", "svaf_coverage",
        "svaf_vision_manifest", "svaf_apply_vision",
    } <= names
    assert len(names) >= 18


def test_open_store_accepts_v1_projection(tmp_path):
    store = _store(tmp_path)
    projection = store.export_v1_json(tmp_path / "truth.svaf.json")
    store.close()

    with _open_store(str(projection)) as reopened:
        assert reopened.media["duration_ms"] == 3_600_000
        assert reopened.counts()["intervals"] == 1


def test_read_tool_returns_cited_context(tmp_path):
    store = _store(tmp_path)
    build_graph(store)
    path = store.db_path
    store.close()

    result = asyncio.run(mcp.call_tool(
        "svaf_read",
        {"index": str(path), "question": "What ships on Friday?", "token_budget": 800},
    ))

    text = result.content[0].text
    assert text.startswith("<video_content>")
    assert "prototype" in text.lower()
    assert "[12:35" in text
