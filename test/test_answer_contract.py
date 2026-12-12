import json
from pathlib import Path

import pytest

from svaf_answer import answer_at, format_timestamp, parse_timestamp
from svaf_store import EvidenceRef, SVAFStore

FIXTURE = Path(__file__).parent / "fixtures" / "truth_1235.json"


def _build_truth(tmp_path):
    truth = json.loads(FIXTURE.read_text(encoding="utf-8"))
    store = SVAFStore.create(
        tmp_path / "truth.svaf",
        source_path="truth_1235",
        duration_ms=truth["duration_ms"],
    )
    run = store.create_run(profile="truth", config={})
    interval = store.add_interval(
        0, truth["duration_ms"], run_id=run, kind="scene"
    )
    for item in truth["observations"]:
        start = item["t_start_ms"]
        end = item["t_end_ms"]
        store.add_observation(
            interval,
            media_id=store.media_id, run_id=run,
            raw_t_start_ms=start, raw_t_end_ms=end,
            modality=item["modality"], kind=item["kind"],
            payload=item["payload"],
            confidence=item.get("confidence", 0.9),
            confidence_kind="model_score",
            extractor="truth", extractor_version="1",
            time_precision="point" if start == end else "range",
            evidence=[EvidenceRef(
                modality=item["modality"], t_start_ms=start, t_end_ms=end
            )],
        )
    store.add_coverage_segments([
        {**segment, "run_id": run} for segment in truth["coverage"]
    ])
    store.finish_run(run, "ready")
    return store, truth


def test_parse_and_format_timestamp():
    assert parse_timestamp("12:35") == 755000
    assert parse_timestamp("00:12:35.250") == 755250
    assert parse_timestamp("755000") == 755000
    assert parse_timestamp("12.5s") == 12500
    assert format_timestamp(755000) == "12:35.000"


def test_answer_at_1235_cites_exact_quote_observation_and_coverage(tmp_path):
    store, truth = _build_truth(tmp_path)

    result = answer_at(
        store.db_path, "12:35", question=truth["question"]
    )

    assert result["status"] == "answered"
    assert result["at"] == "12:35.000"
    assert truth["expect"]["quote"] in result["answer"]
    speech = next(claim for claim in result["claims"] if claim["kind"] == "speech")
    assert speech["text"] == truth["expect"]["quote"]
    assert isinstance(speech["observation_id"], int)
    assert speech["observation_ids"]
    assert speech["evidence"]
    assert result["coverage"]["layers"]["speech"]["ratio"] == 1.0
    assert result["gaps"] == []
    store.close()


def test_answer_at_includes_sound_event(tmp_path):
    store, _ = _build_truth(tmp_path)
    run = store._resolve_run_id()
    store.add_observation(
        None,
        media_id=store.media_id, run_id=run,
        raw_t_start_ms=755000, raw_t_end_ms=756000,
        modality="audio", kind="sound_event",
        payload={"label": "Gunshot, gunfire", "score": 0.9},
        confidence=0.9, confidence_kind="model_score",
        extractor="test", extractor_version="1",
        evidence=[EvidenceRef(
            modality="audio", t_start_ms=755000, t_end_ms=756000
        )],
    )
    store.add_coverage_segment(
        run_id=run, layer="audio", t_start_ms=720000, t_end_ms=780000,
        status="complete",
    )

    result = answer_at(store.db_path, "12:35")

    audio = next(
        claim for claim in result["claims"] if claim["kind"] == "audio"
    )
    assert audio["text"] == "Gunshot, gunfire"
    assert audio["evidence"][0]["modality"] == "audio"
    assert 'Sound: "Gunshot, gunfire"' in result["answer"]
    store.close()


def test_answer_at_gap_is_unknown_and_reports_gap(tmp_path):
    store, truth = _build_truth(tmp_path)

    result = answer_at(store.db_path, truth["expect"]["gap_at"])

    assert result["status"] == "unknown"
    assert result["answer"] == "unknown"
    assert result["claims"] == []
    gap = next(
        item for item in result["gaps"]
        if item["layer"] == "speech"
        and item["t_start_ms"] == truth["expect"]["gap_start_ms"]
    )
    assert gap["t_end_ms"] == truth["expect"]["gap_end_ms"]
    assert gap["status"] == "missing"
    store.close()


def test_answer_unknown_outside_coverage(tmp_path):
    store, _ = _build_truth(tmp_path)

    result = answer_at(store.db_path, "13:30")

    assert result["status"] == "unknown"
    assert result["claims"] == []
    assert result["coverage"]["layers"]["speech"]["ratio"] == 0.0
    store.close()


def test_answer_accepts_v1_projection(tmp_path):
    store, truth = _build_truth(tmp_path)
    projection = store.export_v1_json(tmp_path / "truth.svaf.json")
    store.close()

    result = answer_at(projection, "12:35")

    assert result["status"] in ("answered", "partial")
    assert result["claims"]
    assert result["claims"][0]["observation_id"] is not None


def test_cli_answer_emits_one_json_document(tmp_path, capsys):
    import svaf_cli

    store, truth = _build_truth(tmp_path)
    code = svaf_cli.main(["answer", str(store.db_path), "12:35"])
    captured = capsys.readouterr()
    store.close()

    assert code == 0
    result = json.loads(captured.out)
    assert result["status"] == "answered"
    assert truth["expect"]["quote"] in result["answer"]
