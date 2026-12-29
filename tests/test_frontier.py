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


def test_frontier_link_graph_pagerank_interleaving_and_schedule(tmp_path):
    from datetime import datetime, timedelta, timezone

    frontier = SQLiteFrontier(tmp_path / "graph.sqlite3")
    try:
        # Link graph where /hub receives in-links from both /a and /b.
        frontier.record_links("https://example.com/a", ["https://example.com/hub", "https://example.com/a"])
        frontier.record_links("https://example.com/b", ["https://example.com/hub"])
        scores = frontier.compute_pagerank()
        assert scores["https://example.com/hub"] == 1.0
        assert scores["https://example.com/hub"] > scores["https://example.com/a"]
        assert frontier.get_authority_scores()["https://example.com/hub"] == 1.0

        # Host interleaving avoids picking the recently fetched host when another is queued.
        frontier.enqueue("https://alpha.test/1", 0)
        frontier.enqueue("https://alpha.test/2", 0)
        frontier.enqueue("https://beta.test/1", 0)
        first = frontier.next_url_interleaved([])
        assert first == ("https://alpha.test/1", 0)
        second = frontier.next_url_interleaved(["alpha.test"])
        assert second == ("https://beta.test/1", 0)

        # Adaptive recrawl scheduling backs off when unchanged and speeds up when changed.
        now = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        frontier.mark("https://alpha.test/1", "done")
        frontier.mark("https://alpha.test/2", "done")
        frontier.mark("https://beta.test/1", "done")
        assert frontier.schedule_recrawl("https://alpha.test/1", changed=False, now=now) == 48.0
        assert frontier.schedule_recrawl("https://alpha.test/2", changed=False, now=now) == 48.0
        assert frontier.schedule_recrawl("https://beta.test/1", changed=True, now=now) == 12.0

        assert frontier.requeue_completed(only_due=True, now=now + timedelta(hours=13)) == 1
        assert frontier.next_url() == ("https://beta.test/1", 0)
    finally:
        frontier.close()
