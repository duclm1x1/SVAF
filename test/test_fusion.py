import json
from pathlib import Path

import svaf_fusion_bench
from test_graph import _store


def _questions(tmp_path, required):
    path = tmp_path / "fusion.json"
    path.write_text(json.dumps({
        "questions": [{
            "at": "00:35",
            "question": "What is shown, said, on screen, and heard?",
            "required": required,
        }],
    }), encoding="utf-8")
    return path


def test_fusion_fixture_has_ten_four_channel_questions():
    path = (
        Path(__file__).parent / "fixtures" / "fusion_qa_10.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = data["questions"]

    assert len(questions) == 10
    assert all(
        {item["channel"] for item in question["required"]}
        == {"speech", "visual", "text", "audio"}
        for question in questions
    )
    assert all(question["at"] and question["question"] for question in questions)


def test_nasa_fusion_fixture_has_ten_four_channel_questions():
    path = (
        Path(__file__).parent / "fixtures" / "fusion_nasa_10.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = data["questions"]

    assert len(questions) == 10
    assert all(
        {item["channel"] for item in question["required"]}
        == {"speech", "visual", "text", "audio"}
        for question in questions
    )


def test_fusion_score_requires_every_channel(tmp_path, monkeypatch):
    required = [
        {"channel": "visual", "any": ["clothing store"]},
        {"channel": "speech", "any": ["prep work"]},
        {"channel": "text", "any": ["HOSTAGE"]},
        {"channel": "audio", "any": ["music"]},
    ]
    questions = _questions(tmp_path, required)
    store = _store(tmp_path)
    path = store.db_path
    store.close()

    monkeypatch.setattr(
        svaf_fusion_bench, "query",
        lambda *_args, **_kwargs: {
            "claims": [
                {"text": "A clothing store with mannequins.",
                 "citations": [{"modality": "visual"}]},
                {"text": "Let's do the prep work first.",
                 "citations": [{"modality": "speech"}]},
                {"text": "On-screen text: HOSTAGE",
                 "citations": [{"modality": "text"}]},
                {"text": "Music", "citations": [{"modality": "audio"}]},
            ],
            "retrieved": [],
            "answer": "fused",
        },
    )

    result = svaf_fusion_bench.score(str(path), str(questions))

    assert result["accuracy"] == 1.0
    assert result["channel_recall"] == 1.0


def test_fusion_missing_sound_is_partial(tmp_path, monkeypatch):
    required = [
        {"channel": "visual", "any": ["clothing store"]},
        {"channel": "speech", "any": ["prep work"]},
        {"channel": "text", "any": ["HOSTAGE"]},
        {"channel": "audio", "any": ["music"]},
    ]
    questions = _questions(tmp_path, required)
    store = _store(tmp_path)
    path = store.db_path
    store.close()

    monkeypatch.setattr(
        svaf_fusion_bench, "query",
        lambda *_args, **_kwargs: {
            "claims": [
                {"text": "A clothing store with mannequins.",
                 "citations": [{"modality": "visual"}]},
                {"text": "Let's do the prep work first.",
                 "citations": [{"modality": "speech"}]},
                {"text": "On-screen text: HOSTAGE",
                 "citations": [{"modality": "text"}]},
            ],
            "retrieved": [],
            "answer": "fused",
        },
    )

    result = svaf_fusion_bench.score(str(path), str(questions))

    assert result["accuracy"] == 0.0
    assert result["channel_recall"] == 0.75
    assert result["rows"][0]["missing"] == ["audio"]
