import pytest

from svaf_store import SVAFStore


def _store_with_media(tmp_path, duration_ms=9000):
    store = SVAFStore.create(
        tmp_path / "coverage.svaf", source_path="v.mp4", duration_ms=duration_ms
    )
    run = store.create_run(profile="fast", config={})
    return store, run


def test_coverage_partition_and_gaps(tmp_path):
    store, run = _store_with_media(tmp_path)
    store.add_coverage_segment(
        run_id=run, layer="speech", t_start_ms=0, t_end_ms=9000,
        status="partial", sampled_ms=4500,
    )
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=0, t_end_ms=4000,
        status="empty", observations_n=0,
    )
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=4000, t_end_ms=9000,
        status="missing",
    )

    summary = store.coverage_summary()
    assert summary["speech"]["ratio"] == pytest.approx(0.45)
    assert summary["text"]["ratio"] == pytest.approx(4000 / 9000)
    assert store.coverage_gaps("text")["gaps"] == [
        {"t_start_ms": 4000, "t_end_ms": 9000, "layer": "text",
         "status": "missing", "reason": None}
    ]
    store.close()


def test_skipped_is_excluded_from_denominator(tmp_path):
    store, run = _store_with_media(tmp_path)
    store.add_coverage_segment(
        run_id=run, layer="audio", t_start_ms=0, t_end_ms=9000,
        status="skipped", reason="no audio stream",
    )
    summary = store.coverage_summary()
    assert summary["audio"]["ratio"] is None
    assert summary["audio"]["eligible_ms"] == 0
    assert store.coverage_gaps("audio")["gaps"] == []
    store.close()


def test_no_row_is_missing(tmp_path):
    store, run = _store_with_media(tmp_path)
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=0, t_end_ms=4000,
        status="empty",
    )
    summary = store.coverage_summary()
    assert summary["text"]["missing_ms"] == 5000
    assert store.coverage_gaps("text")["gaps"] == [
        {"t_start_ms": 4000, "t_end_ms": 9000, "layer": "text",
         "status": "missing", "reason": None}
    ]
    store.close()


def test_zoom_segment_overrides_missing(tmp_path):
    store, run = _store_with_media(tmp_path)
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=0, t_end_ms=9000,
        status="missing",
    )
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=5000, t_end_ms=6000,
        status="complete", observations_n=1,
    )
    summary = store.coverage_summary()
    assert summary["text"]["complete_ms"] == 1000
    assert summary["text"]["missing_ms"] == 8000
    assert store.coverage_gaps("text")["gaps"] == [
        {"t_start_ms": 0, "t_end_ms": 5000, "layer": "text",
         "status": "missing", "reason": None},
        {"t_start_ms": 6000, "t_end_ms": 9000, "layer": "text",
         "status": "missing", "reason": None},
    ]
    store.close()


def test_coverage_in_range_uses_the_requested_window(tmp_path):
    store, run = _store_with_media(tmp_path)
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=0, t_end_ms=4000,
        status="complete",
    )
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=4000, t_end_ms=9000,
        status="missing",
    )
    result = store.coverage_in_range(2000, 5000, "text")
    assert result["text"]["ratio"] == pytest.approx(2000 / 3000)
    store.close()


def test_invalid_status_is_rejected(tmp_path):
    store, run = _store_with_media(tmp_path)
    with pytest.raises(Exception, match="status"):
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=0, t_end_ms=1000,
            status="bogus",
        )
    store.close()

def test_adjacent_missing_segments_merge_into_one_gap(tmp_path):
    store, run = _store_with_media(tmp_path)
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=0, t_end_ms=4000, status="missing"
    )
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=4000, t_end_ms=9000, status="missing"
    )
    gaps = store.coverage_gaps("text")["gaps"]
    assert gaps == [
        {"t_start_ms": 0, "t_end_ms": 9000, "layer": "text",
         "status": "missing", "reason": None}
    ]
    store.close()


def test_coverage_spans_cover_the_whole_duration(tmp_path):
    store, run = _store_with_media(tmp_path)
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=0, t_end_ms=3000, status="complete"
    )
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=3000, t_end_ms=6000, status="partial",
        sampled_ms=1500,
    )
    store.add_coverage_segment(
        run_id=run, layer="text", t_start_ms=6000, t_end_ms=9000, status="missing"
    )
    spans = store._coverage_spans("text")
    assert sum(s["t_end_ms"] - s["t_start_ms"] for s in spans) == 9000
    store.close()

def test_coverage_10k_segments_is_linear_and_complete(tmp_path):
    store, run = _store_with_media(tmp_path, duration_ms=10000)
    store.add_coverage_segments([
        {
            "run_id": run, "layer": "text", "t_start_ms": i, "t_end_ms": i + 1,
            "status": "complete",
        }
        for i in range(10000)
    ])
    summary = store.coverage_summary()
    assert summary["text"]["ratio"] == 1.0
    assert store.coverage_gaps("text")["gaps"] == []
    store.close()
