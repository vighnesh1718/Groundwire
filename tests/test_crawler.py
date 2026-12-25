import asyncio

import httpx

from groundwire.crawler import engine as crawler_engine
from groundwire.crawler.engine import CrawlConfig, Crawler
from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.indexing.store import TantivyIndexStore

ARTICLE_HTML = """
<html><head><title>{title}</title>
<link rel="canonical" href="{canonical}">
<meta name="description" content="Sample article description."></head>
<body><nav>{links}</nav><main><h1>{title}</h1>
<p>{body} Search engines index clean article content extracted from HTML pages so users can
retrieve relevant technical documents quickly and reliably without external API dependencies.</p>
</main></body></html>
"""


def _install_mock_http(monkeypatch, handler):
    real_client = httpx.AsyncClient

    class MockedAsyncClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    async def always_public(_url: str) -> bool:
        return True

    monkeypatch.setattr(crawler_engine.httpx, "AsyncClient", MockedAsyncClient)
    monkeypatch.setattr(crawler_engine, "is_public_http_url", always_public)


def test_crawler_handles_redirects_canonical_malformed_cl_and_recrawl(tmp_path, monkeypatch):
    seen_requests: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen_requests.append((url, dict(request.headers)))
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url == "https://example.com/":
            return httpx.Response(301, headers={"location": "/canonical"})
        if url == "https://example.com/canonical":
            if request.headers.get("if-none-match") == '"etag-1"':
                return httpx.Response(304)
            html = ARTICLE_HTML.format(
                title="Canonical Indexing Guide",
                canonical="https://example.com/canonical",
                body="Primary article explaining persistent inverted indexing.",
                links='<a href="/canonical">Self</a><a href="/alias">Alias</a>',
            )
            return httpx.Response(
                200,
                headers={
                    "content-type": "text/html; charset=utf-8",
                    "content-length": "not-a-number",
                    "etag": '"etag-1"',
                    "last-modified": "Tue, 11 Mar 2025 17:00:00 GMT",
                },
                text=html,
            )
        if url == "https://example.com/alias":
            html = ARTICLE_HTML.format(
                title="Canonical Indexing Guide",
                canonical="https://example.com/canonical",
                body="Primary article explaining persistent inverted indexing.",
                links="",
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text=html,
            )
        return httpx.Response(404)

    _install_mock_http(monkeypatch, handler)

    index = TantivyIndexStore(tmp_path / "index")
    frontier = SQLiteFrontier(tmp_path / "crawl.sqlite3")
    try:
        crawler = Crawler(index, frontier, CrawlConfig(max_pages=10, max_depth=1, delay_seconds=0, commit_every=5))
        summary = asyncio.run(crawler.crawl(["https://example.com/"]))
        assert summary["indexed"] == 1
        assert summary["duplicate_content"] == 1
        assert index.document_count == 1
        assert frontier.get_cache_validators("https://example.com/canonical") == (
            '"etag-1"',
            "Tue, 11 Mar 2025 17:00:00 GMT",
        )
        # /canonical was marked done on redirect so it was fetched only once before alias.
        canonical_fetches = [u for u, _ in seen_requests if u == "https://example.com/canonical"]
        assert len(canonical_fetches) == 1

        recrawler = Crawler(
            index,
            frontier,
            CrawlConfig(max_pages=10, max_depth=1, delay_seconds=0, recrawl=True),
        )
        recrawl_summary = asyncio.run(recrawler.crawl(["https://example.com/"]))
        assert recrawl_summary["not_modified"] >= 1
    finally:
        frontier.close()


def test_crawler_fails_closed_on_robots_500(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/robots.txt"):
            return httpx.Response(503)
        raise AssertionError("Should not fetch page when robots.txt returns 5xx")

    _install_mock_http(monkeypatch, handler)

    index = TantivyIndexStore(tmp_path / "index")
    frontier = SQLiteFrontier(tmp_path / "crawl.sqlite3")
    try:
        crawler = Crawler(index, frontier, CrawlConfig(max_pages=5, max_depth=1, delay_seconds=0))
        summary = asyncio.run(crawler.crawl(["https://example.com/"]))
        assert summary["indexed"] == 0
        assert summary["failed_or_skipped"] == 1
    finally:
        frontier.close()


def test_crawler_enforces_streaming_size_limit(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/robots.txt"):
            return httpx.Response(404)
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html><body>" + ("x" * 5000) + "</body></html>",
        )

    _install_mock_http(monkeypatch, handler)

    index = TantivyIndexStore(tmp_path / "index")
    frontier = SQLiteFrontier(tmp_path / "crawl.sqlite3")
    try:
        crawler = Crawler(
            index,
            frontier,
            CrawlConfig(max_pages=5, max_depth=0, delay_seconds=0, max_bytes_per_page=1024),
        )
        summary = asyncio.run(crawler.crawl(["https://example.com/"]))
        assert summary["indexed"] == 0
        assert summary["failed_or_skipped"] == 1
    finally:
        frontier.close()
