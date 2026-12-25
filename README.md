# Groundwire

A small, self-hostable web-search gateway for local LLM applications.

Groundwire gives local models and agents a provider-neutral HTTP interface for web search. It starts with an offline demo provider and an optional Brave Search adapter, so development does not require an API key.

## Features

- FastAPI endpoint: `POST /v1/search`
- Provider interface designed for additional search backends
- Normalized results with title, URL, snippet, source and rank
- In-memory TTL cache
- Health endpoint and environment-based configuration
- Demo mode for local development and tests

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -e ".[dev]"
uvicorn groundwire.main:app --reload
```

Then try:

```bash
curl -X POST http://127.0.0.1:8000/v1/search \
  -H "Content-Type: application/json" \
  -d '{"query":"What is Ollama?"}'
```

## Brave Search

Set `GROUNDWIRE_PROVIDER=brave` and `BRAVE_API_KEY` in your environment. Keep API keys out of source control.

## API

- `GET /health`
- `POST /v1/search` with JSON `{"query":"...", "limit":5}`

## Roadmap

- [ ] More provider adapters
- [ ] Persistent/shared cache
- [ ] Ollama tool-call examples
- [ ] Rate limiting and observability
- [ ] Container image and deployment guide

## Project

Created and maintained by **Vighnesh**. Contributions and practical feedback are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
