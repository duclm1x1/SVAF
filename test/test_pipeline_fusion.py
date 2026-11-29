from svaf_pipeline import (
    FrameAnalysis,
    TextObservation,
    TranscriptChunk,
    fuse_layers,
)


def test_fuse_assigns_boundaries_and_audio():
    events = fuse_layers(
        scene_timestamps=[0, 5000, 10000],
        transcript_chunks=[
            TranscriptChunk(t_start=0, t_end=3000, text="intro"),
            TranscriptChunk(t_start=5000, t_end=6000, text="middle"),
            TranscriptChunk(t_start=11000, t_end=12000, text="ending"),
        ],
        frame_analyses=[],
        text_observations=[],
        duration_ms=12000,
    )

    assert [(e.t_start, e.t_end) for e in events] == [
        (0, 5000),
        (5000, 10000),
        (10000, 12000),
    ]
    assert events[0].audio == {"transcript": "intro"}
    assert events[1].audio == {"transcript": "middle"}
    assert events[2].audio == {"transcript": "ending"}
    assert all(e.type == "scene" for e in events)


def test_fuse_omits_empty_layers():
    events = fuse_layers(
        scene_timestamps=[0],
        transcript_chunks=[],
        frame_analyses=[],
        text_observations=[],
        duration_ms=9000,
    )

    assert len(events) == 1
    assert events[0].audio is None
    assert events[0].visual is None
    assert events[0].text is None
    assert events[0].t_end == 9000


def test_fuse_matches_frames_by_timestamp_and_keeps_onscreen_text():
    events = fuse_layers(
        scene_timestamps=[0, 5000],
        transcript_chunks=[],
        frame_analyses=[
            FrameAnalysis(
                t_ms=0,
                description="A title card.",
                tags=["title"],
                motion_intensity=0.1,
                onscreen_text=["EPISODE 1"],
            ),
            FrameAnalysis(t_ms=5000, description="", tags=[]),
        ],
        text_observations=[
            TextObservation(t_ms=1000, text="SCENE ONE", confidence=0.9, engine="fake"),
            TextObservation(t_ms=9500, text="ignored", confidence=0.9, engine="fake"),
        ],
        duration_ms=9000,
    )

    first, second = events
    assert first.visual == {
        "description": "A title card.",
        "tags": ["title"],
        "motion_intensity": 0.1,
        "onscreen_text": ["EPISODE 1"],
    }
    assert second.visual is None
    assert first.text["onscreen"] == "SCENE ONE"
    assert second.text is None
