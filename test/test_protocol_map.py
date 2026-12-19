import json
import shutil
from pathlib import Path

import pytest

from gen_synthetic import generate
import svaf_protocol
from svaf_protocol import (
    BudgetExhausted,
    ProtocolError,
    build_dossier,
    coverage_view,
    index_path_for,
    map_index,
    open_source,
    parse_ts,
)
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def _open(tmp_path, video, **kw):
    return svaf_protocol.open_source(str(video), output_dir=tmp_path, **kw)


def _minimal_digest() -> dict:
    return {
        "version": 1,
        "duration_ms": 9000,
        "probe": {
            "video": [{
                "codec": "h264", "width": 640, "height": 360,
                "fps": 25.0, "rotation": 0,
            }],
            "audio": [{
                "codec": "aac", "channels": 1, "sample_rate": 16000,
            }],
            "chapters": [
                {"t_start_ms": 0, "t_end_ms": 3000, "title": "Intro"},
                {"t_start_ms": 3000, "t_end_ms": 9000, "title": "Body"},
            ],
            "tags": {},
        },
        "shots": {
            "n": 3,
            "cuts_per_min": 13.33,
            "items": [[0, 3000], [3000, 6000], [6000, 9000]],
        },
        "keyframes_ms": [0],
        "signals": {
            "black": [[1000, 1500]], "freeze": [],
            "silence": [[3000, 6000]], "loudness_lufs": -18.0,
            "crop": None,
        },
        "text": {
            "subtitles": 0, "local_transcript": "not_run",
            "ocr_index": "not_run",
        },
        "artifacts": {"overview_sheets": [], "waveform": None},
    }


def test_parse_ts_and_error_codes():
    assert parse_ts("12:35") == 755_000
    assert parse_ts("00:12:35.250") == 755_250
    assert parse_ts(1500) == 1500
    with pytest.raises(ProtocolError) as exc:
        parse_ts("not-a-time")
    assert exc.value.code == "invalid"
    err = BudgetExhausted("cap reached")
    assert isinstance(err, ProtocolError)
    assert err.code == "budget_exhausted"


def test_index_path_for_names_index_from_source(tmp_path):
    assert index_path_for(tmp_path / "My Clip.mp4", tmp_path) == (
        tmp_path / "My_Clip.svaf"
    )
    existing = tmp_path / "already.svaf"
    assert index_path_for(existing, tmp_path / "ignored") == existing


def test_coverage_view_merges_runs_priority_and_exposure(tmp_path):
    store = SVAFStore.create(
        tmp_path / "cov.svaf", source_path="x.mp4", duration_ms=10_000
    )
    try:
        r1 = store.create_run(profile="protocol", config={"perceiver": "a"})
        store.finish_run(r1, "ready")
        r2 = store.create_run(profile="protocol", config={"perceiver": "b"})
        store.finish_run(r2, "ready")
        store.add_coverage_segment(
            run_id=r1, layer="visual", t_start_ms=0, t_end_ms=4000,
            status="partial", sampled_ms=1000,
        )
        store.add_coverage_segment(
            run_id=r1, layer="visual", t_start_ms=4000, t_end_ms=6000,
            status="complete",
        )
        store.add_coverage_segment(
            run_id=r1, layer="visual", t_start_ms=8000, t_end_ms=10000,
            status="skipped",
        )
        # Same status + overlapping span: later id wins.
        store.add_coverage_segment(
            run_id=r2, layer="visual", t_start_ms=0, t_end_ms=2000,
            status="partial", sampled_ms=2000,
        )
        # Complete beats a later-id partial.
        store.add_coverage_segment(
            run_id=r2, layer="visual", t_start_ms=6000, t_end_ms=7000,
            status="partial", sampled_ms=500,
        )
        store.add_coverage_segment(
            run_id=r2, layer="visual", t_start_ms=6000, t_end_ms=7000,
            status="complete",
        )
        store.add_served_evidence(
            run_id=r2, kind="audio", layer="audio", t_start_ms=0,
            t_end_ms=5000, grain="continuous", samples=None,
            bytes_sha256="audio-hash",
        )
        cov = coverage_view(store)
        for layer in ("speech", "speaker", "text", "visual", "audio"):
            assert layer in cov
        visual = cov["visual"]
        assert visual["complete_ms"] == 3000
        assert visual["partial_ms"] == 4000
        assert visual["missing_ms"] == 1000
        assert visual["ratio"] == pytest.approx(5250 / 8000)
        assert visual["gaps"] == [[0, 4000], [7000, 10000]]
        audio = cov["audio"]
        assert audio["partial_ms"] == 5000
        assert audio["ratio"] == pytest.approx(0.45)
        assert audio["gaps"] == [[0, 10000]]

        only_r2 = coverage_view(store, run_id=r2)
        assert only_r2["visual"]["complete_ms"] == 1000
        assert only_r2["visual"]["partial_ms"] == 2000
        assert only_r2["visual"]["missing_ms"] == 7000
        assert only_r2["visual"]["ratio"] == pytest.approx(2800 / 10000)
        only_r1 = coverage_view(store, run_id=r1)
        assert only_r1["visual"]["complete_ms"] == 2000
        assert only_r1["visual"]["partial_ms"] == 4000
        assert only_r1["visual"]["missing_ms"] == 2000
        assert only_r1["audio"]["ratio"] == 0.0
    finally:
        store.close()


def test_coverage_view_visual_exposure_is_partial_only(tmp_path):
    store = SVAFStore.create(
        tmp_path / "cov2.svaf", source_path="x.mp4", duration_ms=9000
    )
    try:
        run = store.create_run(profile="protocol", config={"perceiver": "a"})
        store.finish_run(run, "ready")
        store.add_served_evidence(
            run_id=run, kind="sheet", layer="visual", t_start_ms=1000,
            t_end_ms=7000, grain="sampled", samples=[1000, 4000, 7000],
            bytes_sha256="sheet-hash",
        )
        cov = coverage_view(store, run_id=run)
        visual = cov["visual"]
        assert visual["complete_ms"] == 0
        assert visual["partial_ms"] == 6000
        assert visual["missing_ms"] == 3000
        assert visual["ratio"] == pytest.approx(round(99 * 0.9) / 9000)
        assert visual["gaps"] == [[0, 9000]]
    finally:
        store.close()


def test_build_dossier_known_focus_rich_and_budget(tmp_path):
    store = SVAFStore.create(
        tmp_path / "dossier.svaf", source_path="x.mp4", duration_ms=9000
    )
    try:
        store.set_meta("digest_json", json.dumps(_minimal_digest()))
        run = store.create_run(profile="protocol", config={"perceiver": "m1"})
        store.finish_run(run, "ready")
        served = store.add_served_evidence(
            run_id=run, kind="frame", layer="visual", t_start_ms=1500,
            t_end_ms=1500, grain="point", samples=[1500], bytes_sha256="f1",
        )
        obs_id = store.add_observation(
            None, media_id=store.media_id, run_id=run,
            raw_t_start_ms=1500, raw_t_end_ms=1500, modality="visual",
            kind="description", payload={"text": "a red zeppelin"},
            confidence=0.6, confidence_kind="model_score",
            extractor="perceiver", extractor_version="1",
            time_precision="point", evidence_ids=[served],
        )
        end_obs = store.add_observation(
            None, media_id=store.media_id, run_id=run,
            raw_t_start_ms=7500, raw_t_end_ms=7500, modality="visual",
            kind="description", payload={"text": "ending credits"},
            confidence=0.6, confidence_kind="model_score",
            extractor="perceiver", extractor_version="1",
            time_precision="point", evidence_ids=[served],
        )
        word = store.add_observation(
            None, media_id=store.media_id, run_id=run,
            raw_t_start_ms=1600, raw_t_end_ms=1700, modality="speech",
            kind="word", payload={"text": "hello"},
            confidence=0.6, confidence_kind="model_score",
            extractor="local_asr", extractor_version="1",
            time_precision="range",
            evidence=[svaf_protocol_evidence_ref()],
        )
        store.add_observation(
            None, media_id=store.media_id, run_id=run,
            raw_t_start_ms=7500, raw_t_end_ms=7600, modality="speech",
            kind="word", payload={"text": "later words"},
            confidence=0.6, confidence_kind="model_score",
            extractor="local_asr", extractor_version="1",
            time_precision="range",
            evidence=[svaf_protocol_evidence_ref(7500, 7600, 7550)],
        )
        store.add_claim(
            text="A red zeppelin floats", t_start_ms=1000, t_end_ms=2000,
            confidence=0.7, confidence_kind="model_score",
            evidence=[(served, "support")], run_id=run,
        )
        out = build_dossier(
            store, question="what floats?", at=1500, token_budget=2000
        )
        content = out["content"]
        for needle in (
            "[SVAF map]", "duration", "video:", "audio:", "chapters",
            "Intro", "shots:", "cuts/min", "signals:", "black=", "freeze=",
            "silence=", "loudness=", "text:", "subtitles=",
            "local_transcript=not_run", "coverage:", "visual", "audio",
            "known:", "claims=1", "observations=4", f"obs#{obs_id}",
            "a red zeppelin", "A red zeppelin floats", "[visual]",
            "question: what floats?", "at:", "next:", "svaf_frames",
            "svaf_audio", "svaf_record", "preset: brief",
        ):
            assert needle in content, f"missing {needle!r} in dossier:\n{content}"
        assert isinstance(out["dossier"], dict)
        assert out["dossier"]["gaps"]

        focused = build_dossier(store, focus=(0, 3000), token_budget=3000)
        focus_content = focused["content"]
        assert "focus" in focus_content.lower()
        assert f"obs#{obs_id}" in focus_content
        assert "ending credits" not in focus_content

        rich = build_dossier(store, token_budget=3000, preset="rich")
        assert "hello" in rich["content"]
        assert "transcript" in rich["content"].lower()

        rich_focus = build_dossier(
            store, focus=(0, 3000), token_budget=3000, preset="rich"
        )
        assert "hello" in rich_focus["content"]
        assert "later words" not in rich_focus["content"]
        assert "transcript" in rich_focus["content"].lower()

        small = build_dossier(store, token_budget=50)
        assert len(small["content"]) <= 200
    finally:
        store.close()


def svaf_protocol_evidence_ref(start_ms=1500, end_ms=2000, frame_ms=1600):
    from svaf_store import EvidenceRef

    return EvidenceRef(
        modality="speech", t_start_ms=start_ms, t_end_ms=end_ms,
        frame_ms=frame_ms, params={"text": "hello"},
    )


def test_map_validation_errors(tmp_path):
    with pytest.raises(ProtocolError) as exc:
        map_index(tmp_path / "missing.svaf", run_id=1)
    assert exc.value.code == "not_found"
    with pytest.raises(ProtocolError) as exc:
        open_source(str(tmp_path / "missing.svaf"))
    assert exc.value.code == "not_found"

    index = tmp_path / "idx.svaf"
    store = SVAFStore.create(index, source_path="x.mp4", duration_ms=9000)
    try:
        run = store.create_run(profile="protocol", config={})
        store.finish_run(run, "ready")
    finally:
        store.close()
    with pytest.raises(ProtocolError) as exc:
        map_index(index, run_id=999)
    assert exc.value.code == "not_found"
    with pytest.raises(ProtocolError) as exc:
        map_index(index, run_id=run, preset="huge")
    assert exc.value.code == "invalid"
    with pytest.raises(ProtocolError) as exc:
        map_index(index, run_id=run, focus=(3000, 1000))
    assert exc.value.code == "invalid"
    with pytest.raises(ProtocolError) as exc:
        map_index(index, run_id=run, focus="00:03-00:01")
    assert exc.value.code == "invalid"


@needs_ffmpeg
def test_open_source_reuses_index_and_mints_runs(tmp_path, sample_video):
    r1 = _open(tmp_path, sample_video, perceiver="deepseek-v4.1-flash")
    r2 = _open(tmp_path, sample_video, perceiver="other")
    assert r1["created"] is True and r2["created"] is False
    assert r1["index"] == r2["index"] and r1["run_id"] != r2["run_id"]
    assert r1["shots"] >= 2 and r1["has_audio"] is False
    reopened = _open(tmp_path, r1["index"], perceiver="x")
    assert reopened["created"] is False
    assert reopened["run_id"] not in (r1["run_id"], r2["run_id"])
    with pytest.raises(ProtocolError) as exc:
        open_source(str(tmp_path / "nope.svaf"))
    assert exc.value.code == "not_found"


@needs_ffmpeg
def test_open_source_run_id_reuses_existing_and_mints_unknown(
    tmp_path, sample_video
):
    first = _open(tmp_path, sample_video, perceiver="m1")
    reused = _open(
        tmp_path, sample_video, run_id=first["run_id"], perceiver="other"
    )
    assert reused["run_id"] == first["run_id"]
    assert reused["perceiver"] == "m1"
    fresh = _open(
        tmp_path, sample_video, run_id=999_999, perceiver="m2"
    )
    assert fresh["run_id"] not in (first["run_id"], reused["run_id"])
    assert fresh["perceiver"] == "m2"
    fresh_index = _open(
        tmp_path, first["index"], run_id=999_999, perceiver="m3"
    )
    assert fresh_index["run_id"] not in (
        first["run_id"], reused["run_id"], fresh["run_id"]
    )
    for bad in ("not-an-int", 1.5, True):
        with pytest.raises(ProtocolError) as exc:
            _open(tmp_path, sample_video, run_id=bad)
        assert exc.value.code == "invalid"


@needs_ffmpeg
def test_map_brief_returns_dossier_and_digest_images(tmp_path):
    gen = tmp_path / "gen"; generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    out = svaf_protocol.map_index(r["index"], run_id=r["run_id"], token_budget=800)
    assert len(out["content"]) <= 800 * 4 + 80
    for needle in ("duration", "shots", "coverage", "next:", "svaf_frames"):
        assert needle in out["content"]
    kinds = {img["kind"] for img in out["images"]}
    assert "sheet" in kinds and "waveform" in kinds
    assert all(Path(img["path"]).is_file() for img in out["images"])
    assert all(img["evidence_id"].startswith("se_") for img in out["images"])
    store = SVAFStore.open(Path(r["index"]))
    try:
        served = store.served_evidence_for_run(r["run_id"])
        assert any(s["kind"] == "sheet" and s["samples"] for s in served)
    finally:
        store.close()
    assert out["coverage"]["visual"]["ratio"] < 0.5  # sheet exposure is partial only


@needs_ffmpeg
def test_map_focus_and_rich_preset(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    focus = svaf_protocol.map_index(r["index"], run_id=r["run_id"], focus=(0, 3000))
    assert "focus" in focus["content"].lower()
    focus_str = svaf_protocol.map_index(
        r["index"], run_id=r["run_id"], focus="00:00-00:03"
    )
    assert "focus" in focus_str["content"].lower()
    assert focus["images"] and all(
        img["kind"] in ("sheet", "waveform") for img in focus["images"]
    )
    rich = svaf_protocol.map_index(r["index"], run_id=r["run_id"], preset="rich")
    assert rich["preset"] == "rich" and rich["images"]
    with pytest.raises(ProtocolError):
        svaf_protocol.map_index(r["index"], run_id=r["run_id"], preset="huge")


@needs_ffmpeg
def test_map_charges_scout_media_budget(tmp_path):
    gen = tmp_path / "gen"; generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    store = SVAFStore.open(Path(r["index"]))
    try:
        capped = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {"media_items": 1}, "segment": {}},
        )
        store.scout_add_segments(capped, [(0, 9000)])
        claim = store.scout_claim_segment(
            capped, worker_id="w1", mode="external", perceiver="m1"
        )
        assert claim is not None
        with pytest.raises(BudgetExhausted) as exc:
            svaf_protocol.map_index(r["index"], run_id=claim["run_id"])
        assert exc.value.code == "budget_exhausted"
        assert store.served_evidence_for_run(claim["run_id"]) == []

        roomy = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {"media_items": 5}, "segment": {}},
        )
        store.scout_add_segments(roomy, [(0, 9000)])
        ok_claim = store.scout_claim_segment(
            roomy, worker_id="w2", mode="external", perceiver="m1"
        )
        assert ok_claim is not None
    finally:
        store.close()
    out = svaf_protocol.map_index(r["index"], run_id=ok_claim["run_id"])
    assert len(out["images"]) == 2
    store = SVAFStore.open(Path(r["index"]))
    try:
        usage = store.scout_get_job(roomy)["stats"]["usage"]
        assert usage == {"media_items": 2}
    finally:
        store.close()


@needs_ffmpeg
def test_map_focus_budget_matches_served_items(tmp_path):
    gen = tmp_path / "gen"; generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    store = SVAFStore.open(Path(r["index"]))
    try:
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {"media_items": 5}, "segment": {}},
        )
        store.scout_add_segments(job, [(0, 3000)])
        claim = store.scout_claim_segment(
            job, worker_id="w1", mode="external", perceiver="m1"
        )
        assert claim is not None
    finally:
        store.close()
    out = svaf_protocol.map_index(
        r["index"], run_id=claim["run_id"], focus=(0, 3000)
    )
    assert out["images"]
    store = SVAFStore.open(Path(r["index"]))
    try:
        served = store.served_evidence_for_run(claim["run_id"])
        usage = store.scout_get_job(job)["stats"]["usage"]
        assert len(served) == len(out["images"])
        assert usage == {"media_items": len(out["images"])}
    finally:
        store.close()


def test_map_focus_no_media_produced_charges_nothing(tmp_path, monkeypatch):
    index = tmp_path / "nomedia.svaf"
    store = SVAFStore.create(index, source_path="x.mp4", duration_ms=9000)
    try:
        store.set_meta("digest_json", json.dumps(_minimal_digest()))
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {"media_items": 1}, "segment": {}},
        )
        store.scout_add_segments(job, [(0, 3000)])
        claim = store.scout_claim_segment(
            job, worker_id="w1", mode="external", perceiver="m1"
        )
        assert claim is not None
    finally:
        store.close()
    monkeypatch.setattr(
        svaf_protocol, "build_overview_sheet", lambda *a, **k: []
    )
    out = svaf_protocol.map_index(
        index, run_id=claim["run_id"], focus=(0, 3000)
    )
    assert out["images"] == []
    store = SVAFStore.open(index)
    try:
        assert store.served_evidence_for_run(claim["run_id"]) == []
        assert store.scout_get_job(job)["stats"]["usage"] == {}
    finally:
        store.close()
