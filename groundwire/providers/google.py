from urllib.parse import urlparse

import httpx

from groundwire.schemas import SearchResult


class GoogleProvider:
    """Google Programmable Search Engine adapter (Custom Search JSON API)."""

    name = "google"
    endpoint = "https://www.googleapis.com/customsearch/v1"

    def __init__(self, api_key: str, search_engine_id: str, timeout: float = 15.0):
        if not api_key or not search_engine_id:
            raise ValueError("GOOGLE_API_KEY and GOOGLE_CSE_ID are required for Google search")
        self.api_key = api_key
        self.search_engine_id = search_engine_id
        self.timeout = timeout

    @staticmethod
    def parse_results(payload: dict, limit: int) -> list[SearchResult]:
        results = []
        for item in payload.get("items", [])[: min(limit, 10)]:
            url = item.get("link")
            title = item.get("title")
            if not url or not title:
                continue
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=item.get("snippet", ""),
                source=item.get("displayLink") or urlparse(url).netloc,
                rank=len(results) + 1,
            ))
        return results

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        params = {
            "key": self.api_key,
            "cx": self.search_engine_id,
            "q": query,
            "num": min(limit, 10),
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(self.endpoint, params=params)
            response.raise_for_status()
            payload = response.json()
        return self.parse_results(payload, limit)
