import asyncio
import json

import pytest
from mcp.client import Client

import svaf_mcp_server
from svaf_v1_compat import import_v1


def _write_v1(tmp_path, doc):
    path = tmp_path / "in.svaf.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def test_resources_list_and_read(tmp_path, monkeypatch, svaf_doc):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)
    store = import_v1(_write_v1(tmp_path, svaf_doc), tmp_path / "episode.svaf")
    store.close()

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            templates = await client.list_resource_templates()
            manifest = await client.read_resource("svaf://episode/manifest")
            coverage = await client.read_resource("svaf://episode/coverage")
            timeline = await client.read_resource("svaf://episode/timeline/0-9000")
            return templates, manifest, coverage, timeline

    templates, manifest, coverage, timeline = asyncio.run(scenario())
    uris = {item.uri_template for item in templates.resource_templates}
    assert "svaf://{index_id}/manifest" in uris
    assert "svaf://{index_id}/coverage" in uris
    assert "svaf://{index_id}/timeline/{from_ms}-{to_ms}" in uris
    assert json.loads(manifest.contents[0].text)["schema_version"] == 2
    assert "text" in json.loads(coverage.contents[0].text)
    assert json.loads(timeline.contents[0].text)["counts"]["intervals"] == 3


@pytest.mark.parametrize(
    "index_id",
    ["../escape", "a/b", "a\\b", "CON", "com1", "a:b", "trailing.", "trailing "],
)
def test_index_id_traversal_and_reserved_names_are_rejected(index_id, tmp_path, monkeypatch):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)
    with pytest.raises((ValueError, FileNotFoundError)):
        svaf_mcp_server._resolve_index(index_id)

def test_resources_subscription_capability_is_off(tmp_path, monkeypatch):
    monkeypatch.setattr(svaf_mcp_server, "SVAF_DIR", tmp_path)

    async def scenario():
        async with Client(svaf_mcp_server.mcp) as client:
            return client.server_capabilities

    caps = asyncio.run(scenario())
    assert caps.resources is not None
    assert caps.resources.subscribe is False
