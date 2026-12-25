from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import trafilatura
from bs4 import BeautifulSoup


def extract_page(html: str, url: str) -> dict | None:
    """Extract main article text, metadata, and outgoing HTML links."""
    try:
        extracted_json = trafilatura.extract(
            html,
            output_format="json",
            with_metadata=True,
            favor_precision=True,
            include_comments=False,
        )
        if not extracted_json:
            return None
        extracted = json.loads(extracted_json)
    except (ValueError, TypeError):
        return None

    text = " ".join((extracted.get("text") or "").split())
    if len(text) < 80:
        return None

    soup = BeautifulSoup(html, "html.parser")
    title = (extracted.get("title") or "").strip()
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)
    if not title:
        title = urlsplit(url).hostname or url

    description = ""
    meta_description = soup.find("meta", attrs={"name": "description"})
    if meta_description:
        description = str(meta_description.get("content", "")).strip()
    if not description:
        og_description = soup.find("meta", attrs={"property": "og:description"})
        if og_description:
            description = str(og_description.get("content", "")).strip()

    canonical_url = ""
    for link_tag in soup.find_all("link", href=True):
        rel_values = link_tag.get("rel") or []
        if isinstance(rel_values, str):
            rel_values = [rel_values]
        if any(str(rel).casefold() == "canonical" for rel in rel_values):
            candidate = urljoin(url, str(link_tag.get("href", "")).strip())
            if candidate.startswith(("http://", "https://")):
                canonical_url = candidate
                break

    content_hash = hashlib.sha256(text.casefold().encode("utf-8")).hexdigest()
    links: list[str] = []
    seen_links: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        candidate = urljoin(url, str(anchor.get("href", "")).strip())
        if candidate.startswith(("http://", "https://")) and candidate not in seen_links:
            seen_links.add(candidate)
            links.append(candidate)

    return {
        "url": url,
        "canonical_url": canonical_url,
        "title": title[:500],
        "text": text[:1_000_000],
        "description": description[:2000],
        "domain": (urlsplit(url).hostname or "").lower(),
        "published_at": extracted.get("date") or "",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "content_hash": content_hash,
        "links": links,
    }
