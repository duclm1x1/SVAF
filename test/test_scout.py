import json
import shutil
from pathlib import Path

import pytest

from gen_synthetic import generate
import svaf_protocol
import svaf_scout
from svaf_protocol import ProtocolError
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)

_MINIMAL_DIGEST = {
    "version": 1,
    "duration_ms": 9000,
    "probe": {"video": [{"codec": "h264"}], "audio": []},
    "shots": {
        "n": 3,
        "cuts_per_min": 13.33,
        "items": [[0, 3000], [3000, 6000], [6000, 9000]],
    },
    "artifacts": {"overview_sheets": [], "waveform": None},
}


def _open(tmp_path, video, **kw):
    return svaf_protocol.open_source(str(video), output_dir=tmp_path, **kw)


def _manual_index(tmp_path, *, digest=None, name="manual.svaf"):
    digest = digest or _MINIMAL_DIGEST
    index = tmp_path / name
    store = SVAFStore.create(
        index, source_path="x.mp4", duration_ms=int(digest["duration_ms"])
    )
    try:
        store.set_meta("digest_json", json.dumps(digest))
    finally:
        store.close()
    return index


def _assert_covers(segments, duration_ms):
    assert segments
    assert segments[0][0] == 0
    assert segments[-1][1] == duration_ms
    for start, end in segments:
        assert end > start
    for prev, nxt in zip(segments, segments[1:]):
        assert prev[1] == nxt[0]


def test_plan_segments_covers_timeline_and_groups_shots():
    shots = [(0, 3000), (3000, 6000), (6000, 9000), (9000, 12000)]
    segs = svaf_scout.plan_segments(shots, 12000, min_ms=6000, max_ms=12000)
    assert segs == [(0, 6000), (6000, 12000)]
    assert svaf_scout.plan_segments([], 130000) == [
        (0, 60000), (60000, 120000), (120000, 130000),
    ]
    one = svaf_scout.plan_segments([(0, 130000)], 130000)
    assert one == [(0, 130000)]


def test_plan_segments_long_shot_clamps_and_empty():
    segs = svaf_scout.plan_segments([(0, 30000), (30000, 130000)], 130000)
    assert segs == [(0, 30000), (30000, 130000)]
    _assert_covers(segs, 130000)
    clamped = svaf_scout.plan_segments(
        [(0, 3000), (3000, 9000)], 8000, min_ms=6000, max_ms=12000
    )
    assert clamped == [(0, 8000)]
    _assert_covers(clamped, 8000)
    assert svaf_scout.plan_segments([], 0) == []
    assert svaf_scout.plan_segments([(0, 3000)], 0) == []


def test_start_job_defaults_budget_and_segments(tmp_path):
    index = _manual_index(tmp_path)
    job = svaf_scout.start_job(index)
    assert job["status"] == "success" and job["job_id"].startswith("sj_")
    assert job["mode"] == "external" and job["preset"] == "brief"
    assert job["layers"] == ["visual"]
    assert job["granularity"] == {"visual": "shots@1"}
    assert job["budget"] == {
        "job": svaf_scout.DEFAULT_JOB_BUDGET,
        "segment": svaf_scout.DEFAULT_SEGMENT_BUDGET,
    }
    assert job["segments"] == [{
        "segment_id": f"{job['job_id']}:000",
        "t_start_ms": 0,
        "t_end_ms": 9000,
    }]
    store = SVAFStore.open(index)
    try:
        got = store.scout_get_job(job["job_id"])
        assert got["mode"] == "external" and got["preset"] == "brief"
        assert got["layers"] == ["visual"]
        assert got["granularity"] == {"visual": "shots@1"}
        assert got["plan"] == {
            "preset": "brief",
            "layers": ["visual"],
            "granularity": {"visual": "shots@1"},
            "shots": 3,
        }
        assert got["budget"] == job["budget"]
    finally:
        store.close()


def test_start_job_explicit_options_and_budget_merge(tmp_path):
    index = _manual_index(tmp_path)
    job = svaf_scout.start_job(
        index,
        mode="runner",
        preset="rich",
        layers=["visual", "text"],
        granularity={"visual": "shots@1"},
        segments=[[0, 3000], (3000, 9000)],
        budget={"job": {"rounds": 2}, "segment": {"media_items": 1}},
    )
    assert job["mode"] == "runner" and job["preset"] == "rich"
    assert job["layers"] == ["visual", "text"]
    assert job["granularity"] == {"visual": "shots@1", "text": "shots@1"}
    assert job["budget"]["job"] == {
        **svaf_scout.DEFAULT_JOB_BUDGET, "rounds": 2,
    }
    assert job["budget"]["segment"] == {
        **svaf_scout.DEFAULT_SEGMENT_BUDGET, "media_items": 1,
    }
    assert [(s["t_start_ms"], s["t_end_ms"]) for s in job["segments"]] == [
        (0, 3000), (3000, 9000),
    ]


def test_start_job_audio_layer_follows_digest_probe(tmp_path):
    digest = {
        **_MINIMAL_DIGEST,
        "probe": {
            "video": [{"codec": "h264"}],
            "audio": [{"codec": "aac", "channels": 1, "sample_rate": 16000}],
        },
    }
    index = _manual_index(tmp_path, digest=digest)
    job = svaf_scout.start_job(index)
    assert job["layers"] == ["visual", "audio"]
    assert job["granularity"] == {
        "visual": "shots@1", "audio": "continuous",
    }


def test_start_job_rejects_invalid_inputs(tmp_path):
    index = _manual_index(tmp_path)
    cases = [
        {"mode": "bogus"},
        {"preset": "huge"},
        {"layers": ["bogus"]},
        {"layers": []},
        {"layers": ["audio"]},
        {"segments": [(0, 0)]},
        {"segments": [(0, 9001)]},
        {"segments": [(-1, 100)]},
        {"segments": "bogus"},
    ]
    for kwargs in cases:
        with pytest.raises(ProtocolError) as exc:
            svaf_scout.start_job(index, **kwargs)
        assert exc.value.code == "invalid", kwargs
    with pytest.raises(ProtocolError) as exc:
        svaf_scout.start_job(tmp_path / "missing.svaf")
    assert exc.value.code == "not_found"


def test_unknown_job_raises_not_found(tmp_path):
    index = _manual_index(tmp_path)
    with pytest.raises(ProtocolError) as exc:
        svaf_scout.claim_segment(index, "sj_missing", worker_id="w1")
    assert exc.value.code == "not_found"
    with pytest.raises(ProtocolError) as exc:
        svaf_scout.finish_segment(index, "sj_missing", "sj_missing:000")
    assert exc.value.code == "not_found"
    with pytest.raises(ProtocolError) as exc:
        svaf_scout.job_status(index, "sj_missing")
    assert exc.value.code == "not_found"


@needs_ffmpeg
def test_external_scout_start_claim_finish_done_and_partial(
    tmp_path, sample_video
):
    r = _open(tmp_path, sample_video, perceiver="driver")
    job = svaf_scout.start_job(
        r["index"], mode="external", budget={"segment": {"media_items": 8}}
    )
    assert job["layers"] == ["visual"] and job["granularity"]["visual"] == "shots@1"
    assert job["budget"]["segment"]["media_items"] == 8
    c = svaf_scout.claim_segment(
        r["index"], job["job_id"], worker_id="w1", perceiver="m1"
    )
    assert c and c["run_id"] and c["segment_map"]["content"]
    assert c["job_id"] == job["job_id"] and c["mode"] == "external"
    assert c["preset"] == "brief" and c["layers"] == ["visual"]
    assert c["budget"]["job"]["rounds"] == 40
    assert c["segment"]["status"] == "claimed"

    with pytest.raises(ProtocolError) as exc:
        svaf_scout.finish_segment(
            r["index"], job["job_id"], c["segment"]["segment_id"],
            status="bogus",
        )
    assert exc.value.code == "invalid"
    with pytest.raises(ProtocolError) as exc:
        svaf_scout.finish_segment(r["index"], job["job_id"], "missing:000")
    assert exc.value.code == "not_found"

    # finish done without coverage -> coerced partial
    fin = svaf_scout.finish_segment(
        r["index"], job["job_id"], c["segment"]["segment_id"], status="done"
    )
    assert fin["coerced"] is True and fin["segment"]["status"] == "partial"
    assert fin["reason"] == "planned layers incomplete: visual"
    assert fin["job_status"] == "partial"

    # cover the segment with frames + a cover note, then finish done
    job2 = svaf_scout.start_job(r["index"], mode="external", segments="all")
    c2 = svaf_scout.claim_segment(
        r["index"], job2["job_id"], worker_id="w2", perceiver="m1"
    )
    a, b = c2["segment"]["t_start_ms"], c2["segment"]["t_end_ms"]
    store = SVAFStore.open(Path(r["index"]))
    try:
        dig = json.loads(store.meta["digest_json"])
    finally:
        store.close()
    mids = [
        int((s[0] + s[1]) / 2)
        for s in dig["shots"]["items"]
        if s[1] > a and s[0] < b
    ]
    frames = svaf_protocol.serve_frames(
        r["index"], run_id=c2["run_id"], points=mids
    )["items"]
    svaf_protocol.record_observations(
        r["index"], run_id=c2["run_id"],
        observations=[{
            "evidence_ids": [i["evidence_id"] for i in frames],
            "modality": "visual", "kind": "cover", "layer": "visual",
            "t_start_ms": a, "t_end_ms": b, "text": "seen",
        }],
    )
    fin2 = svaf_scout.finish_segment(
        r["index"], job2["job_id"], c2["segment"]["segment_id"], status="done"
    )
    assert fin2["coerced"] is False and fin2["segment"]["status"] == "done"
    assert fin2["reason"] is None and fin2["job_status"] == "done"
    st = svaf_scout.job_status(r["index"], job2["job_id"])
    assert st["progress"]["done"] >= 1
    assert st["progress"] == {
        "queued": 0, "claimed": 0, "done": 1, "partial": 0, "failed": 0,
    }
    assert st["coverage"]["visual"]["complete_ratio"] == 1.0
    assert st["job"]["status"] == "done"


@needs_ffmpeg
def test_scout_mode_exclusivity(tmp_path, sample_video):
    r = _open(tmp_path, sample_video, perceiver="driver")
    external = svaf_scout.start_job(r["index"], mode="external")
    runner = svaf_scout.start_job(r["index"], mode="runner")
    store = SVAFStore.open(Path(r["index"]))
    try:
        assert store.scout_claim_segment(
            external["job_id"], worker_id="w", mode="runner"
        ) is None
        assert store.scout_claim_segment(
            runner["job_id"], worker_id="w", mode="external"
        ) is None
    finally:
        store.close()
    assert svaf_scout.claim_segment(
        r["index"], runner["job_id"], worker_id="w"
    ) is None
    claimed = svaf_scout.claim_segment(
        r["index"], external["job_id"], worker_id="w"
    )
    assert claimed is not None
    # external helper never claims runner jobs; job_status still readable
    st = svaf_scout.job_status(r["index"], runner["job_id"])
    assert st["progress"]["queued"] >= 1
    assert st["coverage"]["visual"]["complete_ratio"] == 0.0


@needs_ffmpeg
def test_audio_job_requires_audio_coverage_for_done(tmp_path):
    gen = tmp_path / "gen"
    generate(gen, duration_ms=9000)
    r = _open(tmp_path, gen / "synthetic.mp4", perceiver="driver")
    job = svaf_scout.start_job(r["index"], mode="external")
    assert job["layers"] == ["visual", "audio"]
    assert job["granularity"] == {
        "visual": "shots@1", "audio": "continuous",
    }
    assert len(job["segments"]) == 1
    a, b = job["segments"][0]["t_start_ms"], job["segments"][0]["t_end_ms"]

    c = svaf_scout.claim_segment(
        r["index"], job["job_id"], worker_id="w1", perceiver="m1"
    )
    store = SVAFStore.open(Path(r["index"]))
    try:
        dig = json.loads(store.meta["digest_json"])
    finally:
        store.close()
    mids = [
        int((s[0] + s[1]) / 2)
        for s in dig["shots"]["items"]
        if s[1] > a and s[0] < b
    ]
    frames = svaf_protocol.serve_frames(
        r["index"], run_id=c["run_id"], points=mids
    )["items"]
    svaf_protocol.record_observations(
        r["index"], run_id=c["run_id"],
        observations=[{
            "evidence_ids": [i["evidence_id"] for i in frames],
            "modality": "visual", "kind": "cover", "layer": "visual",
            "t_start_ms": a, "t_end_ms": b, "text": "seen",
        }],
    )
    fin = svaf_scout.finish_segment(
        r["index"], job["job_id"], c["segment"]["segment_id"], status="done"
    )
    assert fin["coerced"] is True and fin["segment"]["status"] == "partial"
    assert fin["reason"] == "planned layers incomplete: audio"

    # full coverage: visual frames + audio clip + both cover notes
    job2 = svaf_scout.start_job(r["index"], mode="external")
    c2 = svaf_scout.claim_segment(
        r["index"], job2["job_id"], worker_id="w2", perceiver="m1"
    )
    a2 = c2["segment"]["t_start_ms"]
    b2 = c2["segment"]["t_end_ms"]
    mids2 = [
        int((s[0] + s[1]) / 2)
        for s in dig["shots"]["items"]
        if s[1] > a2 and s[0] < b2
    ]
    frames2 = svaf_protocol.serve_frames(
        r["index"], run_id=c2["run_id"], points=mids2
    )["items"]
    clips = svaf_protocol.serve_audio(
        r["index"], run_id=c2["run_id"], spans=[(a2, b2)]
    )["items"]
    assert clips
    svaf_protocol.record_observations(
        r["index"], run_id=c2["run_id"],
        observations=[
            {
                "evidence_ids": [i["evidence_id"] for i in frames2],
                "modality": "visual", "kind": "cover", "layer": "visual",
                "t_start_ms": a2, "t_end_ms": b2, "text": "seen",
            },
            {
                "evidence_ids": [i["evidence_id"] for i in clips],
                "modality": "audio", "kind": "cover", "layer": "audio",
                "t_start_ms": a2, "t_end_ms": b2, "text": "heard",
            },
        ],
    )
    fin2 = svaf_scout.finish_segment(
        r["index"], job2["job_id"], c2["segment"]["segment_id"], status="done"
    )
    assert fin2["coerced"] is False and fin2["segment"]["status"] == "done"
    st = svaf_scout.job_status(r["index"], job2["job_id"])
    assert st["coverage"]["visual"]["complete_ratio"] == 1.0
    assert st["coverage"]["audio"]["complete_ratio"] == 1.0
