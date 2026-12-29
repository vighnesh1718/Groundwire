from __future__ import annotations

import logging
from pathlib import Path

from groundwire.crawler.frontier import SQLiteFrontier
from groundwire.indexing.hybrid import EmbeddingStore, OllamaEmbedder, reciprocal_rank_fusion
from groundwire.indexing.language import detect_language
from groundwire.indexing.ranking import build_snippet
from groundwire.indexing.store import TantivyIndexStore
from groundwire.providers.dates import parse_published_date
from groundwire.schemas import SearchResult

logger = logging.getLogger("groundwire.local_search")


class LocalSearchProvider:
    """Groundwire's own search implementation backed by Tantivy, optional PageRank, and optional hybrid RRF."""

    name = "local"

    def __init__(
        self,
        index_path: str | Path = "data/index",
        *,
        state_path: str | Path | None = None,
        embed_db_path: str | Path | None = None,
        embed_model: str | None = None,
        ollama_url: str = "http://127.0.0.1:11434",
        embedder: OllamaEmbedder | None = None,
    ):
        self.index_path = Path(index_path)
        self.state_path = Path(state_path) if state_path else None
        self.embed_db_path = Path(embed_db_path) if embed_db_path else None
        self.embed_model = embed_model.strip() if embed_model and embed_model.strip() else None
        self.ollama_url = ollama_url
        self._embedder = embedder
        self._index: TantivyIndexStore | None = None
        self._authority_cache: tuple[tuple[float, float], dict[str, float]] = ((-1.0, -1.0), {})

    @property
    def index(self) -> TantivyIndexStore:
        if self._index is None:
            self._index = TantivyIndexStore(self.index_path)
        return self._index

    def _load_authority_scores(self) -> dict[str, float] | None:
        if self.state_path is None or not self.state_path.exists():
            return None
        try:
            db_mtime = self.state_path.stat().st_mtime
            wal_path = Path(str(self.state_path) + "-wal")
            wal_mtime = wal_path.stat().st_mtime if wal_path.exists() else 0.0
        except OSError:
            return None
        version = (db_mtime, wal_mtime)
        if version == self._authority_cache[0]:
            return self._authority_cache[1] or None
        frontier = SQLiteFrontier(self.state_path)
        try:
            scores = frontier.get_authority_scores()
        finally:
            frontier.close()
        self._authority_cache = (version, scores)
        return scores or None

    async def _semantic_urls(self, query: str, limit: int) -> list[str]:
        if not self.embed_model or self.embed_db_path is None or not self.embed_db_path.exists():
            return []
        store = EmbeddingStore(self.embed_db_path)
        try:
            if store.count(self.embed_model) == 0:
                return []
            embedder = self._embedder or OllamaEmbedder(self.embed_model, base_url=self.ollama_url)
            vectors = await embedder.embed([query])
            if not vectors:
                return []
            hits = store.search(vectors[0], self.embed_model, limit=limit)
            return [url for url, _ in hits]
        except Exception as exc:
            logger.warning("Semantic search unavailable (%s); falling back to lexical search", type(exc).__name__)
            return []
        finally:
            store.close()

    async def search(self, query: str, limit: int, *, language: str | None = None):
        authority = self._load_authority_scores()
        lang_filter = (language or "").strip().casefold() or None
        lexical_results = self.index.search(
            query,
            limit=max(limit * 2, limit),
            authority_scores=authority,
            language=lang_filter,
        )
        semantic_urls = await self._semantic_urls(query, limit=max(limit * 2, limit))
        if not semantic_urls:
            return lexical_results[:limit]

        lexical_by_url = {str(item.url): item for item in lexical_results}
        fused = reciprocal_rank_fusion([list(lexical_by_url.keys()), semantic_urls])
        top_urls = [url for url, _ in fused[: max(limit * 2, limit)]]
        missing_urls = [url for url in top_urls if url not in lexical_by_url]
        fetched_docs = self.index.get_documents_by_urls(missing_urls) if missing_urls else {}

        merged: list[SearchResult] = []
        max_rrf = fused[0][1] if fused else 1.0
        for url, rrf_score in fused:
            if len(merged) >= limit:
                break
            normalized_score = round(rrf_score / max_rrf, 6) if max_rrf else 0.0
            if url in lexical_by_url:
                item = lexical_by_url[url]
                merged.append(item.model_copy(update={"rank": len(merged) + 1, "score": normalized_score}))
            elif url in fetched_docs:
                doc = fetched_docs[url]
                doc_lang = detect_language(doc["text"])
                if lang_filter and doc_lang != lang_filter:
                    continue
                merged.append(SearchResult(
                    title=doc["title"],
                    url=doc["url"],
                    snippet=build_snippet(query, doc["text"], doc.get("description") or ""),
                    source=doc["domain"],
                    rank=len(merged) + 1,
                    published_at=parse_published_date(doc.get("published_at")),
                    score=normalized_score,
                    language=doc_lang,
                ))
        return merged

    async def search_passages(
        self,
        query: str,
        limit: int = 8,
        *,
        max_chars: int = 600,
        max_per_doc: int = 2,
        token_budget: int | None = None,
        language: str | None = None,
    ):
        return self.index.search_passages(
            query,
            limit=limit,
            max_chars=max_chars,
            max_per_doc=max_per_doc,
            token_budget=token_budget,
            authority_scores=self._load_authority_scores(),
            language=language,
        )

    @property
    def document_count(self) -> int:
        return self.index.document_count

    def stats(self) -> dict:
        info = self.index.stats()
        info["hybrid_model"] = self.embed_model or None
        return info

    def suggest(self, prefix: str, limit: int = 8) -> list[dict]:
        return self.index.suggest(prefix, limit=limit)

    def did_you_mean(self, query: str) -> str | None:
        return self.index.did_you_mean(query)
