from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from groundwire.indexing.passages import extract_best_passages
from groundwire.indexing.ranking import rank_candidates
from groundwire.indexing.store import TantivyIndexStore
from groundwire.providers.dates import parse_published_date
from groundwire.schemas import PassageResult, SearchResult


def shard_for_url(url: str, num_shards: int) -> int:
    """Deterministically map a URL to a shard index (0..num_shards-1)."""
    count = max(1, int(num_shards))
    if count == 1:
        return 0
    digest = hashlib.sha256((url or "").encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % count


class ShardedIndexStore:
    """Multi-shard Tantivy store with consistent URL routing and global BM25 scatter/gather."""

    def __init__(
        self,
        path: str | Path = "data/index",
        num_shards: int = 2,
        *,
        writer_heap_size: int = 15_000_000,
        stem_language: str | None = None,
    ):
        self.path = Path(path)
        self.num_shards = max(1, int(num_shards))
        self.stem_language = stem_language
        self.shards = [
            TantivyIndexStore(
                self.path / f"shard_{idx}",
                writer_heap_size=writer_heap_size,
                stem_language=stem_language,
            )
            for idx in range(self.num_shards)
        ]

    def upsert_documents(self, documents: Iterable[dict], *, commit: bool = True) -> int:
        buckets: dict[int, list[dict]] = defaultdict(list)
        for item in documents:
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            buckets[shard_for_url(url, self.num_shards)].append(item)

        added = 0
        for shard_idx, batch in buckets.items():
            added += self.shards[shard_idx].upsert_documents(batch, commit=commit)
        if commit:
            self.commit()
        return added

    def commit(self) -> None:
        for shard in self.shards:
            shard.commit()

    def optimize(self) -> dict:
        reports = [shard.optimize() for shard in self.shards]
        return {
            "shards": self.num_shards,
            "documents": sum(r["documents"] for r in reports),
            "segments_before": sum(r["segments_before"] for r in reports),
            "segments_after": sum(r["segments_after"] for r in reports),
            "index_path": str(self.path),
            "per_shard": reports,
        }

    def _gather_ranked(
        self,
        query: str,
        limit: int,
        *,
        authority_scores: dict[str, float] | None = None,
        language: str | None = None,
    ) -> tuple[str, list[dict]]:
        pool = max(limit * 6, 30) if language else max(limit * 3, limit)
        # First pass: exact lexical across all shards before falling back to fuzzy.
        clean_query = " ".join(query.split())
        if not clean_query:
            return "", []
        combined: list[dict] = []
        for shard in self.shards:
            _, hits = shard.retrieve_raw_candidates(clean_query, pool, fuzzy_fallback=False)
            combined.extend(hits)
        if not combined:
            for shard in self.shards:
                _, hits = shard.retrieve_raw_candidates(clean_query, pool, fuzzy_fallback=True)
                combined.extend(hits)
        if not combined:
            return clean_query, []
        return clean_query, rank_candidates(
            clean_query,
            combined,
            limit=limit,
            authority_scores=authority_scores,
            language=language,
        )

    def search(
        self,
        query: str,
        limit: int = 10,
        *,
        authority_scores: dict[str, float] | None = None,
        language: str | None = None,
    ) -> list[SearchResult]:
        _, ranked = self._gather_ranked(
            query,
            limit,
            authority_scores=authority_scores,
            language=language,
        )
        return [
            SearchResult(
                title=item["title"],
                url=item["url"],
                snippet=item["snippet"],
                source=item["domain"],
                rank=rank,
                published_at=parse_published_date(item["published_at"]),
                score=item["score"],
                language=item.get("language") or None,
            )
            for rank, item in enumerate(ranked, start=1)
        ]

    def search_passages(
        self,
        query: str,
        limit: int = 8,
        *,
        max_chars: int = 600,
        max_per_doc: int = 2,
        token_budget: int | None = None,
        authority_scores: dict[str, float] | None = None,
        language: str | None = None,
    ) -> list[PassageResult]:
        clean_query, ranked = self._gather_ranked(
            query,
            max(limit * 2, 10),
            authority_scores=authority_scores,
            language=language,
        )
        if not ranked:
            return []
        passages = extract_best_passages(
            clean_query,
            ranked,
            limit=limit,
            max_chars=max_chars,
            max_per_doc=max_per_doc,
            token_budget=token_budget,
        )
        lang_by_url = {item["url"]: item.get("language") or None for item in ranked}
        return [
            PassageResult(
                title=item["title"],
                url=item["url"],
                passage=item["passage"],
                source=item["source"],
                rank=rank,
                published_at=parse_published_date(item["published_at"]),
                score=item["score"],
                approx_tokens=item["approx_tokens"],
                language=lang_by_url.get(item["url"]),
            )
            for rank, item in enumerate(passages, start=1)
        ]

    def suggest(self, prefix: str, limit: int = 8) -> list[dict]:
        merged: dict[str, int] = defaultdict(int)
        for shard in self.shards:
            for item in shard.suggest(prefix, limit=limit * 2):
                merged[item["suggestion"]] += int(item["count"])
        ordered = sorted(merged.items(), key=lambda pair: (-pair[1], pair[0]))[: max(1, limit)]
        return [{"suggestion": text, "count": count} for text, count in ordered]

    def did_you_mean(self, query: str) -> str | None:
        for shard in self.shards:
            suggestion = shard.did_you_mean(query)
            if suggestion:
                return suggestion
        return None

    def get_documents_by_urls(self, urls: Iterable[str]) -> dict[str, dict]:
        buckets: dict[int, list[str]] = defaultdict(list)
        for url in urls:
            clean = str(url or "").strip()
            if clean:
                buckets[shard_for_url(clean, self.num_shards)].append(clean)
        found: dict[str, dict] = {}
        for shard_idx, shard_urls in buckets.items():
            found.update(self.shards[shard_idx].get_documents_by_urls(shard_urls))
        return found

    def iter_documents(self, batch_size: int = 100) -> list[dict]:
        docs: list[dict] = []
        for shard in self.shards:
            docs.extend(shard.iter_documents(batch_size=batch_size))
        return docs

    @property
    def document_count(self) -> int:
        return sum(shard.document_count for shard in self.shards)

    @property
    def segment_count(self) -> int:
        return sum(shard.segment_count for shard in self.shards)

    def stats(self) -> dict:
        return {
            "documents": self.document_count,
            "segments": self.segment_count,
            "shards": self.num_shards,
            "index_path": str(self.path),
            "per_shard": [shard.stats() for shard in self.shards],
        }
