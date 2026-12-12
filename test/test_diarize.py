import importlib.util
import shutil
from pathlib import Path

import numpy as np
import pytest

from svaf_diarize import (
    DiarizationResult,
    cluster_embeddings,
    diarize_speakers,
    windows_to_turns,
)

needs_diarizer = pytest.mark.skipif(
    shutil.which("ffmpeg") is None
    or importlib.util.find_spec("torch") is None
    or importlib.util.find_spec("speechbrain") is None,
    reason="torch/speechbrain/ffmpeg not installed",
)


def test_cluster_embeddings_separates_two_groups():
    embeddings = np.array([
        [1.0, 0.0, 0.0],
        [0.98, 0.02, 0.0],
        [0.0, 1.0, 0.0],
        [0.02, 0.98, 0.0],
    ])

    labels = cluster_embeddings(embeddings, threshold=0.5)

    assert len(set(labels)) == 2
    assert labels[0] == labels[1]
    assert labels[2] == labels[3]
    assert labels[0] != labels[2]


def test_windows_to_turns_merges_overlap_and_names_speakers():
    spans = [
        (0.0, 1.5), (0.75, 2.25), (1.5, 3.0),
        (2.25, 3.75), (3.0, 4.5), (3.75, 5.25),
    ]
    labels = [0, 0, 0, 1, 1, 1]

    turns = windows_to_turns(spans, labels)

    assert [turn["speaker"] for turn in turns] == ["SPEAKER_00", "SPEAKER_01"]
    assert turns[0]["t_start_ms"] == 0
    assert turns[-1]["t_end_ms"] == 5250


@needs_diarizer
def test_speechbrain_diarizes_two_voices():
    fixture = Path(__file__).parent / "fixtures" / "two_speakers.wav"

    result = diarize_speakers(fixture)

    assert isinstance(result, DiarizationResult)
    assert result.extractor == "speechbrain-ecapa"
    assert result.model == "speechbrain/spkrec-ecapa-voxceleb"
    assert result.speakers == 2
    assert {turn["speaker"] for turn in result.turns} == {
        "SPEAKER_00", "SPEAKER_01"
    }
    assert sum(
        turn["t_end_ms"] - turn["t_start_ms"] for turn in result.turns
    ) > 12_000
