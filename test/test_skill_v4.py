from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "svaf-scout" / "SKILL.md"
DOC = ROOT / "docs" / "MODEL-AS-PERCEIVER.md"

SKILL_TOOLS = [
    "svaf_open",
    "svaf_map",
    "svaf_frames",
    "svaf_audio",
    "svaf_record",
    "svaf_verify",
    "svaf_scout_start",
    "svaf_scout_claim",
    "svaf_scout_finish",
    "svaf_scout_status",
]

SKILL_KEYWORDS = [
    "name: svaf-scout",
    "description:",
    "Drive loop",
    "Scout subagent",
    "Coverage honesty",
    "Local fallback",
    "Budget discipline",
    "Citation format",
    "evidence_id",
    "cover",
    "partial",
    "gap",
    "granularity",
    "shots@1",
    "continuous",
]

DOC_TOOLS = SKILL_TOOLS + ["svaf_search"]

DOC_KEYWORDS = [
    "System A",
    "System B",
    "SVAF-RUNNER.md",
    "protocol",
    "coverage",
    "shots@1",
    "continuous",
    "partial",
    "rich",
    "EVAL-v4.md",
    "legacy",
]


def test_skill_and_doc_exist():
    assert SKILL.is_file()
    assert DOC.is_file()


def test_skill_has_frontmatter_tools_and_sections():
    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---")
    for keyword in SKILL_KEYWORDS:
        assert keyword in text, keyword
    for tool in SKILL_TOOLS:
        assert tool in text, tool


def test_doc_covers_protocol_surface():
    text = DOC.read_text(encoding="utf-8")
    for tool in DOC_TOOLS:
        assert tool in text, tool
    for keyword in DOC_KEYWORDS:
        assert keyword in text, keyword
    assert "svaf protocol" in text
