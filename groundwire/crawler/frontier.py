from __future__ import annotations

import sqlite3
from pathlib import Path


class SQLiteFrontier:
    """Durable single-process URL frontier backed by SQLite."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS frontier (
                url TEXT PRIMARY KEY,
                depth INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                discovered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS indexed_pages (
                url TEXT PRIMARY KEY,
                content_hash TEXT NOT NULL,
                indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_frontier_status ON frontier(status)")
        self.connection.commit()
        self.connection.execute("UPDATE frontier SET status='queued' WHERE status='processing'")
        self.connection.commit()

    def enqueue(self, url: str, depth: int) -> bool:
        cursor = self.connection.execute(
            "INSERT OR IGNORE INTO frontier(url, depth) VALUES (?, ?)",
            (url, depth),
        )
        self.connection.commit()
        return cursor.rowcount > 0

    def next_url(self) -> tuple[str, int] | None:
        row = self.connection.execute(
            "SELECT url, depth FROM frontier WHERE status='queued' ORDER BY rowid LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        self.connection.execute(
            "UPDATE frontier SET status='processing' WHERE url=?",
            (row["url"],),
        )
        self.connection.commit()
        return row["url"], int(row["depth"])

    def mark(self, url: str, status: str) -> None:
        self.connection.execute("UPDATE frontier SET status=? WHERE url=?", (status, url))
        self.connection.commit()

    def has_duplicate_content(self, url: str, content_hash: str) -> bool:
        row = self.connection.execute(
            "SELECT url FROM indexed_pages WHERE content_hash=? AND url<>? LIMIT 1",
            (content_hash, url),
        ).fetchone()
        return row is not None

    def record_indexed(self, url: str, content_hash: str) -> None:
        self.connection.execute(
            """
            INSERT INTO indexed_pages(url, content_hash) VALUES (?, ?)
            ON CONFLICT(url) DO UPDATE SET
                content_hash=excluded.content_hash,
                indexed_at=CURRENT_TIMESTAMP
            """,
            (url, content_hash),
        )
        self.connection.commit()

    def stats(self) -> dict[str, int]:
        rows = self.connection.execute(
            "SELECT status, COUNT(*) AS count FROM frontier GROUP BY status"
        ).fetchall()
        result = {row["status"]: int(row["count"]) for row in rows}
        result["indexed_urls"] = int(
            self.connection.execute("SELECT COUNT(*) FROM indexed_pages").fetchone()[0]
        )
        return result

    def close(self) -> None:
        self.connection.close()
