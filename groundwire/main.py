import hmac
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from groundwire import __version__
from groundwire.cache import TTLCache
from groundwire.config import settings
from groundwire.local_search import LocalSearchProvider
from groundwire.providers.brave import BraveProvider
from groundwire.providers.demo import DemoProvider
from groundwire.providers.exa import ExaProvider
from groundwire.providers.google import GoogleProvider
from groundwire.providers.tavily import TavilyProvider
from groundwire.rate_limit import SlidingWindowRateLimiter
from groundwire.schemas import Citation, SearchRequest, SearchResponse
from groundwire.service import SearchService

logger = logging.getLogger("groundwire")


def build_service():
    provider_name = settings.groundwire_provider.casefold().strip()
    timeout = settings.groundwire_request_timeout
    if provider_name == "local":
        provider = LocalSearchProvider(settings.groundwire_index_path)
    elif provider_name == "demo":
        provider = DemoProvider()
    elif provider_name == "brave":
        provider = BraveProvider(settings.brave_api_key or "", timeout=timeout)
    elif provider_name == "exa":
        provider = ExaProvider(settings.exa_api_key or "", timeout=timeout)
    elif provider_name == "google":
        provider = GoogleProvider(
            settings.google_api_key or "",
            settings.google_cse_id or "",
            timeout=timeout,
        )
    elif provider_name == "tavily":
        provider = TavilyProvider(settings.tavily_api_key or "", timeout=timeout)
    else:
        raise RuntimeError(
            f"Unknown GROUNDWIRE_PROVIDER '{provider_name}'. "
            "Choose local, demo, brave, exa, google, or tavily."
        )
    return SearchService(
        provider,
        TTLCache(settings.groundwire_cache_ttl, settings.groundwire_cache_max_items),
    )


def _enforce_access(http_request: Request, x_api_key: str | None) -> JSONResponse | None:
    configured_key = settings.groundwire_api_key
    if configured_key and (
        not x_api_key or not hmac.compare_digest(x_api_key, configured_key)
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    client_key = http_request.client.host if http_request.client else "unknown"
    allowed, retry_after = rate_limiter.allow(client_key)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded"},
            headers={"Retry-After": str(retry_after)},
        )
    return None


app = FastAPI(
    title="Groundwire",
    description="Independent web search engine with its own crawler, index, and ranking layer.",
    version=__version__,
)
service = build_service()
rate_limiter = SlidingWindowRateLimiter(settings.groundwire_rate_limit_per_minute)


@app.get("/health")
async def health():
    response = {"status": "ok", "provider": service.provider.name}
    if hasattr(service.provider, "document_count"):
        response["indexed_documents"] = service.provider.document_count
    return response


@app.get("/v1/index/stats")
async def index_stats(
    http_request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    blocked = _enforce_access(http_request, x_api_key)
    if blocked is not None:
        return blocked
    if not hasattr(service.provider, "stats"):
        raise HTTPException(status_code=409, detail="The configured provider does not use the local index")
    return service.provider.stats()


@app.post("/v1/search", response_model=SearchResponse)
async def search(
    request: SearchRequest,
    http_request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    blocked = _enforce_access(http_request, x_api_key)
    if blocked is not None:
        return blocked
    try:
        results, cached = await service.search(request.query, request.limit)
    except Exception as exc:
        logger.error("Search engine %s failed (%s)", service.provider.name, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Search operation failed") from None
    citations = [
        Citation(
            id=f"[{result.rank}]",
            title=result.title,
            url=result.url,
            source=result.source,
            published_at=result.published_at,
        )
        for result in results
    ]
    return SearchResponse(
        query=request.query,
        results=results,
        citations=citations,
        provider=service.provider.name,
        cached=cached,
    )
