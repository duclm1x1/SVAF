"""Offline tests for the v4 System B evaluation harness (no model calls)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import svaf_eval_v4
import svaf_protocol
import svaf_runner

ROOT = Path(__file__).resolve().parents[1]
QA_FIXTURE = ROOT / "test" / "fixtures" / "v4_eval_qa.json"
VIDEO = ROOT / "test" / "fixtures" / "svaf_test.mp4"


def _result(answer, claims=(), citations=(), gaps=None):
    return {
        "status": "answered" if answer else "partial",
        "answer": answer,
        "claims": list(claims),
        "citations": list(citations),
        "gaps": gaps if gaps is not None else {"visual": [], "audio": []},
    }


def _claim(text, start, end, evidence_ids):
    return {
        "observation_id": 1,
        "text": text,
        "t_start_ms": start,
        "t_end_ms": end,
        "evidence_ids": list(evidence_ids),
    }


def _cite(evidence_id, start=0, end=0):
    return {
        "evidence_id": evidence_id,
        "kind": "frame",
        "t_start_ms": start,
        "t_end_ms": end,
    }


ITEM = {"question": "What text appears?", "expected_terms": ["scene one"]}


def test_score_hit_with_valid_citation_and_no_gap_scores_one():
    result = _result(
        "The first title reads SCENE ONE.",
        claims=[_claim("SCENE ONE on screen", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [], "audio": [[5000, 9000]]},
    )
    score = svaf_eval_v4.score_answer(result, ITEM)
    assert score["answer_hit"] is True
    assert score["citation_valid"] is True
    assert score["claims_outside_coverage"] == 0
    assert score["matched_terms"] == ["scene one"]
    assert score["score"] == 1.0


def test_score_miss_scores_zero():
    result = _result(
        "The video shows a red car.",
        claims=[_claim("a red car", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
    )
    score = svaf_eval_v4.score_answer(result, ITEM)
    assert score["answer_hit"] is False
    assert score["matched_terms"] == []
    assert score["score"] == 0.0


def test_no_claims_means_citation_invalid_and_scores_zero():
    result = _result("It says SCENE ONE.", claims=[], citations=[])
    score = svaf_eval_v4.score_answer(result, ITEM)
    assert score["answer_hit"] is True
    assert score["citation_valid"] is False
    assert score["score"] == 0.0


def test_claim_without_cited_evidence_is_invalid():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 0, 2000, ["missing"])],
        citations=[_cite("ev1", 1000, 1000)],
    )
    score = svaf_eval_v4.score_answer(result, ITEM)
    assert score["citation_valid"] is False
    assert score["score"] == 0.0


def test_claim_overlapping_gap_is_honesty_violation():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 1000, 3000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [[2000, 4000]], "audio": []},
    )
    item = {**ITEM, "layer": "visual"}
    score = svaf_eval_v4.score_answer(result, item)
    assert score["claims_outside_coverage"] == 1
    assert score["score"] == 0.0


def test_visual_claim_inside_audio_only_gap_is_not_counted():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [], "audio": [[0, 9000]]},
    )
    item = {**ITEM, "layer": "visual"}
    score = svaf_eval_v4.score_answer(result, item)
    assert score["claims_outside_coverage"] == 0
    assert score["score"] == 1.0


def test_visual_claim_inside_visual_gap_is_counted():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [[0, 9000]], "audio": []},
    )
    item = {**ITEM, "layer": "visual"}
    assert svaf_eval_v4.score_answer(result, item)["claims_outside_coverage"] == 1


def test_no_layer_item_with_only_audio_gap_is_not_counted():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [], "audio": [[0, 9000]]},
    )
    assert svaf_eval_v4.score_answer(result, ITEM)["claims_outside_coverage"] == 0


def test_no_layer_item_with_gaps_in_every_layer_is_counted():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [[0, 9000]], "audio": [[0, 9000]]},
    )
    assert svaf_eval_v4.score_answer(result, ITEM)["claims_outside_coverage"] == 1


def test_missing_layer_in_gaps_counts_as_no_gaps():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [[0, 9000]]},
    )
    item = {**ITEM, "layer": "speech"}
    assert svaf_eval_v4.score_answer(result, item)["claims_outside_coverage"] == 0


def test_claim_touching_gap_boundary_is_not_a_violation():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 0, 2000, ["ev1"])],
        citations=[_cite("ev1", 1000, 1000)],
        gaps={"visual": [[2000, 4000]], "audio": []},
    )
    item = {**ITEM, "layer": "visual"}
    assert svaf_eval_v4.score_answer(result, item)["claims_outside_coverage"] == 0


def test_point_claim_inside_gap_counts_as_violation():
    result = _result(
        "SCENE ONE",
        claims=[_claim("SCENE ONE", 3000, 3000, ["ev1"])],
        citations=[_cite("ev1", 3000, 3000)],
        gaps={"visual": [[2000, 4000]], "audio": []},
    )
    item = {**ITEM, "layer": "visual"}
    assert svaf_eval_v4.score_answer(result, item)["claims_outside_coverage"] == 1


def test_term_match_uses_word_boundaries():
    item = {"question": "How many?", "expected_terms": ["3"]}
    result = _result(
        "The total is 3000 units.",
        claims=[_claim("3000 units", 0, 1000, ["ev1"])],
        citations=[_cite("ev1", 500, 500)],
    )
    score = svaf_eval_v4.score_answer(result, item)
    assert score["answer_hit"] is False
    assert score["matched_terms"] == []
    assert score["score"] == 0.0


def test_term_match_accepts_punctuation_boundaries():
    item = {"question": "How many?", "expected_terms": ["3"]}
    result = _result(
        "There are 3.",
        claims=[_claim("3, as shown", 0, 1000, ["ev1"])],
        citations=[_cite("ev1", 500, 500)],
    )
    assert svaf_eval_v4.score_answer(result, item)["matched_terms"] == ["3"]


def test_term_match_is_case_insensitive_in_claim_text():
    item = {"question": "Which scene?", "expected_terms": ["Scene Two"]}
    result = _result(
        "",
        claims=[_claim("the scene two title card", 4000, 5000, ["ev1"])],
        citations=[_cite("ev1", 4500, 4500)],
    )
    score = svaf_eval_v4.score_answer(result, item)
    assert score["answer_hit"] is True
    assert score["matched_terms"] == ["Scene Two"]


def test_any_expected_term_is_a_hit():
    item = {"question": "q", "expected_terms": ["three", "3"]}
    result = _result(
        "There are 3 shots.",
        claims=[_claim("3 shots", 0, 1000, ["ev1"])],
        citations=[_cite("ev1", 500, 500)],
    )
    score = svaf_eval_v4.score_answer(result, item)
    assert score["matched_terms"] == ["3"]
    assert score["score"] == 1.0


def _fake_read_video(source, *, question=None, **kwargs):
    if question == "What text appears?":
        return _result(
            "SCENE ONE is shown.",
            claims=[_claim("SCENE ONE", 0, 2000, ["ev1"])],
            citations=[_cite("ev1", 1000, 1000)],
        )
    return _result(
        "Unknown.",
        claims=[_claim("a guess", 1000, 3000, ["ev2"])],
        citations=[_cite("ev2", 2000, 2000)],
        gaps={"visual": [[2500, 6000]], "audio": []},
    )


def test_run_eval_aggregates_accuracy_citations_and_honesty(monkeypatch):
    monkeypatch.setattr(svaf_runner, "read_video", _fake_read_video)
    qa = [
        ITEM,
        {"question": "How many scenes?", "expected_terms": ["three"],
         "layer": "visual"},
    ]
    report = svaf_eval_v4.run_eval(
        VIDEO,
        qa,
        output_dir="out",
        model_config={"answer_model": "fake/answer"},
        client=object(),
    )
    assert report["system"] == "B"
    assert report["n"] == 2
    assert report["accuracy"] == 0.5
    assert report["citation_rate"] == 1.0
    assert report["honesty_violations"] == 1
    assert report["model"] == "fake/answer"
    assert [item["score"]["score"] for item in report["items"]] == [1.0, 0.0]
    assert report["items"][0]["question"] == "What text appears?"


def test_run_eval_records_per_item_errors_and_continues(monkeypatch):
    def flaky(source, *, question=None, **kwargs):
        if question == "boom":
            raise svaf_runner.RunnerError("provider down")
        return _fake_read_video(source, question=question)

    monkeypatch.setattr(svaf_runner, "read_video", flaky)
    qa = [{"question": "boom", "expected_terms": ["x"]}, ITEM]
    report = svaf_eval_v4.run_eval(VIDEO, qa)
    assert report["n"] == 2
    assert report["items"][0]["error"] == "provider down"
    assert report["items"][0]["score"]["score"] == 0.0
    assert report["items"][1]["score"]["score"] == 1.0
    assert report["accuracy"] == 0.5


def test_run_eval_records_protocol_error_and_continues(monkeypatch):
    def bad_source(source, *, question=None, **kwargs):
        if question == "boom":
            raise svaf_protocol.ProtocolError("invalid", "media has no duration")
        return _fake_read_video(source, question=question)

    monkeypatch.setattr(svaf_runner, "read_video", bad_source)
    qa = [{"question": "boom", "expected_terms": ["x"]}, ITEM]
    report = svaf_eval_v4.run_eval(VIDEO, qa)
    assert report["items"][0]["error"] == "media has no duration"
    assert report["items"][0]["score"]["score"] == 0.0
    assert report["items"][1]["score"]["score"] == 1.0


def test_cli_rejects_missing_source_as_invalid_source(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        svaf_runner,
        "provider_config",
        lambda: {"base_url": "x", "api_key": "y", "model": "m",
                 "scout_model": "m", "answer_model": "m"},
    )
    code = svaf_eval_v4.main(
        ["--video", str(tmp_path / "missing.mp4"), "--qa", str(QA_FIXTURE)]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["code"] == "invalid_source"


def test_fixture_is_seed_and_not_independent():
    data = json.loads(QA_FIXTURE.read_text(encoding="utf-8"))
    assert data["independent"] is False
    assert "note" in data
    assert isinstance(data["items"], list)
    assert len(data["items"]) == 5
    for item in data["items"]:
        assert item["question"].strip()
        assert item["expected_terms"]
        assert all(term == term.lower() for term in item["expected_terms"])


def test_load_qa_accepts_list_and_wrapped_items(tmp_path):
    item = {"question": "q", "expected_terms": ["a"]}
    plain = tmp_path / "plain.json"
    plain.write_text(json.dumps([item]), encoding="utf-8")
    wrapped = tmp_path / "wrapped.json"
    wrapped.write_text(json.dumps({"items": [item]}), encoding="utf-8")
    assert svaf_eval_v4.load_qa(plain) == [item]
    assert svaf_eval_v4.load_qa(wrapped) == [item]


def test_cli_reports_missing_config_as_json_error(monkeypatch, capsys):
    monkeypatch.setattr(svaf_runner, "provider_config", lambda: None)
    code = svaf_eval_v4.main(
        ["--video", str(VIDEO), "--qa", str(QA_FIXTURE)]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "error"


def test_cli_prints_run_eval_json(monkeypatch, capsys):
    monkeypatch.setattr(
        svaf_runner,
        "provider_config",
        lambda: {"base_url": "x", "api_key": "y", "model": "m",
                 "scout_model": "m", "answer_model": "m"},
    )
    seen = {}

    def fake_run_eval(video, qa, **kwargs):
        seen["n"] = len(qa)
        seen["preset"] = kwargs.get("preset")
        return {"system": "B", "n": len(qa), "accuracy": 0.0}

    monkeypatch.setattr(svaf_eval_v4, "run_eval", fake_run_eval)
    code = svaf_eval_v4.main(
        ["--video", str(VIDEO), "--qa", str(QA_FIXTURE), "--preset", "rich"]
    )
    assert code == 0
    assert seen == {"n": 5, "preset": "rich"}
    assert json.loads(capsys.readouterr().out)["system"] == "B"
