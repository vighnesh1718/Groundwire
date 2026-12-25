import httpx
from groundwire.schemas import SearchResult


class BraveProvider:
    name = "brave"
    endpoint = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError("BRAVE_API_KEY is required for the Brave provider")
        self.api_key = api_key

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        headers = {"Accept": "application/json", "X-Subscription-Token": self.api_key}
        params = {"q": query, "count": limit}
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(self.endpoint, headers=headers, params=params)
            response.raise_for_status()
            payload = response.json()

        items = payload.get("web", {}).get("results", [])
        results = []
        for rank, item in enumerate(items[:limit], start=1):
            url = item.get("url")
            title = item.get("title")
            if not url or not title:
                continue
            results.append(SearchResult(
                title=title,
                url=url,
                snippet=item.get("description", ""),
                source=item.get("profile", {}).get("long_name", ""),
                rank=rank,
            ))
        return results
