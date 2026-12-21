import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "schemas"


V4_TOOLS = {
    "svaf_open",
    "svaf_map",
    "svaf_frames",
    "svaf_audio",
    "svaf_search",
    "svaf_record",
    "svaf_verify",
    "svaf_scout_start",
    "svaf_scout_claim",
    "svaf_scout_finish",
    "svaf_scout_status",
}


def test_openai_and_gemini_schemas_export_the_v4_canonical_tools():
    openai = json.loads((ROOT / "svaf.openai.json").read_text(encoding="utf-8"))
    gemini = json.loads((ROOT / "svaf.gemini.json").read_text(encoding="utf-8"))

    names = {item["function"]["name"] for item in openai}
    assert names == V4_TOOLS
    assert {item["name"] for item in gemini["functionDeclarations"]} == names
    assert len(openai) == len(V4_TOOLS)
