import json
import shutil
from pathlib import Path

import pytest

from gen_synthetic import generate
import svaf_protocol
from svaf_protocol import BudgetExhausted, ProtocolError
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


def _open(tmp_path, video, **kw):
    return svaf_protocol.open_source(str(video), output_dir=tmp_path, **kw)


def _scout_job_with_budget(index_path: Path, *, segment: dict, job: dict) -> str:
    store = SVAFStore.open(Path(index_path))
    try:
        job_id = store.scout_create_job(
            mode="external",
            preset="brief",
            layers=["visual"],
            granularity={"visual": "shots@1"},
            plan={},
            budget={"job": dict(job), "segment": dict(segment)},
        )
        store.scout_add_segments(job_id, [(0, 9000)])
        return job_id
    finally:
        store.close()


def _claim_for(index_path: Path, job_id: str) -> dict:
    store = SVAFStore.open(Path(index_path))
    try:
        claim = store.scout_claim_segment(
            job_id, worker_id="w1", mode="external", perceiver="m1"
        )
        assert claim is not None
        return claim
    finally:
        store.close()


@needs_ffmpeg
def test_serve_frames_single_points_and_sheet(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    out = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=["00:03", 4500]
    )
    assert len(out["items"]) == 2
    assert all(
        Path(i["path"]).is_file() and i["kind"] == "frame" for i in out["items"]
    )
    assert [i["t_start_ms"] for i in out["items"]] == [3000, 4500]
    assert all(
        i["mime"] == "image/jpeg"
        and i["grain"] == "point"
        and i["samples"] == [i["t_start_ms"]]
        and i["t_end_ms"] == i["t_start_ms"]
        and i["evidence_id"].startswith("se_")
        for i in out["items"]
    )
    sheet = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], spans=[(0, 6000)], mode="sheet", count=2,
    )
    assert len(sheet["items"]) == 1 and sheet["items"][0]["kind"] == "sheet"
    item = sheet["items"][0]
    assert len(item["samples"]) == 2
    assert item["samples"] == [1500, 4500]
    assert item["t_start_ms"] == 1500 and item["t_end_ms"] == 4500
    assert item["grain"] == "sampled"
    assert Path(item["path"]).is_file()
    assert Path(item["path"]).name == "sheet_1500_4500_1.jpg"
    store = SVAFStore.open(Path(r["index"]))
    try:
        served = store.served_evidence_for_run(r["run_id"])
        assert any(row["kind"] == "frame" and row["grain"] == "point" for row in served)
        assert any(row["kind"] == "sheet" and row["grain"] == "sampled" for row in served)
    finally:
        store.close()
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_frames(
            r["index"], run_id=r["run_id"], points=[], mode="weird"
        )


@needs_ffmpeg
def test_serve_frames_clamps_and_validates_caps(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    frames = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], spans=[(0, 6000)], count=3
    )
    assert [i["t_start_ms"] for i in frames["items"]] == [1000, 3000, 5000]
    clamped = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=[-500, 4500]
    )
    assert [i["t_start_ms"] for i in clamped["items"]] == [0, 4500]
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_frames(r["index"], run_id=r["run_id"])
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_frames(
            r["index"], run_id=r["run_id"], points=list(range(25))
        )
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_frames(
            r["index"],
            run_id=r["run_id"],
            spans=[(0, 6000)],
            count=65,
            mode="sheet",
        )
    with pytest.raises(ProtocolError) as exc:
        svaf_protocol.serve_frames(r["index"], run_id=999_999, points=[1000])
    assert exc.value.code == "not_found"


@needs_ffmpeg
def test_serve_frames_sheet_registers_only_rendered_samples(
    tmp_path, sample_video
):
    r = _open(tmp_path, sample_video, perceiver="m1")
    out = svaf_protocol.serve_frames(
        r["index"], run_id=r["run_id"], points=[3000, 8999], mode="sheet"
    )
    assert len(out["items"]) == 1
    item = out["items"][0]
    assert item["samples"] == [3000]
    assert (item["t_start_ms"], item["t_end_ms"]) == (3000, 3000)
    assert Path(item["path"]).is_file()
    assert Path(item["path"]).name == "sheet_3000_3000_1.jpg"
    store = SVAFStore.open(Path(r["index"]))
    try:
        served = store.served_evidence_for_run(r["run_id"])
        assert len(served) == 1
        assert served[0]["samples"] == [3000]
        assert (served[0]["t_start_ms"], served[0]["t_end_ms"]) == (3000, 3000)
        with store._lock:
            row = store._conn.execute(
                "SELECT samples_json FROM served_evidence WHERE id = ?",
                (item["evidence_id"],),
            ).fetchone()
        assert row is not None
        assert json.loads(row["samples_json"]) == [3000]
    finally:
        store.close()


@needs_ffmpeg
def test_serve_frames_sheet_failure_does_not_charge(
    tmp_path, sample_video, monkeypatch
):
    r = _open(tmp_path, sample_video, perceiver="m1")
    job = _scout_job_with_budget(
        Path(r["index"]), segment={"media_items": 1}, job={"media_items": 5}
    )
    claim = _claim_for(Path(r["index"]), job)
    served_dir = Path(r["index"]).parent / f"{Path(r['index']).stem}.served"
    run_dir = served_dir / f"run_{claim['run_id']}"

    def boom(*_args, **_kwargs):
        raise RuntimeError("sheet build failed")

    monkeypatch.setattr(svaf_protocol, "build_overview_sheet", boom)
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_frames(
            r["index"], run_id=claim["run_id"], points=[3000, 4500], mode="sheet"
        )
    store = SVAFStore.open(Path(r["index"]))
    try:
        assert store.scout_get_job(job)["stats"]["usage"] == {}
        assert store.served_evidence_for_run(claim["run_id"]) == []
    finally:
        store.close()
    assert not run_dir.exists()

    monkeypatch.setattr(
        svaf_protocol, "build_overview_sheet", lambda *_a, **_k: ([], [])
    )
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_frames(
            r["index"], run_id=claim["run_id"], points=[3000, 4500], mode="sheet"
        )
    store = SVAFStore.open(Path(r["index"]))
    try:
        assert store.scout_get_job(job)["stats"]["usage"] == {}
        assert store.served_evidence_for_run(claim["run_id"]) == []
    finally:
        store.close()
    assert not run_dir.exists()


@needs_ffmpeg
def test_serve_frames_budget_exhausted(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="m1")
    job = _scout_job_with_budget(
        Path(r["index"]), segment={"media_items": 1}, job={"media_items": 5}
    )
    claim = _claim_for(Path(r["index"]), job)
    with pytest.raises(BudgetExhausted):
        svaf_protocol.serve_frames(
            r["index"], run_id=claim["run_id"], points=[1000, 2000, 3000],
        )
    store = SVAFStore.open(Path(r["index"]))
    try:
        assert store.served_evidence_for_run(claim["run_id"]) == []
        assert store.scout_get_job(job)["stats"]["usage"] == {}
    finally:
        store.close()
    served_dir = Path(r["index"]).parent / f"{Path(r['index']).stem}.served"
    assert not (served_dir / f"run_{claim['run_id']}").exists()


@needs_ffmpeg
def test_serve_audio_ok_and_audio_less(tmp_path, sample_video):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    out = svaf_protocol.serve_audio(
        r["index"], run_id=r["run_id"], spans=[(3000, 4000)]
    )
    item = out["items"][0]
    assert item["kind"] == "audio" and item["grain"] == "continuous"
    assert item["t_start_ms"] == 3000 and item["t_end_ms"] == 4000
    assert item["mime"] == "audio/wav"
    assert Path(item["path"]).is_file() and Path(item["path"]).stat().st_size > 1000
    assert item["evidence_id"].startswith("se_")
    silent = _open(tmp_path / "s", sample_video, perceiver="m1")
    with pytest.raises(ProtocolError) as exc:
        svaf_protocol.serve_audio(
            silent["index"], run_id=silent["run_id"], spans=[(0, 1000)]
        )
    assert exc.value.code == "no_audio"
    with pytest.raises(ProtocolError) as exc:
        svaf_protocol.serve_audio(
            r["index"],
            run_id=r["run_id"],
            spans=[(0, 2000), (2000, 4000), (4000, 6000)],
            max_seconds=4,
        )
    assert exc.value.code == "invalid"


@needs_ffmpeg
def test_serve_audio_at_window_clipping_and_budget(tmp_path):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="m1")
    clip = svaf_protocol.serve_audio(
        r["index"], run_id=r["run_id"], at=4000, window_ms=500
    )
    item = clip["items"][0]
    assert (item["t_start_ms"], item["t_end_ms"]) == (3500, 4500)
    clipped = svaf_protocol.serve_audio(
        r["index"], run_id=r["run_id"], spans=[(8000, 20_000)]
    )
    assert (
        clipped["items"][0]["t_start_ms"], clipped["items"][0]["t_end_ms"]
    ) == (8000, 9000)
    store = SVAFStore.open(Path(r["index"]))
    try:
        served = store.served_evidence_for_run(r["run_id"])
        assert len(served) == 2
        assert all(row["kind"] == "audio" and row["layer"] == "audio" for row in served)
        assert all(row["grain"] == "continuous" and row["samples"] == [] for row in served)
    finally:
        store.close()
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_audio(r["index"], run_id=r["run_id"])
    with pytest.raises(ProtocolError):
        svaf_protocol.serve_audio(
            r["index"], run_id=r["run_id"], spans=[(4000, 1000)]
        )

    job = _scout_job_with_budget(
        Path(r["index"]), segment={"audio_ms": 500}, job={"audio_ms": 5000}
    )
    claim = _claim_for(Path(r["index"]), job)
    with pytest.raises(BudgetExhausted):
        svaf_protocol.serve_audio(
            r["index"], run_id=claim["run_id"], spans=[(0, 1000)]
        )
    store = SVAFStore.open(Path(r["index"]))
    try:
        assert store.served_evidence_for_run(claim["run_id"]) == []
        assert store.scout_get_job(job)["stats"]["usage"] == {}
    finally:
        store.close()


def test_search_index_returns_hits_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("SVAF_VECTOR", "off")
    index = tmp_path / "search.svaf"
    store = SVAFStore.create(index, source_path="x.mp4", duration_ms=9000)
    try:
        run = store.create_run(profile="protocol", config={"perceiver": "m1"})
        store.finish_run(run, "ready")
        served = store.add_served_evidence(
            run_id=run, kind="frame", layer="visual", t_start_ms=1500,
            t_end_ms=1500, grain="point", samples=[1500], bytes_sha256="f1",
        )
        store.add_observation(
            None, media_id=store.media_id, run_id=run,
            raw_t_start_ms=1500, raw_t_end_ms=1500, modality="visual",
            kind="description", payload={"text": "a red zeppelin floats"},
            confidence=0.6, confidence_kind="model_score",
            extractor="perceiver", extractor_version="1",
            time_precision="point", evidence_ids=[served],
        )
    finally:
        store.close()

    out = svaf_protocol.search_index(index, "zeppelin", top_k=5)
    assert out["query"] == "zeppelin" and out["at_ms"] is None
    hit = next(h for h in out["hits"] if "zeppelin" in h["text"].lower())
    assert hit["t_start_ms"] == 1500 and hit["t_end_ms"] == 1500
    assert hit["modality"] == "visual"
    empty = svaf_protocol.search_index(index, "nothingmatchesthis")
    assert empty["hits"] == []
    with pytest.raises(ProtocolError) as exc:
        svaf_protocol.search_index(index, "   ")
    assert exc.value.code == "invalid"
    with pytest.raises(ProtocolError):
        svaf_protocol.search_index(index, "zeppelin", at="not-a-time")
