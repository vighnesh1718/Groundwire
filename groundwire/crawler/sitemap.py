from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import deque
from typing import Awaitable, Callable
from urllib.parse import urljoin, urlsplit

import httpx

from groundwire.crawler.url_policy import host_is_allowed, is_public_http_url, normalize_url

_FORBIDDEN_XML_DECL = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", flags=re.IGNORECASE)


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1].casefold()
    return tag.casefold()


def extract_robots_sitemaps(robots_text: str) -> list[str]:
    """Extract Sitemap directives from robots.txt content."""
    sitemaps: list[str] = []
    seen: set[str] = set()
    for line in robots_text.splitlines():
        stripped = line.split("#", 1)[0].strip()
        if not stripped or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        if key.casefold().strip() != "sitemap":
            continue
        url = value.strip()
        if url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            sitemaps.append(url)
    return sitemaps


def parse_sitemap_xml(xml_text: str, base_url: str = "") -> tuple[list[str], list[str]]:
    """Parse sitemap XML safely into (page_urls, child_sitemap_urls).

    Rejects DOCTYPE/ENTITY declarations and handles namespaces gracefully.
    """
    if not xml_text or _FORBIDDEN_XML_DECL.search(xml_text):
        return [], []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError:
        return [], []

    root_name = _local_name(root.tag)
    page_urls: list[str] = []
    child_sitemaps: list[str] = []

    if root_name == "urlset":
        for elem in root:
            if _local_name(elem.tag) != "url":
                continue
            for child in elem:
                if _local_name(child.tag) == "loc" and child.text:
                    candidate = urljoin(base_url, child.text.strip()) if base_url else child.text.strip()
                    page_urls.append(candidate)
    elif root_name == "sitemapindex":
        for elem in root:
            if _local_name(elem.tag) != "sitemap":
                continue
            for child in elem:
                if _local_name(child.tag) == "loc" and child.text:
                    candidate = urljoin(base_url, child.text.strip()) if base_url else child.text.strip()
                    child_sitemaps.append(candidate)

    return page_urls, child_sitemaps


async def discover_sitemap_urls(
    client: httpx.AsyncClient,
    seed_sitemaps: list[str],
    allowed_domains: set[str],
    *,
    include_subdomains: bool = True,
    max_bytes: int = 2_000_000,
    max_sitemaps: int = 10,
    max_urls: int = 5000,
    wait_for_host: Callable[[str, float], Awaitable[None]] | None = None,
) -> list[str]:
    """Fetch and expand allowed sitemaps (including sitemap indexes) safely."""
    queue: deque[str] = deque()
    visited_sitemaps: set[str] = set()
    discovered_pages: list[str] = []
    seen_pages: set[str] = set()

    for candidate in seed_sitemaps:
        normalized = normalize_url(candidate)
        if normalized and normalized not in visited_sitemaps:
            host = urlsplit(normalized).hostname or ""
            if host_is_allowed(host, allowed_domains, include_subdomains):
                queue.append(normalized)

    fetched_count = 0
    while queue and fetched_count < max(1, max_sitemaps) and len(discovered_pages) < max(1, max_urls):
        sitemap_url = queue.popleft()
        if sitemap_url in visited_sitemaps:
            continue
        visited_sitemaps.add(sitemap_url)

        if not await is_public_http_url(sitemap_url):
            continue
        host = urlsplit(sitemap_url).hostname or ""
        if not host_is_allowed(host, allowed_domains, include_subdomains):
            continue
        if wait_for_host is not None:
            await wait_for_host(host, 0.0)

        fetched_count += 1
        try:
            async with client.stream("GET", sitemap_url, follow_redirects=False) as response:
                if response.status_code != 200:
                    continue
                content_type = response.headers.get("content-type", "").casefold()
                if content_type and "xml" not in content_type and "text/plain" not in content_type:
                    continue
                chunks = []
                total = 0
                oversized = False
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        oversized = True
                        break
                    chunks.append(chunk)
                if oversized:
                    continue
                xml_text = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
        except (httpx.HTTPError, UnicodeError, ValueError):
            continue

        page_urls, child_sitemaps = parse_sitemap_xml(xml_text, base_url=sitemap_url)
        for child in child_sitemaps:
            normalized_child = normalize_url(child)
            if not normalized_child or normalized_child in visited_sitemaps:
                continue
            child_host = urlsplit(normalized_child).hostname or ""
            if host_is_allowed(child_host, allowed_domains, include_subdomains):
                queue.append(normalized_child)

        for page_url in page_urls:
            if len(discovered_pages) >= max_urls:
                break
            normalized_page = normalize_url(page_url)
            if not normalized_page or normalized_page in seen_pages:
                continue
            page_host = urlsplit(normalized_page).hostname or ""
            if host_is_allowed(page_host, allowed_domains, include_subdomains):
                seen_pages.add(normalized_page)
                discovered_pages.append(normalized_page)

    return discovered_pages
