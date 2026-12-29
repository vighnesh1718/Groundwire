from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from groundwire.crawler.backend import partition_host


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class SQLiteFrontier:
    """Durable single-process URL frontier, link graph, and authority store backed by SQLite."""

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
                discovered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                next_recrawl_at TEXT NOT NULL DEFAULT '',
                recrawl_interval_hours REAL NOT NULL DEFAULT 24.0,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT ''
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS indexed_pages (
                url TEXT PRIMARY KEY,
                content_hash TEXT NOT NULL,
                etag TEXT NOT NULL DEFAULT '',
                last_modified TEXT NOT NULL DEFAULT '',
                indexed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS link_graph (
                source_url TEXT NOT NULL,
                target_url TEXT NOT NULL,
                PRIMARY KEY (source_url, target_url)
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS page_authority (
                url TEXT PRIMARY KEY,
                score REAL NOT NULL,
                in_degree INTEGER NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self._ensure_schema_columns()
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_frontier_status ON frontier(status)")
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_link_graph_target ON link_graph(target_url)")
        self.connection.commit()
        self.connection.execute("UPDATE frontier SET status='queued' WHERE status='processing'")
        self.connection.commit()

    def _ensure_schema_columns(self) -> None:
        indexed_cols = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(indexed_pages)").fetchall()
        }
        if "etag" not in indexed_cols:
            self.connection.execute("ALTER TABLE indexed_pages ADD COLUMN etag TEXT NOT NULL DEFAULT ''")
        if "last_modified" not in indexed_cols:
            self.connection.execute(
                "ALTER TABLE indexed_pages ADD COLUMN last_modified TEXT NOT NULL DEFAULT ''"
            )

        frontier_cols = {
            row["name"]
            for row in self.connection.execute("PRAGMA table_info(frontier)").fetchall()
        }
        if "next_recrawl_at" not in frontier_cols:
            self.connection.execute(
                "ALTER TABLE frontier ADD COLUMN next_recrawl_at TEXT NOT NULL DEFAULT ''"
            )
        if "recrawl_interval_hours" not in frontier_cols:
            self.connection.execute(
                "ALTER TABLE frontier ADD COLUMN recrawl_interval_hours REAL NOT NULL DEFAULT 24.0"
            )
        if "attempts" not in frontier_cols:
            self.connection.execute(
                "ALTER TABLE frontier ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
            )
        if "last_error" not in frontier_cols:
            self.connection.execute(
                "ALTER TABLE frontier ADD COLUMN last_error TEXT NOT NULL DEFAULT ''"
            )

    def enqueue(self, url: str, depth: int) -> bool:
        cursor = self.connection.execute(
            "INSERT OR IGNORE INTO frontier(url, depth) VALUES (?, ?)",
            (url, depth),
        )
        self.connection.commit()
        return cursor.rowcount > 0

    def next_url(self) -> tuple[str, int] | None:
        row = self.connection.execute(
            "SELECT url, depth FROM frontier WHERE status='queued' ORDER BY depth ASC, rowid ASC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        self.connection.execute(
            "UPDATE frontier SET status='processing' WHERE url=?",
            (row["url"],),
        )
        self.connection.commit()
        return row["url"], int(row["depth"])

    def next_url_interleaved(
        self,
        last_hosts: list[str] | None = None,
        *,
        partition_index: int | None = None,
        num_partitions: int | None = None,
    ) -> tuple[str, int] | None:
        """Select the next queued URL, preferring lowest depth, host interleaving, and optional partition."""
        use_partition = (
            partition_index is not None
            and num_partitions is not None
            and int(num_partitions) > 1
        )
        scan_limit = 512 if use_partition else 64
        rows = self.connection.execute(
            "SELECT url, depth, rowid FROM frontier WHERE status='queued' ORDER BY depth ASC, rowid ASC LIMIT ?",
            (scan_limit,),
        ).fetchall()
        if not rows:
            return None

        if use_partition:
            target_partition = int(partition_index) % int(num_partitions)
            rows = [
                row for row in rows
                if partition_host(urlsplit(row["url"]).hostname or "", int(num_partitions)) == target_partition
            ]
            if not rows:
                return None

        recent = set(last_hosts or [])
        chosen = rows[0]
        if recent:
            for row in rows:
                host = (urlsplit(row["url"]).hostname or "").casefold()
                if host not in recent:
                    chosen = row
                    break

        self.connection.execute(
            "UPDATE frontier SET status='processing' WHERE url=?",
            (chosen["url"],),
        )
        self.connection.commit()
        return chosen["url"], int(chosen["depth"])

    def mark(self, url: str, status: str) -> None:
        if status == "done":
            self.connection.execute(
                "UPDATE frontier SET status=?, last_error='' WHERE url=?",
                (status, url),
            )
        else:
            self.connection.execute("UPDATE frontier SET status=? WHERE url=?", (status, url))
        self.connection.commit()

    def record_failure(self, url: str, error: str, *, max_attempts: int = 3) -> str:
        """Increment retry count and move URL to dead-letter status once attempts are exhausted."""
        row = self.connection.execute(
            "SELECT attempts FROM frontier WHERE url=? LIMIT 1",
            (url,),
        ).fetchone()
        attempts = (int(row["attempts"]) if row else 0) + 1
        new_status = "dead" if attempts >= max(1, max_attempts) else "queued"
        self.connection.execute(
            "UPDATE frontier SET status=?, attempts=?, last_error=? WHERE url=?",
            (new_status, attempts, str(error or "")[:500], url),
        )
        self.connection.commit()
        return new_status

    def dead_letters(self, limit: int = 50) -> list[dict]:
        rows = self.connection.execute(
            "SELECT url, depth, attempts, last_error, discovered_at FROM frontier WHERE status='dead' ORDER BY rowid DESC LIMIT ?",
            (max(1, limit),),
        ).fetchall()
        return [
            {
                "url": str(row["url"]),
                "depth": int(row["depth"]),
                "attempts": int(row["attempts"]),
                "last_error": str(row["last_error"] or ""),
                "discovered_at": str(row["discovered_at"]),
            }
            for row in rows
        ]

    def requeue_dead_letters(self) -> int:
        cursor = self.connection.execute(
            "UPDATE frontier SET status='queued', attempts=0, last_error='' WHERE status='dead'"
        )
        self.connection.commit()
        return cursor.rowcount

    def mark_upsert(self, url: str, depth: int, status: str) -> None:
        """Insert or update a frontier URL status (used for redirect targets)."""
        self.connection.execute(
            """
            INSERT INTO frontier(url, depth, status) VALUES (?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET status=excluded.status
            """,
            (url, depth, status),
        )
        self.connection.commit()

    def schedule_recrawl(
        self,
        url: str,
        *,
        changed: bool,
        min_hours: float = 1.0,
        max_hours: float = 24.0 * 14,
        now: datetime | None = None,
    ) -> float:
        """Adaptively schedule the next recrawl time (shorter on change, longer when unchanged)."""
        row = self.connection.execute(
            "SELECT recrawl_interval_hours FROM frontier WHERE url=? LIMIT 1",
            (url,),
        ).fetchone()
        current = float(row["recrawl_interval_hours"]) if row and row["recrawl_interval_hours"] else 24.0
        if changed:
            next_interval = max(min_hours, current * 0.5)
        else:
            next_interval = min(max_hours, max(min_hours, current * 2.0))
        base_time = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
        next_at = (base_time + timedelta(hours=next_interval)).isoformat()
        self.connection.execute(
            "UPDATE frontier SET next_recrawl_at=?, recrawl_interval_hours=? WHERE url=?",
            (next_at, next_interval, url),
        )
        self.connection.commit()
        return next_interval

    def requeue_completed(self, *, only_due: bool = False, now: datetime | None = None) -> int:
        """Move completed URLs back to queued for conditional recrawling."""
        if not only_due:
            cursor = self.connection.execute(
                "UPDATE frontier SET status='queued' WHERE status='done'"
            )
            self.connection.commit()
            return cursor.rowcount

        cutoff = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
        rows = self.connection.execute(
            "SELECT url, next_recrawl_at FROM frontier WHERE status='done'"
        ).fetchall()
        due_urls = []
        for row in rows:
            scheduled = _parse_iso_utc(row["next_recrawl_at"])
            if scheduled is None or scheduled <= cutoff:
                due_urls.append((row["url"],))
        if not due_urls:
            return 0
        self.connection.executemany(
            "UPDATE frontier SET status='queued' WHERE url=?",
            due_urls,
        )
        self.connection.commit()
        return len(due_urls)

    def get_cache_validators(self, url: str) -> tuple[str, str]:
        row = self.connection.execute(
            "SELECT etag, last_modified FROM indexed_pages WHERE url=? LIMIT 1",
            (url,),
        ).fetchone()
        if row is None:
            return "", ""
        return str(row["etag"] or ""), str(row["last_modified"] or "")

    def get_content_hash(self, url: str) -> str:
        row = self.connection.execute(
            "SELECT content_hash FROM indexed_pages WHERE url=? LIMIT 1",
            (url,),
        ).fetchone()
        return str(row["content_hash"] or "") if row else ""

    def has_duplicate_content(self, url: str, content_hash: str) -> bool:
        row = self.connection.execute(
            "SELECT url FROM indexed_pages WHERE content_hash=? AND url<>? LIMIT 1",
            (content_hash, url),
        ).fetchone()
        return row is not None

    def record_indexed(
        self,
        url: str,
        content_hash: str,
        *,
        etag: str = "",
        last_modified: str = "",
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO indexed_pages(url, content_hash, etag, last_modified) VALUES (?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                content_hash=excluded.content_hash,
                etag=excluded.etag,
                last_modified=excluded.last_modified,
                indexed_at=CURRENT_TIMESTAMP
            """,
            (url, content_hash, etag, last_modified),
        )
        self.connection.commit()

    def record_links(self, source_url: str, target_urls: list[str]) -> None:
        """Replace stored outgoing links for a crawled page."""
        unique_targets = {target for target in target_urls if target and target != source_url}
        self.connection.execute("DELETE FROM link_graph WHERE source_url=?", (source_url,))
        if unique_targets:
            self.connection.executemany(
                "INSERT OR IGNORE INTO link_graph(source_url, target_url) VALUES (?, ?)",
                [(source_url, target) for target in unique_targets],
            )
        self.connection.commit()

    def load_link_graph(self) -> dict[str, set[str]]:
        graph: dict[str, set[str]] = defaultdict(set)
        rows = self.connection.execute("SELECT source_url, target_url FROM link_graph").fetchall()
        for row in rows:
            graph[row["source_url"]].add(row["target_url"])
        return dict(graph)

    def compute_pagerank(self, *, damping: float = 0.85, iterations: int = 25) -> dict[str, float]:
        """Compute normalized PageRank scores (0..1) from the stored link graph."""
        outgoing = self.load_link_graph()
        nodes: set[str] = set(outgoing.keys())
        in_degree: dict[str, int] = defaultdict(int)
        for src, targets in outgoing.items():
            for target in targets:
                nodes.add(target)
                in_degree[target] += 1

        if not nodes:
            self.connection.execute("DELETE FROM page_authority")
            self.connection.commit()
            return {}

        n = len(nodes)
        rank = {node: 1.0 / n for node in nodes}
        base = (1.0 - damping) / n
        dangling_nodes = [node for node in nodes if not outgoing.get(node)]

        for _ in range(max(1, iterations)):
            dangling_mass = sum(rank[node] for node in dangling_nodes)
            next_rank = {node: base + damping * (dangling_mass / n) for node in nodes}
            for src, targets in outgoing.items():
                if not targets:
                    continue
                share = damping * (rank[src] / len(targets))
                for target in targets:
                    next_rank[target] += share
            rank = next_rank

        max_score = max(rank.values(), default=0.0)
        normalized = {
            node: (score / max_score if max_score > 0 else 0.0)
            for node, score in rank.items()
        }
        updated_at = _utc_now_iso()
        self.connection.execute("DELETE FROM page_authority")
        self.connection.executemany(
            "INSERT INTO page_authority(url, score, in_degree, updated_at) VALUES (?, ?, ?, ?)",
            [(node, normalized[node], in_degree.get(node, 0), updated_at) for node in nodes],
        )
        self.connection.commit()
        return normalized

    def get_authority_scores(self) -> dict[str, float]:
        rows = self.connection.execute("SELECT url, score FROM page_authority").fetchall()
        return {str(row["url"]): float(row["score"]) for row in rows}

    def stats(self) -> dict[str, int]:
        rows = self.connection.execute(
            "SELECT status, COUNT(*) AS count FROM frontier GROUP BY status"
        ).fetchall()
        result = {row["status"]: int(row["count"]) for row in rows}
        result["indexed_urls"] = int(
            self.connection.execute("SELECT COUNT(*) FROM indexed_pages").fetchone()[0]
        )
        result["links"] = int(
            self.connection.execute("SELECT COUNT(*) FROM link_graph").fetchone()[0]
        )
        result["authority_urls"] = int(
            self.connection.execute("SELECT COUNT(*) FROM page_authority").fetchone()[0]
        )
        return result

    def close(self) -> None:
        self.connection.close()
