"""Local web player for a v2 SVAF index.

A zero-build timeline player: video on the left, cited facts and search on the
right. Clicking a claim/timestamp seeks the video; "inspect frame" shows the
source pixels at the current timestamp.
"""

from __future__ import annotations

import json
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from svaf_answer import format_timestamp
from svaf_look import look_frames
from svaf_query import query
from svaf_store import SVAFStore

INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SVAF Player</title>
<style>
  :root { color-scheme: dark; --bg:#0e1117; --panel:#171b24; --line:#2a3140;
          --text:#e6edf3; --muted:#8b949e; --accent:#4c9aff; --ok:#3fb950; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--text);
         font: 14px/1.45 system-ui, -apple-system, Segoe UI, sans-serif; }
  header { padding:14px 18px; border-bottom:1px solid var(--line);
           display:flex; gap:16px; align-items:center; flex-wrap:wrap; }
  h1 { font-size:16px; margin:0; letter-spacing:.02em; }
  .muted { color:var(--muted); }
  .pill { border:1px solid var(--line); border-radius:999px; padding:2px 9px;
          font-size:12px; }
  .ok { color:var(--ok); }
  main { display:grid; grid-template-columns: minmax(0,1.6fr) minmax(320px,1fr);
         gap:16px; padding:16px; }
  .panel { background:var(--panel); border:1px solid var(--line); border-radius:10px;
           padding:12px; }
  video { width:100%; border-radius:8px; background:#000; display:block; }
  .controls { display:flex; gap:8px; align-items:center; margin-top:10px; }
  input[type=text] { flex:1; background:#0b0e14; color:var(--text);
                     border:1px solid var(--line); border-radius:7px; padding:9px; }
  button { background:var(--accent); color:#04101f; border:0; border-radius:7px;
           padding:9px 12px; font-weight:600; cursor:pointer; }
  button.ghost { background:#222938; color:var(--text); }
  .timeline { max-height:360px; overflow:auto; margin-top:10px; }
  .row { padding:7px 8px; border-top:1px solid var(--line); cursor:pointer;
         display:grid; grid-template-columns:56px 1fr; gap:8px; font-size:12px; }
  .row:hover { background:#1d2432; }
  .stamp { color:var(--accent); font-variant-numeric:tabular-nums; }
  .claim { border-top:1px solid var(--line); padding:8px 0; }
  .claim small { color:var(--muted); }
  .claim b { color:var(--accent); cursor:pointer; }
  .bar { height:6px; background:#222938; border-radius:4px; overflow:hidden; }
  .bar > div { height:100%; background:var(--ok); }
  .snapshot { margin-top:10px; max-width:100%; border-radius:8px; display:none; }
  .empty { color:var(--muted); padding:8px 0; }
  @media (max-width:900px){ main { grid-template-columns:1fr; } }
</style>
</head>
<body>
<header>
  <h1>SVAF Player</h1>
  <span id="source" class="muted"></span>
  <span id="duration" class="pill"></span>
  <span id="coverage" class="pill"></span>
</header>
<main>
  <section class="panel">
    <video id="video" controls preload="metadata"></video>
    <div class="controls">
      <input id="q" type="text" placeholder="Ask a question about this video…">
      <button id="ask">Ask</button>
      <button id="look" class="ghost">Inspect frame</button>
    </div>
    <img id="snapshot" class="snapshot" alt="source frame">
  </section>
  <aside class="panel">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <strong>Timeline</strong><span id="tcount" class="muted"></span>
    </div>
    <div class="bar" style="margin:8px 0 4px"><div id="covbar" style="width:0"></div></div>
    <div id="timeline" class="timeline"></div>
    <h3 style="font-size:13px;margin:14px 0 4px" class="muted">Answer</h3>
    <div id="answer" class="empty">Ask a question or click a timeline event.</div>
  </aside>
</main>
<script>
const video = document.getElementById('video');
const fmt = ms => { const s = Math.max(0, Math.floor(ms/1000));
  const h = Math.floor(s/3600), m = Math.floor((s%3600)/60), r = s%60;
  return (h ? String(h).padStart(2,'0') + ':' : '') +
         String(m).padStart(2,'0') + ':' + String(r).padStart(2,'0'); };
function seek(ms) { video.currentTime = ms/1000; video.play().catch(()=>{}); }
async function api(path) { const r = await fetch(path); return await r.json(); }
async function boot() {
  const info = await api('/api/info');
  document.getElementById('source').textContent = info.source || 'video';
  document.getElementById('duration').textContent = fmt(info.duration_ms || 0);
  const cov = info.coverage || {};
  const ratio = cov.speech ? cov.speech.ratio : null;
  document.getElementById('coverage').textContent =
    ratio == null ? 'coverage: n/a' : 'speech coverage: ' + Math.round(ratio*100) + '%';
  document.getElementById('covbar').style.width = Math.round((ratio||0)*100) + '%';
  video.src = '/media';
  const tl = await api('/api/timeline');
  document.getElementById('tcount').textContent = tl.events.length + ' events';
  const box = document.getElementById('timeline');
  if (!tl.events.length) box.textContent = 'No events';
  for (const ev of tl.events) {
    const row = document.createElement('div');
    row.className = 'row';
    row.innerHTML = '<span class="stamp">'+fmt(ev.t_start_ms)+'</span>' +
      '<span>'+(ev.summary || ev.title || 'scene').slice(0,180)+'</span>';
    row.onclick = () => { seek(ev.t_start_ms); searchAt(ev.t_start_ms); };
    box.appendChild(row);
  }
}
async function searchAt(atMs) {
  const q = document.getElementById('q').value.trim();
  if (!q) return;
  const params = new URLSearchParams({q});
  if (atMs != null) params.set('at', Math.round(atMs/1000));
  const result = await api('/api/query?' + params.toString());
  render(result);
}
function render(result) {
  const box = document.getElementById('answer');
  const claims = result.claims || [];
  if (!claims.length) { box.innerHTML = '<div class="empty">No cited claims found.</div>'; return; }
  box.innerHTML = '<small class="muted">status: '+(result.status||'?')+
    ' · window agents: local evidence</small>';
  for (const c of claims) {
    const div = document.createElement('div');
    div.className = 'claim';
    div.innerHTML = '<b data-ms="'+c.t_start_ms+'">'+fmt(c.t_start_ms)+'</b> ' +
      '<small>['+(c.kind||'claim')+']</small><br>' +
      '<span>'+escapeHtml((c.text||'').slice(0,400))+'</span>';
    div.querySelector('b').onclick = () => seek(c.t_start_ms);
    box.appendChild(div);
  }
}
function escapeHtml(s){ return s.replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
document.getElementById('ask').onclick = () => searchAt(Math.round(video.currentTime*1000));
document.getElementById('q').addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); searchAt(Math.round(video.currentTime*1000)); }
});
document.getElementById('look').onclick = () => {
  const img = document.getElementById('snapshot');
  img.style.display = 'block';
  img.src = '/api/frame?at=' + encodeURIComponent(Math.round(video.currentTime*1000));
};
boot();
</script>
</body>
</html>
"""


def _index_path(index: str | Path) -> Path:
    path = Path(index)
    if not path.is_file():
        raise FileNotFoundError(f"index not found: {index}")
    return path


def _open(index: str | Path) -> SVAFStore:
    path = _index_path(index)
    if path.name.endswith(".svaf.json"):
        sibling = path.with_suffix("")
        if sibling.is_file():
            return SVAFStore.open(sibling)
        raise ValueError("web player requires a v2 .svaf index")
    return SVAFStore.open(path)


def create_app(index: str | Path) -> Starlette:
    index_path = _index_path(index)

    async def home(request: Request):
        return HTMLResponse(INDEX_HTML)

    async def api_info(request: Request):
        with _open(index_path) as store:
            media = store.media or {}
            return JSONResponse({
                "source": Path(str(media.get("path") or "video")).name,
                "duration_ms": int(media.get("duration_ms") or 0),
                "coverage": store.coverage_summary(),
                "counts": store.counts(),
            })

    async def api_timeline(request: Request):
        with _open(index_path) as store:
            events = []
            for event in store.events()[:500]:
                events.append({
                    "t_start_ms": event["t_start_ms"],
                    "t_end_ms": event["t_end_ms"],
                    "summary": event.get("summary") or "",
                })
        return JSONResponse({"events": events})

    async def api_query(request: Request):
        question = request.query_params.get("q", "").strip()
        if not question:
            return JSONResponse({"status": "unknown", "claims": []})
        at = request.query_params.get("at")
        with _open(index_path) as store:
            result = query(
                store, question,
                at=(int(float(at) * 1000) if at else None),
                window_ms=10000, top_k=12,
            )
        return JSONResponse({
            "status": result["status"],
            "claims": [
                {
                    "text": claim["text"],
                    "kind": claim["kind"],
                    "t_start_ms": claim["t_start_ms"],
                    "t_end_ms": claim["t_end_ms"],
                }
                for claim in result["claims"]
            ],
        })

    async def api_frame(request: Request):
        at = request.query_params.get("at", "0")
        import tempfile
        import shutil

        out_dir = Path(tempfile.mkdtemp(prefix="svaf_web_"))
        try:
            with _open(index_path) as store:
                result = look_frames(
                    store, at, window_ms=0, frames=1, output_dir=out_dir
                )
            path = Path(result["frames"][0]["path"])
            return Response(path.read_bytes(), media_type="image/jpeg")
        finally:
            shutil.rmtree(out_dir, ignore_errors=True)

    async def media(request: Request):
        with _open(index_path) as store:
            source = str((store.media or {}).get("path") or "")
        path = Path(source)
        if not path.is_file():
            return JSONResponse({"error": "source video not found"}, status_code=404)
        size = path.stat().st_size
        range_header = request.headers.get("range")
        start, end = 0, size - 1
        status = 200
        headers = {"Accept-Ranges": "bytes", "Content-Type": "video/mp4"}
        if range_header and range_header.startswith("bytes="):
            spec = range_header[6:].split(",")[0].strip()
            a, _, b = spec.partition("-")
            start = int(a) if a else 0
            end = int(b) if b else size - 1
            end = min(end, size - 1)
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        length = max(0, end - start + 1)
        headers["Content-Length"] = str(length)

        def stream():
            with path.open("rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(
            stream(), status_code=status, headers=headers,
            media_type="video/mp4",
        )

    return Starlette(routes=[
        Route("/", home),
        Route("/api/info", api_info),
        Route("/api/timeline", api_timeline),
        Route("/api/query", api_query),
        Route("/api/frame", api_frame),
        Route("/media", media),
    ])


def run(index: str | Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    import uvicorn

    app = create_app(index)
    print(f"[SVAF web] http://{host}:{port}", flush=True)
    uvicorn.run(app, host=host, port=port, log_level="info")
