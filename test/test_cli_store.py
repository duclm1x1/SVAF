import json

import svaf_cli


def _run(capsys, argv):
    code = svaf_cli.main(argv)
    out = capsys.readouterr().out.strip().splitlines()
    return code, json.loads(out[-1]) if out else None


def test_store_import_info_coverage_export(tmp_path, capsys, svaf_doc):
    src = tmp_path / "in.svaf.json"
    src.write_text(json.dumps(svaf_doc, ensure_ascii=False), encoding="utf-8")
    db = tmp_path / "out.svaf"

    code, imported = _run(capsys, ["store-import", str(src), str(db)])
    assert code == 0
    assert imported["status"] == "success"
    assert imported["schema_version"] == 2

    code, info = _run(capsys, ["store-info", str(db)])
    assert code == 0
    assert info["schema_version"] == 2
    assert info["counts"]["intervals"] == 3
    assert info["coverage"]["text"]["ratio"] is not None

    code, coverage = _run(capsys, ["store-coverage", str(db), "--layer", "text"])
    assert code == 0
    assert "summary" in coverage and "gaps" in coverage

    out = tmp_path / "roundtrip.svaf.json"
    code, exported = _run(capsys, ["store-export", str(db), str(out)])
    assert code == 0
    assert exported["status"] == "success"
    assert json.loads(out.read_text(encoding="utf-8")) == svaf_doc


def test_store_info_missing_db_is_json_error(tmp_path, capsys):
    code, result = _run(capsys, ["store-info", str(tmp_path / "missing.svaf")])
    assert code != 0
    assert result["status"] == "error"


def test_store_info_corrupt_db_is_json_error(tmp_path, capsys):
    db = tmp_path / "bad.svaf"
    db.write_bytes(b"not sqlite")
    code, result = _run(capsys, ["store-info", str(db)])
    assert code != 0
    assert result["status"] == "error"
