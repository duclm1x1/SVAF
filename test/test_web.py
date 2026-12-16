from starlette.testclient import TestClient

from svaf_web import create_app
from test_graph import _store, build_graph


def test_web_player_serves_timeline_and_query(tmp_path):
    store = _store(tmp_path)
    build_graph(store)
    path = store.db_path
    store.close()
    client = TestClient(create_app(path))

    home = client.get("/")
    assert home.status_code == 200
    assert "SVAF Player" in home.text
    info = client.get("/api/info").json()
    assert info["duration_ms"] == 3_600_000
    timeline = client.get("/api/timeline").json()
    assert timeline["events"]
    result = client.get("/api/query", params={"q": "prototype", "at": 755}).json()
    assert result["claims"]
    assert result["claims"][0]["t_start_ms"] >= 0
