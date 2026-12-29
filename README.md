# Groundwire

**An independent, self-hostable web search engine with its own crawler, index, and ranking layer.**

Groundwire is being built as a search engine—not just an API wrapper around existing search platforms. It discovers public web pages, extracts their main content, stores documents in its own persistent full-text index, and retrieves and ranks pages through its own search API.

The first milestone is intentionally focused: a polite, scope-limited single-node crawler and a local search index that developers can run on their own machines or servers. It is suitable for experiments, curated topic indexes, documentation search, and local-LLM grounding.

- **Maintainer:** Vighnesh
- **License:** MIT
- **Python:** 3.10+
- **Index engine:** Tantivy (Rust full-text indexing library with Python bindings)
- **Crawler state:** SQLite
- **Content extraction:** Trafilatura + Beautiful Soup
- **API:** FastAPI

## What Groundwire is

Groundwire owns the search pipeline:

1. **Discover:** start from seed URLs and discover links within the selected site scope.
2. **Fetch politely:** check robots.txt, apply per-host delays, limit response size, and avoid private network destinations.
3. **Extract:** remove page boilerplate and extract article text and metadata.
4. **Deduplicate:** normalize URLs and calculate content fingerprints.
5. **Index:** write title, body, URL, domain, and metadata into a persistent Tantivy inverted index.
6. **Retrieve:** use Tantivy's BM25-based full-text retrieval with title-field boosting.
7. **Rank:** apply Groundwire's first reranking layer using lexical relevance, title match, exact-title phrase, freshness, and content-length signals.
8. **Serve:** return structured results and citation metadata through a stable HTTP API.

Tantivy is an indexing library, not a hosted search service. Groundwire owns the crawler, document pipeline, ranking layer, API, configuration, and deployment. The external search-provider adapters remain optional fallbacks and are not the default search path.

## Current implementation status

| Capability | Status |
|---|---|
| Scope-limited HTTP(S) crawler with sitemap discovery | Implemented |
| Multi-format extraction (HTML, Markdown, plain text, optional PDF) | Implemented |
| robots.txt checks, per-host locks, and async concurrency | Implemented |
| Public-address checks and redirect revalidation | Implemented |
| URL normalization and content fingerprinting | Implemented |
| Persistent SQLite crawl frontier and link graph | Implemented |
| PageRank authority scoring blended into ranking | Implemented |
| Persistent Tantivy inverted index (single or sharded, optional stemmers) | Implemented |
| URL-based document replacement and batched commits | Implemented |
| BM25 retrieval with boosted title field and lenient query fallback | Implemented |
| Groundwire ranking layer, query-aware snippets, typo fallback, and freshness routing | Implemented |
| Optional proximity & Ollama embedding second-stage rerankers | Implemented |
| Query autocomplete suggestions (`GET /v1/suggest`) and "did you mean" hints | Implemented |
| Zero-dependency language detection and `language` / `--lang` filtering | Implemented |
| Built-in local web search UI (`GET /`) | Implemented |
| Prometheus-format metrics endpoint (`GET /metrics`) | Implemented |
| Crawler exponential backoff retries and dead-letter queue (`groundwire dead-letters`) | Implemented |
| Pluggable `FrontierBackend` protocol and host-partitioned worker mode | Implemented |
| Tantivy index maintenance / compaction (`groundwire optimize`) | Implemented |
| Passage-level retrieval with token-budget control (`/v1/search/passages`) | Implemented |
| Built-in stdio MCP server (`groundwire mcp`) | Implemented |
| Optional hybrid lexical + Ollama embedding search (RRF) | Implemented |
| Conditional recrawling (`ETag` / `Last-Modified` / HTTP 304) and adaptive scheduling | Implemented |
| Canonical URL extraction and redirect frontier consolidation | Implemented |
| Curated evaluation dataset, benchmark CLI (`groundwire eval`), and CI regression test | Implemented |
| CLI for crawl, recrawl, search, passages, suggest, embed, eval, optimize, dead-letters, mcp, and stats | Implemented |
| FastAPI search, passage, suggest, metrics, and index stats endpoints (auth + rate limiting) | Implemented |
| Redis/Postgres frontier adapters, cross-node replication, JS rendering | Roadmap |

This is an early search-engine implementation. It does not yet crawl the entire internet, execute JavaScript, or ship a pre-built multi-node cluster runtime.

## What's new

Major capabilities in Groundwire's core engine:

- **Built-in MCP server (`groundwire mcp`):** Zero-dependency stdio JSON-RPC server exposing `groundwire_search`, `groundwire_search_passages`, and `groundwire_stats` directly to AI agents and local LLM workflows.
- **Built-in local web search UI (`GET /`):** Zero-build HTML/CSS/JS search console served directly by FastAPI with Pages and Passages modes, language and token-budget controls, live index stats, and optional API-key support.
- **Language detection & freshness-aware routing:** Zero-dependency script/stopword detector (`en`, `es`, `fr`, `de`, `pt`, `it`, `hi`, `ja`, `ko`, `zh`, `ru`, `ar`) with `language` / `--lang` filtering, plus automatic recency boosting when queries ask for `latest`, `recent`, `news`, `changelog`, or recent years.
- **Curated eval dataset & CI regression test:** Ships `examples/eval_corpus.jsonl` and `examples/eval_queries.jsonl` tested automatically in CI (`MRR >= 0.85`, `NDCG@5 >= 0.85`) and runnable via `groundwire eval --corpus`.
- **Typo tolerance & query suggestions:** Automatic fuzzy-term fallback when exact searches return no hits, `did_you_mean` spelling hints on `/v1/search`, autocomplete via `GET /v1/suggest` (`groundwire suggest`), and datalist/click-to-retry support in the web UI.
- **Observability, retries & maintenance:** Prometheus text-format `GET /metrics`, transient `429`/`5xx`/timeout retries with exponential backoff and `Retry-After` support, SQLite dead-letter tracking (`groundwire dead-letters`, `--retry-dead`), and `groundwire optimize` to merge Tantivy segments and garbage-collect obsolete files.
- **Sharded Tantivy indexing (`--shards`):** `ShardedIndexStore` deterministically routes URLs by SHA-256 across `shard_0..shard_{N-1}` with global BM25 scatter/gather normalization, O(1) shard lookups, cross-shard suggestions, and multi-shard compaction.
- **Partitioned worker contract (`FrontierBackend`):** Formal pluggable frontier protocol plus deterministic host partitioning (`--worker-id` / `--num-workers`) so multiple workers crawl disjoint hosts politely.
- **Language-aware stemming & second-stage rerankers:** Optional Tantivy built-in stemmers (`--stem-language` for `en`, `es`, `fr`, `de`, `pt`, `it`, `ru`, `nl`, `sv`, `fi`, `da`, `no`), zero-dependency `TermProximityReranker` (`GROUNDWIRE_PROXIMITY_RERANK=true`), and optional async `OllamaEmbeddingReranker`.
- **Passage-level retrieval (`/v1/search/passages`, `groundwire search --passages`):** Returns overlapping grounded chunks scored against the query with `max_chars`, `max_per_doc`, and approximate `token_budget` controls.
- **Sitemap discovery (`--use-sitemaps`):** Reads `Sitemap:` directives from `robots.txt` (or `/sitemap.xml`), safely expands `<sitemapindex>` files while rejecting XML entities/DOCTYPEs, and filters to allowed hosts.
- **Multi-format content extraction:** Indexes HTML (Trafilatura + BeautifulSoup), Markdown (preserving `#` headings and links), plain text, and optional PDFs (`pip install -e ".[pdf]"`).
- **Link graph & PageRank authority:** Stores normalized in-scope links in SQLite, computes iterative normalized PageRank scores after crawls, and blends authority into ranking when present.
- **Optional hybrid search (BM25 + Ollama embeddings via RRF):** Run `groundwire embed --model nomic-embed-text` and set `GROUNDWIRE_EMBED_MODEL` to fuse Tantivy lexical search with semantic cosine similarity using Reciprocal Rank Fusion — falling back cleanly to lexical search when Ollama is offline.
- **Concurrent host-interleaved crawling (`--concurrency`):** Runs multiple async workers with per-host locks and `robots.txt` deduplication so multi-domain crawls run in parallel while staying polite per host.
- **Adaptive recrawl scheduling (`--recrawl-due`):** Uses `ETag` / `Last-Modified` (`304 Not Modified`) and adjusts each URL's next recrawl interval based on whether its content changed.
- **Benchmark evaluation CLI (`groundwire eval`):** Evaluates `MRR` and `NDCG@k` against any JSONL query dataset.
- **Safer search & batched indexing:** Lenient query fallback (`C++`, `foo:bar`, unbalanced quotes), safe date parsing, query-aware snippets, batched Tantivy commits (`--commit-every`), lazy index opening, and `/v1/index/stats` auth + rate limiting.

## Architecture

~~~text
Seed URLs
   |
   v
SQLite URL frontier ---- crawl state / duplicate fingerprints
   |
   v
Crawler
   |-- URL normalization + site scope
   |-- robots.txt + host delay
   |-- HTTP fetch + size limits
   |-- redirect / public-IP checks
   |
   v
HTML extraction (Trafilatura)
   |
   v
Document pipeline
   |-- metadata
   |-- content hash
   |-- same-content deduplication
   |
   v
Tantivy inverted index
   |
   v
Candidate retrieval (BM25)
   |
   v
Groundwire ranking layer
   |-- title match
   |-- phrase signal
   |-- freshness
   |-- content quality
   |
   v
FastAPI /v1/search ---- CLI search ---- local LLMs and applications
~~~

## Quick start

### 1. Install

Clone the repository and install Groundwire with its development tools:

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

The Tantivy Python binding is pinned to the 0.26.x line to retain compatibility with Python 3.10. If your platform does not have a compatible wheel, package installation may require a Rust toolchain.

### 2. Crawl a small site

Start with a documentation page or a site that you own or are allowed to crawl:

~~~bash
groundwire crawl https://docs.python.org/3/ \
  --max-pages 100 \
  --max-depth 2 \
  --delay 2
~~~

This crawls up to 100 HTML pages, following links up to depth 2. The crawler restricts discovery to the seed host and its subdomains by default. Use `--exact-hosts-only` to disable subdomain discovery.

The crawler uses a minimum delay of two seconds between requests to the same host. A longer crawl delay declared in robots.txt takes precedence.

### 3. Search your index

~~~bash
groundwire search "python asyncio task groups" --limit 10
~~~

### 4. Start the HTTP API

~~~bash
uvicorn groundwire.main:app --host 127.0.0.1 --port 8000
~~~

Search your own index:

~~~bash
curl -X POST http://127.0.0.1:8000/v1/search \
  -H "Content-Type: application/json" \
  -d '{"query":"python asyncio task groups","limit":5}'
~~~

The local index is created lazily the first time a search, health check, or stats endpoint runs. Crawl some pages before expecting search results.

## CLI reference

Groundwire installs a `groundwire` command.

### Crawl

~~~bash
groundwire crawl URL [URL ...] \
  --max-pages 100 \
  --max-depth 2 \
  --delay 2 \
  --timeout 15 \
  --max-bytes 2000000 \
  --commit-every 25 \
  --concurrency 1 \
  --use-sitemaps \
  --max-retries 2 \
  --shards 1 \
  --index-path data/index \
  --state-path data/crawl.sqlite3
~~~

Options:
- `--max-pages`: maximum successful page downloads in one run.
- `--max-depth`: maximum link depth from the seed URLs.
- `--delay`: minimum seconds between requests to the same host.
- `--timeout`: per-request timeout in seconds.
- `--max-bytes`: maximum decoded response size for one page.
- `--commit-every`: number of indexed pages buffered before committing and reloading Tantivy.
- `--concurrency`: number of concurrent async workers across hosts (per-host locks keep politeness delays intact).
- `--use-sitemaps`: discover URLs from `robots.txt` `Sitemap:` directives or `/sitemap.xml` (up to `--max-sitemaps`).
- `--recrawl`: re-queue all completed URLs and send stored `If-None-Match` / `If-Modified-Since` headers.
- `--recrawl-due`: re-queue only completed URLs whose adaptive `next_recrawl_at` time has elapsed.
- `--max-retries` / `--retry-dead`: retry transient HTTP/network failures with exponential backoff and re-queue dead-lettered URLs.
- `--shards` / `--stem-language`: split a new index across `N` Tantivy shards and optionally pick a built-in Tantivy stemmer (e.g., `en`, `es`, `fr`).
- `--worker-id` / `--num-workers`: partition queued hosts across multiple worker processes.
- `--exact-hosts-only`: do not follow links to subdomains.
- `--index-path` and `--state-path`: persistent index and frontier locations.

The crawl frontier is persistent. Pass `--recrawl` or `--recrawl-due` to re-check previously completed URLs using conditional HTTP requests (`ETag` / `Last-Modified` / HTTP `304 Not Modified`).

### Search (pages or passages)

~~~bash
groundwire search "your search terms" --limit 10
groundwire search "your search terms" --lang en --passages --max-chars 600 --token-budget 1200
~~~

Searches the local Tantivy index (and optionally fuses Ollama embeddings when `--embed-model` or `GROUNDWIRE_EMBED_MODEL` is set) and prints JSON with rank, URL, title, snippet/passage, source, and score.

### MCP server (AI agents & local LLMs)

~~~bash
groundwire mcp --index-path data/index --state-path data/crawl.sqlite3
~~~

Runs Groundwire as a dependency-free stdio MCP server exposing `groundwire_search`, `groundwire_search_passages`, and `groundwire_stats`.

### Embeddings (optional hybrid search)

~~~bash
groundwire embed --model nomic-embed-text --ollama-url http://127.0.0.1:11434
~~~

Computes float32 embeddings for new or updated documents using Ollama's local `/api/embed` endpoint and stores them in `data/embeddings.sqlite3`. Set `GROUNDWIRE_EMBED_MODEL=nomic-embed-text` to enable Reciprocal Rank Fusion (RRF) during search.

### Evaluation

~~~bash
groundwire eval examples/eval_queries.jsonl --corpus examples/eval_corpus.jsonl --k 5
groundwire eval path/to/eval.jsonl --k 10
~~~

Reads JSONL queries (`{"query": "...", "relevant_urls": {"https://...": 3}}` or a list of URLs) and outputs `MRR` and `NDCG@k`. Pass `--corpus` to benchmark against a temporary index without touching `data/index`.

### Suggestions, maintenance & dead letters

~~~bash
groundwire suggest "python asy" --limit 8
groundwire optimize --index-path data/index
groundwire dead-letters --state-path data/crawl.sqlite3
~~~

Pass `--max-retries N` (default `2`) and `--retry-dead` to `groundwire crawl` to tune transient-error retries and re-queue previously dead-lettered URLs.

### Stats

~~~bash
groundwire stats
~~~

Displays indexed document counts, Tantivy segments, crawl-frontier state, link graph edges, and authority URL counts.

## Search API

### `GET /`

Serves Groundwire's built-in local web search UI (Pages & Passages modes, live index stats, language filter, token budget, and optional `X-API-Key` input).

### `GET /v1/suggest`

Returns autocomplete completions from indexed title and body terms (`?q=<prefix>&limit=8`).

### `GET /metrics`

Returns Prometheus exposition metrics (`groundwire_search_requests_total`, cache hits/misses, latency sum/count, rate-limit blocks, and `groundwire_indexed_documents`). Uses the same optional `X-API-Key` check and rate limit.

### `GET /health`

Returns process health, the active backend, and (for the local backend) the indexed document count.

### `GET /v1/index/stats`

Returns local index statistics, including the document count, segment count, and index path. Uses the same optional `X-API-Key` check and rate limit as `/v1/search`. Returns HTTP 409 when an external fallback provider is selected.

### `POST /v1/search/passages`

Returns grounded passage chunks optimized for LLM context windows with optional `max_chars` (120–2000), `max_per_doc` (1–5), and `token_budget` (50–32000) limits, plus matching citations and `total_approx_tokens`. Uses the same optional `X-API-Key` check and rate limit. Returns HTTP 409 for external providers that do not support passage retrieval.

### `POST /v1/search`

Request:

~~~json
{
  "query": "python asyncio task groups",
  "limit": 5
}
~~~

- `query`: required string, 1–1000 characters.
- `limit`: optional integer, 1–20; defaults to 5.

The response contains:
- `provider`: `local` when Groundwire's own index is used.
- `results`: ordered results with title, URL, snippet, source, rank, and score.
- `citations`: matching title, URL, source, and citation ID (for example `[1]`).
- `cached`: whether the process-local query cache supplied the result.

When `GROUNDWIRE_API_KEY` is configured, send it using `X-API-Key`. Rate limiting is per client IP and process. Error codes include 401 (authentication), 422 (invalid request), 429 (rate limit), and 502 (search operation failed).

## How ranking works today

Tantivy retrieves candidates using BM25 over the title and body fields, with the title field boosted by 3x during query construction. Groundwire then applies a transparent first-stage reranker:

| Signal | Current weight | Purpose |
|---|---:|---|
| Normalized BM25 score | 70% | Core lexical relevance |
| Query-token coverage in title | 16% | Prefer descriptive titles |
| Exact query phrase in title | 5% | Reward a direct title match |
| Publication freshness | 5% | Small recency preference |
| Content length quality | 4% | Downweight very thin text |

For each returned result, Groundwire also builds a **query-aware snippet** centered on the strongest matching passage in the extracted body text (falling back to the meta description or lead text when no query terms appear in the body). Queries containing special syntax characters (such as `C++`, colons, or unbalanced quotes) automatically fall back to plain-word parsing instead of failing.

These are initial heuristic weights, not learned ranking coefficients. The ranking module records its individual signals in the candidate pipeline to make later evaluation and tuning easier. Domain authority, link graph metrics, language-aware ranking, semantic retrieval, and learned-to-rank are future work.

## Crawler safety and scope

The crawler is deliberately conservative:

- Only HTTP and HTTPS URLs are accepted.
- Each seed determines the host scope; links outside that scope are ignored.
- robots.txt is checked before requesting a page. A 4xx robots response is treated as unavailable, while server errors, unexpected redirects, and network failures fail closed.
- The larger of the configured delay and robots crawl-delay is applied per host.
- Redirect targets are revalidated for domain scope and public IP addresses.
- Loopback, private, link-local, reserved, and non-global IP destinations are rejected before a connection is attempted.
- Only HTML/XHTML responses are extracted. Each page has a configurable response-size cap.
- Content hashes are stored to avoid indexing identical article content from multiple URLs.

Run the crawler only on public sites you are permitted to access. Identify the crawler, respect site terms and rate limits, and never attempt to bypass authentication, paywalls, CAPTCHAs, or access controls. robots.txt is a crawler preference protocol, not an access-control or authorization mechanism.

The current implementation is single-process and sequential. DNS is checked before connection, but this early version is not a hardened multi-tenant crawler and should not be exposed as an arbitrary-URL crawling service.

## Data and deployment

By default Groundwire stores:
- Tantivy index: `data/index`
- SQLite frontier: `data/crawl.sqlite3`

Both locations can be changed using environment variables or CLI options. The `data/` directory is ignored by Git because it contains generated crawl and index data, not source code.

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `GROUNDWIRE_PROVIDER` | `local` | `local` (default), `demo`, `brave`, `exa`, `google` (legacy), or `tavily` |
| `GROUNDWIRE_INDEX_PATH` | `data/index` | Local Tantivy index directory |
| `GROUNDWIRE_INDEX_SHARDS` | `1` | Number of Tantivy shards (`>1` enables `ShardedIndexStore`) |
| `GROUNDWIRE_STEM_LANGUAGE` | empty | Optional Tantivy stemmer language for newly created indexes (e.g. `en`, `es`, `fr`) |
| `GROUNDWIRE_PROXIMITY_RERANK` | `false` | Enable zero-dep `TermProximityReranker` second-stage reranking |
| `GROUNDWIRE_CRAWL_DB_PATH` | `data/crawl.sqlite3` | SQLite frontier, link graph, and authority database |
| `GROUNDWIRE_EMBED_DB_PATH` | `data/embeddings.sqlite3` | Optional SQLite store for float32 document embeddings |
| `GROUNDWIRE_EMBED_MODEL` | empty | Optional Ollama embedding model to enable hybrid RRF search |
| `GROUNDWIRE_OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama server URL used by `groundwire embed` and hybrid search |
| `GROUNDWIRE_CRAWLER_USER_AGENT` | GroundwireBot | User-Agent sent by the crawler |
| `GROUNDWIRE_CACHE_TTL` | `30` | Search cache lifetime in seconds |
| `GROUNDWIRE_CACHE_MAX_ITEMS` | `512` | Maximum cached queries per API process |
| `GROUNDWIRE_REQUEST_TIMEOUT` | `15` | Default provider/API timeout |
| `GROUNDWIRE_RATE_LIMIT_PER_MINUTE` | `60` | Search API requests per client per minute; `0` disables it |
| `GROUNDWIRE_API_KEY` | empty | Optional API key for the search API |

### Docker

~~~bash
cp .env.example .env
docker compose up --build -d
~~~

The Compose file mounts a named volume at `/app/data` so the index and frontier survive container replacement. Crawl from inside the container:

~~~bash
docker compose exec groundwire groundwire crawl https://docs.python.org/3/ --max-pages 100 --max-depth 2 --delay 2
~~~

Search API is available on port 8000. Put it behind TLS and a reverse proxy before exposing it publicly. Set `GROUNDWIRE_API_KEY` and firewall the service. Do not expose crawler command execution to untrusted users.

## Optional external fallbacks

Groundwire's own local index is the default and primary architecture. The existing adapters remain available for comparison or fallback while the independent index grows:

- Brave: `GROUNDWIRE_PROVIDER=brave` and `BRAVE_API_KEY`.
- Exa: `GROUNDWIRE_PROVIDER=exa` and `EXA_API_KEY`.
- Tavily: `GROUNDWIRE_PROVIDER=tavily` and `TAVILY_API_KEY`.
- Google Custom Search: retained as a legacy adapter for existing eligible customers only; the upstream API is scheduled to retire on January 1, 2027.

Selecting a fallback provider routes the search API through that provider rather than through the local index. The crawler and Tantivy index remain the core Groundwire project.

## Development and tests

~~~bash
pip install -e ".[dev]"
pytest -q
~~~

CI tests Python 3.10, 3.11, and 3.12. Unit tests cover URL normalization and scope checks, HTML/Markdown/canonical extraction, sitemap parsing and index expansion, SQLite frontier/link graph/PageRank/recrawl scheduling/retries/dead letters/partitioning, `FrontierBackend` protocol compliance, mocked crawling (robots, redirects, malformed headers, size caps, conditional recrawling, sitemaps, concurrency, transient `503` retries), ranking/snippets/freshness routing/language detection/stemming/proximity & embedding rerankers, typo tolerance and autocomplete suggestions, passage-level retrieval, hybrid RRF embedding search and fallback, sharded Tantivy scatter/gather indexing, stdio MCP server round-trips, curated benchmark evaluation (`MRR`/`NDCG@5`), index batching/optimization, service caching, `/metrics`, web UI serving, provider adapters, and API auth/rate-limit/error paths. CI does not crawl live sites or verify real DNS behavior. Run a small crawl against a site you control before a production deployment.

## Roadmap

### Phase 1 — Single-node independent search engine
- [x] Durable SQLite URL frontier
- [x] Scope-limited HTTP(S) crawler
- [x] robots.txt checks and per-host politeness delay
- [x] HTML article extraction and metadata
- [x] URL normalization and content fingerprints
- [x] Tantivy persistent inverted index
- [x] BM25 candidate retrieval and title boosting
- [x] First-party heuristic reranking
- [x] CLI, API, stats, and Docker data persistence

### Phase 2 — Better search quality and recrawling
- [x] Conditional recrawling using HTTP ETag and Last-Modified (`--recrawl`)
- [x] Adaptive recrawl scheduling (`--recrawl-due`)
- [x] Canonical URL discovery and redirect frontier consolidation
- [x] Query-aware passage snippets and lenient query-syntax fallback
- [x] Sitemap discovery (`--use-sitemaps`)
- [x] Evaluation metric helpers and benchmark CLI (`groundwire eval`)
- [x] Markdown, plain text, and optional PDF (`groundwire-search[pdf]`) extraction
- [x] Curated public search evaluation dataset and CI regression test
- [x] Language detection and `--lang` / `language` filtering
- [x] Language-specific stemming/tokenization analyzers (opt-in Tantivy stemmers via `--stem-language`)
- [x] Ranking experiments and query suggestions (fuzzy fallback, `did_you_mean`, `/v1/suggest`)

### Phase 3 — Link graph and scale
- [x] Link graph storage and PageRank authority signals in SQLite
- [x] Concurrent host-interleaved async crawler (`--concurrency`)
- [x] Pluggable `FrontierBackend` protocol and host-partitioned worker mode (`--worker-id` / `--num-workers`)
- [x] Sharded Tantivy index store with global BM25 scatter/gather (`--shards`)
- [x] Queue retry/backoff and dead-letter handling (single-node SQLite)
- [x] Metrics (`/metrics`) and index maintenance (`groundwire optimize`)
- [ ] Redis/Postgres frontier adapters, cross-node replication, tracing, and crawl dashboards

### Phase 4 — AI-native retrieval
- [x] Optional hybrid lexical + Ollama semantic retrieval via Reciprocal Rank Fusion (RRF)
- [x] Passage-level retrieval with token-budget control (`/v1/search/passages`)
- [x] Built-in stdio MCP server (`groundwire mcp`)
- [x] Ollama tool integration for the local search engine (`examples/ollama_tool_search.py`)
- [x] Freshness-aware query routing
- [x] Pluggable second-stage rerankers (`TermProximityReranker` and `OllamaEmbeddingReranker`)
- [ ] Optional HNSW/vector index backend and learned-to-rank models

## Contributing

Provider adapters, crawler safety improvements, extraction tests, ranking evaluation data, and documentation are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Maintainer

Created and maintained by **Vighnesh**. Groundwire is an independent open-source project.

[Repository](https://github.com/vighnesh1718/Groundwire) · [Issues](https://github.com/vighnesh1718/Groundwire/issues) · [Contributing](CONTRIBUTING.md)
