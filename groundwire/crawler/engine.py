from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from groundwire.crawler.extractor import extract_page
from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.crawler.url_policy import host_is_allowed, is_public_http_url, normalize_url
from groundwire.indexing.store import TantivyIndexStore


@dataclass
class CrawlConfig:
    max_pages: int = 100
    max_depth: int = 2
    delay_seconds: float = 2.0
    request_timeout: float = 15.0
    max_bytes_per_page: int = 2_000_000
    user_agent: str = "GroundwireBot/0.1 (+https://github.com/vighnesh1718/Groundwire)"
    include_subdomains: bool = True
    commit_every: int = 25
    recrawl: bool = False


@dataclass
class _DownloadResult:
    url: str
    html: str = ""
    not_modified: bool = False
    etag: str = ""
    last_modified: str = ""


class Crawler:
    """Single-process, same-site crawler with robots checks and a durable frontier."""

    def __init__(
        self,
        index: TantivyIndexStore,
        frontier: SQLiteFrontier,
        config: CrawlConfig | None = None,
    ):
        self.index = index
        self.frontier = frontier
        self.config = config or CrawlConfig()
        self._robots: dict[str, RobotFileParser | None] = {}
        self._host_last_request: dict[str, float] = {}

    async def _robots_for(self, client: httpx.AsyncClient, origin: str) -> RobotFileParser | None:
        if origin in self._robots:
            return self._robots[origin]
        parser = RobotFileParser(origin.rstrip("/") + "/robots.txt")
        try:
            response = await client.get(parser.url, follow_redirects=False)
            if 200 <= response.status_code < 300:
                parser.parse(response.text.splitlines())
                self._robots[origin] = parser
                return parser
            if 400 <= response.status_code < 500:
                # RFC 9309 treats an unavailable (4xx) robots file as allowing access.
                self._robots[origin] = None
                return None
            parser.parse(["User-agent: *", "Disallow: /"])
        except httpx.HTTPError:
            parser.parse(["User-agent: *", "Disallow: /"])
        self._robots[origin] = parser
        return parser

    async def _allowed_by_robots(self, client: httpx.AsyncClient, url: str) -> tuple[bool, float]:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        parser = await self._robots_for(client, origin)
        if parser is None:
            return True, 0.0
        allowed = parser.can_fetch(self.config.user_agent, url)
        delay = parser.crawl_delay(self.config.user_agent)
        if delay is None:
            delay = parser.crawl_delay("*")
        if delay is None:
            delay = 0
        return allowed, float(delay)

    async def _wait_for_host(self, host: str, robots_delay: float) -> None:
        delay = max(self.config.delay_seconds, robots_delay)
        previous = self._host_last_request.get(host)
        if previous is not None:
            remaining = delay - (time.monotonic() - previous)
            if remaining > 0:
                await asyncio.sleep(remaining)
        self._host_last_request[host] = time.monotonic()

    async def _download(
        self,
        client: httpx.AsyncClient,
        start_url: str,
        allowed_domains: set[str],
    ) -> _DownloadResult | None:
        current = start_url
        for _ in range(6):
            current = normalize_url(current) or ""
            if not current or not await is_public_http_url(current):
                return None

            parts = urlsplit(current)
            host = parts.hostname or ""
            if not host_is_allowed(host, allowed_domains, self.config.include_subdomains):
                return None

            permitted, robots_delay = await self._allowed_by_robots(client, current)
            if not permitted:
                return None
            await self._wait_for_host(host, robots_delay)

            etag, last_modified = self.frontier.get_cache_validators(current)
            headers: dict[str, str] = {}
            if etag:
                headers["If-None-Match"] = etag
            if last_modified:
                headers["If-Modified-Since"] = last_modified

            try:
                async with client.stream(
                    "GET",
                    current,
                    headers=headers,
                    follow_redirects=False,
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            return None
                        current = urljoin(current, location)
                        continue
                    if response.status_code == 304:
                        return _DownloadResult(
                            url=current,
                            not_modified=True,
                            etag=response.headers.get("etag") or etag,
                            last_modified=response.headers.get("last-modified") or last_modified,
                        )
                    if response.status_code != 200:
                        return None

                    content_type = response.headers.get("content-type", "").casefold()
                    if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                        return None
                    content_length = response.headers.get("content-length")
                    if content_length:
                        try:
                            if int(content_length) > self.config.max_bytes_per_page:
                                return None
                        except ValueError:
                            # Ignore malformed Content-Length headers; stream cap still applies.
                            pass

                    chunks = []
                    total = 0
                    async for chunk in response.aiter_bytes():
                        total += len(chunk)
                        if total > self.config.max_bytes_per_page:
                            return None
                        chunks.append(chunk)
                    body = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
                    return _DownloadResult(
                        url=current,
                        html=body,
                        etag=response.headers.get("etag") or "",
                        last_modified=response.headers.get("last-modified") or "",
                    )
            except (httpx.HTTPError, UnicodeError, ValueError):
                return None
        return None

    async def crawl(self, seeds: list[str]) -> dict:
        if self.config.recrawl:
            self.frontier.requeue_completed()

        allowed_domains: set[str] = set()
        normalized_seeds = []
        for seed in seeds:
            normalized = normalize_url(seed)
            if normalized:
                host = urlsplit(normalized).hostname
                if host:
                    allowed_domains.add(host)
                    normalized_seeds.append(normalized)
        for seed in normalized_seeds:
            self.frontier.enqueue(seed, 0)

        commit_every = max(1, int(self.config.commit_every))
        pending_docs: list[dict] = []
        fetched = indexed = duplicates = skipped = not_modified = 0
        client_timeout = httpx.Timeout(self.config.request_timeout)

        def flush_pending() -> None:
            if pending_docs:
                self.index.upsert_documents(pending_docs, commit=True)
                pending_docs.clear()

        async with httpx.AsyncClient(
            headers={"User-Agent": self.config.user_agent},
            timeout=client_timeout,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            try:
                while fetched < self.config.max_pages:
                    item = self.frontier.next_url()
                    if item is None:
                        break
                    url, depth = item
                    if depth > self.config.max_depth or not await is_public_http_url(url):
                        self.frontier.mark(url, "skipped")
                        skipped += 1
                        continue

                    downloaded = await self._download(client, url, allowed_domains)
                    if downloaded is None:
                        self.frontier.mark(url, "skipped")
                        skipped += 1
                        continue

                    if downloaded.not_modified:
                        not_modified += 1
                        self.frontier.mark(url, "done")
                        if downloaded.url != url:
                            self.frontier.mark_upsert(downloaded.url, depth, "done")
                        continue

                    final_url = downloaded.url
                    page = extract_page(downloaded.html, final_url)
                    fetched += 1
                    if page is None:
                        self.frontier.mark(url, "skipped")
                        skipped += 1
                        continue

                    if self.frontier.has_duplicate_content(final_url, page["content_hash"]):
                        duplicates += 1
                    else:
                        pending_docs.append(page)
                        self.frontier.record_indexed(
                            final_url,
                            page["content_hash"],
                            etag=downloaded.etag,
                            last_modified=downloaded.last_modified,
                        )
                        indexed += 1
                        if len(pending_docs) >= commit_every:
                            flush_pending()

                    canonical_url = normalize_url(page.get("canonical_url") or "")
                    if canonical_url and canonical_url != final_url:
                        canonical_host = urlsplit(canonical_url).hostname or ""
                        if host_is_allowed(
                            canonical_host,
                            allowed_domains,
                            self.config.include_subdomains,
                        ):
                            self.frontier.enqueue(canonical_url, depth)

                    if depth < self.config.max_depth:
                        for link in page["links"]:
                            normalized_link = normalize_url(link)
                            if not normalized_link:
                                continue
                            link_host = urlsplit(normalized_link).hostname or ""
                            if host_is_allowed(
                                link_host,
                                allowed_domains,
                                self.config.include_subdomains,
                            ):
                                self.frontier.enqueue(normalized_link, depth + 1)

                    self.frontier.mark(url, "done")
                    if final_url != url:
                        self.frontier.mark_upsert(final_url, depth, "done")
            finally:
                flush_pending()

        return {
            "fetched": fetched,
            "indexed": indexed,
            "duplicate_content": duplicates,
            "not_modified": not_modified,
            "failed_or_skipped": skipped,
            "frontier": self.frontier.stats(),
            "index": self.index.stats(),
        }
