# Local web player

`svaf web index.svaf` starts a local web player on `http://127.0.0.1:8765`.

It provides:

- source video with range requests (seeking works in the browser)
- event timeline; clicking an event seeks the video
- question box using `svaf_query` with timestamp context
- claims with clickable timestamps
- “Inspect frame” button (`svaf_look`) showing the actual source frame
- speech coverage indicator

Run:

```bash
svaf web output/episode.svaf --port 8765
```

The server binds loopback by default and serves one index; it is a local
review UI, not a public multi-tenant service. For hosted multi-user access use
the authenticated HTTP MCP endpoint (`svaf-mcp --http`) and put TLS/auth in
front.

Docs: `docs/WEB-PLAYER.md`; code `python/svaf_web.py`; test `test/test_web.py`.
