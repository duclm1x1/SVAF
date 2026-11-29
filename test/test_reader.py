from svaf_reader import SVAFReader


def test_metadata_and_repr(svaf_file):
    reader = SVAFReader(str(svaf_file))

    assert reader.duration_ms == 9000
    assert reader.duration_str == "00:00:09"
    assert reader.token_count > 0
    assert reader.manifest["language_detected"] == "en"
    assert "events=3" in repr(reader)


def test_seek_returns_event_active_at_timestamp(svaf_file):
    reader = SVAFReader(str(svaf_file))

    assert reader.seek(0)["t_start"] == 0
    assert reader.seek(3999)["t_start"] == 0
    assert reader.seek(4000)["t_start"] == 4000
    assert reader.seek(8999)["t_start"] == 8000
    assert reader.seek(9000)["t_start"] == 8000
    assert reader.seek(-1)["t_start"] == 0


def test_scene_at_returns_nearest_scene(svaf_file):
    reader = SVAFReader(str(svaf_file))

    assert reader.scene_at(3900)["t_start"] == 4000
    assert reader.scene_at(0)["t_start"] == 0


def test_search_matches_visual_tags(svaf_file):
    reader = SVAFReader(str(svaf_file))

    matches = reader.search("combat")
    assert len(matches) == 1
    assert matches[0]["t_start"] == 4000


def test_search_transcript_matches_speech(svaf_file):
    reader = SVAFReader(str(svaf_file))

    matches = reader.search_transcript("hero")
    assert len(matches) == 1
    assert matches[0]["t_start"] == 0


def test_search_text_matches_onscreen_text(svaf_file):
    reader = SVAFReader(str(svaf_file))

    matches = reader.search_text("tdee")
    assert len(matches) == 1
    assert matches[0]["t_start"] == 0
    assert reader.search_text("missing") == []


def test_search_text_matches_vision_onscreen_text(svaf_file):
    reader = SVAFReader(str(svaf_file))

    matches = reader.search_text("hero card")
    assert len(matches) == 1
    assert matches[0]["t_start"] == 0


def test_summarize_and_to_prompt_include_content(svaf_file):
    reader = SVAFReader(str(svaf_file))

    summary = reader.summarize()
    assert "00:00:00" in summary
    assert "combat begins now" in summary

    prompt = reader.to_prompt()
    assert prompt.startswith("<video_content>")
    assert prompt.rstrip().endswith("</video_content>")
    assert "TDEE 2000" in prompt
    assert "tags: studio, product" in prompt


def test_empty_document_is_safe(tmp_path):
    path = tmp_path / "empty.svaf.json"
    path.write_text('{"source": {"duration_ms": 0}, "events": []}', encoding="utf-8")

    reader = SVAFReader(str(path))
    assert reader.seek(1234) is None
    assert reader.scene_at(1234) is None
    assert reader.summarize()
    assert reader.to_prompt()
