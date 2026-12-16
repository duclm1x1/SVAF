import svaf_ingest
import svaf_mcp_server
from svaf_prewarm import prewarm


def test_prewarm_respects_disabled_vector(monkeypatch):
    monkeypatch.setenv("SVAF_VECTOR", "off")

    result = prewarm()

    assert result["provider"] == "off"
    assert result["loaded"] is False


def test_background_ingest_job_records_result(monkeypatch):
    monkeypatch.setattr(
        svaf_ingest, "ingest_v2",
        lambda **_kwargs: {"status": "success", "svaf_path": "x.svaf"},
    )
    svaf_mcp_server._JOBS["job-test"] = {"job_id": "job-test", "status": "queued"}

    svaf_mcp_server._run_ingest_job("job-test", {"input_str": "x.mp4"})

    job = svaf_mcp_server._JOBS.pop("job-test")
    assert job["status"] == "completed"
    assert job["result"]["svaf_path"] == "x.svaf"
