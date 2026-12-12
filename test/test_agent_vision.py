import json
import shutil
from pathlib import Path

import pytest

from gen_synthetic import generate
import svaf_ingest
from svaf_agent_vision import (
    load_vision_replay,
    write_vision_manifest,
)
from svaf_extract import detect_shots
from svaf_store import SVAFStore

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_manifest_extracts_interior_frames(tmp_path):
    generate(tmp_path, duration_ms=9000)
    media = tmp_path / "synthetic.mp4"
    shots = detect_shots(media, 9000)

    manifest_path = write_vision_manifest(
        media, [(s.start_ms, s.end_ms) for s in shots], tmp_path,
        duration_ms=9000, frames_per_shot=2,
    )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["version"] == 1
    assert len(manifest["frames"]) == len(shots) * 2
    for frame, shot in zip(
        manifest["frames"], [shot for shot in shots for _ in range(2)]
    ):
        assert frame["path"]
        assert (tmp_path / "synthetic.vision_frames").is_dir()
        assert frame["shot_start_ms"] <= frame["t_ms"] <= frame["shot_end_ms"]
    assert all(Path(frame["path"]).is_file() for frame in manifest["frames"])


def test_load_replay_normalizes_and_rejects_empty(tmp_path):
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({
        "model": "agent-x",
        "frames": [{
            "t_ms": 1000,
            "description": "  a blue slide  ",
            "tags": "slide",
            "onscreen_text": ["SCENE ONE"],
            "motion_intensity": 2,
        }],
    }), encoding="utf-8")

    loaded = load_vision_replay(replay)

    assert loaded.model == "agent-x"
    assert loaded.frames[0]["description"] == "a blue slide"
    assert loaded.frames[0]["tags"] == ["slide"]
    assert loaded.frames[0]["onscreen_text"] == ["SCENE ONE"]
    assert loaded.frames[0]["motion_intensity"] == 1.0

    replay.write_text(json.dumps({"frames": [{"t_ms": 0}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="description"):
        load_vision_replay(replay)


@needs_ffmpeg
def test_ingest_consumes_agent_replay_without_api(tmp_path, monkeypatch):
    generate(tmp_path, duration_ms=9000)
    import svaf_pipeline

    async def must_not_run(*_a, **_k):
        raise AssertionError("replay must not call the vision API")

    monkeypatch.setattr(svaf_pipeline, "run_vision_layer", must_not_run)
    monkeypatch.setattr(svaf_ingest, "transcribe_words", lambda *_a, **_k: [])
    monkeypatch.setattr(
        svaf_ingest, "ocr_shot",
        lambda _path, shot, frames=1: [{
            "t_ms": shot.start_ms + 100, "text": "OCR", "confidence": 0.9,
            "engine": "fake", "bbox": None,
        }],
    )
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({
        "model": "deepseek-v4.1-flash-1017",
        "frames": [
            {"t_ms": 1000, "description": "blue slide",
             "tags": ["slide"], "onscreen_text": ["SCENE ONE"],
             "motion_intensity": 0.1},
            {"t_ms": 7500, "description": "orange slide",
             "tags": ["slide"], "onscreen_text": [], "motion_intensity": 0.0},
        ],
    }), encoding="utf-8")

    result = svaf_ingest.ingest_v2(
        str(tmp_path / "synthetic.mp4"), tmp_path / "out",
        profile="balanced", vision_replay=replay,
    )

    assert result["vision_provider"] == "agent-replay"
    assert result["vision_frames"] == 2
    assert result["coverage"]["visual"]["partial_sampled_ms"] > 0
    assert result["coverage"]["visual"]["missing_ms"] > 0
    with SVAFStore.open(result["svaf_path"]) as store:
        visual = store.observations(modality="visual")
        assert len(visual) == 2
        assert visual[0]["payload"]["provider"] == "agent-replay"
        assert visual[0]["payload"]["description"] == "blue slide"
        assert visual[0]["model"] == "deepseek-v4.1-flash-1017"
        store.verify()


def test_apply_replay_to_existing_store_is_idempotent(tmp_path):
    from test_graph import _store
    from svaf_agent_vision import apply_vision_replay

    store = _store(tmp_path)
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({
        "model": "agent-test",
        "frames": [
            {"t_ms": 1000, "description": "frame one",
             "tags": [], "onscreen_text": [], "motion_intensity": 0.0},
            {"t_ms": 8000, "description": "frame two",
             "tags": [], "onscreen_text": [], "motion_intensity": 0.0},
        ],
    }), encoding="utf-8")

    first = apply_vision_replay(store, replay)
    second = apply_vision_replay(store, replay)

    assert first["frames_applied"] == 2
    assert second["frames_applied"] == 2
    assert len(store.observations(modality="visual")) == 3  # truth + 2
    assert first["coverage"]["partial_sampled_ms"] > 0
    assert first["verification"]["ok"] is True
    store.close()
