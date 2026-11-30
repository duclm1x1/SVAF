# SVAF as an MCP server

`python/svaf_mcp_server.py` exposes SVAF to any Model Context Protocol client
(Claude Desktop, Cursor, Cline, Dive, …) using the MCP Python SDK **2.x**
(`mcp>=2,<3`).

## Tools

All arguments are flat objects — no nested `params` wrapper.

| Tool | Read-only | Arguments |
|---|---|---|
| `svaf_ingest_video` | no | `input` (required), `output_dir`, `skip_vision`, `force_reingest` |
| `svaf_summarize_video` | yes | `svaf_path` |
| `svaf_search_video` | yes | `svaf_path`, `query`, `search_type` (`all`/`visual`/`transcript`/`text`), `max_results` |
| `svaf_seek_video` | yes | `svaf_path`, `timestamp_ms` |
| `svaf_list_scenes` | yes | `svaf_path` |
| `svaf_to_prompt` | yes | `svaf_path` |
| `svaf_list_cached` | yes | — |

`svaf_path` is either a `.svaf.json` path or a source URL/path that was already
ingested. `svaf_ingest_video` reuses the cache unless `force_reingest: true`.

## Transports

```bash
python python/svaf_mcp_server.py                  # stdio (default)
python python/svaf_mcp_server.py --http           # streamable HTTP :8090/mcp
python python/svaf_mcp_server.py --http --port 9000
```

Env: `SVAF_MCP_TRANSPORT=stdio|http`, `SVAF_MCP_HOST` (default `127.0.0.1`),
`SVAF_MCP_PORT` (default `8090`). HTTP clients connect to
`http://<host>:<port>/mcp`.

## Configure a client

See [`examples/claude_desktop_config.json`](../examples/claude_desktop_config.json).
Replace `<ABSOLUTE_PATH_TO_REPO>` with this repo's path, point `command` at the
virtualenv interpreter, and set a real key only if you want AI vision.

```json
{
  "mcpServers": {
    "svaf": {
      "command": "<ABSOLUTE_PATH_TO_REPO>/.venv/bin/python",
      "args": ["<ABSOLUTE_PATH_TO_REPO>/python/svaf_mcp_server.py"],
      "env": {
        "SVAF_OUTPUT_DIR": "<ABSOLUTE_PATH_TO_REPO>/output"
      }
    }
  }
}
```

On Windows use `<ABSOLUTE_PATH_TO_REPO>/.venv/Scripts/python.exe`; on
macOS/Linux use `<ABSOLUTE_PATH_TO_REPO>/.venv/bin/python`.

## Notes

- The MCP server reuses the same cache as the CLI and the Dive tools, keyed by
  the source input — ingest once, query from any surface. Source lookup uses
  `SVAF_OUTPUT_DIR`; if ingest used a custom `output_dir`, pass the returned
  `svaf_path` to the query tools.
- Install with `pip install -r requirements.txt -r requirements_mcp.txt`.
- `ffmpeg`/`ffprobe` must be on PATH.
- HTTP binds to loopback by default. Set `SVAF_MCP_HOST=0.0.0.0` only behind a
  trusted network boundary; the server has no authentication.
