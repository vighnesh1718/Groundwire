from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

import trafilatura
from bs4 import BeautifulSoup

from groundwire.indexing.language import detect_language

logger = logging.getLogger("groundwire.extractor")
_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
_MARKDOWN_HEADING_RE = re.compile(r"^#\s+(.+)$", flags=re.MULTILINE)


def pdf_support_available() -> bool:
    """Return True when the optional pypdf dependency is installed."""
    try:
        import pypdf  # noqa: F401
        return True
    except ImportError:
        return False


def classify_content_type(content_type: str, url: str = "") -> str | None:
    """Map an HTTP Content-Type (and optional URL suffix) to a supported extractor kind."""
    mime = (content_type or "").split(";", 1)[0].strip().casefold()
    if mime in {"text/html", "application/xhtml+xml"}:
        return "html"
    if mime in {"text/markdown", "text/x-markdown"}:
        return "markdown"
    if mime == "text/plain":
        path = urlsplit(url).path.casefold()
        return "markdown" if path.endswith((".md", ".markdown")) else "text"
    if mime == "application/pdf":
        return "pdf" if pdf_support_available() else None
    return None


def _fallback_title(url: str) -> str:
    parts = urlsplit(url)
    name = PurePosixPath(parts.path).name
    if name:
        return name.replace("-", " ").replace("_", " ").strip()
    return parts.hostname or url


def _build_document(
    url: str,
    title: str,
    text: str,
    *,
    canonical_url: str = "",
    description: str = "",
    published_at: str = "",
    links: list[str] | None = None,
) -> dict:
    content_hash = hashlib.sha256(text.casefold().encode("utf-8")).hexdigest()
    return {
        "url": url,
        "canonical_url": canonical_url,
        "title": (title or _fallback_title(url))[:500],
        "text": text[:1_000_000],
        "description": description[:2000],
        "domain": (urlsplit(url).hostname or "").lower(),
        "published_at": published_at,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "language": detect_language(text),
        "content_hash": content_hash,
        "links": links or [],
    }


def extract_page(html: str, url: str) -> dict | None:
    """Extract main article text, metadata, canonical URL, and outgoing HTML links."""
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

    links: list[str] = []
    seen_links: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        candidate = urljoin(url, str(anchor.get("href", "")).strip())
        if candidate.startswith(("http://", "https://")) and candidate not in seen_links:
            seen_links.add(candidate)
            links.append(candidate)

    return _build_document(
        url,
        title,
        text,
        canonical_url=canonical_url,
        description=description,
        published_at=extracted.get("date") or "",
        links=links,
    )


def extract_text_document(raw_text: str, url: str, *, is_markdown: bool = False) -> dict | None:
    """Extract searchable text, title, and (for Markdown) outgoing HTTP(S) links."""
    if not raw_text:
        return None
    title = ""
    links: list[str] = []
    if is_markdown:
        heading = _MARKDOWN_HEADING_RE.search(raw_text)
        if heading:
            title = heading.group(1).strip()
        seen: set[str] = set()
        for match in _MARKDOWN_LINK_RE.finditer(raw_text):
            target = urljoin(url, match.group(1).strip())
            if target.startswith(("http://", "https://")) and target not in seen:
                seen.add(target)
                links.append(target)

    text = " ".join(raw_text.split())
    if len(text) < 80:
        return None

    if not title:
        for line in raw_text.splitlines():
            clean = line.strip()
            if clean:
                if len(clean) <= 120:
                    title = clean.lstrip("#").strip()
                break

    return _build_document(url, title, text, links=links)


def extract_pdf_bytes(data: bytes, url: str) -> dict | None:
    """Extract text and title metadata from PDF bytes when pypdf is installed."""
    if not data:
        return None
    try:
        from pypdf import PdfReader
    except ImportError:
        logger.debug("Skipping PDF extraction because optional dependency 'pypdf' is not installed")
        return None

    try:
        reader = PdfReader(io.BytesIO(data))
        metadata = reader.metadata
        title = str(metadata.title).strip() if metadata and metadata.title else ""
        parts = []
        for page in reader.pages:
            extracted = page.extract_text() or ""
            if extracted.strip():
                parts.append(extracted)
    except Exception:
        return None

    text = " ".join(" ".join(parts).split())
    if len(text) < 80:
        return None
    return _build_document(url, title, text)
