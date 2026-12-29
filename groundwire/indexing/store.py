from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

import tantivy

from groundwire.indexing.passages import extract_best_passages
from groundwire.indexing.ranking import rank_candidates
from groundwire.providers.dates import parse_published_date
from groundwire.schemas import PassageResult, SearchResult

_DEFAULT_QUERY_FIELDS = ["title", "body"]
_DEFAULT_FIELD_BOOSTS = {"title": 3.0, "body": 1.0}


class TantivyIndexStore:
    """Persistent Tantivy index with exact-URL document replacement and batched commits."""

    def __init__(self, path: str | Path = "data/index", writer_heap_size: int = 15_000_000):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        if (self.path / "meta.json").exists():
            self.index = tantivy.Index.open(str(self.path))
        else:
            builder = tantivy.SchemaBuilder()
            builder.add_text_field("url", stored=True, tokenizer_name="raw")
            builder.add_text_field("title", stored=True)
            builder.add_text_field("body", stored=True)
            builder.add_text_field("description", stored=True)
            builder.add_text_field("domain", stored=True, tokenizer_name="raw")
            builder.add_text_field("published_at", stored=True, tokenizer_name="raw")
            builder.add_text_field("fetched_at", stored=True, tokenizer_name="raw")
            builder.add_text_field("content_hash", stored=True, tokenizer_name="raw")
            self.index = tantivy.Index(builder.build(), path=str(self.path))

        self.index.config_reader(reload_policy="OnCommit")
        self.writer_heap_size = max(3_000_000, int(writer_heap_size))
        self._writer = None
        self._pending_count = 0

    def _get_writer(self):
        if self._writer is None:
            self._writer = self.index.writer(heap_size=self.writer_heap_size, num_threads=1)
        return self._writer

    def upsert_documents(self, documents: Iterable[dict], *, commit: bool = True) -> int:
        batch = list(documents)
        if not batch:
            if commit and self._pending_count > 0:
                self.commit()
            return 0

        writer = self._get_writer()
        added = 0
        for item in batch:
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            body = str(item.get("text") or item.get("body") or "").strip()
            if not url or not title or not body:
                continue

            writer.delete_documents_by_term("url", url)
            doc = tantivy.Document()
            values = {
                "url": url,
                "title": title,
                "body": body,
                "description": str(item.get("description") or ""),
                "domain": str(item.get("domain") or ""),
                "published_at": str(item.get("published_at") or ""),
                "fetched_at": str(item.get("fetched_at") or ""),
                "content_hash": str(item.get("content_hash") or ""),
            }
            for field_name, value in values.items():
                if value:
                    doc.add_text(field_name, value)
            writer.add_document(doc)
            added += 1

        self._pending_count += added
        if commit and self._pending_count > 0:
            self.commit()
        return added

    def commit(self) -> None:
        """Commit any buffered document writes and reload the searcher."""
        if self._writer is None:
            return
        try:
            self._writer.commit()
            self.index.reload()
        finally:
            self._writer = None
            self._pending_count = 0

    def _parse_query(self, clean_query: str):
        try:
            return self.index.parse_query(
                clean_query,
                _DEFAULT_QUERY_FIELDS,
                field_boosts=_DEFAULT_FIELD_BOOSTS,
            )
        except ValueError:
            tokens = re.findall(r"\w+", clean_query, flags=re.UNICODE)
            if not tokens:
                return None
            safe_query = " ".join(tokens)
            try:
                return self.index.parse_query(
                    safe_query,
                    _DEFAULT_QUERY_FIELDS,
                    field_boosts=_DEFAULT_FIELD_BOOSTS,
                )
            except ValueError:
                return None

    def _retrieve_ranked_candidates(
        self,
        query: str,
        limit: int,
        *,
        authority_scores: dict[str, float] | None = None,
        language: str | None = None,
    ) -> tuple[str, list[dict]]:
        clean_query = " ".join(query.split())
        if not clean_query:
            return "", []

        parsed = self._parse_query(clean_query)
        if parsed is None:
            return clean_query, []

        searcher = self.index.searcher()
        pool = max(limit * 8, 40) if language else max(limit * 5, limit)
        response = searcher.search(parsed, limit=pool)
        candidates = []

        for bm25_score, address in response.hits:
            stored = searcher.doc(address).to_dict()

            def value(key):
                return (stored.get(key) or [""])[0]

            candidates.append({
                "url": value("url"),
                "title": value("title"),
                "text": value("body"),
                "description": value("description"),
                "domain": value("domain"),
                "published_at": value("published_at"),
                "fetched_at": value("fetched_at"),
                "bm25_score": float(bm25_score),
            })

        return clean_query, rank_candidates(
            clean_query,
            candidates,
            limit=limit,
            authority_scores=authority_scores,
            language=language,
        )

    def get_documents_by_urls(self, urls: Iterable[str]) -> dict[str, dict]:
        """Fetch stored documents by exact URL (used by hybrid semantic fusion)."""
        searcher = self.index.searcher()
        schema = self.index.schema
        found: dict[str, dict] = {}
        for raw_url in urls:
            url = str(raw_url or "").strip()
            if not url or url in found:
                continue
            query = tantivy.Query.term_query(schema, "url", url)
            response = searcher.search(query, limit=1)
            if not response.hits:
                continue
            _, address = response.hits[0]
            stored = searcher.doc(address).to_dict()

            def value(key):
                return (stored.get(key) or [""])[0]

            found[url] = {
                "url": value("url"),
                "title": value("title"),
                "text": value("body"),
                "description": value("description"),
                "domain": value("domain"),
                "published_at": value("published_at"),
                "fetched_at": value("fetched_at"),
                "content_hash": value("content_hash"),
            }
        return found

    def iter_documents(self, batch_size: int = 100) -> list[dict]:
        """Return stored documents for offline tasks such as embedding generation."""
        searcher = self.index.searcher()
        docs: list[dict] = []
        if searcher.num_docs == 0:
            return docs
        query = tantivy.Query.all_query()
        response = searcher.search(query, limit=max(searcher.num_docs, batch_size))
        for _, address in response.hits:
            stored = searcher.doc(address).to_dict()

            def value(key):
                return (stored.get(key) or [""])[0]

            docs.append({
                "url": value("url"),
                "title": value("title"),
                "text": value("body"),
                "description": value("description"),
                "domain": value("domain"),
                "published_at": value("published_at"),
                "content_hash": value("content_hash"),
            })
        return docs

    def search(
        self,
        query: str,
        limit: int = 10,
        *,
        authority_scores: dict[str, float] | None = None,
        language: str | None = None,
    ) -> list[SearchResult]:
        _, ranked = self._retrieve_ranked_candidates(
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
        clean_query, ranked = self._retrieve_ranked_candidates(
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

    @property
    def document_count(self) -> int:
        return self.index.searcher().num_docs

    @property
    def segment_count(self) -> int:
        return self.index.searcher().num_segments

    def stats(self) -> dict:
        return {
            "documents": self.document_count,
            "segments": self.segment_count,
            "index_path": str(self.path),
        }
