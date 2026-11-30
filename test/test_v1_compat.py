import json

import pytest

from svaf_store import SVAFStore
from svaf_v1_compat import import_v1


def test_v1_round_trip_is_exact(tmp_path, svaf_doc):
    src = tmp_path / "in.svaf.json"
    src.write_text(json.dumps(svaf_doc, ensure_ascii=False), encoding="utf-8")

    store = import_v1(src, tmp_path / "out.svaf")
    out = tmp_path / "out.svaf.json"
    store.export_v1_json(out)
    doc = json.loads(out.read_text(encoding="utf-8"))

    assert doc == svaf_doc
    assert store.counts()["intervals"] == 3
    assert store.counts()["observations"] >= 4
    store.close()


def test_v1_edge_cases_are_imported_and_preserved(tmp_path):
    doc = {
        "svaf_version": "1.1",
        "created_at": "2026-01-01T00:00:00Z",
        "source": {
            "type": "local", "input": "edge.mp4", "duration_ms": 9000,
            "width": 640, "height": 360, "codec": "h264",
        },
        "manifest": {"total_events": 4, "scenes": 3, "deltas": 1},
        "events": [
            {"t_start": 0, "t_end": 0, "type": "delta", "delta": {"kind": "cut"}},
            {"t_start": 8000, "t_end": 12000, "type": "scene",
             "audio": {"transcript": "late"}},
            {"t_start": 4000, "t_end": 4000, "type": "scene",
             "text": {"onscreen": "zero"}},
            {"t_start": 4000, "t_end": 8000, "type": "scene",
             "text": {"observations": [{"t_ms": 4500, "text": "SCENE", "confidence": 0.9}]},
             "visual": {"description": "A room", "tags": ["indoor"],
                        "motion_intensity": 0.1, "onscreen_text": ["EXTRA"]}},
        ],
    }
    src = tmp_path / "edge.svaf.json"
    src.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    store = import_v1(src, tmp_path / "edge.svaf")
    out = tmp_path / "edge.out.json"
    store.export_v1_json(out)

    assert json.loads(out.read_text(encoding="utf-8")) == doc
    warnings = json.loads(store.meta["v1_import_warnings"])
    assert any("zero" in item for item in warnings)
    assert any("duration" in item for item in warnings)
    assert store.counts()["intervals"] == 4
    rows = store._conn.execute(
        "SELECT start_ms, end_ms FROM intervals WHERE level = 0 ORDER BY start_ms"
    ).fetchall()
    assert all(
        rows[i]["end_ms"] <= rows[i + 1]["start_ms"]
        for i in range(len(rows) - 1)
    )
    store.close()


def test_v2_store_exports_lossy_projection(tmp_path):
    store = SVAFStore.create(tmp_path / "v2.svaf", source_path="v2.mp4", duration_ms=9000)
    run = store.create_run(profile="fast", config={})
    interval = store.add_interval(0, 9000, run_id=run)
    store.add_observation(
        interval, media_id=store.media_id, run_id=run,
        raw_t_start_ms=0, raw_t_end_ms=9000,
        modality="speech", kind="transcript", payload={"text": "hello"},
        confidence=0.9, confidence_kind="model_score",
        extractor="asr", extractor_version="1",
    )
    out = tmp_path / "v2.svaf.json"
    store.export_v1_json(out)
    doc = json.loads(out.read_text(encoding="utf-8"))

    assert doc["svaf_version"] == "1.1"
    assert doc["events"][0]["audio"]["transcript"] == "hello"
    assert doc["x_svaf_v2"]["lossy"] is True
    store.close()

def test_v1_point_ocr_is_partial_not_complete(tmp_path):
    doc = {
        "svaf_version": "1.1", "created_at": "2026-01-01T00:00:00Z",
        "source": {"type": "local", "input": "p.mp4", "duration_ms": 9000},
        "manifest": {"total_events": 1, "scenes": 1},
        "events": [{
            "t_start": 0, "t_end": 4000, "type": "scene",
            "text": {"observations": [{"t_ms": 1000, "text": "SCENE", "confidence": 0.9}]},
        }],
    }
    src = tmp_path / "p.svaf.json"
    src.write_text(json.dumps(doc), encoding="utf-8")
    store = import_v1(src, tmp_path / "p.svaf")

    summary = store.coverage_summary()
    assert summary["text"]["complete_ms"] == 0
    assert summary["text"]["ratio"] < 1.0
    assert summary["text"]["partial_credit_ms"] == 0

    observations = store.observations()
    text_obs = [o for o in observations if o["modality"] == "text"]
    assert len(text_obs) == 1
    assert text_obs[0]["confidence"] == 0.9
    store.close()


def test_v1_import_keeps_motion_only_event(tmp_path):
    doc = {
        "svaf_version": "1.1", "created_at": "2026-01-01T00:00:00Z",
        "source": {"type": "local", "input": "m.mp4", "duration_ms": 9000},
        "manifest": {"total_events": 1, "scenes": 1},
        "events": [{
            "t_start": 0, "t_end": 4000, "type": "scene",
            "visual": {"motion_intensity": 0.7},
        }],
    }
    src = tmp_path / "m.svaf.json"
    src.write_text(json.dumps(doc), encoding="utf-8")
    store = import_v1(src, tmp_path / "m.svaf")
    visual = [o for o in store.observations() if o["modality"] == "visual"]
    assert len(visual) == 1
    assert visual[0]["payload"]["motion_intensity"] == 0.7
    store.close()


def test_failed_v1_import_leaves_no_store(tmp_path):
    doc = {
        "svaf_version": "1.1",
        "source": {"input": "bad.mp4", "duration_ms": 9000},
        "events": [{"t_start": "not-a-number", "t_end": 1000}],
    }
    src = tmp_path / "bad.svaf.json"
    src.write_text(json.dumps(doc), encoding="utf-8")
    db = tmp_path / "bad.svaf"
    with pytest.raises(ValueError):
        import_v1(src, db)
    assert not db.exists()
