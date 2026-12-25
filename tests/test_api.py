from fastapi.testclient import TestClient
from groundwire.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_search_demo_provider():
    response = client.post("/v1/search", json={"query": "Ollama", "limit": 2})
    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "demo"
    assert len(payload["results"]) == 2
    assert payload["results"][0]["rank"] == 1
    assert payload["citations"][0]["id"] == "[1]"
    assert payload["citations"][0]["url"] == payload["results"][0]["url"]


def test_search_rejects_empty_query():
    response = client.post("/v1/search", json={"query": ""})
    assert response.status_code == 422
