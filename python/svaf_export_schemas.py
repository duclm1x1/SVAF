"""Export canonical SVAF tools as OpenAI and Gemini function schemas."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

CANONICAL = [
    "svaf_ingest",
    "svaf_ingest_async",
    "svaf_job_status",
    "svaf_read",
    "svaf_look",
    "svaf_query_video",
    "svaf_answer",
    "svaf_zoom_video",
    "svaf_verify_video",
    "svaf_coverage",
    "svaf_build_tracks",
    "svaf_tracks",
    "svaf_vision_manifest",
    "svaf_apply_vision",
    "svaf_clip_video",
]


def _openai(tools) -> list[dict]:
    by_name = {tool.name: tool for tool in tools}
    return [{
        "type": "function",
        "function": {
            "name": name,
            "description": by_name[name].description,
            "parameters": by_name[name].input_schema,
        },
    } for name in CANONICAL if name in by_name]


def _gemini_schema(node):
    """Reduce JSON Schema to the subset Gemini function declarations accept."""
    if isinstance(node, dict):
        node = dict(node)
        any_of = node.pop("anyOf", None)
        if any_of:
            non_null = [
                item for item in any_of
                if not (isinstance(item, dict) and item.get("type") == "null")
            ]
            if len(non_null) == 1 and isinstance(non_null[0], dict):
                node.update(non_null[0])
                node["nullable"] = True
        for key in ("default", "title", "additionalProperties", "$defs"):
            node.pop(key, None)
        return {key: _gemini_schema(value) for key, value in node.items()}
    if isinstance(node, list):
        return [_gemini_schema(item) for item in node]
    return node


def _gemini(tools) -> dict:
    by_name = {tool.name: tool for tool in tools}
    return {
        "functionDeclarations": [{
            "name": name,
            "description": by_name[name].description,
            "parameters": _gemini_schema(by_name[name].input_schema),
            "response": {"type": "string"},
        } for name in CANONICAL if name in by_name],
    }


def main() -> int:
    from svaf_mcp_server import mcp

    tools = asyncio.run(mcp.list_tools())
    out = Path.cwd() / "schemas"
    out.mkdir(parents=True, exist_ok=True)
    (out / "svaf.openai.json").write_text(
        json.dumps(_openai(tools), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out / "svaf.gemini.json").write_text(
        json.dumps(_gemini(tools), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"wrote {len(CANONICAL)} canonical tools to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
