# SVAF v2 — progress

Plan: `docs/BLUEPRINT-SVAF-v2.md`
Simulation: `.superpowers/reviews/2026-12-01-v2-simulation.md`

Ruling: tabletop simulation verdict was "sound with changes"; at that point Wave 1
had not started. The blueprint was revised to v1.1 (runs, segment coverage,
provenance, per-claim citations, v1 fixtures, storage/MCP/security/FTS fixes,
synthetic truth harness). Cost if wrong: extra schema work before observations
exist; cheaper than migrating interval-keyed coverage after ingest.

Ruling: Phase 0.5 is a deterministic "12:35" vertical slice before storage, to
prove the AI-user contract (exact quote, citation, coverage-in-range, unknown)
without an LLM or extractor. Cost if wrong: one small fixture/module that is
still useful as a contract test.

Wave 1 tasks 0–7 are complete; the review fix pass follows.
Task 0 — 3131cfd | synthetic truth harness | `pytest -q test/test_synthetic_truth.py` → 2 passed
Task 1 — 0ba530a | v2 schema + lifecycle + runs table | `pytest -q` → 46 passed; full suite green
Task 2 — 4006719 | runs, intervals, observations, evidence | `pytest -q` → 52 passed
Ruling: Task 2 methods were added on top of the Task 1 schema and the new tests were written immediately after; they pass, but this task did not have a pre-code RED. Cost if wrong: a behavior could be under-tested; the Task 2 tests cover clamping, point precision, quarantine, overlap, confidence and evidence.
Task 3 — b85c111 | segment coverage + gaps + in-range | `pytest -q` → 58 passed
Ruling: coverage segments may overlap (zoom overrides); effective spans use status priority, and partial credit is divided by non-skipped duration. Cost if wrong: overlapping coverage policy must be revisited if two runs disagree.
Task 4 — aac882b | v1 import/export full-document fidelity | `pytest -q` → 61 passed
Ruling: imported v1 documents are preserved verbatim in meta.v1_document_json for exact export; v2-created stores export a lossy level-0 projection with x_svaf_v2.lossy. Cost if wrong: edited v1 docs do not reflect new v2 observations on export.
Task 5 — 0744cfe | store-info/coverage/export/import CLI | `pytest -q` → 64 passed
Task 6 — d0173a3 | MCP manifest/coverage/timeline resources + index_id allowlist | `pytest -q` → 73 passed
Ruling: no resources/subscribe; timeline uses a path range, coverage summary is a resource, gaps/ranges stay in tools. Cost if wrong: clients wanting query-param resources use the tool fallback.
Task 7 — ea96dcf | docs + full suite | `pytest -q` → 73 passed; `compileall` exit 0; git status clean after commit
Final review fix pass — d7eb9c1
C1 fixed: v1 field-present coverage is partial with sampled_ms=0; absent is missing; metadata complete. Test: test_v1_point_ocr_is_partial_not_complete.
C2 fixed: intervals/coverage/timeline/export are run-scoped; latest ready run is the default. Test: test_two_runs_are_isolated.
C3 fixed: boundary_slop clamps near-boundary words and quarantine is point precision. Test: test_boundary_slop_clamps_near_word_and_quarantines_far.
I1 fixed: adjacent gaps merge. I2 fixed: timeline reports totals/truncated/next_cursor; points at range start included. I3 fixed: atomic temp import; invalid doc leaves no store. I4/I5 fixed: failed open closes and required tables checked. I6 fixed: coverage sweep O(n log n); 10k summary ~0.05s. I7/I8 fixed: OCR dedupe, raw point times, motion-only visual, delta/zero-length level. I9/I10/I11/I13 fixed: point inclusion, evidence frame/params/run hash, subscriptions off, audio/tone/font truth harness.
Ruling: imported v1 documents still export verbatim (cache echo); store-level mappings are tested separately. Cost if wrong: edited v1 docs do not reflect new v2 observations.
Deferred minors: M10 config resolved at import/case collisions, M11 unused v1 meta rows, source_sha256 not computed for v1 imports, source_status hardcoded.
Final: `pytest -q` → 86 passed; compileall exit 0.
Phase 2 — 52c9207 | real shot detection, word ASR, OCR tracks, audio events, v2 ingest profiles, CLI ingest-v2 | `pytest -q` → 96 passed
Real probe: 9 s speech clip → 10 shots, 28 words, 95 observations, speech/text coverage 1.0.
Ruling: faster-whisper 1.2.1 + av 19 fails on PyAV `metadata_errors`; ASR now decodes through ffmpeg to 16 kHz WAV → numpy, avoiding the PyAV API drift. Cost if wrong: one temp WAV per ASR run.
Ruling: diarization (pyannote) and audio events are optional; missing diarization/pyannote records skipped coverage, audio events use ffmpeg silence/activity. Cost if wrong: max profile lacks speakers on installs without pyannote.
