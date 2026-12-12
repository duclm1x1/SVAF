from svaf_motion import _pick_peaks


def test_pick_peaks_uses_strongest_non_adjacent_changes():
    scored = [
        {"t_ms": 1000, "score": 9.0},
        {"t_ms": 1200, "score": 8.0},
        {"t_ms": 3000, "score": 5.0},
        {"t_ms": 5000, "score": 7.0},
    ]

    picked = _pick_peaks(scored, count=2, min_gap_ms=1000)

    assert [item["t_ms"] for item in picked] == [1000, 5000]
