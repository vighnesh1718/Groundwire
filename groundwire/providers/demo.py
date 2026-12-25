from groundwire.schemas import SearchResult


class DemoProvider:
    name = "demo"

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        safe_query = query.strip()
        return [
            SearchResult(
                title=f"Demo result {i}: {safe_query}",
                url=f"https://example.com/search-result-{i}",
                snippet="This is sample data from Groundwire's offline demo provider.",
                source="example.com",
                rank=i,
            )
            for i in range(1, min(limit, 3) + 1)
        ]
