from fastapi.testclient import TestClient

from groundwire import main
from groundwire.config import settings
from groundwire.indexing.passages import extract_best_passages, split_into_passages
from groundwire.indexing.store import TantivyIndexStore
from groundwire.local_search import LocalSearchProvider
from groundwire.providers.demo import DemoProvider
from groundwire.rate_limit import SlidingWindowRateLimiter


def test_split_into_passages_respects_boundaries_and_overlap():
    text = " ".join(f"Sentence number {i} explains inverted search indexing cleanly." for i in range(25))
    chunks = split_into_passages(text, max_chars=220, overlap_chars=40)
    assert len(chunks) >= 3
    assert all(len(chunk) <= 220 for chunk in chunks)
    assert split_into_passages("Short text.", max_chars=220) == ["Short text."]


def test_extract_best_passages_respects_max_per_doc_and_token_budget():
    docs = [
        {
            "title": "Doc A",
            "url": "https://example.com/a",
            "domain": "example.com",
            "score": 0.9,
            "text": (
                "Unrelated preface words. " * 20
                + "Tantivy inverted index postings lists accelerate lexical search queries. "
                + "More unrelated filler words. " * 20
                + "Tantivy segments are immutable files merged in the background."
            ),
        },
        {
            "title": "Doc B",
            "url": "https://example.com/b",
            "domain": "example.com",
            "score": 0.85,
            "text": "Tantivy inverted index stores term dictionaries for rapid local retrieval.",
        },
    ]
    passages = extract_best_passages(
        "Tantivy inverted index",
        docs,
        limit=5,
        max_chars=180,
        max_per_doc=1,
        token_budget=60,
    )
    assert len(passages) >= 1
    assert len(passages) <= 2
    assert sum(p["approx_tokens"] for p in passages) <= 60 or len(passages) == 1
    assert all("Tantivy" in p["passage"] for p in passages)


def test_store_and_api_passage_search(tmp_path, monkeypatch):
    store = TantivyIndexStore(tmp_path / "index")
    store.upsert_documents([{
        "url": "https://example.com/guide",
        "title": "Groundwire Guide",
        "text": (
            "General overview of search engine design and crawling. " * 12
            + "Passage retrieval lets local LLMs stay inside compact token budgets with citations. "
            + "Additional notes about Docker volumes and configuration." * 6
        ),
        "domain": "example.com",
        "content_hash": "hash-g",
    }])
    results = store.search_passages("local LLMs token budgets", limit=3, max_chars=220, max_per_doc=1)
    assert len(results) == 1
    assert "token budgets" in results[0].passage

    provider = LocalSearchProvider(tmp_path / "index")
    monkeypatch.setattr(main.service, "provider", provider)
    main.service.cache.clear()
    monkeypatch.setattr(settings, "groundwire_api_key", None)
    monkeypatch.setattr(main, "rate_limiter", SlidingWindowRateLimiter(60))

    client = TestClient(main.app)
    resp = client.post(
        "/v1/search/passages",
        json={"query": "local LLMs token budgets", "limit": 3, "max_chars": 220},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["provider"] == "local"
    assert payload["total_approx_tokens"] > 0
    assert payload["citations"][0]["id"] == "[1]"

    monkeypatch.setattr(main.service, "provider", DemoProvider())
    assert client.post("/v1/search/passages", json={"query": "test"}).status_code == 409
