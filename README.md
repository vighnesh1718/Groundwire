# Groundwire

**A self-hostable web-search gateway for local LLMs and AI agents.**

Groundwire gives applications a provider-neutral HTTP API for web search. Instead of wiring Brave, Google Programmable Search, or Tavily into every model integration, point your application at Groundwire and switch providers through configuration.

It is intended for people running local models with Ollama, self-hosted agents, small applications, and teams that want control over search providers, keys, caching, and deployment.

- **Maintainer:** Vighnesh
- **License:** MIT
- **Python:** 3.10+
- **Framework:** FastAPI

## Purpose

A local LLM cannot reliably know what changed yesterday. Groundwire is the retrieval bridge: your application decides when to search, Groundwire retrieves web results, and your application passes those sources to the model as context.

Groundwire does not make a model browse by itself, train a model, or guarantee that a generated answer is true. It supplies a search tool and structured source metadata. The agent/model integration decides when to call it and how to cite returned sources.

## Features

- One normalized `POST /v1/search` endpoint.
- Adapters for **Brave Search**, **Exa**, and **Tavily**, plus a legacy Google Custom Search adapter for eligible existing accounts.
- Offline demo provider; no API key needed for development.
- Normalized title, URL, snippet, source, rank, optional publication date and score.
- Parallel `citations` array with stable result IDs.
- Process-local TTL/LRU cache.
- Per-client in-process rate limiting.
- Optional API-key protection using `X-API-Key`.
- Configurable outbound timeout and sanitized API errors.
- Dockerfile, Compose deployment, and Ollama tool-calling example.

## Architecture

~~~text
Local app / agent / Ollama
          |
          | POST /v1/search
          v
     Groundwire API
          |
   auth + rate limit
          |
    TTL/LRU cache
          |
    provider adapter
     /      |       \
  Brave   Exa     Tavily
          Google (legacy)
          |
   normalized results
   + citation metadata
          |
          v
Local app adds sources to the model prompt
~~~

Groundwire is a gateway, not an agent framework. Your application owns the prompt, tool-call policy, final response, and source-quality decisions.

## Quick start

### 1. Clone and install

~~~bash
git clone https://github.com/vighnesh1718/Groundwire.git
cd Groundwire
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
# .venv\Scripts\Activate.ps1

pip install -e ".[dev]"
~~~

### 2. Start the API

The default provider is `demo`, so no credentials are needed.

~~~bash
uvicorn groundwire.main:app --host 127.0.0.1 --port 8000 --reload
~~~

Interactive API docs: `http://127.0.0.1:8000/docs`. Health check: `GET /health`.

### 3. Search

~~~bash
curl -X POST http://127.0.0.1:8000/v1/search \
  -H "Content-Type: application/json" \
  -d '{"query":"What is Ollama?","limit":5}'
~~~

The demo provider returns sample `example.com` results, not live search results. Configure a live provider to retrieve current pages.

Example response shape:

~~~json
{
  "query": "What is Ollama?",
  "provider": "demo",
  "cached": false,
  "results": [
    {
      "title": "Demo result 1: What is Ollama?",
      "url": "https://example.com/search-result-1",
      "snippet": "This is sample data from Groundwire's offline demo provider.",
      "source": "example.com",
      "rank": 1,
      "published_at": null,
      "score": null
    }
  ],
  "citations": [
    {
      "id": "[1]",
      "title": "Demo result 1: What is Ollama?",
      "url": "https://example.com/search-result-1",
      "source": "example.com",
      "published_at": null
    }
  ]
}
~~~

## Configure a provider

Copy the environment template and edit it:

~~~bash
cp .env.example .env
~~~

Restart Groundwire after changing environment variables.

### Brave Search

Obtain a Brave Search API key, then set:

~~~dotenv
GROUNDWIRE_PROVIDER=brave
BRAVE_API_KEY=your_brave_api_key
~~~

The adapter sends the key in Brave's `X-Subscription-Token` header.

### Google Custom Search (legacy; retiring January 1, 2027)

Google states that the Custom Search JSON API is closed to new customers and that existing customers must transition by **January 1, 2027**. This adapter is retained temporarily for existing customers only. Do not select it for a new deployment; use Exa, Brave, or Tavily instead.

Existing eligible customers can configure their already-issued credentials:

~~~dotenv
GROUNDWIRE_PROVIDER=google
GOOGLE_API_KEY=your_existing_google_api_key
GOOGLE_CSE_ID=your_existing_search_engine_id
~~~

The adapter requests at most 10 results per provider call. The Google service's announced retirement date is imminent, so this compatibility adapter will be removed after the upstream service is discontinued.

### Tavily

Obtain a Tavily API key, then set:

~~~dotenv
GROUNDWIRE_PROVIDER=tavily
TAVILY_API_KEY=your_tavily_api_key
~~~

The adapter maps Tavily's result content, relevance score, and publication date (when provided) into the common response.

### Exa

1. Create an Exa API key.
2. Configure:

~~~dotenv
GROUNDWIRE_PROVIDER=exa
EXA_API_KEY=your_exa_api_key
~~~

The adapter uses Exa's Search API with the automatic search mode and relevance-focused highlights. Exa returns ranked results and may include publication dates.

### Environment variables

| Variable | Default | Purpose |
|---|---:|---|
| `GROUNDWIRE_PROVIDER` | `demo` | `demo`, `brave`, `exa`, `google` (legacy), or `tavily` |
| `GROUNDWIRE_CACHE_TTL` | `60` | Cache lifetime in seconds; `0` disables useful cache hits |
| `GROUNDWIRE_CACHE_MAX_ITEMS` | `256` | Maximum cached queries per process |
| `GROUNDWIRE_REQUEST_TIMEOUT` | `15` | Outbound provider timeout in seconds |
| `GROUNDWIRE_RATE_LIMIT_PER_MINUTE` | `60` | Requests per client IP per minute; `0` disables limiting |
| `GROUNDWIRE_API_KEY` | empty | Optional key required in `X-API-Key` |
| `BRAVE_API_KEY` | empty | Brave credential |
| `GOOGLE_API_KEY` | empty | Google Custom Search credential |
| `GOOGLE_CSE_ID` | empty | Google search engine ID |
| `TAVILY_API_KEY` | empty | Tavily credential |
| `EXA_API_KEY` | empty | Exa credential |

Never commit `.env` or include provider keys in issues. `.env.example` contains placeholders only.

## API reference

### `GET /health`

Returns process health and the configured provider name.

~~~json
{"status":"ok","provider":"brave"}
~~~

This is not an upstream credential or provider-availability check.

### `POST /v1/search`

Request:

~~~json
{
  "query": "latest developments in local language models",
  "limit": 5
}
~~~

- `query`: required string, 1–1000 characters.
- `limit`: optional integer, 1–20; default 5.

Response fields:

| Field | Meaning |
|---|---|
| `query` | Original query |
| `provider` | Adapter used |
| `cached` | Whether results came from this process's cache |
| `results` | Normalized search results |
| `citations` | Compact attribution records for the results |

Each result contains `title`, `url`, `snippet`, `source`, and `rank`, plus optional `published_at` and `score`. Citation IDs (`[1]`, `[2]`, …) correspond to result ranks. Use the returned URL; do not ask the model to invent citations.

Errors:
- `422` invalid request.
- `401` missing/invalid API key when authentication is configured.
- `429` per-client rate limit exceeded; includes `Retry-After`.
- `502` upstream search request failed. Raw upstream bodies and secrets are not returned.

## Use Groundwire with Ollama

`examples/ollama_tool_search.py` is a runnable reference integration. It registers a `web_search` function tool with Ollama, lets the model request a search, calls Groundwire, then returns results and citations to the model.

Pull a model with tool-calling support, for example:

~~~bash
ollama pull qwen2.5:7b
~~~

Start Ollama, run Groundwire with a live provider, then:

~~~bash
python examples/ollama_tool_search.py
~~~

Optional variables:
- `OLLAMA_BASE_URL` defaults to `http://127.0.0.1:11434`.
- `OLLAMA_MODEL` defaults to `qwen2.5:7b`.
- `GROUNDWIRE_URL` defaults to `http://127.0.0.1:8000`.
- `GROUNDWIRE_API_KEY` is needed only when API-key auth is enabled.

This is a tool integration, not an automatic browser agent. The model chooses whether to call the tool. Tool-calling behavior differs across models and Ollama versions.

## Docker deployment

~~~bash
cp .env.example .env
# Edit .env and select a live provider if live results are required.
docker compose up --build -d
docker compose logs -f
~~~

The API is exposed on port `8000`. Stop it with `docker compose down`.

For public deployments, put Groundwire behind TLS and an authenticated reverse proxy, set `GROUNDWIRE_API_KEY`, restrict inbound access with a firewall, and keep the environment file private.

## Development and tests

~~~bash
pip install -e ".[dev]"
pytest -q
~~~

GitHub Actions tests Python 3.10, 3.11, and 3.12. Unit tests cover the API contract, Google/Tavily normalization, caching, and rate limiting. CI does not make live provider calls; test real credentials separately before deployment.

## Operational notes and limitations

- Cache and rate limiter are **in-memory and process-local**. They reset on restart and are not shared between workers or replicas. Use one worker per instance for predictable limits; add a shared Redis implementation before horizontal scaling.
- Rate limits use the client IP visible to the ASGI app. Configure trusted proxy handling deliberately; do not blindly trust arbitrary forwarded headers.
- A static API key helps protect a private service but does not replace TLS, user-level authorization, secret rotation, or a production identity system.
- Search providers have separate pricing, quotas, regions, and terms. Groundwire does not bundle paid search access.
- Snippets and dates are provider-supplied and may be incomplete or stale. Verify important claims at the source URL.
- Demo output is sample data and must not be treated as current facts.

## Contributing

Bug reports, provider adapters, tests, docs, and deployment feedback are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before submitting a pull request.

## Roadmap

- [x] Brave, Exa, and Tavily adapters; legacy Google Custom Search compatibility
- [x] Citation metadata
- [x] Ollama tool-calling example
- [x] Docker and Compose deployment
- [x] Optional authentication, rate limiting, and TTL/LRU cache
- [ ] Redis-backed shared cache and distributed rate limiting
- [ ] Provider health probes and observability metrics
- [ ] More adapters based on community demand

## Maintainer

Created and maintained by **Vighnesh**. Groundwire is an independent open-source project.

[Repository](https://github.com/vighnesh1718/Groundwire) · [Issues](https://github.com/vighnesh1718/Groundwire/issues) · [Contributing](CONTRIBUTING.md)
