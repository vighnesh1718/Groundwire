from groundwire.crawler.extractor import extract_page


def test_extract_page_returns_article_and_links():
    html = """
    <html><head><title>Example Technical Article</title>
    <link rel="canonical" href="/canonical-article">
    <meta name="description" content="A useful description."></head>
    <body><nav><a href="/navigation">Navigation</a></nav>
    <main><h1>Example Technical Article</h1>
    <p>This is a substantial article paragraph about indexing documents with an inverted index.
    Search engines use tokenization, term dictionaries, postings lists, and relevance ranking to
    retrieve useful pages for readers. The document contains enough text for extraction.</p>
    <p>Additional details explain how an index stores searchable text and document metadata.
    The crawler discovers links and sends cleaned content to the indexing pipeline.</p>
    <a href="/next">Next page</a>
    <a href="/next">Duplicate next page</a></main></body></html>
    """
    page = extract_page(html, "https://example.com/start")
    assert page is not None
    assert page["title"]
    assert page["canonical_url"] == "https://example.com/canonical-article"
    assert "inverted index" in page["text"].lower()
    assert page["links"].count("https://example.com/next") == 1
    assert page["content_hash"]


def test_extract_markdown_text_and_content_types():
    from groundwire.crawler.extractor import (
        classify_content_type,
        extract_pdf_bytes,
        extract_text_document,
    )

    assert classify_content_type("text/html; charset=utf-8") == "html"
    assert classify_content_type("text/markdown") == "markdown"
    assert classify_content_type("text/plain", "https://example.com/README.md") == "markdown"
    assert classify_content_type("text/plain", "https://example.com/notes.txt") == "text"

    md = (
        "# Groundwire Docs\n\n"
        "Groundwire indexes clean Markdown documentation pages directly alongside HTML articles "
        "and follows [related links](/docs/guide.md) automatically for local LLM search."
    )
    doc = extract_text_document(md, "https://example.com/index.md", is_markdown=True)
    assert doc is not None
    assert doc["title"] == "Groundwire Docs"
    assert "https://example.com/docs/guide.md" in doc["links"]

    # Gracefully returns None when given empty or unreadable bytes (or missing pypdf).
    assert extract_pdf_bytes(b"", "https://example.com/file.pdf") is None
