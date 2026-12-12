import json
from pathlib import Path

from svaf_graph import build_graph, canonicalize_text, query_graph
from svaf_store import EvidenceRef, SVAFStore

FIXTURE = Path(__file__).parent / "fixtures" / "truth_1235.json"


def _store(tmp_path):
    truth = json.loads(FIXTURE.read_text(encoding="utf-8"))
    store = SVAFStore.create(
        tmp_path / "graph.svaf", source_path="truth", duration_ms=truth["duration_ms"]
    )
    run = store.create_run(profile="truth", config={})
    interval = store.add_interval(0, truth["duration_ms"], run_id=run, kind="scene")
    for item in truth["observations"]:
        start, end = item["t_start_ms"], item["t_end_ms"]
        store.add_observation(
            interval, media_id=store.media_id, run_id=run,
            raw_t_start_ms=start, raw_t_end_ms=end,
            modality=item["modality"], kind=item["kind"],
            payload=item["payload"], confidence=item.get("confidence", 0.9),
            confidence_kind="model_score", extractor="truth",
            extractor_version="1",
            time_precision="point" if start == end else "range",
            evidence=[EvidenceRef(
                modality=item["modality"], t_start_ms=start, t_end_ms=end
            )],
        )
    store.add_coverage_segments([
        {**segment, "run_id": run} for segment in truth["coverage"]
    ])
    store.finish_run(run, "ready")
    return store


def test_canonicalize_numbers_and_names():
    assert canonicalize_text("2,000") == "2000"
    assert canonicalize_text("two thousand") == "2000"
    assert canonicalize_text("Twenty Five") == "25"
    assert SVAFStore.canonical_name("The  Launch, Plan") == "the launch plan"
    assert SVAFStore.canonical_name("two thousand") == "2000"


def test_build_graph_has_evidence_and_no_orphans(tmp_path):
    store = _store(tmp_path)

    result = build_graph(store)

    assert result["events"] == 1
    assert result["claims"] >= 3
    assert result["relations"] >= 1
    assert result["verification"]["ok"] is True
    assert result["verification"]["issues"] == []
    events = store.events()
    claims = store.claims()
    relations = store.relations()
    assert events[0]["observation_ids"]
    assert all(claim["evidence"] for claim in claims)
    assert all(claim["evidence"][0]["stance"] in ("supports", "refutes")
               for claim in claims)
    assert all(relation["evidence_id"] for relation in relations)
    names = {entity["name_norm"] for entity in store.entities()}
    assert "friday" in names
    assert {"micro", "meso", "macro"} <= {
        summary["level"] for summary in store.summaries()
    }
    store.close()


def test_graph_query_returns_timestamps(tmp_path):
    store = _store(tmp_path)
    build_graph(store)

    result = query_graph(store, 755000, window_ms=5000)

    assert result["events"]
    assert result["claims"]
    assert all("t_start_ms" in claim for claim in result["claims"])
    assert result["entities"]
    store.close()


def test_orphan_entity_is_reported(tmp_path):
    store = _store(tmp_path)
    build_graph(store)
    store.add_entity("name", "Nobody Mentions Me")

    report = store.verify_graph()

    assert report["ok"] is False
    assert any("orphaned" in issue for issue in report["issues"])
    store.close()


def test_graph_rebuild_prunes_stale_entities(tmp_path):
    store = _store(tmp_path)
    build_graph(store)
    store.add_entity("name", "Stale Entity")

    result = build_graph(store)

    assert result["verification"]["ok"] is True
    assert "stale entity" not in {
        entity["name_norm"] for entity in store.entities()
    }
    store.close()


def test_cross_modal_event_and_claims(tmp_path):
    store = _store(tmp_path)
    result = build_graph(store)

    event = store.events()[0]
    modalities = {
        observation["modality"]
        for observation in store.observations(limit=1000)
        if observation["id"] in event["observation_ids"]
    }
    assert {"speech", "visual", "text"} <= modalities
    claim_texts = [claim["text"] for claim in store.claims()]
    assert any(text.startswith("Said:") for text in claim_texts)
    assert any(text.startswith("On screen:") for text in claim_texts)
    assert any(text.startswith("On-screen text:") for text in claim_texts)
    assert result["verification"]["ok"] is True
    store.close()


def test_money_entities_canonicalize_across_formats(tmp_path):
    store = _store(tmp_path)
    entity_id = store.add_entity("money", "2000", aliases=["2,000"])
    same_id = store.add_entity("money", "2,000")

    assert entity_id == same_id
    assert store.entities()[0]["name_norm"] == "2000"
    store.close()


def test_cli_graph_build_and_query(tmp_path, capsys):
    import svaf_cli

    store = _store(tmp_path)
    path = store.db_path
    store.close()

    code = svaf_cli.main(["graph-build", str(path)])
    built = json.loads(capsys.readouterr().out)
    code2 = svaf_cli.main(["graph-query", str(path), "12:35"])
    queried = json.loads(capsys.readouterr().out)

    assert code == 0 and code2 == 0
    assert built["verification"]["ok"] is True
    assert queried["events"] and queried["claims"]


def test_graph_rebuild_is_idempotent(tmp_path):
    store = _store(tmp_path)
    first = build_graph(store)
    second = build_graph(store)

    assert first["events"] == second["events"] == 1
    assert first["claims"] == second["claims"]
    assert first["relations"] == second["relations"]
    assert len(store.events()) == 1
    assert second["verification"]["ok"] is True
    store.close()


def test_agent_enrichment_requires_evidence(tmp_path):
    from svaf_graph_enrich import apply_enrichment, build_enrichment_manifest

    store = _store(tmp_path)
    build_graph(store)
    manifest = build_enrichment_manifest(store)
    observation_id = manifest["observations"][0]["observation_id"]
    event_id = store.events()[0]["id"]

    result = apply_enrichment(store, {
        "entities": [{"kind": "name", "name": "Ignored Orphan"}],
        "relations": [{
            "subject": {"kind": "person", "name": "SPEAKER_00"},
            "predicate": "mentions",
            "object": {"kind": "name", "name": "Launch Plan"},
            "observation_id": observation_id,
            "event_id": event_id,
        }],
        "claims": [{
            "text": "Agent claim: the prototype ships on Friday.",
            "t_start_ms": 755000,
            "t_end_ms": 756000,
            "observation_id": observation_id,
            "subject": {"kind": "person", "name": "SPEAKER_00"},
            "predicate": "said",
            "object": {"kind": "name", "name": "prototype"},
        }],
    })

    assert result["relations_added"] == 1
    assert result["claims_added"] == 1
    assert result["verification"]["ok"] is True
    assert all(claim["evidence"] for claim in store.claims())
    assert all(relation["evidence_id"] for relation in store.relations())
    store.close()


def test_live_llm_enrichment_payload_quality(tmp_path):
    from svaf_graph_enrich import apply_enrichment

    store = _store(tmp_path)
    build_graph(store)
    payload = json.loads(
        (Path(__file__).parent / "fixtures" / "graph_enrichment_llm.json")
        .read_text(encoding="utf-8")
    )

    result = apply_enrichment(store, payload)

    assert result["relations_added"] == 2
    assert result["claims_added"] == 1
    assert result["verification"]["ok"] is True
    names = {
        entity["name_norm"]: entity for entity in store.entities()
    }
    assert {"launch plan", "friday", "prototype"} <= set(names)
    predicates = {relation["predicate"] for relation in store.relations()}
    assert {"ships_on", "highlights"} <= predicates
    claims = [
        claim for claim in store.claims()
        if "prototype ships" in claim["text"]
        and claim["predicate"] == "ships_on"
    ]
    assert claims and claims[0]["evidence"]
    assert claims[0]["predicate"] == "ships_on"
    store.close()
