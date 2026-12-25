import hashlib
import json

from groundwire.cache import TTLCache
from groundwire.schemas import SearchResult


class SearchService:
    def __init__(self, provider, cache: TTLCache):
        self.provider = provider
        self.cache = cache

    async def search(self, query: str, limit: int):
        provider_name = getattr(self.provider, "name", type(self.provider).__name__)
        normalized_query = " ".join(query.casefold().split())
        key = hashlib.sha256(
            json.dumps([provider_name, normalized_query, limit], ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        cached = self.cache.get(key)
        if cached is not None:
            return list(cached), True

        results: list[SearchResult] = await self.provider.search(query, limit)
        self.cache.set(key, list(results))
        return results, False
