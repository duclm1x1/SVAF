from svaf_actions import build_action_tracks, query_tracks
from svaf_store import EvidenceRef, SVAFStore


def _action_store(tmp_path):
    store = SVAFStore.create(
        tmp_path / "actions.svaf", source_path="synthetic", duration_ms=10000
    )
    run = store.create_run(profile="test", config={})
    interval = store.add_interval(0, 5000, run_id=run, kind="scene")
    store.add_observation(
        interval,
        media_id=store.media_id, run_id=run,
        raw_t_start_ms=0, raw_t_end_ms=5000,
        modality="visual", kind="description",
        payload={
            "description": "The player runs through the bank and opens the door.",
            "motion_intensity": 0.8,
        },
        confidence=0.9, confidence_kind="model_score",
        extractor="test", extractor_version="1",
        evidence=[EvidenceRef(
            modality="visual", t_start_ms=0, t_end_ms=5000
        )],
    )
    store.add_coverage_segment(
        run_id=run, layer="visual", t_start_ms=0, t_end_ms=5000,
        status="complete",
    )
    store.finish_run(run, "ready")
    return store


def test_action_tracks_detect_and_merge_spans(tmp_path):
    store = _action_store(tmp_path)
    try:
        built = build_action_tracks(store)
        result = query_tracks(store, action="run")
    finally:
        store.close()

    assert built["action_tracks"] == 1
    assert "run" in built["actions"]
    assert "open" in built["actions"]
    assert result["count"] == 1
    track = result["tracks"][0]
    assert track["action"] == "run"
    assert track["t_start_ms"] == 0
    assert track["t_end_ms"] == 5000
    assert track["max_motion"] == 0.8
