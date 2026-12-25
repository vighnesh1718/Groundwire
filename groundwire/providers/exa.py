from urllib.parse import urlparse

import httpx

from groundwire.providers.dates import parse_published_date
from groundwire.schemas import SearchResult


class ExaProvider:
    """Exa Search adapter using result highlights for concise model context."""

    name = "exa"
    endpoint = "https://api.exa.ai/search"

    def __init__(self, api_key: str, timeout: float = 15.0):
        if not api_key:
            raise ValueError("EXA_API_KEY is required for the Exa provider")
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
            highlights = item.get("highlights") or []
            if isinstance(highlights, str):
                snippet = highlights
            else:
                snippet = " ".join(str(part) for part in highlights if part)
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=snippet or item.get("text", ""),
                source=urlparse(url).netloc,
                rank=len(results) + 1,
                published_at=parse_published_date(item.get("publishedDate")),
                score=item.get("score"),
            ))
        return results

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        headers = {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        body = {
            "query": query,
            "type": "auto",
            "numResults": min(limit, 100),
            "contents": {"highlights": True},
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(self.endpoint, headers=headers, json=body)
            response.raise_for_status()
            payload = response.json()
        return self.parse_results(payload, limit)
