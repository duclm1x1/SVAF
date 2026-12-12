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
