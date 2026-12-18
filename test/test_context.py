from svaf_context import build_context
from test_graph import _store


def test_context_includes_citations_coverage_and_budget(tmp_path):
    store = _store(tmp_path)
    from svaf_graph import build_graph

    build_graph(store)

    result = build_context(store, question="What ships on Friday?", token_budget=500)

    assert result["content"].startswith("<video_content>")
    assert result["content"].endswith("</video_content>")
    assert "prototype" in result["content"].lower()
    assert "coverage:" in result["content"]
    assert result["token_estimate"] <= 600
    store.close()


def test_context_without_question_returns_timeline(tmp_path):
    store = _store(tmp_path)
    from svaf_graph import build_graph

    build_graph(store)

    result = build_context(store, token_budget=1000)

    assert "summary:" in result["content"]
    assert "[00:00" in result["content"]
    assert result["coverage"]["speech"]["ratio"] > 0
    store.close()


def test_context_lists_not_run_layers_with_tools(tmp_path, monkeypatch):
    import shutil
    import pytest
    import svaf_ingest
    from gen_synthetic import generate
    from svaf_store import SVAFStore

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    generate(tmp_path, duration_ms=9000)  # synthetic has audio
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out"
    )
    store = SVAFStore.open(result["svaf_path"])
    try:
        content = build_context(store)["content"]
    finally:
        store.close()
    assert "not_run:" in content
    assert "svaf_look" in content and "svaf_perceive_window" in content
    assert "text" in content and "sound" in content and "speaker" in content


def test_context_without_depth_config_has_no_not_run_line(tmp_path):
    store = _store(tmp_path)
    from svaf_graph import build_graph

    build_graph(store)
    content = build_context(store)["content"]
    assert "not_run:" not in content
    store.close()


def test_context_not_run_omits_sound_when_perceived_windows_cover_duration(tmp_path):
    from svaf_store import SVAFStore

    store = SVAFStore.create(
        tmp_path / "cfg.svaf", source_path="x.mp4", duration_ms=10_000
    )
    run = store.create_run(profile="fast", config={
        "depth": "read", "sound": False, "has_audio": True,
        "perceived_windows": [
            {"start_ms": 0, "end_ms": 5000, "layers": ["sound"], "at": "now"},
            {"start_ms": 5000, "end_ms": 10000, "layers": ["sound"], "at": "now"},
        ],
    })
    for layer in ("text", "speaker"):
        store.add_coverage_segment(
            run_id=run, layer=layer, t_start_ms=0, t_end_ms=10_000,
            status="complete",
        )
    store.finish_run(run, "ready")
    content = build_context(store)["content"]
    store.close()
    assert "not_run:" not in content
