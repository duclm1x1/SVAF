import json
import shutil

import pytest

import svaf_cli
from svaf_converter import find_cached_svaf


def _write_doc(path, source_input):
    path.write_text(
        json.dumps(
            {
                "svaf_version": "1.1",
                "source": {"input": source_input, "duration_ms": 9000},
                "events": [],
            }
        ),
        encoding="utf-8",
    )


def test_finds_doc_by_normalized_source_identity(tmp_path, sample_video):
    doc = tmp_path / "legacy-name.svaf.json"
    _write_doc(doc, str(sample_video.resolve()))

    relative_input = sample_video.relative_to(sample_video.parents[2])
    found = find_cached_svaf(str(relative_input), output_dir=tmp_path)

    assert found == doc


def test_finds_doc_written_by_converter_name(tmp_path, sample_video):
    doc = tmp_path / "svaf_test.svaf.json"
    _write_doc(doc, str(sample_video.resolve()))

    found = find_cached_svaf(str(sample_video), output_dir=tmp_path)

    assert found == doc


def test_does_not_return_same_filename_for_different_source(tmp_path, sample_video):
    doc = tmp_path / "svaf_test.svaf.json"
    _write_doc(doc, "some other source")

    assert find_cached_svaf(str(sample_video), output_dir=tmp_path) is None


def test_does_not_search_other_output_dirs(tmp_path, sample_video):
    other = tmp_path / "other"
    other.mkdir()
    _write_doc(other / "svaf_test.svaf.json", str(sample_video.resolve()))

    assert find_cached_svaf(str(sample_video), output_dir=tmp_path) is None


def test_missing_cache_returns_none(tmp_path, sample_video):
    assert find_cached_svaf(str(sample_video), output_dir=tmp_path) is None


needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="ffmpeg/ffprobe not on PATH",
)


@needs_ffmpeg
def test_cli_reuses_cache_with_custom_output_dir(tmp_path, monkeypatch, capsys, sample_video):
    monkeypatch.setattr(svaf_cli, "SVAF_DIR", tmp_path)
    argv = ["ingest", str(sample_video), "--skip-vision", "--output-dir", str(tmp_path)]

    assert svaf_cli.main(argv) == 0
    first = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert first["status"] == "success"

    assert svaf_cli.main(argv) == 0
    second = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert second["status"] == "cached"
    assert second["svaf_path"] == first["svaf_path"]

def test_truncated_json_is_not_a_cache_hit(tmp_path, sample_video):
    (tmp_path / "svaf_test.svaf.json").write_text("{", encoding="utf-8")

    assert find_cached_svaf(str(sample_video), output_dir=tmp_path) is None


def test_non_object_json_is_not_a_cache_hit(tmp_path, sample_video):
    (tmp_path / "svaf_test.svaf.json").write_text("[]", encoding="utf-8")

    assert find_cached_svaf(str(sample_video), output_dir=tmp_path) is None


def test_null_source_is_not_a_cache_hit(tmp_path, sample_video):
    (tmp_path / "svaf_test.svaf.json").write_text('{"source": null}', encoding="utf-8")

    assert find_cached_svaf(str(sample_video), output_dir=tmp_path) is None


def test_bad_candidate_does_not_hide_a_good_one(tmp_path, sample_video):
    (tmp_path / "a.svaf.json").write_text("[]", encoding="utf-8")
    _write_doc(tmp_path / "b.svaf.json", str(sample_video.resolve()))

    assert find_cached_svaf(str(sample_video), output_dir=tmp_path) == tmp_path / "b.svaf.json"


@needs_ffmpeg
def test_cli_ingest_survives_a_corrupt_cache(tmp_path, monkeypatch, capsys, sample_video):
    monkeypatch.setattr(svaf_cli, "SVAF_DIR", tmp_path)
    (tmp_path / "broken.svaf.json").write_text("[]", encoding="utf-8")

    code = svaf_cli.main(
        [
            "ingest",
            str(sample_video),
            "--skip-vision",
            "--output-dir",
            str(tmp_path),
        ]
    )
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    assert code == 0
    assert result["status"] == "success"
