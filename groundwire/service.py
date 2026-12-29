import hashlib
import inspect
import json

from groundwire.cache import TTLCache
from groundwire.schemas import SearchResult


class SearchService:
    def __init__(self, provider, cache: TTLCache):
        self.provider = provider
        self.cache = cache

    async def search(self, query: str, limit: int, *, language: str | None = None):
        provider_name = getattr(self.provider, "name", type(self.provider).__name__)
        normalized_query = " ".join(query.casefold().split())
        lang_key = (language or "").strip().casefold()
        key = hashlib.sha256(
            json.dumps([provider_name, normalized_query, limit, lang_key], ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        cached = self.cache.get(key)
        if cached is not None:
            return list(cached), True

        search_fn = self.provider.search
        if lang_key and "language" in inspect.signature(search_fn).parameters:
            results: list[SearchResult] = await search_fn(query, limit, language=lang_key)
        else:
            results = await search_fn(query, limit)
        self.cache.set(key, list(results))
        return results, False
