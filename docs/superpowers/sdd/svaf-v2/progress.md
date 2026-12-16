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

Phase 2 review fix pass (HEAD after 810bc09)
C1 fixed: detect_audio_events checks ffmpeg returncode, maps 0:a only, and refuses when has_audio is false. No-audio video -> skipped audio coverage, zero observations. Test: test_no_audio_stream_is_skipped_not_fabricated, test_audio_events_reject_missing_audio_stream.
C2 fixed: shot intervals export as v1 type "scene". Test: test_fast_ingest_writes_store_and_v1_projection asserts SVAFReader.scenes() == shots.
C3 fixed: vision counts successes and marks error when every call has no description; OCR raises on engine errors instead of returning []; provider failure is never empty. Tests: test_failure_removes_the_partial_index, test_ocr_failure_keeps_earlier_shots_and_marks_the_rest.
C4 fixed: output names loop until both .svaf and .svaf.json are free; projections are never overwritten. Test: test_repeated_ingest_never_overwrites_or_stops (third ingest + pre-existing v1 projection).
I1 fixed: audio events are interval_id=None (run-scoped), spans match payload. Test: test_audio_event_crossing_a_cut_is_not_truncated.
I2 fixed: BaseException -> finish_run(failed) + unlink partial db/WAL/projection; success export happens only after ready. Test: test_failure_removes_the_partial_index.
I3 fixed: OCR coverage is partial with sampled_ms; text observations use sampled times.
I4/I5 fixed: ASR decodes 10-minute ffmpeg slices with offset reassembly (SVAF_ASR_CHUNK_MS); audio decode has -vn/-map 0:a and a duration-proportional timeout. Test: test_chunked_asr_offsets_words_into_source_time. Real 3-chunk probe: 31 monotonic words, offsets 0..8980 on a 9 s clip.
I6 fixed: svaf_pipeline logs to stderr; shot fallback records a warning; CLI test parses the whole stdout as one JSON document.
I7 fixed: vision is opt-in (--vision) with --vision-max-frames cap; env keys alone do not spend money.
I8 fixed: embedded/sidecar subtitles (.srt/.vtt/.ass) take priority over OCR and dedupe by normalized text + time overlap; speaker and objects got their own coverage layers.
Ruling: subtitle cues spanning cuts are split at shot boundaries (payload keeps cue_t_start/end_ms), so v1 scenes keep their text and no span is lost. Cost if wrong: repeated text on adjacent scenes.
Ruling: text coverage is partial even when subtitles cover a shot, because OCR was not run; partial credit uses sampled_ms. Cost if wrong: subtitle-only text caps at 0.9 ratio.
Layers extended: speech, speaker, text, visual, objects, audio, metadata, graph.
Final: pytest -q -> 107 passed; compileall exit 0. Real probe: 10 shots, 28 words, speech 1.0, text partial sampled, audio/speaker/visual/objects skipped with reasons; v1 projection reads back 10 scenes.

Phase 2 review fix pass 2 (after 73e5fe0)
Critical fixed: OCR failure no longer drops subtitle cues. Cues are written before the OCR attempt; coverage splits into partial (subtitle spans) + error (unread spans). result.subtitle_observations counts stored pieces. Test: test_ocr_failure_preserves_subtitle_cues.
Important fixed: OCR sampling that finds nothing is partial with sampled_ms (was empty/full credit); vision one-frame samples are partial, cap-truncated shots are missing, provider all-empty is error. Tests: test_ocr_sampling_that_finds_nothing_is_partial, test_vision_cap_marks_unlooked_shots_missing, test_vision_provider_failure_is_error_not_empty, test_vision_requires_explicit_opt_in, test_vision_fast_profile_never_calls.
Important fixed: extract_subtitles call is guarded; sidecar/embedded subprocess timeouts raise/skip instead of killing the run; ocr_shot raises when no frame can be extracted. Test: test_ocr_shot_raises_when_no_frame_can_be_extracted.
Important fixed: online_reader download logs go to stderr, so URL ingest stdout stays one JSON document.
Minor fixed: vision opt-in/cap tests; chunk decode sample counts asserted; cleanup checks -shm; ASR short-circuits no-audio inputs (no model load) and records the reason; invalid SVAF_ASR_CHUNK_MS falls back with a warning; projection write is atomic (temp + os.replace) and result reports projection ok/failed; dedupe is indexed by normalized text; run config records effective ASR model/chunk and vision key presence; warnings deduped; TOCTOU cleanup only unlinks stores this run created.
Ruling: text and visual layers never report complete from sampling. partial_credit is capped at 0.9 of sampled_ms; caps/crashes use missing/error so they enter the denominator and coverage_gaps. Cost if wrong: sampled layers cap below 1.0 until a full-frame scan exists.
Ruling: ASR/diarization are skipped without an audio stream rather than loading a model to fail. Cost if wrong: a video with a detached audio file needs explicit preprocessing.
Deferred: _resolve_run_id still falls back to a building run (Wave 1 contract); chunk-boundary word duplication; subtitle sidecar language suffixes; projection observation cap 1000/interval; real paid vision and pyannote behavior.
Final: pytest -q -> 114 passed; compileall exit 0. Real probe: 10 shots, 28 words, speech 1.0, text partial (0.033 sampled), v1 projection 10 scenes, projection ok.
Final polish (after 7c97edf): audio detector failure is error; ASS sidecar conversion failures warn; subtitle failure coverage counts pieces per span; atomic export uses unique temp names. Tests: test_audio_detector_failure_is_error_not_skipped.
Final: pytest -q -> 115 passed; compileall exit 0. Review verdict: Ready (no Critical/Important remaining; deferred items documented).

Phase 2 deferred acceptance (E: root, HEAD + working changes)
API ASR: new python/svaf_asr.py adds plan_asr_chunks (10 min core, 1.5 s forward overlap), chunked ffmpeg decode, word-level POST to /audio/transcriptions with 	imestamp_granularities[]=word, offset reassembly, core-boundary filtering and dedupe_words. --asr-mode api|auto plus SVAF_ASR_BASE_URL/SVAF_ASR_API_KEY/SVAF_TRANSCRIBE_MODEL; local mode remains default. v1 svaf_pipeline now uses the same chunked segment API before its local fallback (45-min files no longer upload one WAV).
45-minute probe: synthetic 45:00 fixture -> 5 uploads, bytes [19,248,561 x4, 9,600,561], max 18.36 MB (<25 MB), words at [100, 600100, 1200100, 1800100, 2400100].
Language sidecars: discovers movie.vi.srt/movie.en.vtt/ASS, stores language per cue, selects one track (SVAF_SUBTITLE_LANG; default prefers 
i, otherwise first) and warns when several exist; dedupe key is (text, language).
Tests: 	est_asr.py covers 45-min chunk plan, boundary dedupe, real ffmpeg decode + fake API offsets/auth/WAV bodies, missing config; 	est_extract.py covers language sidecar selection. Suite: pytest -q -> 120 passed; compileall exit 0.
Ruling: API ASR is opt-in (pi/uto), never triggered by a vision key alone. Cost if wrong: users expecting env-key auto-use must pass a flag.
Ruling: API word-level requires a word-capable model (default whisper-1); a segment-only response raises instead of inventing word spans. Cost if wrong: gateways that only expose segment timestamps need local fallback.
Blocked: real credential smoke. No process/user/machine ANTHROPIC_API_KEY, OPENAI_API_KEY, HF_TOKEN, SVAF_ASR_API_KEY or SVAF_VISION_API_KEY; no pyannote/torch installed and no HF model cache. Real 45-min API + pyannote + vision runs need keys/token (and model terms acceptance) before evidence can be recorded.

Phase 2 hybrid agent vision (no new keys)
New python/svaf_agent_vision.py: 
ision-manifest extracts one JPEG per shot + timestamps + response schema; load_vision_replay validates the agent reply. ingest-v2 --vision-replay writes visual observations with extractor gent-vision, the agent model name, evidence and sampled partial coverage; shots without a frame are missing.
MCP: server now exposes svaf_vision_manifest and svaf_ingest_agent_vision, so an MCP client can request frames, use its own vision model and ingest the replay. Tool count 7 -> 9; tests updated.
Real smoke (9 s Vietnam food clip, model deepseek-v4.1-flash-1017): 10 shots, 10 frames, 28 words, 10 agent visual observations, vision provider gent-replay, visual coverage partial 0.033, audio 1.0, speaker skipped (pyannote.audio is not installed), v1 projection 10 scenes.
45-minute local ASR real run: 1,056 words, monotonic, 496 s, 81.8 MB WAV; chunk planning also proven for the API path at 5 uploads / 18.36 MB max with a fake gateway.
Tests: agent vision manifest/replay, MCP manifest+ingest round trip, CLI manifest+replay; pytest -q -> 127 passed; compileall exit 0.
Ruling: agent vision is a replay contract, not a live provider. The agent reads local JPEGs; SVAF records model + evidence. Cost if wrong: no automatic frame analysis without an agent or API.
Ruling: MCP tools accept local frame paths, so server and agent must share a filesystem (the current product is local-first). Cost if wrong: remote MCP deployments need a file-transfer resource later.
Still blocked: real pyannote speaker diarization (no HF_TOKEN, pyannote/torch absent). Real hosted ASR/vision also unneeded for the hybrid path.

Phase 2 real diarization (open backend)
Installed CPU torch/torchaudio, speechbrain, scikit-learn, soundfile; ECAPA model speechbrain/spkrec-ecapa-voxceleb loads with LocalStrategy.COPY (Windows symlink privilege workaround).
New python/svaf_diarize.py: auto backend prefers pyannote when HF_TOKEN exists, otherwise SpeechBrain ECAPA embeddings over faster-whisper VAD windows + agglomerative cosine clustering (threshold 0.70, window 1.5s/hop 0.75s), merged into speaker turns. svaf_extract.diarize_words stays as a wrapper; ingest persists each turn as a `speaker`/`turn` observation with evidence, records speaker_extractor, speaker_model, speakers, speaker_turns and uses the extractor on the speaker coverage row.
Real two-voice fixture (David/Zira SAPI, 19s): 2 speakers, 8 turns, 46 words, speaker coverage 1.0, extractor speechbrain-ecapa. Single-voice fixture: 1 speaker. Ingest max result records both.
Tests: pure clustering/turn merging + real SpeechBrain two-voice test; fixtures test/fixtures/two_speakers.wav|mp4. Suite: pytest -q -> 130 passed; compileall exit 0. The 10k coverage test exposed per-insert fsync on E: (~224s); added SVAFStore.add_coverage_segments (one transaction) and switched the scale test to it.
Ruling: SpeechBrain ECAPA is the default open diarizer; pyannote remains preferred when a token is supplied. Cost if wrong: ECAPA clustering is weaker on overlapping speech and far-field audio.
Ruling: threshold 0.70 is tuned on two clean TTS voices; SVAF_DIARIZER_THRESHOLD exists for real corpora. Cost if wrong: noisy audio may over/under-split speakers.
Phase 0.5 12:35 vertical slice
New `python/svaf_answer.py`: deterministic extractive answer at a timestamp; no LLM. Speech words are grouped into a quote, visual/text claims use the nearest observation, each claim carries observation_id(s), evidence, coverage ratio and gaps for the window. `unknown` when no claims or the window is a gap. CLI: `svaf_cli.py answer <index> 12:35 [--window-ms] [--question]`.
Truth fixture `test/fixtures/truth_1235.json`: 12:00-13:00 context, exact quote "The prototype ships on Friday.", visual slide, OCR text, and a 12:40-12:42 gap. Contract tests cover answered/gap/unknown/v1 projection/CLI.
Evidence: `pytest -q test/test_answer_contract.py` -> 6 passed.

Diarization benchmark (real corpus)
`python/svaf_der.py`: 10 ms frame DER, 250 ms collar, overlap ignored, Hungarian speaker mapping. `python/svaf_diarize_bench.py`: threshold sweep on RTTM.
Corpus: AMI ES2002a/ES2003a Mix-Headset 5-min excerpts (4 speakers each; 175.0s / 178.9s speech). ES2002a tune 0-150s, eval 150-300s; ES2003a held-out full 0-300s.
Results: threshold 0.55-0.90 sweep; 0.85 best with 4 hyp speakers. ES2002a DER 31.2% tune / 31.3% eval; ES2003a held-out DER 25.1%, 5 hyp speakers, 58 turns (ref 4/44). Default threshold changed 0.70 -> 0.85; two-voice fixture still 2 speakers.
Ruling: 25-31% DER is a baseline, not production-grade; ECAPA is a verification embedding. pyannote remains preferred with HF_TOKEN; `SVAF_DIARIZER_THRESHOLD` is the tuning knob. Cost if wrong: noisy/overlap-heavy corpora need re-tuning.
Diarization quality pass (after 34d3a70)
Swept window/hop (1.0-3.0s), VAD threshold/padding, min cluster size and centroid merge distance on four AMI 5-min excerpts (ES2002a, ES2003a, ES2005a, ES2006a; 4 speakers each).
Chosen defaults: VAD threshold 0.30, pad 300ms, min silence 150ms; clustering threshold 0.85; min cluster 2 windows; centroid merge 0.30; window 1.5s/hop 0.75s. Added tiny-cluster reassignment, centroid merging and VAD-region gap filling.
Result: mean DER 32.6% -> 17.1% (ES2002a 31.6->26.2, ES2003a 24.9->13.9, ES2005a 46.5->14.6, ES2006a 27.4->13.5). Hyp speakers 5/4/5/4 vs 4 reference. Two-voice fixture remains 2 speakers/8 turns.
Ruling: lower VAD threshold recovered speech the old settings treated as silence; tiny-cluster reassignment fixed the resulting over-split. Cost if wrong: noisier audio may add false alarms; env knobs documented.
Honest limit: these four excerpts are the tuning/validation set, not a held-out split; 17% DER is a baseline, pyannote remains preferred with HF_TOKEN.
Phase 3 fusion/graph
New `python/svaf_graph.py`: deterministic pass over a ready run. Scene events link every overlapping observation (`event_observations`); entities use UNIQUE(kind,name_norm) with digit/word-number canonicalization; speaker/source mention relations carry an existing evidence_id; claims carry exact text + claim_evidence(stance); micro/meso/macro summaries carry run_id and evidence ids. Rebuild clears the run graph first, so it is idempotent.
Added store APIs: add_event/events/intervals, add_entity/entities, add_relation/relations, add_claim/claims, add_summary/summaries, clear_graph, verify_graph. `verify_graph` fails on uncited relations/claims, orphan entities or events without observations.
CLI: `graph-build <index.svaf>` and `graph-query <index> 12:35`. Tests: canonicalization, cross-modal event, claim/relation evidence, query timestamps, orphan detection, idempotent rebuild, CLI. `pytest -q test/test_graph.py` -> 8 passed.
Ruling: deterministic fusion first; optional LLM graph builder remains a provider layer on the same schema. Cost if wrong: entity rules are conservative and may miss implicit entities.
Acceptance: every relation/claim has evidence; graph query returns timestamps; no orphan entities; claims structurally verifiable.
Held-out diarization split (untouched)
ES2008a 13.7% DER (5 hyp speakers), ES2009a 9.8% (4), ES2010a 15.6% (5); mean 13.0%. Tuning-set mean 17.1%. Confirms the VAD/cluster defaults generalize. pyannote still not run: no HF_TOKEN, package absent.
Phase 4 query/verify
Added `python/svaf_query.py`: FTS5 index over observations/claims/events/summaries, hybrid retrieval, cited query planner, `zoom` with persistent cache, `verify_claim`, chapters. Store adds `index_search`, `search`, `observation`, `evidence`; graph build reindexes. CLI `query`, `zoom`, `verify`, `chapters`; MCP `svaf_query_video`, `svaf_zoom_video`, `svaf_verify_video` (tool count 12).
20-question truth benchmark: Recall@10 1.0, MRR 0.85, every claim cited, gap questions return unknown. `pytest -q test/test_query.py` -> 6 passed.
Ruling: lexical FTS5 is the no-key provider; optional vector search/LLM provider remains later. Cost if wrong: paraphrase queries rely on token overlap.
Ruling: MCP query tools require a v2 `.svaf` store (not `.svaf.json`); v1 remains queryable through the existing v1 tools.
Agent/LLM graph enrichment: `graph-enrich-manifest` exposes observations + evidence; `graph-enrich-apply` accepts entities/relations/claims, requires an observation_id for each relation/claim and reuses its evidence id. Uncited items are dropped; `verify_graph` remains green. Test: test_agent_enrichment_requires_evidence.
v2.0.0 release tail
Added `clip` (ffmpeg range cut from the source) and optional `SVAF_VECTOR=hash` hashed-vector retrieval fused with FTS5 via RRF; `SVAF_VECTOR=off` keeps lexical-only. CLI `clip`; MCP `svaf_clip_video` (13 tools).
Version bumped in package.json and README badge; CHANGELOG 2.0.0 and `docs/RELEASE-v2.0.0.md`; local annotated tag `v2.0.0` (no push).
Final suite: `pytest -q` -> 157 passed; compileall exit 0.
Known tail: vector is hashed, not neural; `svaf_clip` uses source stream copy with re-encode fallback; pyannote still unverified without HF_TOKEN.
Phase 5 evaluation additions
Real-video 20-question benchmark (`test/test_benchmark_real.py`, two-speaker restaurant clip, real ASR + speechbrain diarization + graph): Recall@10 1.00, MRR 0.75, all claims cited. This is beyond the hand-authored truth fixture.
Held-out AMI split extended to four meetings: ES2008a 13.7%, ES2009a 9.8%, ES2010a 15.6%, ES2012a 19.1%; mean 14.6% DER (tuning-set mean 17.1%).
Release v2.0.0 was cut before this evaluation; release notes updated with the four-meeting held-out mean. pyannote still blocked (no HF_TOKEN); LLM enrichment is a replay contract, not a live model-quality study.
v2.1.0 quality pass
Installed `sentence-transformers` 6.3.0 with `all-MiniLM-L6-v2`; `SVAF_VECTOR=st` is now the default when installed, fused with FTS5 via RRF. Hash/off remain. Truth 20Q Recall@10 1.0/MRR 0.85; real-video 20Q Recall@10 1.0/MRR 0.72; zero uncited claims.
Eight-meeting AMI study: four tuning meetings 17.1% mean DER; four untouched held-out meetings 14.6% mean DER (ES2008a 13.7, ES2009a 9.8, ES2010a 15.6, ES2012a 19.1). pyannote still blocked: no HF_TOKEN, gated weights unavailable.
Live LLM graph enrichment: `test/fixtures/graph_enrichment_llm.json` (DeepSeek V4.1 Flash payload) applied through the replay contract; entities/relations/claims verified, evidence attached, `verify_graph` ok.
Release: 2.1.0 tagged locally. Final suite 159 passed; compileall exit 0.
Semantic retrieval benchmark + direct YouTube test
Paraphrase benchmark (`test/fixtures/semantic_20.json`, 30 docs, 20 synonym questions, top-k 5): hash 0.80 Recall / 0.52 MRR; SentenceTransformers 1.00 / 1.00. RRF weight grid 1/1, 0.5/1, 0.25/1, 0/1, 1/1.5 gives identical results because lexical has no hits; keep 1/1 to preserve truth/real lexical strength. Docs: `docs/RETRIEVAL-BENCHMARK.md`.
Direct YouTube test `ad0ujb_wCXM` (15:25): 160 shots, 2,365 ASR words (base), 420 entities, 817 relations, 547 claims, 37 summaries, graph verify ok. DeepSeek (current session model) read only the 25.7KB SVAF block and answered 12/12 questions with timestamps/quotes; one payout answer was run-specific. Docs: `docs/YOUTUBE-TEST-2026-12-12.md`.
pyannote still blocked (no HF_TOKEN); 8-meeting AMI study already recorded (4 tuning 17.1%, 4 held-out 14.6%).
Agent vision applied to YouTube index
Added `apply_vision_replay` + CLI `vision-apply`: applies an agent replay to an existing `.svaf` without re-ingest, replaces prior agent-vision observations/visual coverage, and marks unobserved intervals missing. Test: idempotent reapply.
YouTube test: 20 keyframes (5s-15:00) described by DeepSeek and applied; visual coverage 20 partial intervals / 613s missing; graph rebuilt to 436 entities, 833 relations, 567 claims; visual answers at 00:05/08:20/15:00 returned cited descriptions. pyannote still blocked; HF_TOKEN is for gated speaker weights, not replaceable by an LLM.
Visual benchmark + agent replay apply
`vision-apply` applies a replay to an existing store; it replaces prior agent-vision observations and visual coverage, so reapply is idempotent. Test added.
20-keyframe YouTube benchmark (`test/fixtures/visual_qa_20.json`, manually authored frame labels): 20/20 cited answers, MRR 0.65. A Lombank sign label mismatch exposed an incomplete description; corrected, rerun. Caveat: same DeepSeek model authored descriptions and labels (human-confirmed later, 2026-12-12).
pyannote still blocked: no HF_TOKEN, pyannote absent. HF_TOKEN is for gated speaker weights; DeepSeek cannot substitute diarization.
Cross-model visual labels
Claude Haiku 5.5 and Gemini 4 Argon independently labeled the same 20 frames with no access to the fixture/descriptions: both 20/20 against the current labels. Disagreements for human review: Q12 armored truck vs pickup truck, Q17 orange vs brown duffel bag; Q9 office/conference and Q4 hostage/posture added as accepted label synonyms. Answers and comparison under `docs/visual-review/` (`claude_answers.json`, `gemini_answers.json`, `cross_model.json`). Human `labels.csv` verification was pending at this point; closed by the 2026-12-12 sign-off below.
Sound understanding (PANNs)
Installed `panns-inference` 0.1.1 + Cnn14 checkpoint and AudioSet labels; added `svaf_sound.py` (1s/0.5s windows, top-5, threshold 0.2) and `--sound` ingest option. Sound events are audio observations with evidence and graph claims (predicate `sounds`); FTS indexes payload label.
YouTube 15:25 video: 386 merged events; labels include Gunshot/gunfire, Machine gun, sirens, Music, Vehicle. Ten time-pinned retrieval questions: 10/10 after query terms/time filtering. Docs: `docs/SOUND-BENCHMARK.md`.
Caveat: questions were chosen from detected events, so this is grounding/retrieval, not independent sound accuracy; no human audio labels. DeepSeek cannot hear audio; PANNs does the sound classification.
Independent sound check (ESC-50)
Ten human-labeled ESC-50 clips (siren, engine, dog, footsteps, glass, clock alarm, thunderstorm, car horn, church bells, airplane) score 10/10 top-5 with PANNs. Script `python/svaf_sound_esc50.py`, docs `docs/SOUND-INDEPENDENT.md`. Caveat: ESC-50 has no gunshot class, ten clips is a smoke test, and the audio mirror's license should be checked before commercial use.
Q12/Q17 resolved by frame inspection (1280px frames)
Q12 06:40 is a black pickup truck in a garage (label corrected from truck/van); Q17 14:10 is an orange/tan duffel bag (label `orange`). Indexed Q12 description corrected and `vision-apply`/graph rebuilt; visual benchmark still 20/20, MRR 0.65. Claude and Gemini each score 19/20 on the corrected labels; `labels.csv` human `verified` column is still blank.
Human visual sign-off
User confirmed all 20 visual labels on 2026-12-12 with no further corrections. `docs/visual-review/labels.csv` now records `verified=yes` for every row; `docs/VISUAL-BENCHMARK.md` and `docs/visual-review/README.md` mark review closed. Caveat retained: human confirmation validates the labels, but the 20/20 retrieval score is still not independent of the index because DeepSeek wrote both the descriptions and the original labels.
Cross-modal fusion + second video
`answer_at` now bundles speech, visual, up to six OCR lines and up to five non-speech AudioSet labels, all cited. Added `svaf_fusion_bench.py`, `fusion_qa_10.json` and `fusion_nasa_10.json`.
Game video: 10/10 answers, 40/40 required channel facts. NASA explainer (`_T8cn2J13-4`, 5:31, balanced + sound): 51 shots, 879 words, 88 OCR observations, 35 PANNs events, 18 agent-described frames, graph 78 entities/130 relations/245 claims/27 summaries, verify ok. Fusion on NASA: 10/10, 40/40. Visual coverage 0.16% and OCR 0.9% (sampled), so answers are honestly `partial`; speech/audio coverage 1.0.
Caveat: both fusion fixtures were authored from the fixture's own channels after ingest, not independent human labels; this is a fusion/grounding test and a genre-generalization smoke test. PANNs false positives on NASA audio (Drip, Chopping, Artillery fire). Docs: `docs/FUSION-BENCHMARK.md`, `docs/SECOND-VIDEO-TEST.md`.
Current-video depth: all 51 NASA shots described
Completed one agent description per shot (51/51), re-applied vision and rebuilt the graph. Visual coverage is now complete at shot level: 51 partial intervals, 1.683 s sampled, 0 missing (was 18 frames / 176 s missing). Graph: 87 entities, 172 relations, 278 claims, 27 summaries, verify ok. Rebuild exposed stale-entity orphans; `clear_graph` now prunes entities with no relation/claim references. Added `test_graph_rebuild_prunes_stale_entities`.
Full timeline read written to `docs/CURRENT-VIDEO-READ.md` (Apollo legacy -> Artemis/Orion/SLS -> pre-staging/Gateway -> landing -> reentry/splashdown). Fusion on NASA rechecked 10/10, 40/40. Caveat: one frame per shot, OCR still 0.9%, read authored from the same video.
Current-video depth: second keyframes + denser OCR + full game coverage
NASA: added a second keyframe per shot (102 total, 0 missing, 3.4 s sampled) and ran `ocr-densify` at 8 frames/shot (88->191 text observations, coverage 0.9%->3.7%). Graph 173 entities/283 relations/304 claims/27 summaries, verify ok. Fusion rechecked 10/10, 40/40 after widening OCR context to 8 lines.
GTA: described all 160 shot frames with 8 parallel agents, merged with the 20 curated keyframes (180 visual observations, 0 missing, 5.9 s sampled). Graph 500 entities/1,237 relations/1,077 claims/37 summaries, verify ok. Visual benchmark 20/20 (MRR 0.65), fusion 10/10, 40/40, sound 10/10. Full reads: `docs/GAME-VIDEO-READ.md`, `docs/CURRENT-VIDEO-READ.md`.
Added `svaf_ocr_densify.py` + `ocr-densify` CLI and test. Full suite 175 passed; compile clean.
Caveat: one/two frames per shot is not full motion; OCR is sampled; fusion/read fixtures authored from the same videos.
Dense OCR + motion peaks on both videos
GTA OCR densified 8 frames/shot: 229->2,193 text observations, coverage 1.0%->4.1%. Added `svaf_motion.py` + `motion-manifest` CLI: 2 fps candidates, frame-difference peaks, one per shot. NASA 51 motion peaks merged to 153 visual frames (ratio 1.4%); GTA 148 motion peaks merged to 328 visual frames (ratio 1.05%); both 0 missing. Graphs: NASA 204 entities/331 relations/304 claims; GTA 500/2,235/1,122; both verify ok.
Benchmarks after: GTA fusion 10/10, visual 20/20 (MRR 0.65), sound 10/10; NASA fusion 10/10, 40/40. `answer_at` now includes up to 24 OCR lines and multiple visual frames, since dense OCR can exceed the old limit. Full suite 176 passed; compile clean.
Caveat: motion peaks are 0.5s-resolution frame differences, not optical flow; OCR and frames remain sampled.
Motion scoring v2: optical flow + UI filter
Replaced mean pixel difference with dense Farneback optical flow in `svaf_motion.py`; added `min-score` and OCR-based map/pause filtering (`MAP`, `BRIEF`, `PROGRESS`, `SET DESTINATION`, ...). Regenerated manifests: NASA 51 flow peaks, GTA 147 (one shot's only peak was a map screen, skipped; fixed frame covers it). Reused 35/71 unchanged NASA/GTA descriptions, described only changed frames (16 NASA, 76 GTA) with parallel agents.
Final: NASA 153 visual frames (ratio 1.4%), graph 199/330/304; GTA 327 visual frames (ratio 1.05%), graph 500/2,309/1,122; both verify ok. Benchmarks: GTA fusion 10/10, visual 20/20 MRR 0.65, sound 10/10; NASA fusion 10/10, 40/40. Full suite 176 passed.
Caveat: flow is 2 fps/160px, not full optical flow; UI filter is OCR-keyword based; sample coverage remains.
Productization: unified MCP, install, host, schemas, 3-genre read
Added `svaf_context.py` + MCP `svaf_read` (one token-budgeted `<video_content>` block with citations/coverage/gaps). Canonical MCP `svaf_ingest` -> `svaf_read`; `svaf_answer`, `svaf_coverage`, `svaf_apply_vision`. `_open_store` accepts `.svaf`, `.svaf.json` or cached source; v1-only projections are imported into a temp v2 store. 18 tools total, legacy v1 family retained.
Portable vision: `svaf_vision_manifest(inline_images=true)` returns MCP ImageContent blocks; `svaf_apply_vision` / `svaf_ingest_agent_vision` accept inline replay. MCP 2.x sampling is deprecated (SEP-2577), so image content + inline replay is the supported path.
Distribution: `pyproject.toml` wheel (`svaf`, `svaf-mcp`, `svaf-schemas`), Dockerfile + compose, bearer-token HTTP with non-loopback refusal, OpenAI + Gemini schemas (10 canonical tools). Wheel build and console-script smoke test pass; HTTP 401/200 auth test passes. Docker build not run (Docker unavailable).
Benchmark: briefing fixture (`test/fixtures/read_briefing_10.json`) adds a third genre (NASA Columbia briefing, 2:27, 11 shots, 188 words, 11 visual frames). `svaf_read_bench.py`: 30/30, 100% timestamp citations across game/explainer/briefing. Caveat: pre-registered but authored from the videos; game/NASA fixtures were tuned earlier.
Full suite 183 passed; compile clean.
SVAF v3 core
Added `svaf_look` (CLI `look`, MCP `svaf_look`): extracts actual source frames around a timestamp, returns claims + MCP ImageContent for visual verification; live-tested on NASA (TextContent + 2 ImageContent).
Added `svaf_actions` action tracks (`actions-build`/`tracks`, MCP `svaf_build_tracks`/`svaf_tracks`): heuristic lexicon over shot evidence with motion score, merged spans and evidence. Built on NASA (50 tracks), briefing (9), GTA (157); caveat lexical false positives.
Added OAuth 2.1 resource-server auth: JWT/JWKS validation, `/.well-known/oauth-protected-resource`, `WWW-Authenticate` discovery, static token alongside; tests cover metadata + RS256 JWT. `docs/OAUTH.md`.
Added prewarm (`svaf_prewarm.py`, `SVAF_PREWARM`) and background ingest jobs (`svaf_ingest_async`/`svaf_job_status`) with tests.
Canonical tools 15 / MCP tools 23; schemas regenerated. Benchmark remains 30/30 (game/explainer/briefing), 100% timestamp citations. Full suite 189 passed; compile clean. Docker CI job added (local Docker unavailable).
Bumped version to 3.0.0; release notes `docs/RELEASE-v3.0.0.md`.
v3 production polish: web player, held-out eval, Vietnamese
Added local Starlette web player (`svaf_web.py`, CLI `web`): range-streamed video, event timeline, cited query box, clickable timestamps, frame inspection and coverage bar; TestClient test.
Added held-out 10-question eval (`heldout_10.json`, `svaf_eval.py`) with budget curve: 10/10 at budgets 600/1200/2500/4000, 100% timestamp citations; two fixture timestamp mistakes corrected after first run and documented.
Added Vietnamese query expansion (`svaf_multilingual.py`, glossary + Latin entity preservation) and fixture `vietnamese_qa.json`; query uses expanded retrieval; tested with vector off/hash. Docs WEB-PLAYER.md, HELDOUT-EVAL.md, VIETNAMESE.md.
Full suite 192 passed; wheel 3.0.0 built (139,399 bytes).
