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

    from groundwire.crawler import sitemap as sitemap_mod

    monkeypatch.setattr(crawler_engine.httpx, "AsyncClient", MockedAsyncClient)
    monkeypatch.setattr(crawler_engine, "is_public_http_url", always_public)
    monkeypatch.setattr(sitemap_mod, "is_public_http_url", always_public)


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


def test_crawler_sitemaps_markdown_authority_and_concurrency(tmp_path, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /\nSitemap: https://a.test/sitemap.xml\n")
        if url == "https://a.test/sitemap.xml":
            return httpx.Response(
                200,
                headers={"content-type": "application/xml"},
                text="<urlset><url><loc>https://a.test/doc.md</loc></url></urlset>",
            )
        if url == "https://a.test/doc.md":
            return httpx.Response(
                200,
                headers={"content-type": "text/markdown"},
                text=(
                    "# Markdown Guide\n\n"
                    "Groundwire crawls raw Markdown docs cleanly alongside HTML pages and records links "
                    "to [hub](https://b.test/hub) for PageRank authority calculation."
                ),
            )
        if url == "https://a.test/":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text=ARTICLE_HTML.format(
                    title="Site A Home",
                    canonical="https://a.test/",
                    body="Homepage introducing Groundwire crawler indexing.",
                    links='<a href="https://b.test/hub">Hub</a>',
                ),
            )
        if url == "https://b.test/":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text=ARTICLE_HTML.format(
                    title="Site B Home",
                    canonical="https://b.test/",
                    body="Companion documentation portal for search experiments.",
                    links='<a href="https://b.test/hub">Hub</a>',
                ),
            )
        if url == "https://b.test/hub":
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text=ARTICLE_HTML.format(
                    title="Shared Hub",
                    canonical="https://b.test/hub",
                    body="Central reference page linked from multiple crawled documents.",
                    links="",
                ),
            )
        return httpx.Response(404)

    _install_mock_http(monkeypatch, handler)

    index = TantivyIndexStore(tmp_path / "index")
    frontier = SQLiteFrontier(tmp_path / "crawl.sqlite3")
    try:
        crawler = Crawler(
            index,
            frontier,
            CrawlConfig(
                max_pages=10,
                max_depth=1,
                delay_seconds=0,
                use_sitemaps=True,
                concurrency=2,
                update_authority=True,
            ),
        )
        summary = asyncio.run(crawler.crawl(["https://a.test/", "https://b.test/"]))
        assert summary["sitemap_urls_enqueued"] == 1
        assert summary["indexed"] == 4
        assert frontier.get_authority_scores()["https://b.test/hub"] == 1.0
    finally:
        frontier.close()


def test_crawler_retries_transient_503_and_records_dead_letters(tmp_path, monkeypatch):
    attempts = {"flaky": 0, "broken": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if url == "https://example.com/flaky":
            attempts["flaky"] += 1
            if attempts["flaky"] == 1:
                return httpx.Response(503, headers={"retry-after": "0"})
            return httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text=ARTICLE_HTML.format(
                    title="Recovered Flaky Page",
                    canonical="https://example.com/flaky",
                    body="This page succeeded after a transient 503 retry with backoff.",
                    links="",
                ),
            )
        if url == "https://example.com/broken":
            attempts["broken"] += 1
            return httpx.Response(503, headers={"retry-after": "0"})
        return httpx.Response(404)

    _install_mock_http(monkeypatch, handler)

    index = TantivyIndexStore(tmp_path / "index")
    frontier = SQLiteFrontier(tmp_path / "crawl.sqlite3")
    try:
        crawler = Crawler(
            index,
            frontier,
            CrawlConfig(
                max_pages=5,
                max_depth=0,
                delay_seconds=0,
                max_retries=1,
                retry_backoff_seconds=0,
            ),
        )
        summary = asyncio.run(crawler.crawl(["https://example.com/flaky", "https://example.com/broken"]))
        assert attempts["flaky"] == 2
        assert attempts["broken"] == 2
        assert summary["indexed"] == 1
        assert summary["dead_letters"] == 1
        dead = frontier.dead_letters()
        assert len(dead) == 1
        assert dead[0]["url"] == "https://example.com/broken"
        assert dead[0]["last_error"] == "http_503"
        assert frontier.requeue_dead_letters() == 1
    finally:
        frontier.close()
