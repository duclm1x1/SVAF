import json
from pathlib import Path

from svaf_visual_bench import score
from test_graph import _store


def test_visual_score_uses_cited_answers(tmp_path):
    questions = tmp_path / "questions.json"
    questions.write_text(json.dumps({
        "questions": [
            {
                "at": "12:35",
                "question": "What does the slide show?",
                "expected": ["launch plan"],
            },
            {
                "at": "12:35",
                "question": "Who ships on Friday?",
                "expected": ["prototype"],
            },
        ],
    }), encoding="utf-8")
    store = _store(tmp_path)
    path = store.db_path
    store.close()

    result = score(str(path), str(questions))

    assert result["count"] == 2
    assert result["accuracy"] == 1.0
    assert result["mrr"] >= 0.75


def test_visual_fixture_has_twenty_questions():
    fixture = (
        Path(__file__).parent / "fixtures" / "visual_qa_20.json"
    )
    data = json.loads(fixture.read_text(encoding="utf-8"))

    assert len(data["questions"]) == 20
    assert all(
        item["at"] and item["question"] and item["expected"]
        for item in data["questions"]
    )
