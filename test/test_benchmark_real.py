import json
import shutil
from pathlib import Path

import pytest

from svaf_graph import build_graph
from svaf_ingest import ingest_v2
from svaf_query import query
from svaf_store import SVAFStore

FIXTURE = Path(__file__).parent / "fixtures" / "questions_real_20.json"
CLIP = Path(__file__).parent / "fixtures" / "two_speakers.mp4"

needs_real = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or not CLIP.is_file(),
    reason="ffmpeg or two-speaker fixture missing",
)


@needs_real
def test_real_video_20_question_benchmark(tmp_path):
    result = ingest_v2(
        str(CLIP), tmp_path / "out", profile="max", skip_vision=True,
        depth="deep",
    )
    store = SVAFStore.open(result["svaf_path"])
    try:
        build_graph(store)
        questions = json.loads(FIXTURE.read_text(encoding="utf-8"))
        hits = 0
        reciprocal_rank = 0.0
        for item in questions:
            answer = query(store, item["question"], top_k=10)
            assert all(claim["citations"] for claim in answer["claims"])
            texts = [claim["text"].casefold() for claim in answer["claims"]]
            texts += [hit["text"].casefold() for hit in answer["retrieved"]]
            rank = next(
                (
                    index + 1 for index, text in enumerate(texts)
                    if any(expected in text for expected in item["expected"])
                ),
                None,
            )
            if rank is not None:
                hits += 1
                reciprocal_rank += 1.0 / rank
        recall = hits / len(questions)
        mrr = reciprocal_rank / len(questions)
        assert recall >= 0.85, f"real Recall@10 too low: {recall:.2f}"
        assert mrr >= 0.65, f"real MRR too low: {mrr:.2f}"
    finally:
        store.close()
