from svaf_ocr_densify import densify
from svaf_store import SVAFStore
from test_graph import _store


def test_ocr_densify_replaces_text_layer(tmp_path, monkeypatch):
    import svaf_ocr_densify

    store = _store(tmp_path)
    path = store.db_path
    store.close()

    monkeypatch.setattr(
        svaf_ocr_densify,
        "ocr_shot",
        lambda *_args, **_kwargs: [{
            "t_ms": 755000,
            "text": "Densified Text",
            "confidence": 0.9,
            "engine": "test",
            "bbox": None,
        }],
    )

    result = densify(str(path), "fake.mp4", frames=3)

    assert result["shots"] == 1
    assert result["text_observations"] == 1
    reopened = SVAFStore.open(path)
    try:
        texts = {
            item["payload"].get("text")
            for item in reopened.observations(modality="text", limit=100)
        }
        assert "Densified Text" in texts
        assert "Launch Plan — Friday" not in texts
        coverage = reopened.coverage_summary()["text"]
        assert coverage["observations_n"] == 1
        assert coverage["partial_sampled_ms"] == 99
    finally:
        reopened.close()
