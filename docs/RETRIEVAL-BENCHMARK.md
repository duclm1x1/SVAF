# Retrieval benchmark — truth, real video, semantic paraphrases

Metrics: Recall@k and MRR. All returned claims must carry citations.

## 1. Truth fixture (20 questions)

Hand-authored 12:35 truth store (`test/fixtures/truth_1235.json`).

| Provider | Recall@10 | MRR |
|---|---:|---:|
| FTS5 + hash vector | 1.0 | 0.85 |
| FTS5 + SentenceTransformers | 1.0 | 0.85 |

## 2. Real-video (20 questions)

Two-speaker restaurant clip, real ASR + diarization + graph
(`test/fixtures/questions_real_20.json`).

| Provider | Recall@10 | MRR |
|---|---:|---:|
| FTS5 + hash vector | 1.0 | 0.75 |
| FTS5 + SentenceTransformers | 1.0 | 0.72 |

These questions are mostly lexical, so the neural provider does not improve
them.

## 3. Paraphrase benchmark (20 questions)

30 documents, 20 questions using synonyms with little/no word overlap
(`test/fixtures/semantic_20.json`). Top-k = 5.

| Provider | Recall@5 | MRR |
|---|---:|---:|
| FTS5 + hash vector | 0.80 | 0.52 |
| FTS5 + SentenceTransformers | **1.00** | **1.00** |

This is the benchmark that isolates semantic retrieval: the questions say
“car”, “doctor”, “buy”, “baby”, “fast”, “cheap”, “building”, “start”,
“mailman”, “movie” while the documents say “automobile”, “physician”,
“purchased”, “infant”, “velocity”, “inexpensive”, “edifice”, “commenced”,
“courier”, “motion picture”.

## RRF weights

`SVAF_RRF_FTS` and `SVAF_RRF_VECTOR` control the fusion weights (default 1.0
each). On the paraphrase set the lexical side returns no hits, so
`1/1`, `0.5/1`, `0.25/1`, `0/1` and `1/1.5` all give the same result:
hash 0.80/0.52, ST 1.00/1.00. We kept `1/1` because it preserves the strong
lexical results on the truth/real sets.

## Reproduce

```bash
pytest -q test/test_query.py
```

The semantic comparison runs hash and ST against the same store and asserts
ST recall is strictly higher.
