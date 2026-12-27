import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V4_MODULES = [
    "svaf_digest",
    "svaf_protocol",
    "svaf_scout",
    "svaf_model",
    "svaf_runner",
    "svaf_eval_v4",
]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_readme_documents_v4_two_systems():
    text = _read("README.md")
    lowered = text.lower()
    assert "model-as-perceiver" in lowered
    assert "Release-v4.3.0" in text
    for needle in [
        "svaf_open",
        "svaf_scout_start",
        "/v1/read",
        "/v1/scout",
        "/v1/jobs/",
        "SVAF_MODEL_BASE_URL",
        "SVAF_MODEL_API_KEY",
        "SVAF_MODEL_SCOUT",
        "svaf run",
        "svaf protocol",
        "skills/svaf-scout/SKILL.md",
        "38 tools",
        "docs/MODEL-AS-PERCEIVER.md",
        "docs/SVAF-RUNNER.md",
        "docs/EVAL-v4.md",
        "docs/CODE-VIDEO.md",
    ]:
        assert needle in text, needle


def test_mcp_doc_lists_v4_canonical_tools():
    text = _read("docs/MCP.md")
    for needle in ["svaf_open", "svaf_scout_claim", "svaf_perceive_window", "/v1/"]:
        assert needle in text, needle


def test_architecture_doc_lists_v4_modules_and_schema():
    text = _read("docs/ARCHITECTURE.md")
    for needle in [
        "svaf_digest.py",
        "svaf_protocol.py",
        "svaf_scout.py",
        "svaf_model.py",
        "svaf_runner.py",
        "svaf_eval_v4.py",
        "served_evidence",
        "scout_jobs",
        "scout_segments",
    ]:
        assert needle in text, needle


def test_changelog_has_4_3_0_section_on_top():
    text = _read("CHANGELOG.md")
    match = re.search(r"^## (\S+)", text, re.MULTILINE)
    assert match is not None
    assert match.group(1) == "4.3.0"
    assert text.index("## 4.3.0") < text.index("## 4.2.0")


def test_release_notes_exist():
    assert (ROOT / "docs" / "RELEASE-v4.0.0.md").is_file()


def test_codevideo_doc_is_linked_and_present():
    assert "docs/CODE-VIDEO.md" in _read("README.md")
    doc = _read("docs/CODE-VIDEO.md")
    for needle in [
        "video-code-studio",
        "skills/video-code-studio",
        "svaf_codevideo.py",
        "svaf codevideo analyze",
        "svaf_codevideo_analyze",
        "svaf_codevideo_search",
        "7121f95bd0263069c0042e6fc35d5059f602c75e",
    ]:
        assert needle in doc, needle
    assert "Code-video forensics" in _read("docs/MCP.md")
    assert "svaf_codevideo.py" in _read("docs/ARCHITECTURE.md")


def test_pyproject_version_and_v4_modules():
    data = tomllib.loads(_read("pyproject.toml"))
    assert data["project"]["version"] == "4.3.0"
    py_modules = data["tool"]["setuptools"]["py-modules"]
    for module in V4_MODULES + ["svaf_codevideo", "svaf_e2e"]:
        assert module in py_modules, module


def test_full_pipeline_doc_is_linked_and_present():
    assert "docs/FULL-PIPELINE.md" in _read("README.md")
    assert "svaf pipeline" in _read("README.md")
    doc = _read("docs/FULL-PIPELINE.md")
    for needle in [
        "svaf pipeline",
        "svaf-pipeline/1",
        "svaf_e2e.py",
        "pipeline.json",
        "svaf_pipeline",
        "acquire",
        "ingest-v2",
        "codevideo",
    ]:
        assert needle in doc, needle


def test_package_and_plugin_versions_are_4_3_0():
    assert json.loads(_read("package.json"))["version"] == "4.3.0"
    assert json.loads(_read("dive-plugin.json"))["version"] == "4.3.0"
    assert "image: svaf:4.3.0" in _read("docker-compose.yml")


def test_mcp_server_reports_4_3_0():
    assert 'version="4.3.0"' in _read("python/svaf_mcp_server.py")


def test_productization_doc_is_v4():
    text = _read("docs/PRODUCTIZATION.md")
    for needle in ["v4.3.0", "System A", "System B", "svaf protocol", "svaf run", "38", "458"]:
        assert needle in text, needle
    for stale in ["v3.1.0", "192 tests", "canonical LLM surface is `svaf_read`"]:
        assert stale not in text, stale


def test_readme_has_no_stale_wave_one_claim():
    text = _read("README.md")
    assert "Wave 1 is storage + v1 bridge only" not in text


def test_v4_performance_report_is_linked_and_present():
    assert "docs/V4-PERFORMANCE.md" in _read("README.md")
    report = _read("docs/V4-PERFORMANCE.md")
    for needle in ["svaf_bench_v4.py", "open_cold", "map_brief", "map_rich", "frames_points", "Limitations"]:
        assert needle in report, needle
