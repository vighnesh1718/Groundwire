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
