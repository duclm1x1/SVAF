from svaf_der import diarization_error_rate, filter_turns


def test_der_is_zero_after_speaker_mapping():
    reference = [
        {"speaker": "A", "t_start_ms": 0, "t_end_ms": 1000},
        {"speaker": "B", "t_start_ms": 1000, "t_end_ms": 2000},
    ]
    hypothesis = [
        {"speaker": "X", "t_start_ms": 0, "t_end_ms": 1000},
        {"speaker": "Y", "t_start_ms": 1000, "t_end_ms": 2000},
    ]

    result = diarization_error_rate(
        reference, hypothesis, duration_ms=2000, collar_ms=0
    )

    assert result["der"] == 0.0
    assert result["ref_speakers"] == 2
    assert result["hyp_speakers"] == 2


def test_der_counts_missing_and_false_alarm():
    reference = [{"speaker": "A", "t_start_ms": 0, "t_end_ms": 1000}]
    missing = []

    result = diarization_error_rate(
        reference, missing, duration_ms=1000, collar_ms=0
    )
    assert result["der"] == 1.0
    assert result["miss"] > 0

    false_alarm = [{"speaker": "X", "t_start_ms": 0, "t_end_ms": 1000}]
    result = diarization_error_rate(
        [], false_alarm, duration_ms=1000, collar_ms=0
    )
    assert result["false_alarm"] > 0


def test_filter_turns_clips_to_window():
    turns = [{"speaker": "A", "t_start_ms": 0, "t_end_ms": 2000}]

    assert filter_turns(turns, 500, 1500) == [
        {"speaker": "A", "t_start_ms": 500, "t_end_ms": 1500}
    ]
