import pytest
from fastapi.testclient import TestClient

from groundwire import __version__, main
from groundwire.config import settings
from groundwire.local_search import LocalSearchProvider
from groundwire.providers.demo import DemoProvider
from groundwire.rate_limit import SlidingWindowRateLimiter

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def isolate_api_state(tmp_path, monkeypatch):
    provider = LocalSearchProvider(tmp_path / "test-index")
    monkeypatch.setattr(main.service, "provider", provider)
    main.service.cache.clear()
    monkeypatch.setattr(settings, "groundwire_api_key", None)
    monkeypatch.setattr(main, "rate_limiter", SlidingWindowRateLimiter(60))
    return provider


def test_health_reports_local_search_engine():
    assert main.app.version == __version__
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["provider"] == "local"
    assert response.json()["indexed_documents"] == 0


def test_search_returns_results_and_citations(isolate_api_state):
    isolate_api_state.index.upsert_documents([{
        "url": "https://example.com/ollama",
        "title": "Ollama local model runner",
        "text": "Ollama lets developers run local language models on their own hardware.",
        "description": "Run local LLMs.",
        "domain": "example.com",
        "published_at": "",
    }])

    response = client.post("/v1/search", json={"query": "Ollama local models", "limit": 5})
    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "local"
    assert payload["results"][0]["title"] == "Ollama local model runner"
    assert payload["citations"][0]["id"] == "[1]"
    assert payload["citations"][0]["url"] == payload["results"][0]["url"]


def test_search_rejects_empty_query():
    response = client.post("/v1/search", json={"query": ""})
    assert response.status_code == 422


def test_index_stats_available():
    response = client.get("/v1/index/stats")
    assert response.status_code == 200
    assert "documents" in response.json()


def test_index_stats_returns_409_for_non_local_provider(monkeypatch):
    monkeypatch.setattr(main.service, "provider", DemoProvider())
    response = client.get("/v1/index/stats")
    assert response.status_code == 409


def test_api_key_protects_search_and_stats(monkeypatch):
    monkeypatch.setattr(settings, "groundwire_api_key", "secret-token")

    assert client.post("/v1/search", json={"query": "test"}).status_code == 401
    assert client.get("/v1/index/stats").status_code == 401
    assert client.post(
        "/v1/search",
        json={"query": "test"},
        headers={"X-API-Key": "wrong"},
    ).status_code == 401

    assert client.post(
        "/v1/search",
        json={"query": "test"},
        headers={"X-API-Key": "secret-token"},
    ).status_code == 200
    assert client.get(
        "/v1/index/stats",
        headers={"X-API-Key": "secret-token"},
    ).status_code == 200


def test_rate_limit_applies_to_search_and_stats(monkeypatch):
    monkeypatch.setattr(main, "rate_limiter", SlidingWindowRateLimiter(1))

    first = client.get("/v1/index/stats")
    assert first.status_code == 200

    blocked = client.post("/v1/search", json={"query": "test"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_search_returns_502_when_provider_raises(monkeypatch):
    class FailingProvider:
        name = "failing"

        async def search(self, query: str, limit: int):
            raise RuntimeError("boom")

    monkeypatch.setattr(main.service, "provider", FailingProvider())
    response = client.post("/v1/search", json={"query": "boom"})
    assert response.status_code == 502


def test_search_ui_served_at_root():
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Groundwire" in response.text
    assert "/v1/search/passages" in response.text
