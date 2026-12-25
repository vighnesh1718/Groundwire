from groundwire.indexing.store import TantivyIndexStore


def test_tantivy_index_upserts_and_searches(tmp_path):
    store = TantivyIndexStore(tmp_path / "index")
    page = {
        "url": "https://example.com/search",
        "title": "Groundwire search indexing",
        "text": "Groundwire builds an inverted index and ranks documents with BM25.",
        "description": "A local search engine.",
        "domain": "example.com",
        "published_at": "",
        "fetched_at": "2026-12-25T00:00:00+00:00",
        "content_hash": "hash-1",
    }

    store.upsert_documents([page])
    results = store.search("inverted index", limit=5)
    assert len(results) == 1
    assert results[0].title == page["title"]
    assert str(results[0].url) == page["url"]
    assert store.document_count == 1

    updated = dict(page, title="Groundwire inverted search engine", content_hash="hash-2")
    store.upsert_documents([updated])
    results = store.search("inverted index", limit=5)
    assert len(results) == 1
    assert results[0].title == updated["title"]
    assert store.document_count == 1


def test_tantivy_handles_special_query_syntax_and_bad_dates(tmp_path):
    store = TantivyIndexStore(tmp_path / "index")
    store.upsert_documents([{
        "url": "https://example.com/cpp",
        "title": "C++ inverted index guide",
        "text": "Learn how to build an inverted index using modern systems programming.",
        "description": "Guide.",
        "domain": "example.com",
        "published_at": "not-a-valid-date",
        "fetched_at": "2026-12-25T00:00:00+00:00",
        "content_hash": "hash-cpp",
    }])

    for query in ['"unclosed quote index', "(inverted", "field:index", "C++ index"]:
        results = store.search(query, limit=5)
        assert isinstance(results, list)

    results = store.search("inverted index", limit=5)
    assert len(results) == 1
    assert results[0].published_at is None
    assert store.search("!!! ???", limit=5) == []


def test_tantivy_batched_writes_commit_together(tmp_path):
    store = TantivyIndexStore(tmp_path / "index")
    for idx in range(3):
        store.upsert_documents([{
            "url": f"https://example.com/doc-{idx}",
            "title": f"Document {idx} about search",
            "text": f"Search engines index document number {idx} in batches.",
            "domain": "example.com",
            "content_hash": f"hash-{idx}",
        }], commit=False)

    assert store.document_count == 0
    store.commit()
    assert store.document_count == 3
    assert store.segment_count >= 1
