import json
import sqlite3
import threading
from pathlib import Path

import pytest

from svaf_store import SCHEMA_VERSION, SVAFStore, StoreError


def _store(tmp_path):
    store = SVAFStore.create(tmp_path / "v4.svaf", source_path="x.mp4", duration_ms=9000)
    return store


def test_schema_version_is_3_and_tables_exist(tmp_path):
    store = _store(tmp_path)
    try:
        assert SCHEMA_VERSION == 3
        assert store.schema_version == 3
        names = {r["name"] for r in store._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"served_evidence", "scout_jobs", "scout_segments"} <= names
    finally:
        store.close()


def test_v2_store_migrates_additively(tmp_path):
    store = _store(tmp_path)
    path = store.db_path
    with store._conn:
        for t in ("served_evidence", "scout_jobs", "scout_segments"):
            store._conn.execute(f"DROP TABLE {t}")
        store._conn.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
        store._conn.execute("PRAGMA user_version = 2")
    store.close()
    reopened = SVAFStore.open(path)
    try:
        assert reopened.schema_version == 3
        assert reopened.meta["schema_version"] == "3"
        assert reopened.media["duration_ms"] == 9000
        reopened.verify()
    finally:
        reopened.close()


def test_open_rejects_unknown_schema_version(tmp_path):
    store = _store(tmp_path)
    path = store.db_path
    with store._conn:
        store._conn.execute("PRAGMA user_version = 4")
    store.close()
    with pytest.raises(StoreError, match="unsupported schema version"):
        SVAFStore.open(path)


def test_v1_store_is_rejected(tmp_path):
    store = _store(tmp_path)
    path = store.db_path
    with store._conn:
        store._conn.execute("PRAGMA user_version = 1")
    store.close()
    with pytest.raises(StoreError, match="unsupported schema version"):
        SVAFStore.open(path)


def test_served_evidence_and_observation_links(tmp_path):
    store = _store(tmp_path)
    try:
        run = store.create_run(profile="protocol", config={"perceiver": "m1"})
        store.finish_run(run, "ready")
        eid = store.add_served_evidence(
            run_id=run, kind="frame", layer="visual", t_start_ms=3000,
            t_end_ms=3000, grain="point", bytes_sha256="abc", source_sha256="src",
        )
        assert eid.startswith("se_")
        assert store.add_served_evidence(
            run_id=run, kind="frame", layer="visual", t_start_ms=3000,
            t_end_ms=3000, grain="point", bytes_sha256="abc",
        ) == eid
        rows = store.served_evidence_for_run(run)
        assert rows and rows[0]["id"] == eid and rows[0]["grain"] == "point"
        with pytest.raises(StoreError):
            store.add_served_evidence(
                run_id=run, kind="frame", layer="visual", t_start_ms=1,
                t_end_ms=2, grain="point", bytes_sha256="x",
            )
        obs = store.add_observation(
            None, media_id=store.media_id, run_id=run, raw_t_start_ms=3000,
            raw_t_end_ms=3000, modality="visual", kind="description",
            payload={"text": "slide"}, confidence=0.6,
            confidence_kind="model_score", extractor="perceiver",
            extractor_version="1", time_precision="point", evidence_ids=[eid],
        )
        with pytest.raises(StoreError):
            store.add_observation(
                None, media_id=store.media_id, run_id=run,
                raw_t_start_ms=10, raw_t_end_ms=10, modality="visual",
                kind="description", payload={"text": "x"}, confidence=0.6,
                confidence_kind="model_score", extractor="perceiver",
                extractor_version="1", time_precision="point",
                evidence_ids=["se_missing"],
            )
        assert store.evidence_for(obs)
    finally:
        store.close()


def test_served_evidence_validates_fields(tmp_path):
    store = _store(tmp_path)
    try:
        run = store.create_run(profile="protocol", config={})
        base = dict(
            run_id=run, kind="frame", layer="visual", t_start_ms=0,
            t_end_ms=0, grain="point", bytes_sha256="b",
        )
        bad_cases = [
            dict(base, kind="bogus"),
            dict(base, layer="speech"),
            dict(base, grain="bogus"),
            dict(base, t_start_ms=-1),
            dict(base, t_start_ms=9000, t_end_ms=9001),
            dict(base, bytes_sha256=""),
            dict(base, t_start_ms=0, t_end_ms=1),
            dict(base, run_id=999),
        ]
        for bad in bad_cases:
            with pytest.raises(StoreError):
                store.add_served_evidence(**bad)
        assert store.served_evidence_for_run(run) == []
    finally:
        store.close()


def test_served_evidence_for_run_parses_and_orders(tmp_path):
    store = _store(tmp_path)
    try:
        run = store.create_run(profile="protocol", config={})
        e_late = store.add_served_evidence(
            run_id=run, kind="sheet", layer="visual", t_start_ms=3000,
            t_end_ms=6000, grain="sampled", samples=[3000, 4500, 6000],
            params={"cols": 2}, bytes_sha256="sheet-bytes",
        )
        e_early = store.add_served_evidence(
            run_id=run, kind="frame", layer="visual", t_start_ms=0,
            t_end_ms=0, grain="point", bytes_sha256="frame-bytes",
        )
        rows = store.served_evidence_for_run(run)
        assert [r["id"] for r in rows] == [e_early, e_late]
        assert rows[1]["samples"] == [3000, 4500, 6000]
        assert rows[1]["params"] == {"cols": 2}
        assert rows[1]["bytes_sha256"] == "sheet-bytes"
        assert rows[1]["run_id"] == run and rows[1]["media_id"] == store.media_id
        ev = store.evidence(e_late)
        assert ev["modality"] == "visual"
        assert ev["params"]["served_kind"] == "sheet"
        assert ev["params"]["grain"] == "sampled"
        assert ev["params"]["samples"] == [3000, 4500, 6000]
        assert ev["params"]["bytes_sha256"] == "sheet-bytes"
    finally:
        store.close()


def test_served_evidence_allows_unknown_duration(tmp_path):
    store = SVAFStore.create(
        tmp_path / "unknown.svaf", source_path="x.mp4", duration_ms=None
    )
    try:
        run = store.create_run(profile="protocol", config={})
        eid = store.add_served_evidence(
            run_id=run, kind="audio", layer="audio", t_start_ms=0,
            t_end_ms=60000, grain="continuous", bytes_sha256="a",
        )
        assert store.served_evidence_for_run(run)[0]["id"] == eid
    finally:
        store.close()


def test_add_observation_with_unknown_evidence_writes_nothing(tmp_path):
    store = _store(tmp_path)
    try:
        run = store.create_run(profile="protocol", config={})
        with pytest.raises(StoreError):
            store.add_observation(
                None, media_id=store.media_id, run_id=run,
                raw_t_start_ms=10, raw_t_end_ms=10, modality="visual",
                kind="description", payload={"text": "x"}, confidence=0.6,
                confidence_kind="model_score", extractor="perceiver",
                extractor_version="1", time_precision="point",
                evidence_ids=["se_missing"],
            )
        assert store.observations() == []
    finally:
        store.close()


def test_scout_jobs_leases_claims_and_budget(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={"v": 1},
            budget={"job": {"media_items": 4, "rounds": 5},
                    "segment": {"media_items": 2, "rounds": 2}},
        )
        assert job.startswith("sj_")
        assert store.scout_add_segments(job, [(0, 3000), (3000, 6000)])
        assert store.scout_claim_segment(job, worker_id="w", mode="runner") is None
        c1 = store.scout_claim_segment(job, worker_id="w1", mode="external", perceiver="m1")
        c2 = store.scout_claim_segment(job, worker_id="w2", mode="external")
        assert c1["segment"]["segment_id"] != c2["segment"]["segment_id"]
        assert store.scout_claim_segment(job, worker_id="w3", mode="external") is None
        assert store.scout_try_add_usage(job, {"media_items": 2}, segment_id=c1["segment"]["segment_id"])
        assert not store.scout_try_add_usage(job, {"media_items": 1}, segment_id=c1["segment"]["segment_id"])
        assert not store.scout_try_add_usage(job, {"media_items": 3})  # job cap 4: 2 used + 3 > 4
        assert store.scout_get_job(job)["segments"][0]["attempts"] == 1
    finally:
        store.close()


def test_owner_lease_and_expired_claim_reclaims_same_run(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="runner", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {}, "segment": {}},
        )
        store.scout_add_segments(job, [(0, 3000)])
        assert store.scout_acquire_owner(job, "owner-a", ttl_ms=60_000) is True
        assert store.scout_acquire_owner(job, "owner-b", ttl_ms=60_000) is False
        assert store.scout_renew_owner(job, "owner-a", 60_000) is True
        c1 = store.scout_claim_segment(job, worker_id="w1", mode="runner", lease_ms=1)
        with store._conn:
            store._conn.execute(
                "UPDATE scout_segments SET lease_expires_at='2000-01-01T00:00:00Z'"
                " WHERE id=?", (c1["segment"]["segment_id"],),
            )
        c2 = store.scout_claim_segment(job, worker_id="w2", mode="runner")
        assert c2["segment"]["segment_id"] == c1["segment"]["segment_id"]
        assert c2["run_id"] == c1["run_id"]
        store.scout_release_owner(job, "owner-a")
        assert store.scout_acquire_owner(job, "owner-b", ttl_ms=60_000) is True
    finally:
        store.close()


def test_scout_job_lifecycle_segments_and_runs(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={"v": 1},
            budget={"job": {}, "segment": {}},
        )
        segs = store.scout_add_segments(job, [(0, 3000), (3000, 6000)])
        assert [s["segment_id"] for s in segs] == [f"{job}:000", f"{job}:001"]
        assert [s["seq"] for s in segs] == [0, 1]
        jobs = store.scout_list_jobs()
        assert len(jobs) == 1 and jobs[0]["id"] == job
        assert jobs[0]["status"] == "queued" and "segments" not in jobs[0]
        assert jobs[0]["segments_total"] == 2 and jobs[0]["segments_done"] == 0
        claim = store.scout_claim_segment(
            job, worker_id="w1", mode="external",
            perceiver="m1", skill_version="1.0",
        )
        assert claim["job_id"] == job and claim["mode"] == "external"
        assert claim["preset"] == "brief" and claim["layers"] == ["visual"]
        assert claim["granularity"] == {"visual": "shots@1"}
        assert claim["budget"] == {"job": {}, "segment": {}}
        assert claim["perceiver"] == "m1"
        assert claim["segment"]["status"] == "claimed"
        assert claim["segment"]["attempts"] == 1
        run_config = store.get_run_config(claim["run_id"])
        assert run_config["mode"] == "scout"
        assert run_config["perceiver"] == "m1"
        assert run_config["skill_version"] == "1.0"
        assert run_config["scout_job_id"] == job
        assert run_config["scout_segment_id"] == segs[0]["segment_id"]
        assert run_config["layers"] == ["visual"]
        assert run_config["granularity"] == {"visual": "shots@1"}
        assert run_config["preset"] == "brief"
        run_row = store._conn.execute(
            "SELECT status, profile FROM runs WHERE id = ?", (claim["run_id"],)
        ).fetchone()
        assert run_row["status"] == "ready" and run_row["profile"] == "scout"
        finished = store.scout_finish_segment(
            job, segs[0]["segment_id"], status="done", summary={"notes": 2}
        )
        seg0 = finished["segments"][0]
        assert seg0["status"] == "done"
        assert seg0["lease_owner"] is None and seg0["lease_expires_at"] is None
        assert seg0["stats"]["notes"] == 2
        store.scout_update_job(job, status="done", finished=True)
        got = store.scout_get_job(job)
        assert got["status"] == "done" and got["finished_at"] is not None
        assert store.scout_list_jobs()[0]["segments_done"] == 1
        with pytest.raises(StoreError):
            store.scout_finish_segment(job, "missing", status="done")
        with pytest.raises(StoreError):
            store.scout_finish_segment(job, segs[1]["segment_id"], status="bogus")
        assert store.scout_claim_segment(job, worker_id="w2", mode="external") is None
    finally:
        store.close()


def test_reclaimed_segment_keeps_run_and_first_perceiver(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {}, "segment": {}},
        )
        store.scout_add_segments(job, [(0, 3000)])
        c1 = store.scout_claim_segment(
            job, worker_id="w1", mode="external", perceiver="m1", lease_ms=1
        )
        with store._conn:
            store._conn.execute(
                "UPDATE scout_segments SET lease_expires_at='2000-01-01T00:00:00Z'"
                " WHERE id=?", (c1["segment"]["segment_id"],),
            )
        c2 = store.scout_claim_segment(
            job, worker_id="w2", mode="external", perceiver="m2"
        )
        assert c2["run_id"] == c1["run_id"]
        assert c2["perceiver"] == "m1"
        assert c2["segment"]["attempts"] == 2
        assert c2["segment"]["lease_owner"] == "w2"
        assert store.get_run_config(c1["run_id"])["perceiver"] == "m1"
    finally:
        store.close()


def test_owner_lease_expiry_allows_takeover(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="runner", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {}, "segment": {}},
        )
        assert store.scout_acquire_owner(job, "a", ttl_ms=60_000) is True
        assert store.scout_renew_owner(job, "b", 60_000) is False
        with store._conn:
            store._conn.execute(
                "UPDATE scout_jobs SET owner_expires_at='2000-01-01T00:00:00Z'"
                " WHERE id=?", (job,),
            )
        assert store.scout_renew_owner(job, "a", 60_000) is False
        assert store.scout_acquire_owner(job, "b", ttl_ms=60_000) is True
        assert store.scout_get_job(job)["owner_id"] == "b"
        store.scout_release_owner(job, "a")
        assert store.scout_get_job(job)["owner_id"] == "b"
        store.scout_release_owner(job, "b")
        got = store.scout_get_job(job)
        assert got["owner_id"] is None and got["owner_expires_at"] is None
    finally:
        store.close()


def test_usage_rejects_invalid_and_is_atomic_across_keys(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {"rounds": 5, "tokens": 100, "media_items": 4},
                    "segment": {"rounds": 2}},
        )
        segs = store.scout_add_segments(job, [(0, 3000)])
        sid = segs[0]["segment_id"]
        with pytest.raises(StoreError):
            store.scout_try_add_usage(job, {"bogus": 1})
        with pytest.raises(StoreError):
            store.scout_try_add_usage(job, {"rounds": -1})
        with pytest.raises(StoreError):
            store.scout_try_add_usage(job, {"rounds": 1}, segment_id="missing")
        assert store.scout_try_add_usage(job, {"rounds": 2, "tokens": 50}, segment_id=sid)
        assert not store.scout_try_add_usage(
            job, {"media_items": 1, "rounds": 1}, segment_id=sid
        )
        got = store.scout_get_job(job)
        assert got["stats"]["usage"] == {"rounds": 2, "tokens": 50}
        assert got["segments"][0]["stats"]["usage"] == {"rounds": 2, "tokens": 50}
        assert store.scout_try_add_usage(job, {"media_items": 4})
        assert not store.scout_try_add_usage(job, {"media_items": 1})
        assert store.scout_try_add_usage(job, {"seconds": 1.5, "cost_usd": 0.25})
        usage = store.scout_get_job(job)["stats"]["usage"]
        assert usage == {
            "rounds": 2, "tokens": 50, "media_items": 4,
            "seconds": 1.5, "cost_usd": 0.25,
        }
        assert store.scout_get_job(job)["segments"][0]["stats"]["usage"] == {
            "rounds": 2, "tokens": 50,
        }
    finally:
        store.close()


def test_concurrent_claims_never_share_segment(tmp_path):
    store = _store(tmp_path)
    try:
        job = store.scout_create_job(
            mode="external", preset="brief", layers=["visual"],
            granularity={"visual": "shots@1"}, plan={},
            budget={"job": {}, "segment": {}},
        )
        store.scout_add_segments(job, [(i * 1000, (i + 1) * 1000) for i in range(8)])
        barrier = threading.Barrier(8)
        results = []
        errors = []

        def worker(index):
            try:
                barrier.wait()
                results.append(store.scout_claim_segment(
                    job, worker_id=f"w{index}", mode="external"
                ))
            except Exception as exc:  # pragma: no cover - surfaced via assert
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(i,)) for i in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors
        claimed = [c["segment"]["segment_id"] for c in results if c]
        assert len(claimed) == 8 and len(set(claimed)) == 8
        run_ids = {c["run_id"] for c in results if c}
        assert len(run_ids) == 8
    finally:
        store.close()


def test_scout_methods_reject_unknown_job(tmp_path):
    store = _store(tmp_path)
    try:
        with pytest.raises(StoreError):
            store.scout_get_job("sj_missing")
        with pytest.raises(StoreError):
            store.scout_add_segments("sj_missing", [(0, 1000)])
        with pytest.raises(StoreError):
            store.scout_claim_segment("sj_missing", worker_id="w", mode="external")
        with pytest.raises(StoreError):
            store.scout_acquire_owner("sj_missing", "o")
        with pytest.raises(StoreError):
            store.scout_renew_owner("sj_missing", "o", 1000)
        with pytest.raises(StoreError):
            store.scout_release_owner("sj_missing", "o")
        with pytest.raises(StoreError):
            store.scout_try_add_usage("sj_missing", {"rounds": 1})
        with pytest.raises(StoreError):
            store.scout_update_job("sj_missing", status="done")
    finally:
        store.close()
