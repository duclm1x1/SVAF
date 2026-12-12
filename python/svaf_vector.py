"""Optional dependency-free vector retrieval.

This is a hashed bag-of-words/char-trigram vector, not a neural embedding. It
adds fuzzy overlap to the FTS hits without an external model or key. Disable
with ``SVAF_VECTOR=off``; the default ``hash`` mode keeps the release
self-contained. A neural provider can implement the same table later.
"""

from __future__ import annotations

import hashlib
import json
import math
import re

DEFAULT_DIM = 256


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


def cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right))


def ensure_vector_table(store) -> None:
    with store._lock:
        columns = {
            row["name"] for row in store._conn.execute(
                "PRAGMA table_info(search_vectors)"
            ).fetchall()
        }
        if columns and "text" not in columns:
            store._conn.execute("DROP TABLE search_vectors")
        store._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS search_vectors (
              kind TEXT NOT NULL,
              ref_id INTEGER NOT NULL,
              run_id INTEGER NOT NULL,
              t_start_ms INTEGER NOT NULL,
              t_end_ms INTEGER NOT NULL,
              text TEXT NOT NULL,
              vector_json TEXT NOT NULL,
              PRIMARY KEY (kind, ref_id, run_id)
            )
            """
        )


def index_vectors(store, run_id: int | None = None) -> int:
    resolved = store._resolve_run_id(run_id)
    ensure_vector_table(store)
    with store._lock, store._conn:
        store._conn.execute(
            "DELETE FROM search_vectors WHERE run_id = ?", (resolved,)
        )
        rows = store._conn.execute(
            "SELECT text, kind, ref_id, t_start_ms, t_end_ms FROM search_fts"
            " WHERE run_id = ?", (str(resolved),),
        ).fetchall()
        values = [
            (
                row["kind"], int(row["ref_id"]), resolved,
                int(row["t_start_ms"]), int(row["t_end_ms"]),
                row["text"], json.dumps(embed(row["text"])),
            )
            for row in rows if row["text"].strip()
        ]
        store._conn.executemany(
            "INSERT OR REPLACE INTO search_vectors"
            " (kind, ref_id, run_id, t_start_ms, t_end_ms, text, vector_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        store._conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES"
            " ('vector_index_run_id', ?)",
            (str(resolved),),
        )
        return len(values)


def search_vectors(store, query: str, *, limit: int = 10) -> list[dict]:
    ensure_vector_table(store)
    resolved = store._resolve_run_id()
    query_vector = embed(query)
    with store._lock:
        rows = store._conn.execute(
            "SELECT * FROM search_vectors WHERE run_id = ?", (resolved,)
        ).fetchall()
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
    import os

    return os.environ.get("SVAF_VECTOR", "hash").lower() not in (
        "off", "0", "false", "none"
    )
