from pathlib import Path

from svaf_env import load_env


def test_load_env_reads_quotes_and_never_overrides(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n"
        "SVAF_TEST_NEW=value\n"
        "export SVAF_TEST_QUOTED=\"two words\"\n"
        "SVAF_TEST_EXISTING=file\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SVAF_TEST_NEW", raising=False)
    monkeypatch.delenv("SVAF_TEST_QUOTED", raising=False)
    monkeypatch.setenv("SVAF_TEST_EXISTING", "shell")

    applied = load_env()

    assert env_file.resolve() in applied
    assert environ("SVAF_TEST_NEW") == "value"
    assert environ("SVAF_TEST_QUOTED") == "two words"
    assert environ("SVAF_TEST_EXISTING") == "shell"


def test_env_file_override(tmp_path, monkeypatch):
    env_file = Path(tmp_path) / "custom.env"
    env_file.write_text("SVAF_TEST_CUSTOM=ok\n", encoding="utf-8")
    monkeypatch.setenv("SVAF_ENV_FILE", str(env_file))
    monkeypatch.delenv("SVAF_TEST_CUSTOM", raising=False)

    applied = load_env()

    assert applied == [env_file.resolve()]
    assert environ("SVAF_TEST_CUSTOM") == "ok"


def environ(name: str) -> str | None:
    import os

    return os.environ.get(name)
