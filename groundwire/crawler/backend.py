from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Protocol, runtime_checkable


def partition_host(host: str, num_partitions: int) -> int:
    """Assign a host deterministically to a worker partition (0..num_partitions-1)."""
    count = max(1, int(num_partitions))
    if count == 1:
        return 0
    normalized = (host or "").casefold().rstrip(".").encode("utf-8")
    digest = hashlib.sha256(normalized).digest()
    return int.from_bytes(digest[:8], "big") % count


@runtime_checkable
class FrontierBackend(Protocol):
    """Pluggable frontier, link-graph, and authority contract for single-node or distributed workers."""

    def enqueue(self, url: str, depth: int) -> bool: ...

    def next_url(self) -> tuple[str, int] | None: ...

    def next_url_interleaved(
        self,
        last_hosts: list[str] | None = None,
        *,
        partition_index: int | None = None,
        num_partitions: int | None = None,
    ) -> tuple[str, int] | None: ...

    def mark(self, url: str, status: str) -> None: ...

    def mark_upsert(self, url: str, depth: int, status: str) -> None: ...

    def record_failure(self, url: str, error: str, *, max_attempts: int = 3) -> str: ...

    def dead_letters(self, limit: int = 50) -> list[dict]: ...

    def requeue_dead_letters(self) -> int: ...

    def schedule_recrawl(
        self,
        url: str,
        *,
        changed: bool,
        min_hours: float = 1.0,
        max_hours: float = 24.0 * 14,
        now: datetime | None = None,
    ) -> float: ...

    def requeue_completed(self, *, only_due: bool = False, now: datetime | None = None) -> int: ...

    def get_cache_validators(self, url: str) -> tuple[str, str]: ...

    def get_content_hash(self, url: str) -> str: ...

    def has_duplicate_content(self, url: str, content_hash: str) -> bool: ...

    def record_indexed(
        self,
        url: str,
        content_hash: str,
        *,
        etag: str = "",
        last_modified: str = "",
    ) -> None: ...

    def record_links(self, source_url: str, target_urls: list[str]) -> None: ...

    def compute_pagerank(self, *, damping: float = 0.85, iterations: int = 25) -> dict[str, float]: ...

    def get_authority_scores(self) -> dict[str, float]: ...

    def stats(self) -> dict[str, int]: ...

    def close(self) -> None: ...
