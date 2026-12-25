from __future__ import annotations

from pathlib import Path
from typing import Iterable

import tantivy

from groundwire.indexing.ranking import rank_candidates
from groundwire.schemas import SearchResult


class TantivyIndexStore:
    """Persistent Tantivy index with exact-URL document replacement."""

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

    def upsert_documents(self, documents: Iterable[dict]) -> int:
        batch = list(documents)
        if not batch:
            return 0

        writer = self.index.writer(heap_size=self.writer_heap_size, num_threads=1)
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

        writer.commit()
        self.index.reload()
        return added

    def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        clean_query = " ".join(query.split())
        if not clean_query:
            return []

        parsed = self.index.parse_query(
            clean_query,
            ["title", "body"],
            field_boosts={"title": 3.0, "body": 1.0},
        )
        searcher = self.index.searcher()
        response = searcher.search(parsed, limit=max(limit * 5, limit))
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

        ranked = rank_candidates(clean_query, candidates, limit=limit)
        return [
            SearchResult(
                title=item["title"],
                url=item["url"],
                snippet=item["snippet"],
                source=item["domain"],
                rank=rank,
                published_at=item["published_at"] or None,
                score=item["score"],
            )
            for rank, item in enumerate(ranked, start=1)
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
