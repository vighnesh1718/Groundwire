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
