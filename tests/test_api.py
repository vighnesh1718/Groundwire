from fastapi.testclient import TestClient

from groundwire import main
from groundwire.local_search import LocalSearchProvider

client = TestClient(main.app)


def test_health_reports_local_search_engine():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["provider"] == "local"


def test_search_returns_results_and_citations(tmp_path, monkeypatch):
    provider = LocalSearchProvider(tmp_path / "test-index")
    provider.index.upsert_documents([{
        "url": "https://example.com/ollama",
        "title": "Ollama local model runner",
        "text": "Ollama lets developers run local language models on their own hardware.",
        "description": "Run local LLMs.",
        "domain": "example.com",
        "published_at": "",
    }])
    monkeypatch.setattr(main.service, "provider", provider)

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
