import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "schemas"


def test_openai_and_gemini_schemas_are_present():
    openai = json.loads((ROOT / "svaf.openai.json").read_text(encoding="utf-8"))
    gemini = json.loads((ROOT / "svaf.gemini.json").read_text(encoding="utf-8"))

    names = {item["function"]["name"] for item in openai}
    assert len(names) == 15
    assert "svaf_read" in names
    assert "svaf_ingest" in names
    assert {
        item["name"] for item in gemini["functionDeclarations"]
    } == names
