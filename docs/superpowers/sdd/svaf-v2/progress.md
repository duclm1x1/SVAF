# SVAF v2 — progress

Plan: `docs/BLUEPRINT-SVAF-v2.md`
Simulation: `.superpowers/reviews/2026-12-01-v2-simulation.md`

Ruling: tabletop simulation verdict is "sound with changes"; Wave 1 is not
started. The blueprint was revised to v1.1 (runs, segment coverage, provenance,
per-claim citations, v1 fixtures, storage/MCP/security/FTS fixes, synthetic
truth harness). Cost if wrong: extra schema work before observations exist;
cheaper than migrating interval-keyed coverage after ingest.

Ruling: Phase 0.5 is a deterministic "12:35" vertical slice before storage, to
prove the AI-user contract (exact quote, citation, coverage-in-range, unknown)
without an LLM or extractor. Cost if wrong: one small fixture/module that is
still useful as a contract test.

Wave 1 tasks 0–7 are defined in the blueprint; no task has been executed.
Task 0 — 3131cfd | synthetic truth harness | `pytest -q test/test_synthetic_truth.py` → 2 passed
Task 1 — 0ba530a | v2 schema + lifecycle + runs table | `pytest -q` → 46 passed; full suite green
