from svaf_context import build_context
from svaf_multilingual import expand_question, is_vietnamese
from svaf_store import EvidenceRef, SVAFStore


def test_vietnamese_expansion():
    assert is_vietnamese("Ba phần của Orion là gì?")
    assert expand_question("Ba phần của Orion là gì?") == "Orion three parts"
    assert expand_question("Có tiếng súng không?") == "gunshot gunfire gun"
    assert expand_question("Ngân hàng nào bị cướp?") == "bank rob"
    assert expand_question("What are the parts?") == "What are the parts?"


def test_vietnamese_query_reaches_english_index(tmp_path, monkeypatch):
    monkeypatch.setenv("SVAF_VECTOR", "off")
    store = SVAFStore.create(
        tmp_path / "vi.svaf", source_path="synthetic", duration_ms=10000
    )
    run = store.create_run(profile="test", config={})
    interval = store.add_interval(0, 10000, run_id=run, kind="scene")
    store.add_observation(
        interval,
        media_id=store.media_id, run_id=run,
        raw_t_start_ms=1000, raw_t_end_ms=4000,
        modality="speech", kind="word",
        payload={"text": "Orion has three parts: crew module and service module."},
        confidence=0.9, confidence_kind="model_score",
        extractor="test", extractor_version="1",
        evidence=[EvidenceRef(
            modality="speech", t_start_ms=1000, t_end_ms=4000
        )],
    )
    store.add_coverage_segment(
        run_id=run, layer="speech", t_start_ms=0, t_end_ms=10000,
        status="complete",
    )
    store.finish_run(run, "ready")
    store.index_search()

    result = build_context(store, question="Ba phần của Orion là gì?")

    assert "crew module" in result["content"].lower()
    assert "service module" in result["content"].lower()
    store.close()
