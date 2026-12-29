import asyncio

from groundwire.crawler.backend import FrontierBackend, partition_host
from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.indexing.language import stemmer_tokenizer_for_language
from groundwire.indexing.rerank import OllamaEmbeddingReranker, TermProximityReranker
from groundwire.indexing.sharded import ShardedIndexStore, shard_for_url
from groundwire.indexing.store import TantivyIndexStore
from groundwire.local_search import LocalSearchProvider


def test_sharded_index_routes_searches_suggests_and_optimizes(tmp_path):
    store = ShardedIndexStore(tmp_path / "sharded", num_shards=3)
    docs = [
        {
            "url": f"https://example.com/page-{i}",
            "title": f"Groundwire Shard Document {i}",
            "text": f"Distributed Tantivy sharded search engine guide number {i} for local LLMs.",
            "domain": "example.com",
            "content_hash": f"hash-{i}",
        }
        for i in range(9)
    ]
    assert store.upsert_documents(docs) == 9
    assert store.document_count == 9
    assert store.stats()["shards"] == 3
    assert shard_for_url("https://example.com/page-0", 3) == shard_for_url("https://example.com/page-0", 3)

    # Replacing a document updates the exact same shard without duplicating count.
    updated = dict(docs[0], title="Updated Groundwire Shard Guide 0")
    store.upsert_documents([updated])
    assert store.document_count == 9

    results = store.search("sharded search engine", limit=5)
    assert len(results) == 5
    assert [r.rank for r in results] == [1, 2, 3, 4, 5]

    passages = store.search_passages("local LLMs", limit=3, max_chars=200)
    assert len(passages) == 3

    fetched = store.get_documents_by_urls([docs[0]["url"], docs[4]["url"]])
    assert set(fetched.keys()) == {docs[0]["url"], docs[4]["url"]}

    assert any(item["suggestion"] == "sharded" for item in store.suggest("sha", limit=5))
    assert store.optimize()["documents"] == 9


def test_frontier_protocol_and_host_partitioning(tmp_path):
    frontier = SQLiteFrontier(tmp_path / "part.sqlite3")
    try:
        assert isinstance(frontier, FrontierBackend)
        hosts = [f"site-{i}.example.com" for i in range(20)]
        partitions = {h: partition_host(h, 2) for h in hosts}
        assert set(partitions.values()) == {0, 1}

        for h in hosts:
            frontier.enqueue(f"https://{h}/", 0)

        picked_p0 = []
        while True:
            item = frontier.next_url_interleaved(partition_index=0, num_partitions=2)
            if item is None:
                break
            picked_p0.append(item[0])

        expected_p0 = {f"https://{h}/" for h, p in partitions.items() if p == 0}
        assert set(picked_p0) == expected_p0
    finally:
        frontier.close()


def test_stemming_and_proximity_and_embedding_rerankers(tmp_path):
    assert stemmer_tokenizer_for_language("en") == "en_stem"
    assert stemmer_tokenizer_for_language("es") == "es_stem"
    assert stemmer_tokenizer_for_language("unknown") == "default"

    stemmed = TantivyIndexStore(tmp_path / "en-index", stem_language="en")
    stemmed.upsert_documents([{
        "url": "https://example.com/stem",
        "title": "Crawling and Indexing Web Pages",
        "text": "Our crawler indexes documents continuously using inverted postings.",
        "domain": "example.com",
        "content_hash": "hs-1",
    }])
    assert len(stemmed.search("crawl index", limit=3)) == 1

    # Proximity reranker boosts exact adjacent phrase over spread-out terms.
    prox = TermProximityReranker(blend_weight=0.30)
    reranked = prox.rerank(
        "inverted index",
        [
            {
                "url": "https://example.com/far",
                "title": "Notes",
                "text": "inverted data structures take lots of unrelated filler words before index appears",
                "score": 0.90,
            },
            {
                "url": "https://example.com/near",
                "title": "Notes",
                "text": "Groundwire builds an inverted index for fast local search",
                "score": 0.85,
            },
        ],
        limit=2,
    )
    assert reranked[0]["url"] == "https://example.com/near"
    assert reranked[0]["ranking_signals"]["ordered_bigram"] == 1.0

    # LocalSearchProvider integrates proximity reranking transparently.
    provider = LocalSearchProvider(tmp_path / "en-index", enable_proximity_rerank=True)
    hits = asyncio.run(provider.search("crawl index", limit=2))
    assert len(hits) == 1

    # Optional async embedding reranker uses cosine similarity.
    class StubEmbedder:
        async def embed(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0], [0.1, 0.9], [0.95, 0.05]]

    emb_reranker = OllamaEmbeddingReranker(StubEmbedder(), blend_weight=0.5)
    emb_out = asyncio.run(
        emb_reranker.rerank_async(
            "query",
            [
                {"url": "https://example.com/1", "title": "A", "text": "x", "score": 0.9},
                {"url": "https://example.com/2", "title": "B", "text": "y", "score": 0.8},
            ],
            limit=2,
        )
    )
    assert emb_out[0]["url"] == "https://example.com/2"
