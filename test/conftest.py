import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON_DIR = ROOT / "python"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
for path in (ROOT, PYTHON_DIR, FIXTURES):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def svaf_doc() -> dict:
    return {
        "svaf_version": "1.1",
        "source": {
            "type": "local",
            "input": "fixture.mp4",
            "duration_ms": 9000,
            "format": "mp4",
        },
        "manifest": {
            "total_events": 3,
            "scenes": 3,
            "deltas": 0,
            "has_speech": True,
            "has_visual_descriptions": True,
            "has_onscreen_text": True,
            "language_detected": "en",
        },
        "index": [
            {"t": 0, "type": "scene", "offset": 0},
            {"t": 4000, "type": "scene", "offset": 1},
            {"t": 8000, "type": "scene", "offset": 2},
        ],
        "events": [
            {
                "t_start": 0,
                "t_end": 4000,
                "type": "scene",
                "visual": {
                    "description": "A presenter holds a product.",
                    "tags": ["studio", "product"],
                    "motion_intensity": 0.2,
                    "onscreen_text": ["HERO CARD"],
                },
                "audio": {"transcript": "hello hero, meet the product"},
                "text": {"onscreen": "TDEE 2000"},
            },
            {
                "t_start": 4000,
                "t_end": 8000,
                "type": "scene",
                "visual": {
                    "description": "Two fighters trade blows.",
                    "tags": ["combat", "action"],
                    "motion_intensity": 0.9,
                },
                "audio": {"transcript": "combat begins now"},
            },
            {"t_start": 8000, "t_end": 9000, "type": "scene"},
        ],
    }


@pytest.fixture
def svaf_file(tmp_path, svaf_doc) -> Path:
    path = tmp_path / "fixture.svaf.json"
    path.write_text(json.dumps(svaf_doc, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def sample_video() -> Path:
    video = FIXTURES / "svaf_test.mp4"
    if not video.exists():
        pytest.skip("test fixture video is missing")
    return video
