import hashlib
import json

from groundwire.cache import TTLCache
from groundwire.schemas import SearchResult


class SearchService:
    def __init__(self, provider, cache: TTLCache):
        self.provider = provider
        self.cache = cache

    async def search(self, query: str, limit: int):
        normalized_query = " ".join(query.casefold().split())
        key = hashlib.sha256(
            json.dumps([normalized_query, limit], ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        cached = self.cache.get(key)
        if cached is not None:
            return cached, True

        results: list[SearchResult] = await self.provider.search(query, limit)
        self.cache.set(key, results)
        return results, False
