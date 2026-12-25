from fastapi import FastAPI, HTTPException
from groundwire.cache import TTLCache
from groundwire.config import settings
from groundwire.providers.demo import DemoProvider
from groundwire.schemas import SearchRequest, SearchResponse
from groundwire.service import SearchService

try:
    from groundwire.providers.brave import BraveProvider
except ImportError:  # pragma: no cover
    BraveProvider = None


def build_service():
    provider_name = settings.groundwire_provider.casefold()
    if provider_name == "demo":
        provider = DemoProvider()
    elif provider_name == "brave":
        if BraveProvider is None or not settings.brave_api_key:
            raise RuntimeError("Brave provider selected but BRAVE_API_KEY is missing")
        provider = BraveProvider(settings.brave_api_key)
    else:
        raise RuntimeError(f"Unknown provider: {provider_name}")
    cache = TTLCache(settings.groundwire_cache_ttl, settings.groundwire_cache_max_items)
    return SearchService(provider, cache)


app = FastAPI(title="Groundwire", version="0.1.0")
service = build_service()


@app.get("/health")
async def health():
    return {"status": "ok", "provider": service.provider.name}


@app.post("/v1/search", response_model=SearchResponse)
async def search(request: SearchRequest):
    try:
        results, cached = await service.search(request.query, request.limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Search provider request failed") from exc
    return SearchResponse(
        query=request.query,
        results=results,
        provider=service.provider.name,
        cached=cached,
    )
