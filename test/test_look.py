from pathlib import Path

from svaf_look import look_frames
from svaf_store import EvidenceRef, SVAFStore


def _video_store(tmp_path, sample_video):
    store = SVAFStore.create(
        tmp_path / "look.svaf",
        source_path=str(sample_video),
        duration_ms=9000,
    )
    run = store.create_run(profile="test", config={})
    interval = store.add_interval(0, 9000, run_id=run, kind="scene")
    store.add_observation(
        interval,
        media_id=store.media_id, run_id=run,
        raw_t_start_ms=2500, raw_t_end_ms=3200,
        modality="speech", kind="word",
        payload={"text": "The prototype ships on Friday."},
        confidence=0.9, confidence_kind="model_score",
        extractor="test", extractor_version="1",
        evidence=[EvidenceRef(
            modality="speech", t_start_ms=2500, t_end_ms=3200
        )],
    )
    store.add_coverage_segment(
        run_id=run, layer="speech", t_start_ms=0, t_end_ms=9000,
        status="complete",
    )
    store.finish_run(run, "ready")
    return store


def test_look_extracts_frames_and_claims(tmp_path, sample_video):
    store = _video_store(tmp_path, sample_video)
    try:
        result = look_frames(
            store, "00:03", window_ms=1000, frames=2,
            output_dir=tmp_path / "look",
        )
    finally:
        store.close()

    assert len(result["frames"]) == 2
    assert all(Path(frame["path"]).is_file() for frame in result["frames"])
    assert result["claims"]
    assert result["at"] == "00:03.000"


def test_look_spawns_one_decoder(tmp_path, sample_video, monkeypatch):
    import svaf_look
    import svaf_scan

    store = _video_store(tmp_path, sample_video)
    calls = []
    real_popen = svaf_scan.subprocess.Popen

    def counting_popen(*args, **kwargs):
        calls.append(args[0] if args else kwargs.get("args"))
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(svaf_scan.subprocess, "Popen", counting_popen)
    monkeypatch.setattr(
        svaf_look.subprocess, "run",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("per-frame spawn")),
    )
    try:
        result = look_frames(
            store, "00:03", window_ms=1000, frames=3,
            output_dir=tmp_path / "look3",
        )
    finally:
        store.close()

    assert len(result["frames"]) == 3
    assert all(Path(f["path"]).is_file() for f in result["frames"])
    assert len(calls) == 1


def test_look_clamps_timestamp_at_video_end(tmp_path, sample_video):
    store = _video_store(tmp_path, sample_video)
    try:
        result = look_frames(
            store, "00:09", window_ms=0, frames=1,
            output_dir=tmp_path / "look_end",
        )
    finally:
        store.close()
    assert len(result["frames"]) == 1
    assert 0 <= result["frames"][0]["t_ms"] < 9000
    assert Path(result["frames"][0]["path"]).is_file()
