# SVAF as an MCP server

`python/svaf_mcp_server.py` exposes SVAF to any Model Context Protocol client
(Claude Desktop, Cursor, Cline, Dive, …).

## Tools

| Tool | Read-only | Description |
|---|---|---|
| `svaf_ingest_video` | no | Convert a video URL/path into a `.svaf.json`. Entry point. |
| `svaf_summarize_video` | yes | Scene-by-scene summary, under ~2k tokens. |
| `svaf_search_video` | yes | Keyword over visual tags, transcript, on-screen text. |
| `svaf_seek_video` | yes | The event active at a timestamp (+ neighbours). |
| `svaf_list_scenes` | yes | Compact scene index for navigation. |
| `svaf_to_prompt` | yes | Export a `<video_content>` block for prompts. |
| `svaf_list_cached` | yes | List cached `.svaf.json` files. |

## Transports

```bash
python python/svaf_mcp_server.py                 # stdio (default) — Claude Desktop, local agents
python python/svaf_mcp_server.py --http          # streamable HTTP on SVAF_MCP_PORT (default 8090)
```

Env: `SVAF_MCP_TRANSPORT=stdio|http`, `SVAF_MCP_PORT`.

## Configure a client

See [`examples/claude_desktop_config.json`](../examples/claude_desktop_config.json).
Replace `<ABSOLUTE_PATH_TO_REPO>` with this repo's path and set a real
`SVAF_VISION_API_KEY` (or `ANTHROPIC_API_KEY`).

```json
{
  "mcpServers": {
    "svaf": {
      "command": "python",
      "args": ["<ABSOLUTE_PATH_TO_REPO>/python/svaf_mcp_server.py"],
      "env": {
        "SVAF_OUTPUT_DIR": "<ABSOLUTE_PATH_TO_REPO>/output",
        "SVAF_VISION_API_KEY": "YOUR_KEY_HERE"
      }
    }
  }
}
```

## Notes

- The MCP server reuses the same cache as the CLI and the Dive tools, keyed by
  the source input string — ingest once, query from any surface.
- Install once with `pip install -r requirements.txt -r requirements_mcp.txt`.
- `ffmpeg`/`ffprobe` must be on PATH.
