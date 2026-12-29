from fastapi.testclient import TestClient

from groundwire import main
from groundwire.config import settings
from groundwire.indexing.store import TantivyIndexStore
from groundwire.local_search import LocalSearchProvider
from groundwire.providers.demo import DemoProvider
from groundwire.rate_limit import SlidingWindowRateLimiter


def test_fuzzy_fallback_suggestions_did_you_mean_and_optimize(tmp_path):
    store = TantivyIndexStore(tmp_path / "index")
    store.upsert_documents([
        {
            "url": "https://example.com/asyncio",
            "title": "Python asyncio task groups",
            "text": "Structured concurrency with asyncio runs concurrent tasks cleanly.",
            "domain": "example.com",
            "content_hash": "h-1",
        },
        {
            "url": "https://example.com/tantivy",
            "title": "Tantivy inverted search engine",
            "text": "Tantivy stores inverted postings lists inside immutable segments.",
            "domain": "example.com",
            "content_hash": "h-2",
        },
    ])

    # Exact prefix autocomplete preserves leading terms.
    suggestions = store.suggest("python asy", limit=5)
    assert any(item["suggestion"] == "python asyncio" for item in suggestions)

    # Typo query still retrieves relevant document via fuzzy fallback.
    fuzzy_results = store.search("asynico", limit=3)
    assert len(fuzzy_results) >= 1
    assert str(fuzzy_results[0].url) == "https://example.com/asyncio"

    # Did-you-mean suggests corrected spelling.
    assert store.did_you_mean("tantviy") == "tantivy"
    assert store.did_you_mean("asyncio") is None

    # Optimize merges/GCs without losing documents.
    report = store.optimize()
    assert report["documents"] == 2
    assert report["segments_after"] >= 1


def test_suggest_and_metrics_endpoints(tmp_path, monkeypatch):
    provider = LocalSearchProvider(tmp_path / "index")
    provider.index.upsert_documents([{
        "url": "https://example.com/mcp",
        "title": "Groundwire MCP server",
        "text": "Groundwire exposes an MCP server for local AI agents.",
        "domain": "example.com",
        "content_hash": "h-mcp",
    }])
    monkeypatch.setattr(main.service, "provider", provider)
    main.service.cache.clear()
    main.metrics.reset()
    monkeypatch.setattr(settings, "groundwire_api_key", None)
    monkeypatch.setattr(main, "rate_limiter", SlidingWindowRateLimiter(60))

    client = TestClient(main.app)
    s_resp = client.get("/v1/suggest", params={"q": "gro", "limit": 5})
    assert s_resp.status_code == 200
    assert any(item["suggestion"] == "groundwire" for item in s_resp.json()["suggestions"])

    search_resp = client.post("/v1/search", json={"query": "groundwrie", "limit": 3})
    assert search_resp.status_code == 200
    assert search_resp.json()["did_you_mean"] == "groundwire"

    m_resp = client.get("/metrics")
    assert m_resp.status_code == 200
    assert "text/plain" in m_resp.headers["content-type"]
    body = m_resp.text
    assert "groundwire_search_requests_total" in body
    assert "groundwire_indexed_documents 1" in body

    monkeypatch.setattr(main.service, "provider", DemoProvider())
    assert client.get("/v1/suggest", params={"q": "test"}).status_code == 409
