import sqlite3

from groundwire.crawler.frontier import SQLiteFrontier


def test_frontier_orders_by_depth_and_recovers_processing(tmp_path):
    db_path = tmp_path / "crawl.sqlite3"
    frontier = SQLiteFrontier(db_path)
    frontier.enqueue("https://example.com/deep", 2)
    frontier.enqueue("https://example.com/root", 0)
    frontier.enqueue("https://example.com/mid", 1)

    assert frontier.next_url() == ("https://example.com/root", 0)
    frontier.close()

    reopened = SQLiteFrontier(db_path)
    try:
        # Previously processing root URL is recovered and served first by depth.
        assert reopened.next_url() == ("https://example.com/root", 0)
        reopened.mark("https://example.com/root", "done")
        assert reopened.next_url() == ("https://example.com/mid", 1)
        reopened.mark("https://example.com/mid", "done")
        assert reopened.requeue_completed() == 2
        assert reopened.next_url() == ("https://example.com/root", 0)
    finally:
        reopened.close()


def test_frontier_migrates_legacy_schema_and_stores_validators(tmp_path):
    db_path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE indexed_pages (url TEXT PRIMARY KEY, content_hash TEXT NOT NULL, indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.execute(
        "INSERT INTO indexed_pages(url, content_hash) VALUES ('https://example.com/old', 'hash-old')"
    )
    conn.commit()
    conn.close()

    frontier = SQLiteFrontier(db_path)
    try:
        assert frontier.get_cache_validators("https://example.com/old") == ("", "")
        assert frontier.has_duplicate_content("https://example.com/other", "hash-old") is True
        frontier.record_indexed(
            "https://example.com/new",
            "hash-new",
            etag='"v1"',
            last_modified="Tue, 11 Mar 2025 17:00:00 GMT",
        )
        assert frontier.get_cache_validators("https://example.com/new") == (
            '"v1"',
            "Tue, 11 Mar 2025 17:00:00 GMT",
        )
        frontier.mark_upsert("https://example.com/redirect-target", 0, "done")
        assert frontier.stats()["done"] == 1
    finally:
        frontier.close()
