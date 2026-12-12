"""Optional vector retrieval: neural sentence-transformers or hash fallback.

``SVAF_VECTOR`` selects:

- ``st`` / ``neural`` — SentenceTransformers (default when installed),
  model ``all-MiniLM-L6-v2`` unless ``SVAF_VECTOR_MODEL`` overrides;
- ``hash`` — dependency-free hashed word/char-trigram vectors;
- ``off`` — lexical FTS only.

The provider is recorded in store meta so an index built with one provider is
not queried with another.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re

DEFAULT_DIM = 256
ST_MODEL = os.environ.get(
    "SVAF_VECTOR_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
)
_MODEL = None


def _st_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("sentence_transformers") is not None


def active_provider() -> str:
    value = os.environ.get("SVAF_VECTOR", "").strip().lower()
    if value in ("off", "0", "false", "none"):
        return "off"
    if value in ("st", "neural", "sentence-transformers"):
        return "st" if _st_available() else "hash"
    if value in ("hash", "hashed"):
        return "hash"
    return "st" if _st_available() else "hash"


def _load_model():
    global _MODEL
    if _MODEL is None:
        from sentence_transformers import SentenceTransformer

        _MODEL = SentenceTransformer(ST_MODEL)
    return _MODEL


def embed(text: str, dim: int = DEFAULT_DIM) -> list[float]:
    vector = [0.0] * dim
    value = str(text).casefold()
    words = re.findall(r"[^\W_]+", value, re.UNICODE)
    features = [(word, 1.0) for word in words]
    compact = re.sub(r"\s+", " ", value)
    for index in range(max(0, len(compact) - 2)):
        features.append((compact[index:index + 3], 0.4))
    for feature, weight in features:
        digest = hashlib.sha1(feature.encode("utf-8")).digest()
        slot = int.from_bytes(digest[:4], "big") % dim
        vector[slot] += weight
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def embed_many(texts: list[str], provider: str) -> list[list[float]]:
    if provider == "st":
        model = _load_model()
        return [
            [float(value) for value in row]
            for row in model.encode(texts, normalize_embeddings=True)
        ]
    return [embed(text) for text in texts]


def cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def ensure_vector_table(store) -> None:
    with store._lock:
        columns = {
            row["name"] for row in store._conn.execute(
                "PRAGMA table_info(search_vectors)"
            ).fetchall()
        }
        if columns and ("text" not in columns or "provider" not in columns):
            store._conn.execute("DROP TABLE search_vectors")
        store._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS search_vectors (
              kind TEXT NOT NULL,
              ref_id INTEGER NOT NULL,
              run_id INTEGER NOT NULL,
              provider TEXT NOT NULL,
              t_start_ms INTEGER NOT NULL,
              t_end_ms INTEGER NOT NULL,
              text TEXT NOT NULL,
              vector_json TEXT NOT NULL,
              PRIMARY KEY (kind, ref_id, run_id, provider)
            )
            """
        )


def index_vectors(store, run_id: int | None = None) -> int:
    resolved = store._resolve_run_id(run_id)
    ensure_vector_table(store)
    provider = active_provider()
    with store._lock, store._conn:
        rows = store._conn.execute(
            "SELECT text, kind, ref_id, t_start_ms, t_end_ms FROM search_fts"
            " WHERE run_id = ?", (str(resolved),),
        ).fetchall()
        texts = [row["text"] for row in rows if row["text"].strip()]
        try:
            vectors = embed_many(texts, provider)
        except Exception:
            provider = "hash"
            vectors = embed_many(texts, provider)
        store._conn.execute(
            "DELETE FROM search_vectors WHERE run_id = ?", (resolved,)
        )
        values = []
        cursor = 0
        for row in rows:
            if not row["text"].strip():
                continue
            values.append((
                row["kind"], int(row["ref_id"]), resolved, provider,
                int(row["t_start_ms"]), int(row["t_end_ms"]),
                row["text"], json.dumps(vectors[cursor]),
            ))
            cursor += 1
        store._conn.executemany(
            "INSERT OR REPLACE INTO search_vectors"
            " (kind, ref_id, run_id, provider, t_start_ms, t_end_ms,"
            "  text, vector_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        store._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES"
            " ('vector_index_run_id', ?)",
            (str(resolved),),
        )
        store._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES"
            " ('vector_provider', ?)",
            (provider,),
        )
        return len(values)


def search_vectors(store, query: str, *, limit: int = 10) -> list[dict]:
    ensure_vector_table(store)
    resolved = store._resolve_run_id()
    provider = store.meta.get("vector_provider") or active_provider()
    with store._lock:
        rows = store._conn.execute(
            "SELECT * FROM search_vectors WHERE run_id = ? AND provider = ?",
            (resolved, provider),
        ).fetchall()
    if not rows:
        return []
    query_vector = embed_many([query], provider)[0]
    scored = []
    for row in rows:
        score = cosine(query_vector, json.loads(row["vector_json"]))
        if score > 0:
            scored.append({
                "text": row["text"],
                "kind": row["kind"],
                "ref_id": int(row["ref_id"]),
                "t_start_ms": int(row["t_start_ms"]),
                "t_end_ms": int(row["t_end_ms"]),
                "score": float(score),
            })
    scored.sort(key=lambda item: -item["score"])
    return scored[:limit]


def enabled() -> bool:
    return active_provider() != "off"
