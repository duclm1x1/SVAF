import json
import shutil
from pathlib import Path

import pytest

from gen_synthetic import generate
import svaf_protocol
from svaf_protocol import ProtocolError
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)

_MINIMAL_DIGEST = {
    "version": 1,
    "duration_ms": 9000,
    "shots": {"n": 3, "items": [[0, 3000], [3000, 6000], [6000, 9000]]},
}


def _open(tmp_path, video, **kw):
    return svaf_protocol.open_source(str(video), output_dir=tmp_path, **kw)


def _manual_index(tmp_path, *, perceiver="m1", granularity=None):
    index = tmp_path / "manual.svaf"
    store = SVAFStore.create(index, source_path="x.mp4", duration_ms=9000)
    try:
        store.set_meta("digest_json", json.dumps(_MINIMAL_DIGEST))
        config = {"perceiver": perceiver} if perceiver is not None else {}
        if granularity is not None:
            config["granularity"] = granularity
        run = store.create_run(profile="protocol", config=config)
        store.finish_run(run, "ready")
    finally:
        store.close()
    return index, run


def _add_served(
    index, run, *, kind, layer, start, end, grain, samples=None
):
    store = SVAFStore.open(Path(index))
    try:
        return store.add_served_evidence(
            run_id=run,
            kind=kind,
            layer=layer,
            t_start_ms=start,
            t_end_ms=end,
            grain=grain,
            samples=samples,
            bytes_sha256=f"{kind}-{layer}-{start}-{end}-{grain}-{samples}",
        )
    finally:
        store.close()


@needs_ffmpeg
def test_record_requires_same_run_served_evidence_and_containment(
    tmp_path, sample_video
):
    r = _open(tmp_path, sample_video, perceiver="m1")
    fr = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=[3000]
    )["items"][0]
    eid = fr["evidence_id"]
    other = _open(tmp_path, sample_video, perceiver="m2")
    other_eid = svaf_protocol.serve_frames(
        other["index"], run_id=other["run_id"], points=[3000]
    )["items"][0]["evidence_id"]
    bad = [
        {"evidence_ids": [], "modality": "visual", "kind": "description",
         "t_start_ms": 3000, "t_end_ms": 3000, "text": "x"},
        {"evidence_ids": [eid], "modality": "visual", "kind": "description",
         "t_start_ms": 2000, "t_end_ms": 4000, "text": "range"},
        {"evidence_ids": [other_eid], "modality": "visual",
         "kind": "description", "t_start_ms": 3000, "t_end_ms": 3000,
         "text": "other run"},
        {"evidence_ids": [eid], "modality": "visual", "kind": "description",
         "t_start_ms": 3000, "t_end_ms": 9001, "text": "out of range"},
        {"evidence_ids": [eid], "modality": "smell", "kind": "description",
         "t_start_ms": 3000, "t_end_ms": 3000, "text": "bad modality"},
    ]
    for draft in bad:
        with pytest.raises(ProtocolError) as exc:
            svaf_protocol.record_observations(
                r["index"], run_id=r["run_id"], observations=[draft]
            )
        assert exc.value.code == "invalid"
        assert str(r["index"]) in str(exc.value)
    with pytest.raises(ProtocolError) as exc:
        svaf_protocol.record_observations(
            r["index"], run_id=999_999,
            observations=[{"evidence_ids": [eid], "modality": "visual",
                           "kind": "description", "t_start_ms": 3000,
                           "t_end_ms": 3000, "text": "x"}],
        )
    assert exc.value.code == "invalid"
    check = SVAFStore.open(Path(r["index"]))
    try:
        assert check.observations(modality="visual") == []
    finally:
        check.close()
    ok = svaf_protocol.record_observations(
        r["index"], run_id=r["run_id"],
        observations=[{"evidence_ids": [eid], "modality": "visual",
                       "kind": "description", "t_start_ms": 3000,
                       "t_end_ms": 3000, "text": "a slide"}],
    )
    assert len(ok["observation_ids"]) == 1
    assert ok["evidence_count"] == 1
    assert ok["coverage_written"] == []
    assert svaf_protocol.verify_recorded(
        r["index"], run_id=r["run_id"]
    )["status"] == "ok"
    store = SVAFStore.open(Path(r["index"]))
    try:
        obs = store.observations(modality="visual")
        assert len(obs) == 1
        assert obs[0]["extractor"] == "perceiver"
        assert obs[0]["extractor_version"] == "1"
        assert obs[0]["model"] == "m1"
        assert obs[0]["confidence"] == pytest.approx(0.6)
        assert obs[0]["confidence_kind"] == "model_score"
        assert obs[0]["time_precision"] == "point"
        assert obs[0]["payload"] == {"text": "a slide"}
        assert store.verify() is True
    finally:
        store.close()


@needs_ffmpeg
def test_cover_note_needs_declared_granularity_then_completes(
    tmp_path, sample_video
):
    r = _open(tmp_path, sample_video, perceiver="m1")
    # shots on sample_video: cuts at 3000 and 6000 -> 3 shots; one frame is
    # not enough for shots@1.
    one = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=[1500]
    )["items"]
    with pytest.raises(ProtocolError) as exc:
        svaf_protocol.record_observations(
            r["index"], run_id=r["run_id"],
            observations=[{"evidence_ids": [i["evidence_id"] for i in one],
                           "modality": "visual", "kind": "cover",
                           "layer": "visual", "t_start_ms": 0,
                           "t_end_ms": 9000, "text": "overview"}],
        )
    assert exc.value.code == "invalid"
    frames = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=[1500, 4500, 7500]
    )["items"]
    res = svaf_protocol.record_observations(
        r["index"], run_id=r["run_id"],
        observations=[{
            "evidence_ids": [i["evidence_id"] for i in frames],
            "modality": "visual", "kind": "cover", "layer": "visual",
            "t_start_ms": 0, "t_end_ms": 9000,
            "text": "opening, title, ending",
        }],
    )
    assert len(res["observation_ids"]) == 1
    assert res["evidence_count"] == 3
    assert res["coverage_written"] == [{
        "layer": "visual", "t_start_ms": 0, "t_end_ms": 9000,
        "status": "complete",
    }]
    store = SVAFStore.open(Path(r["index"]))
    try:
        cov = svaf_protocol.coverage_view(store)
        assert cov["visual"]["ratio"] == pytest.approx(1.0)
        assert cov["visual"]["gaps"] == []
        obs = [o for o in store.observations() if o["kind"] == "cover"]
        assert len(obs) == 1
        assert obs[0]["modality"] == "visual"
        assert obs[0]["confidence"] == pytest.approx(0.8)
        assert obs[0]["time_precision"] == "range"
        assert obs[0]["payload"]["covers"] == [0, 9000]
        assert obs[0]["payload"]["grain"] == "shots@1"
        assert store.coverage_spans("visual", run_id=r["run_id"])[0][
            "status"
        ] == "complete"
        assert store.verify() is True
    finally:
        store.close()
    assert svaf_protocol.verify_recorded(
        r["index"], run_id=r["run_id"]
    )["status"] == "ok"


@needs_ffmpeg
def test_record_batch_is_all_or_nothing_and_searchable(
    tmp_path, sample_video
):
    r = _open(tmp_path, sample_video, perceiver="m1")
    eid = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=[1500]
    )["items"][0]["evidence_id"]
    with pytest.raises(ProtocolError):
        svaf_protocol.record_observations(
            r["index"], run_id=r["run_id"],
            observations=[
                {"evidence_ids": [eid], "modality": "visual",
                 "kind": "description", "t_start_ms": 1500,
                 "t_end_ms": 1500, "text": "zeppelin"},
                {"evidence_ids": ["se_nope"], "modality": "visual",
                 "kind": "description", "t_start_ms": 1500,
                 "t_end_ms": 1500, "text": "bad"},
            ],
        )
    store = SVAFStore.open(Path(r["index"]))
    try:
        assert not [
            o for o in store.observations(modality="visual")
            if o["kind"] == "description"
        ]
    finally:
        store.close()
    res = svaf_protocol.record_observations(
        r["index"], run_id=r["run_id"],
        observations=[{"evidence_ids": [eid], "modality": "visual",
                       "kind": "description", "t_start_ms": 1500,
                       "t_end_ms": 1500, "text": "red zeppelin"}],
    )
    assert len(res["observation_ids"]) == 1
    hits = svaf_protocol.search_index(r["index"], "zeppelin")
    assert any("zeppelin" in str(h).lower() for h in hits["hits"])


def test_record_cover_layers_granularity_and_containment(tmp_path):
    index, run = _manual_index(tmp_path)
    frames = [
        _add_served(index, run, kind="frame", layer="visual", start=t,
                    end=t, grain="point", samples=[t])
        for t in (1500, 4500, 7500)
    ]
    sheet = _add_served(index, run, kind="sheet", layer="visual",
                        start=1500, end=7500, grain="sampled",
                        samples=[1500, 4500, 7500])
    audio = _add_served(index, run, kind="audio", layer="audio", start=0,
                        end=9000, grain="continuous", samples=None)

    # One frame cannot back a full-video visual cover note.
    with pytest.raises(ProtocolError) as exc:
        svaf_protocol.record_observations(
            index, run_id=run,
            observations=[{"evidence_ids": [frames[0]], "modality": "visual",
                           "kind": "cover", "layer": "visual",
                           "t_start_ms": 0, "t_end_ms": 9000,
                           "text": "all"}],
        )
    assert exc.value.code == "invalid"

    # A sheet backs shots@1 through its rendered samples.
    res = svaf_protocol.record_observations(
        index, run_id=run,
        observations=[{"evidence_ids": [sheet], "modality": "visual",
                       "kind": "cover", "layer": "visual",
                       "t_start_ms": 0, "t_end_ms": 9000, "text": "all"}],
    )
    assert res["coverage_written"][0]["status"] == "complete"

    # Text layer accepts visual evidence at shots@1 granularity.
    res = svaf_protocol.record_observations(
        index, run_id=run,
        observations=[{"evidence_ids": frames, "modality": "text",
                       "kind": "cover", "layer": "text",
                       "t_start_ms": 0, "t_end_ms": 9000,
                       "text": "on-screen text"}],
    )
    assert res["coverage_written"][0]["layer"] == "text"

    # Audio continuous: full clip covers a sub-span; frames do not.
    with pytest.raises(ProtocolError):
        svaf_protocol.record_observations(
            index, run_id=run,
            observations=[{"evidence_ids": frames, "modality": "audio",
                           "kind": "cover", "layer": "audio",
                           "t_start_ms": 0, "t_end_ms": 9000,
                           "text": "heard"}],
        )
    res = svaf_protocol.record_observations(
        index, run_id=run,
        observations=[{"evidence_ids": [audio], "modality": "audio",
                       "kind": "cover", "layer": "audio",
                       "t_start_ms": 1000, "t_end_ms": 8000,
                       "text": "music"}],
    )
    assert res["coverage_written"] == [{
        "layer": "audio", "t_start_ms": 1000, "t_end_ms": 8000,
        "status": "complete",
    }]

    # Cover notes need a real span, a valid layer and in-range bounds.
    for draft in (
        {"evidence_ids": [frames[0]], "modality": "visual", "kind": "cover",
         "layer": "visual", "t_start_ms": 1500, "t_end_ms": 1500,
         "text": "zero"},
        {"evidence_ids": [frames[0]], "modality": "visual", "kind": "cover",
         "layer": "speech", "t_start_ms": 0, "t_end_ms": 3000,
         "text": "bad layer"},
        {"evidence_ids": [frames[0]], "modality": "visual", "kind": "cover",
         "layer": "visual", "t_start_ms": 0, "t_end_ms": 9001,
         "text": "too far"},
        {"evidence_ids": [frames[0]], "modality": "visual", "kind": "cover",
         "layer": "visual", "t_start_ms": 4500, "t_end_ms": 1000,
         "text": "reversed"},
    ):
        with pytest.raises(ProtocolError) as exc:
            svaf_protocol.record_observations(
                index, run_id=run, observations=[draft]
            )
        assert exc.value.code == "invalid"

    # Empty note writes an empty coverage segment for a covered shot.
    res = svaf_protocol.record_observations(
        index, run_id=run,
        observations=[{"evidence_ids": [frames[0]], "modality": "visual",
                       "kind": "empty", "layer": "visual",
                       "t_start_ms": 0, "t_end_ms": 3000}],
    )
    assert res["coverage_written"][0]["status"] == "empty"
    store = SVAFStore.open(Path(index))
    try:
        obs = next(
            o for o in store.observations() if o["kind"] == "empty"
        )
        assert obs["payload"]["text"] == "nothing perceived"
        assert obs["payload"]["covers"] == [0, 3000]
        assert store.coverage_spans("visual", 0, 3000, run_id=run)[0][
            "status"
        ] == "empty"
        assert svaf_protocol.verify_recorded(index, run_id=run)[
            "status"
        ] == "ok"
    finally:
        store.close()


def test_record_content_payload_merge_and_containment(tmp_path):
    index, run = _manual_index(tmp_path, perceiver=None)
    pts = [
        _add_served(index, run, kind="frame", layer="visual", start=t,
                    end=t, grain="point", samples=[t])
        for t in (1500, 4500)
    ]
    sheet = _add_served(index, run, kind="sheet", layer="visual",
                        start=1500, end=7500, grain="sampled",
                        samples=[1500, 4500, 7500])
    audio = _add_served(index, run, kind="audio", layer="audio", start=3000,
                        end=6000, grain="continuous", samples=None)

    bad_obs = [
        # Range spanning a gap between two disjoint point frames.
        {"evidence_ids": pts, "modality": "visual", "kind": "description",
         "t_start_ms": 1500, "t_end_ms": 4500, "text": "gap"},
        # Range not contained in the cited sheet extent.
        {"evidence_ids": [sheet], "modality": "visual", "kind": "description",
         "t_start_ms": 1000, "t_end_ms": 2000, "text": "outside"},
        # Point not matching the cited frame.
        {"evidence_ids": [pts[0]], "modality": "visual", "kind": "description",
         "t_start_ms": 4500, "t_end_ms": 4500, "text": "wrong point"},
    ]
    for draft in bad_obs:
        with pytest.raises(ProtocolError) as exc:
            svaf_protocol.record_observations(
                index, run_id=run, observations=[draft]
            )
        assert exc.value.code == "invalid"

    res = svaf_protocol.record_observations(
        index, run_id=run,
        observations=[
            {"evidence_ids": [pts[0]], "modality": "visual",
             "kind": "description", "t_start_ms": 1500, "t_end_ms": 1500,
             "payload": {"label": "title"}, "text": "visible title",
             "confidence": 0.7},
            {"evidence_ids": [sheet], "modality": "text",
             "kind": "screen_text", "t_start_ms": 2000, "t_end_ms": 3000,
             "payload": {"label": "card"}},
            {"evidence_ids": [audio], "modality": "speech",
             "kind": "speech", "t_start_ms": 3000, "t_end_ms": 6000,
             "text": "hello"},
            {"evidence_ids": pts, "modality": "visual",
             "kind": "description", "t_start_ms": 1500, "t_end_ms": 1500,
             "text": "only one point cited"},
        ],
    )
    assert len(res["observation_ids"]) == 4
    assert res["evidence_count"] == 5
    store = SVAFStore.open(Path(index))
    try:
        obs = {o["id"]: o for o in store.observations()}
        first = obs[res["observation_ids"][0]]
        assert first["payload"] == {
            "label": "title", "text": "visible title",
        }
        assert first["confidence"] == pytest.approx(0.7)
        assert first["model"] == "unknown"
        assert first["time_precision"] == "point"
        second = obs[res["observation_ids"][1]]
        assert second["payload"] == {"label": "card"}
        assert second["time_precision"] == "range"
        third = obs[res["observation_ids"][2]]
        assert third["modality"] == "speech"
        assert third["payload"]["text"] == "hello"
        assert svaf_protocol.verify_recorded(index)[
            "status"
        ] == "ok", svaf_protocol.verify_recorded(index)
    finally:
        store.close()


@needs_ffmpeg
def test_record_audio_continuous_cover_and_exposure_honesty(tmp_path):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    clip = svaf_protocol.serve_audio(
        r["index"], run_id=r["run_id"], spans=[(0, 5000)]
    )["items"][0]
    store = SVAFStore.open(Path(r["index"]))
    try:
        before = svaf_protocol.coverage_view(store)
        assert before["audio"]["complete_ms"] == 0
        assert before["audio"]["ratio"] < 1.0
        assert before["audio"]["gaps"] == [[0, 9000]]
    finally:
        store.close()
    # The decoded clip only covers 0..5000, so it cannot back 0..9000.
    with pytest.raises(ProtocolError):
        svaf_protocol.record_observations(
            r["index"], run_id=r["run_id"],
            observations=[{"evidence_ids": [clip["evidence_id"]],
                           "modality": "audio", "kind": "cover",
                           "layer": "audio", "t_start_ms": 0,
                           "t_end_ms": 9000, "text": "all audio"}],
        )
    clip2 = svaf_protocol.serve_audio(
        r["index"], run_id=r["run_id"], spans=[(5000, 9000)]
    )["items"][0]
    res = svaf_protocol.record_observations(
        r["index"], run_id=r["run_id"],
        observations=[{
            "evidence_ids": [clip["evidence_id"], clip2["evidence_id"]],
            "modality": "audio", "kind": "cover", "layer": "audio",
            "t_start_ms": 0, "t_end_ms": 9000, "text": "all audio",
        }],
    )
    assert res["coverage_written"] == [{
        "layer": "audio", "t_start_ms": 0, "t_end_ms": 9000,
        "status": "complete",
    }]
    store = SVAFStore.open(Path(r["index"]))
    try:
        after = svaf_protocol.coverage_view(store)
        assert after["audio"]["ratio"] == pytest.approx(1.0)
        assert after["audio"]["complete_ms"] == 9000
        assert after["audio"]["gaps"] == []
        assert store.verify() is True
    finally:
        store.close()
    assert svaf_protocol.verify_recorded(r["index"])["status"] == "ok"


def test_verify_recorded_reports_issues_and_filters_run(tmp_path):
    index, run1 = _manual_index(tmp_path)
    store = SVAFStore.open(Path(index))
    try:
        config = {"perceiver": "m1"}
        run2 = store.create_run(profile="protocol", config=config)
        store.finish_run(run2, "ready")
    finally:
        store.close()
    frames1 = [
        _add_served(index, run1, kind="frame", layer="visual", start=t,
                    end=t, grain="point", samples=[t])
        for t in (1500, 4500, 7500)
    ]
    frame2 = _add_served(index, run2, kind="frame", layer="visual",
                         start=1500, end=1500, grain="point", samples=[1500])
    content = svaf_protocol.record_observations(
        index, run_id=run1,
        observations=[{"evidence_ids": [frames1[0]], "modality": "visual",
                       "kind": "description", "t_start_ms": 1500,
                       "t_end_ms": 1500, "text": "run1"}],
    )["observation_ids"][0]
    cover = svaf_protocol.record_observations(
        index, run_id=run1,
        observations=[{"evidence_ids": frames1, "modality": "visual",
                       "kind": "cover", "layer": "visual",
                       "t_start_ms": 0, "t_end_ms": 9000, "text": "all"}],
    )["observation_ids"][0]
    svaf_protocol.record_observations(
        index, run_id=run2,
        observations=[{"evidence_ids": [frame2], "modality": "visual",
                       "kind": "description", "t_start_ms": 1500,
                       "t_end_ms": 1500, "text": "run2"}],
    )
    assert svaf_protocol.verify_recorded(index, run_id=run1) == {
        "status": "ok", "checked": 2, "ok": 2, "problems": [],
    }
    assert svaf_protocol.verify_recorded(index)["checked"] == 3

    store = SVAFStore.open(Path(index))
    try:
        with store._lock, store._conn:
            store._conn.execute(
                "DELETE FROM observation_evidence WHERE observation_id = ?",
                (content,),
            )
        out = svaf_protocol.verify_recorded(index, run_id=run1)
        assert out["status"] == "issues"
        assert out["checked"] == 2 and out["ok"] == 1
        assert [p["observation_id"] for p in out["problems"]] == [content]

        with store._lock, store._conn:
            store._conn.execute(
                "DELETE FROM served_evidence WHERE id = ?", (frames1[0],)
            )
        out = svaf_protocol.verify_recorded(index, run_id=run1)
        assert any(
            p["observation_id"] == cover and "not served" in p["issue"]
            for p in out["problems"]
        )

        with store._lock, store._conn:
            store._conn.execute(
                "DELETE FROM coverage_segments WHERE run_id = ?", (run1,)
            )
        out = svaf_protocol.verify_recorded(index, run_id=run1)
        assert any(
            p["observation_id"] == cover and "coverage" in p["issue"]
            for p in out["problems"]
        )
        # run2 is still unaffected by run1 filtering.
        assert svaf_protocol.verify_recorded(index, run_id=run2)[
            "status"
        ] == "ok"
    finally:
        store.close()
