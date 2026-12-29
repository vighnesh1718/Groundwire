from __future__ import annotations

import array
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

import httpx


def _pack_vector(vector: Sequence[float]) -> bytes:
    buf = array.array("f", (float(x) for x in vector))
    return buf.tobytes()


def _unpack_vector(blob: bytes) -> array.array:
    buf = array.array("f")
    buf.frombytes(blob)
    return buf


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute cosine similarity between two equal-length float vectors."""
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b):
        dot += a * b
        norm_a += a * a
        norm_b += b * b
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[str]],
    *,
    k: int = 60,
) -> list[tuple[str, float]]:
    """Fuse multiple ordered URL lists using Reciprocal Rank Fusion (RRF)."""
    scores: dict[str, float] = defaultdict(float)
    offset = max(1, int(k))
    for ranking in rankings:
        seen: set[str] = set()
        for rank, url in enumerate(ranking, start=1):
            if not url or url in seen:
                continue
            seen.add(url)
            scores[url] += 1.0 / (offset + rank)
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


class EmbeddingStore:
    """Zero-dependency SQLite store for compact float32 document embeddings."""

    def __init__(self, path: str | Path = "data/embeddings.sqlite3"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS doc_embeddings (
                url TEXT NOT NULL,
                model TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                dims INTEGER NOT NULL,
                vector BLOB NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (url, model)
            )
            """
        )
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_embeddings_model ON doc_embeddings(model)"
        )
        self.connection.commit()

    def get_content_hash(self, url: str, model: str) -> str:
        row = self.connection.execute(
            "SELECT content_hash FROM doc_embeddings WHERE url=? AND model=? LIMIT 1",
            (url, model),
        ).fetchone()
        return str(row["content_hash"]) if row else ""

    def upsert(self, url: str, model: str, content_hash: str, vector: Sequence[float]) -> None:
        packed = _pack_vector(vector)
        self.connection.execute(
            """
            INSERT INTO doc_embeddings(url, model, content_hash, dims, vector, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(url, model) DO UPDATE SET
                content_hash=excluded.content_hash,
                dims=excluded.dims,
                vector=excluded.vector,
                updated_at=excluded.updated_at
            """,
            (
                url,
                model,
                content_hash,
                len(vector),
                packed,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self.connection.commit()

    def upsert_many(self, rows: Iterable[tuple[str, str, str, Sequence[float]]]) -> int:
        now_iso = datetime.now(timezone.utc).isoformat()
        payload = [
            (url, model, content_hash, len(vector), _pack_vector(vector), now_iso)
            for url, model, content_hash, vector in rows
            if url and model and vector
        ]
        if not payload:
            return 0
        self.connection.executemany(
            """
            INSERT INTO doc_embeddings(url, model, content_hash, dims, vector, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(url, model) DO UPDATE SET
                content_hash=excluded.content_hash,
                dims=excluded.dims,
                vector=excluded.vector,
                updated_at=excluded.updated_at
            """,
            payload,
        )
        self.connection.commit()
        return len(payload)

    def search(self, query_vector: Sequence[float], model: str, limit: int = 20) -> list[tuple[str, float]]:
        if not query_vector or not model:
            return []
        dims = len(query_vector)
        rows = self.connection.execute(
            "SELECT url, dims, vector FROM doc_embeddings WHERE model=?",
            (model,),
        ).fetchall()
        scored: list[tuple[str, float]] = []
        for row in rows:
            if int(row["dims"]) != dims:
                continue
            vec = _unpack_vector(row["vector"])
            sim = cosine_similarity(query_vector, vec)
            if sim > 0.0:
                scored.append((str(row["url"]), sim))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[: max(1, limit)]

    def count(self, model: str | None = None) -> int:
        if model:
            row = self.connection.execute(
                "SELECT COUNT(*) FROM doc_embeddings WHERE model=?",
                (model,),
            ).fetchone()
        else:
            row = self.connection.execute("SELECT COUNT(*) FROM doc_embeddings").fetchone()
        return int(row[0])

    def close(self) -> None:
        self.connection.close()


class OllamaEmbedder:
    """Client for Ollama's local /api/embed endpoint (zero extra ML dependencies)."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 30.0,
    ):
        if not model or not model.strip():
            raise ValueError("Embedding model name is required")
        self.model = model.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": texts},
            )
            response.raise_for_status()
            payload = response.json()
        embeddings = payload.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise ValueError("Unexpected embedding response shape from Ollama")
        return [[float(v) for v in vector] for vector in embeddings]
