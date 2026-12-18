import pytest

from svaf_store import SVAFStore, StoreError


def _store(tmp_path):
    store = SVAFStore.create(tmp_path / "h.svaf", source_path="x.mp4", duration_ms=9000)
    run = store.create_run(profile="test", config={"depth": "read"})
    return store, run


def test_run_config_round_trip(tmp_path):
    store, run = _store(tmp_path)
    try:
        assert store.get_run_config() == {"depth": "read"}
        store.update_run_config(run, {"depth": "read", "perceived_windows": [
            {"start_ms": 0, "end_ms": 3000, "layers": ["sound"]}
        ]})
        assert store.get_run_config(run)["perceived_windows"][0]["end_ms"] == 3000
        with pytest.raises(StoreError):
            store.update_run_config(9999, {})
    finally:
        store.close()


def test_replace_coverage_splits_skipped_span(tmp_path):
    store, run = _store(tmp_path)
    try:
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=0, t_end_ms=9000,
            status="skipped", reason="not run: on-demand layer (ocr)",
        )
        store.replace_coverage_spans(
            run_id=run, layer="text", t_start_ms=2000, t_end_ms=4000,
            segments=[{
                "t_start_ms": 2000, "t_end_ms": 4000, "status": "partial",
                "sampled_ms": 66, "observations_n": 1, "extractor": "ocr",
                "reason": "sampled OCR",
            }],
        )
        spans = [(s["t_start_ms"], s["t_end_ms"], s["status"])
                 for s in store.coverage_spans("text")]
        assert spans == [
            (0, 2000, "skipped"),
            (2000, 4000, "partial"),
            (4000, 9000, "skipped"),
        ]
        summary = store.coverage_summary()["text"]
        assert summary["total_ms"] == 9000
        assert summary["skipped_ms"] == 7000
        assert summary["partial_sampled_ms"] == 66
    finally:
        store.close()


def test_replace_coverage_leaves_non_skipped_rows_untouched(tmp_path):
    store, run = _store(tmp_path)
    try:
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=0, t_end_ms=3000,
            status="partial", sampled_ms=3000, reason="subtitle text",
        )
        store.add_coverage_segment(
            run_id=run, layer="text", t_start_ms=3000, t_end_ms=9000,
            status="skipped", reason="not run: on-demand layer (ocr)",
        )
        store.replace_coverage_spans(
            run_id=run, layer="text", t_start_ms=2000, t_end_ms=5000,
            segments=[{
                "t_start_ms": 3000, "t_end_ms": 5000, "status": "partial",
                "sampled_ms": 66, "observations_n": 1, "extractor": "ocr",
            }],
        )
        rows = [(s["t_start_ms"], s["t_end_ms"], s["status"])
                for s in store._conn.execute(
                    "SELECT t_start_ms, t_end_ms, status FROM coverage_segments"
                    " WHERE layer='text' ORDER BY t_start_ms"
                ).fetchall()]
        assert (0, 3000, "partial") in rows
        assert (5000, 9000, "skipped") in rows
        assert store.coverage_summary()["text"]["total_ms"] == 9000
    finally:
        store.close()


def test_replace_coverage_validates_segments(tmp_path):
    store, run = _store(tmp_path)
    try:
        with pytest.raises(StoreError):
            store.replace_coverage_spans(
                run_id=run, layer="nope", t_start_ms=0, t_end_ms=1000,
                segments=[],
            )
        with pytest.raises(StoreError):
            store.replace_coverage_spans(
                run_id=run, layer="text", t_start_ms=0, t_end_ms=1000,
                segments=[{"t_start_ms": 0, "t_end_ms": 2000, "status": "partial"}],
            )
    finally:
        store.close()


def test_store_uses_normal_synchronous(tmp_path):
    store, run = _store(tmp_path)
    try:
        assert store._conn.execute("PRAGMA synchronous").fetchone()[0] == 1
    finally:
        store.close()
    reopened = SVAFStore.open(tmp_path / "h.svaf")
    try:
        assert reopened._conn.execute("PRAGMA synchronous").fetchone()[0] == 1
    finally:
        reopened.close()


def test_index_search_invalidates_vector_marker(tmp_path):
    store, run = _store(tmp_path)
    try:
        store.set_meta("vector_index_run_id", str(run))
        store.set_meta("vector_provider", "hash")
        store.index_search(run)
        assert store.meta.get("search_index_run_id") == str(run)
        assert "vector_index_run_id" not in store.meta
    finally:
        store.close()


def test_clear_zoom_cache(tmp_path):
    store, run = _store(tmp_path)
    try:
        with store._lock, store._conn:
            store._conn.execute(
                "INSERT INTO zoom_cache (cache_key, media_id, t_ms, mode,"
                " result_json, created_at) VALUES ('k', ?, 0, 'zoom', '{}', 'now')",
                (store.media_id,),
            )
        store.clear_zoom_cache()
        assert store._conn.execute("SELECT COUNT(*) AS n FROM zoom_cache").fetchone()["n"] == 0
    finally:
        store.close()
