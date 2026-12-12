import json
import shutil
from pathlib import Path

import pytest

from svaf_graph import build_graph
from svaf_query import chapters, query, verify_claim, zoom
from test_graph import _store

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)

QUESTIONS = json.loads(
    (Path(__file__).parent / "fixtures" / "questions_20.json").read_text(
        encoding="utf-8"
    )
)


@pytest.fixture
def graph_store(tmp_path):
    store = _store(tmp_path)
    build_graph(store)
    yield store
    store.close()


def test_query_at_1235_has_citations(graph_store):
    result = query(graph_store, "What ships on Friday?", at="12:35")

    assert result["status"] == "answered"
    assert result["claims"]
    assert all(claim["citations"] for claim in result["claims"])
    assert any(
        "prototype ships on friday" in claim["text"].casefold()
        for claim in result["claims"]
    )
    assert all(
        verify_claim(graph_store, claim)["status"] == "supported"
        for claim in result["claims"]
    )


def test_query_gap_is_unknown(graph_store):
    result = query(graph_store, "What is said at 12:41?", at="12:41")

    assert result["status"] == "unknown"
    assert result["claims"] == []
    assert result["gaps"]


def test_zoom_is_cached_and_has_coverage(graph_store):
    first = zoom(graph_store, "12:35", window_ms=5000)
    second = zoom(graph_store, "12:35", window_ms=5000)

    assert first["cached"] is False
    assert second["cached"] is True
    assert first["observations"]
    assert first["coverage"]["speech"]["ratio"] == 1.0


def test_verify_without_citations_is_unknown(graph_store):
    result = verify_claim(graph_store, {"text": "unsupported"})

    assert result["status"] == "unknown"
    assert result["checked"] == 0


def test_chapters_return_timestamps(graph_store):
    result = chapters(graph_store)

    assert result
    assert all("t_start_ms" in chapter for chapter in result)


def test_20_question_benchmark_recall_and_zero_uncited(graph_store):
    hits = 0
    reciprocal_rank = 0.0
    for item in QUESTIONS:
        result = query(
            graph_store, item["question"], at=item.get("at"), top_k=10
        )
        assert all(claim["citations"] for claim in result["claims"])
        if item["expected"] == "__unknown__":
            assert result["status"] == "unknown"
            hits += 1
            reciprocal_rank += 1.0
            continue
        texts = [claim["text"].casefold() for claim in result["claims"]]
        texts += [hit["text"].casefold() for hit in result["retrieved"]]
        rank = next(
            (
                index + 1 for index, text in enumerate(texts)
                if item["expected"] in text
            ),
            None,
        )
        if rank is not None:
            hits += 1
            reciprocal_rank += 1.0 / rank

    recall = hits / len(QUESTIONS)
    mrr = reciprocal_rank / len(QUESTIONS)
    assert recall >= 0.90, f"Recall@10 too low: {recall:.2f}"
    assert mrr >= 0.75, f"MRR too low: {mrr:.2f}"


@needs_ffmpeg
def test_clip_writes_a_media_file(tmp_path, sample_video):
    from svaf_query import clip
    from svaf_store import SVAFStore

    store = SVAFStore.create(
        tmp_path / "clip.svaf", source_path=str(sample_video), duration_ms=9000
    )
    run = store.create_run(profile="test", config={})
    store.finish_run(run, "ready")
    output = tmp_path / "clip.mp4"

    result = clip(store, "00:01", "00:03", output)
    store.close()

    assert result["status"] == "success"
    assert output.is_file()
    assert result["bytes"] > 0


def test_hash_vector_similarity_and_hybrid_fuzzy_query(graph_store):
    from svaf_vector import cosine, embed

    assert cosine(embed("prototype ships"), embed("prototype ship")) > cosine(
        embed("prototype ships"), embed("restaurant table")
    )
    result = query(graph_store, "prototyp", top_k=10)
    texts = [claim["text"].casefold() for claim in result["claims"]]
    assert any("prototype" in text for text in texts)


def test_vector_can_be_disabled(graph_store, monkeypatch):
    monkeypatch.setenv("SVAF_VECTOR", "off")
    result = query(graph_store, "prototyp", top_k=10)

    assert result["status"] == "unknown"
    assert result["claims"] == []
