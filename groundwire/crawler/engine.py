from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from groundwire.crawler.extractor import (
    classify_content_type,
    extract_page,
    extract_pdf_bytes,
    extract_text_document,
)
from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.crawler.sitemap import discover_sitemap_urls, extract_robots_sitemaps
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
    recrawl_due_only: bool = False
    use_sitemaps: bool = False
    max_sitemaps: int = 10
    concurrency: int = 1
    update_authority: bool = True
    max_retries: int = 2
    retry_backoff_seconds: float = 0.5
    retry_dead: bool = False
    worker_id: int = 0
    num_workers: int = 1


@dataclass
class _DownloadResult:
    url: str
    content_kind: str = "html"
    html: str = ""
    raw_bytes: bytes = b""
    not_modified: bool = False
    etag: str = ""
    last_modified: str = ""
    ok: bool = True
    retryable: bool = False
    error: str = ""


class Crawler:
    """Polite, scope-limited crawler with robots checks, sitemaps, link graph, and async concurrency."""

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
        self._robots_sitemaps: dict[str, list[str]] = {}
        self._robots_locks: dict[str, asyncio.Lock] = {}
        self._host_last_request: dict[str, float] = {}
        self._host_locks: dict[str, asyncio.Lock] = {}

    async def _robots_for(self, client: httpx.AsyncClient, origin: str) -> RobotFileParser | None:
        if origin in self._robots:
            return self._robots[origin]
        lock = self._robots_locks.setdefault(origin, asyncio.Lock())
        async with lock:
            if origin in self._robots:
                return self._robots[origin]
            parser = RobotFileParser(origin.rstrip("/") + "/robots.txt")
            try:
                response = await client.get(parser.url, follow_redirects=False)
                if 200 <= response.status_code < 300:
                    self._robots_sitemaps[origin] = extract_robots_sitemaps(response.text)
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
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        async with lock:
            delay = max(self.config.delay_seconds, robots_delay)
            previous = self._host_last_request.get(host)
            if previous is not None:
                remaining = delay - (time.monotonic() - previous)
                if remaining > 0:
                    await asyncio.sleep(remaining)
            self._host_last_request[host] = time.monotonic()

    @staticmethod
    def _parse_retry_after(header_value: str | None) -> float | None:
        if not header_value:
            return None
        try:
            seconds = float(header_value.strip())
        except ValueError:
            return None
        if seconds < 0:
            return None
        return min(30.0, seconds)

    async def _download(
        self,
        client: httpx.AsyncClient,
        start_url: str,
        allowed_domains: set[str],
    ) -> _DownloadResult:
        current = start_url
        for _ in range(6):
            current = normalize_url(current) or ""
            if not current or not await is_public_http_url(current):
                return _DownloadResult(url=start_url, ok=False, error="disallowed_or_private_url")

            parts = urlsplit(current)
            host = parts.hostname or ""
            if not host_is_allowed(host, allowed_domains, self.config.include_subdomains):
                return _DownloadResult(url=current, ok=False, error="out_of_scope")

            permitted, robots_delay = await self._allowed_by_robots(client, current)
            if not permitted:
                return _DownloadResult(url=current, ok=False, error="robots_disallowed")

            etag, last_modified = self.frontier.get_cache_validators(current)
            headers: dict[str, str] = {}
            if etag:
                headers["If-None-Match"] = etag
            if last_modified:
                headers["If-Modified-Since"] = last_modified

            redirect_target: str | None = None
            last_error = ""
            max_attempts = max(1, int(self.config.max_retries) + 1)
            for attempt in range(max_attempts):
                await self._wait_for_host(host, robots_delay)
                try:
                    async with client.stream(
                        "GET",
                        current,
                        headers=headers,
                        follow_redirects=False,
                    ) as response:
                        status = response.status_code
                        if status in {301, 302, 303, 307, 308}:
                            location = response.headers.get("location")
                            if not location:
                                return _DownloadResult(url=current, ok=False, error="redirect_missing_location")
                            redirect_target = urljoin(current, location)
                            break
                        if status == 304:
                            return _DownloadResult(
                                url=current,
                                not_modified=True,
                                etag=response.headers.get("etag") or etag,
                                last_modified=response.headers.get("last-modified") or last_modified,
                            )
                        if status in {429, 500, 502, 503, 504}:
                            last_error = f"http_{status}"
                            if attempt + 1 < max_attempts:
                                retry_after = self._parse_retry_after(response.headers.get("retry-after"))
                                backoff = retry_after if retry_after is not None else min(
                                    30.0, self.config.retry_backoff_seconds * (2 ** attempt)
                                )
                                if backoff > 0:
                                    await asyncio.sleep(backoff)
                                continue
                            return _DownloadResult(url=current, ok=False, retryable=True, error=last_error)
                        if status != 200:
                            return _DownloadResult(url=current, ok=False, error=f"http_{status}")

                        content_type = response.headers.get("content-type", "")
                        content_kind = classify_content_type(content_type, current)
                        if content_kind is None:
                            return _DownloadResult(url=current, ok=False, error="unsupported_content_type")
                        content_length = response.headers.get("content-length")
                        if content_length:
                            try:
                                if int(content_length) > self.config.max_bytes_per_page:
                                    return _DownloadResult(url=current, ok=False, error="oversized_content_length")
                            except ValueError:
                                # Ignore malformed Content-Length headers; stream cap still applies.
                                pass

                        chunks = []
                        total = 0
                        async for chunk in response.aiter_bytes():
                            total += len(chunk)
                            if total > self.config.max_bytes_per_page:
                                return _DownloadResult(url=current, ok=False, error="oversized_body")
                            chunks.append(chunk)
                        raw_bytes = b"".join(chunks)
                        if content_kind == "pdf":
                            return _DownloadResult(
                                url=current,
                                content_kind="pdf",
                                raw_bytes=raw_bytes,
                                etag=response.headers.get("etag") or "",
                                last_modified=response.headers.get("last-modified") or "",
                            )
                        body = raw_bytes.decode(response.encoding or "utf-8", errors="replace")
                        return _DownloadResult(
                            url=current,
                            content_kind=content_kind,
                            html=body,
                            etag=response.headers.get("etag") or "",
                            last_modified=response.headers.get("last-modified") or "",
                        )
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    last_error = type(exc).__name__
                    if attempt + 1 < max_attempts:
                        backoff = min(30.0, self.config.retry_backoff_seconds * (2 ** attempt))
                        if backoff > 0:
                            await asyncio.sleep(backoff)
                        continue
                    return _DownloadResult(url=current, ok=False, retryable=True, error=last_error)
                except (httpx.HTTPError, UnicodeError, ValueError) as exc:
                    return _DownloadResult(url=current, ok=False, error=type(exc).__name__)

            if redirect_target is not None:
                current = redirect_target
                continue
            return _DownloadResult(url=current, ok=False, retryable=True, error=last_error or "fetch_failed")

        return _DownloadResult(url=current, ok=False, error="too_many_redirects")

    async def crawl(self, seeds: list[str]) -> dict:
        if self.config.retry_dead:
            self.frontier.requeue_dead_letters()
        if self.config.recrawl_due_only:
            self.frontier.requeue_completed(only_due=True)
        elif self.config.recrawl:
            self.frontier.requeue_completed(only_due=False)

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
        worker_count = max(1, min(int(self.config.concurrency), max(1, self.config.max_pages)))
        pending_docs: list[dict] = []
        recent_hosts: deque[str] = deque(maxlen=max(1, worker_count * 2))
        fetched = indexed = duplicates = skipped = not_modified = dead_letters = sitemap_urls_enqueued = 0
        client_timeout = httpx.Timeout(self.config.request_timeout)

        def flush_pending() -> None:
            if pending_docs:
                self.index.upsert_documents(pending_docs, commit=True)
                pending_docs.clear()

        async def worker(client: httpx.AsyncClient) -> None:
            nonlocal fetched, indexed, duplicates, skipped, not_modified, dead_letters
            while fetched < self.config.max_pages:
                item = self.frontier.next_url_interleaved(
                    list(recent_hosts),
                    partition_index=self.config.worker_id if self.config.num_workers > 1 else None,
                    num_partitions=self.config.num_workers if self.config.num_workers > 1 else None,
                )
                if item is None:
                    break
                url, depth = item
                recent_hosts.append((urlsplit(url).hostname or "").casefold())

                if depth > self.config.max_depth or not await is_public_http_url(url):
                    self.frontier.mark(url, "skipped")
                    skipped += 1
                    continue

                downloaded = await self._download(client, url, allowed_domains)
                if not downloaded.ok:
                    if downloaded.retryable:
                        new_status = self.frontier.record_failure(
                            url,
                            downloaded.error,
                            max_attempts=1,
                        )
                        if new_status == "dead":
                            dead_letters += 1
                    else:
                        self.frontier.mark(url, "skipped")
                        skipped += 1
                    continue

                if downloaded.not_modified:
                    not_modified += 1
                    self.frontier.mark(url, "done")
                    self.frontier.schedule_recrawl(url, changed=False)
                    if downloaded.url != url:
                        self.frontier.mark_upsert(downloaded.url, depth, "done")
                        self.frontier.schedule_recrawl(downloaded.url, changed=False)
                    continue

                final_url = downloaded.url
                if downloaded.content_kind == "pdf":
                    page = extract_pdf_bytes(downloaded.raw_bytes, final_url)
                elif downloaded.content_kind in {"markdown", "text"}:
                    page = extract_text_document(
                        downloaded.html,
                        final_url,
                        is_markdown=(downloaded.content_kind == "markdown"),
                    )
                else:
                    page = extract_page(downloaded.html, final_url)
                fetched += 1
                if page is None:
                    self.frontier.mark(url, "skipped")
                    skipped += 1
                    continue

                previous_hash = self.frontier.get_content_hash(final_url)
                changed = previous_hash != page["content_hash"]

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

                in_scope_links: list[str] = []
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
                        in_scope_links.append(normalized_link)
                        if depth < self.config.max_depth:
                            self.frontier.enqueue(normalized_link, depth + 1)

                self.frontier.record_links(final_url, in_scope_links)
                self.frontier.mark(url, "done")
                self.frontier.schedule_recrawl(url, changed=changed)
                if final_url != url:
                    self.frontier.mark_upsert(final_url, depth, "done")
                    self.frontier.schedule_recrawl(final_url, changed=changed)

        async with httpx.AsyncClient(
            headers={"User-Agent": self.config.user_agent},
            timeout=client_timeout,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            if self.config.use_sitemaps and normalized_seeds:
                seed_sitemaps: list[str] = []
                seen_origins: set[str] = set()
                for seed in normalized_seeds:
                    parts = urlsplit(seed)
                    origin = f"{parts.scheme}://{parts.netloc}"
                    if origin in seen_origins:
                        continue
                    seen_origins.add(origin)
                    await self._robots_for(client, origin)
                    declared = self._robots_sitemaps.get(origin) or []
                    if declared:
                        seed_sitemaps.extend(declared)
                    else:
                        seed_sitemaps.append(f"{origin}/sitemap.xml")
                sitemap_urls = await discover_sitemap_urls(
                    client,
                    seed_sitemaps,
                    allowed_domains,
                    include_subdomains=self.config.include_subdomains,
                    max_bytes=self.config.max_bytes_per_page,
                    max_sitemaps=self.config.max_sitemaps,
                    max_urls=max(self.config.max_pages * 5, 100),
                    wait_for_host=self._wait_for_host,
                )
                for sitemap_page in sitemap_urls:
                    if self.frontier.enqueue(sitemap_page, 0):
                        sitemap_urls_enqueued += 1

            try:
                if worker_count == 1:
                    await worker(client)
                else:
                    await asyncio.gather(*(worker(client) for _ in range(worker_count)))
            finally:
                flush_pending()
                if self.config.update_authority and (fetched > 0 or not_modified > 0):
                    self.frontier.compute_pagerank()

        return {
            "fetched": fetched,
            "indexed": indexed,
            "duplicate_content": duplicates,
            "not_modified": not_modified,
            "failed_or_skipped": skipped,
            "dead_letters": dead_letters,
            "sitemap_urls_enqueued": sitemap_urls_enqueued,
            "frontier": self.frontier.stats(),
            "index": self.index.stats(),
        }
