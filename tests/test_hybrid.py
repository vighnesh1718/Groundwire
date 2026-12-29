import asyncio
import math

from groundwire.indexing.hybrid import (
    EmbeddingStore,
    cosine_similarity,
    reciprocal_rank_fusion,
)
from groundwire.local_search import LocalSearchProvider


def test_cosine_and_rrf():
    assert math.isclose(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine_similarity([1.0], [1.0, 2.0]) == 0.0

    fused = reciprocal_rank_fusion([
        ["https://example.com/a", "https://example.com/b"],
        ["https://example.com/b", "https://example.com/c"],
    ])
    assert fused[0][0] == "https://example.com/b"
    assert len(fused) == 3


def test_embedding_store_and_hybrid_local_search(tmp_path):
    index_path = tmp_path / "index"
    embed_db = tmp_path / "embeddings.sqlite3"
    provider = LocalSearchProvider(
        index_path,
        embed_db_path=embed_db,
        embed_model="test-embed",
    )
    provider.index.upsert_documents([
        {
            "url": "https://example.com/lexical",
            "title": "Async concurrency",
            "text": "Python asyncio task groups coordinate concurrent coroutines cleanly.",
            "domain": "example.com",
            "content_hash": "h1",
        },
        {
            "url": "https://example.com/semantic",
            "title": "Parallel work coordination",
            "text": "Structured worker pools let programs juggle multiple I/O jobs safely.",
            "domain": "example.com",
            "content_hash": "h2",
        },
    ])

    store = EmbeddingStore(embed_db)
    store.upsert_many([
        ("https://example.com/lexical", "test-embed", "h1", [0.8, 0.2]),
        ("https://example.com/semantic", "test-embed", "h2", [1.0, 0.0]),
    ])
    assert store.count("test-embed") == 2
    assert store.get_content_hash("https://example.com/semantic", "test-embed") == "h2"
    hits = store.search([1.0, 0.0], "test-embed", limit=5)
    assert hits[0][0] == "https://example.com/semantic"
    store.close()

    class StubEmbedder:
        async def embed(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    provider._embedder = StubEmbedder()
    results = asyncio.run(provider.search("asyncio", limit=5))
    urls = [str(r.url) for r in results]
    # Hybrid RRF returns both the exact keyword match and the semantic-only match.
    assert "https://example.com/lexical" in urls
    assert "https://example.com/semantic" in urls

    class BrokenEmbedder:
        async def embed(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("ollama offline")

    provider._embedder = BrokenEmbedder()
    fallback = asyncio.run(provider.search("asyncio", limit=5))
    assert len(fallback) == 1
    assert str(fallback[0].url) == "https://example.com/lexical"
