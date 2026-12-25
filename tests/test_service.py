import asyncio

from groundwire.cache import TTLCache
from groundwire.schemas import SearchResult
from groundwire.service import SearchService


class _StubProvider:
    def __init__(self, name: str, url: str):
        self.name = name
        self.url = url
        self.calls = 0

    async def search(self, query: str, limit: int) -> list[SearchResult]:
        self.calls += 1
        return [
            SearchResult(
                title=f"{self.name} result",
                url=self.url,
                snippet="ok",
                source="example.com",
                rank=1,
            )
        ]


def test_service_cache_scopes_by_provider_and_copies_list():
    service = SearchService(_StubProvider("first", "https://example.com/1"), TTLCache(60, 10))
    first, cached = asyncio.run(service.search("hello", 5))
    assert not cached
    first.clear()

    second, cached = asyncio.run(service.search("hello", 5))
    assert cached
    assert len(second) == 1
    assert str(second[0].url) == "https://example.com/1"

    service.provider = _StubProvider("second", "https://example.com/2")
    third, cached = asyncio.run(service.search("hello", 5))
    assert not cached
    assert str(third[0].url) == "https://example.com/2"
