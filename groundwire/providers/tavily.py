from urllib.parse import urlparse

import httpx

from groundwire.schemas import SearchResult


class TavilyProvider:
    """Tavily search adapter."""

    name = "tavily"
    endpoint = "https://api.tavily.com/search"

    def __init__(self, api_key: str, timeout: float = 15.0):
        if not api_key:
            raise ValueError("TAVILY_API_KEY is required for the Tavily provider")
        self.api_key = api_key
        self.timeout = timeout

    @staticmethod
    def parse_results(payload: dict, limit: int) -> list[SearchResult]:
        results = []
        for item in payload.get("results", [])[:limit]:
            url = item.get("url")
            title = item.get("title")
            if not url or not title:
                continue
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=item.get("content", ""),
                source=urlparse(url).netloc,
                rank=len(results) + 1,
                published_at=item.get("published_date"),
                score=item.get("score"),
            ))
        return results

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        body = {
            "api_key": self.api_key,
            "query": query,
            "max_results": min(limit, 20),
            "search_depth": "basic",
            "include_answer": False,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(self.endpoint, json=body)
            response.raise_for_status()
            payload = response.json()
        return self.parse_results(payload, limit)
