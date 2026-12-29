import hmac
import logging
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

from groundwire import __version__
from groundwire.cache import TTLCache
from groundwire.config import settings
from groundwire.local_search import LocalSearchProvider
from groundwire.metrics import MetricsRegistry
from groundwire.providers.brave import BraveProvider
from groundwire.providers.demo import DemoProvider
from groundwire.providers.exa import ExaProvider
from groundwire.providers.google import GoogleProvider
from groundwire.providers.tavily import TavilyProvider
from groundwire.rate_limit import SlidingWindowRateLimiter
from groundwire.schemas import (
    Citation,
    PassageSearchRequest,
    PassageSearchResponse,
    SearchRequest,
    SearchResponse,
    SuggestResponse,
)
from groundwire.service import SearchService

logger = logging.getLogger("groundwire")


def build_service():
    provider_name = settings.groundwire_provider.casefold().strip()
    timeout = settings.groundwire_request_timeout
    if provider_name == "local":
        provider = LocalSearchProvider(
            settings.groundwire_index_path,
            num_shards=settings.groundwire_index_shards,
            stem_language=settings.groundwire_stem_language,
            enable_proximity_rerank=settings.groundwire_proximity_rerank,
            state_path=settings.groundwire_crawl_db_path,
            embed_db_path=settings.groundwire_embed_db_path,
            embed_model=settings.groundwire_embed_model,
            ollama_url=settings.groundwire_ollama_url,
        )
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
        metrics.inc("groundwire_rate_limit_blocks_total", help_text="Requests rejected by rate limiter")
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
metrics = MetricsRegistry()


_UI_HTML_PATH = Path(__file__).parent / "static" / "index.html"


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def search_ui():
    return HTMLResponse(_UI_HTML_PATH.read_text(encoding="utf-8"))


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


@app.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics(
    http_request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    blocked = _enforce_access(http_request, x_api_key)
    if blocked is not None:
        return blocked
    if hasattr(service.provider, "document_count"):
        metrics.set_gauge(
            "groundwire_indexed_documents",
            service.provider.document_count,
            help_text="Number of indexed documents in the local Tantivy index",
        )
    return PlainTextResponse(
        metrics.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@app.get("/v1/suggest", response_model=SuggestResponse)
async def suggest(
    http_request: Request,
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=8, ge=1, le=20),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    blocked = _enforce_access(http_request, x_api_key)
    if blocked is not None:
        metrics.inc("groundwire_search_requests_total", endpoint="suggest", status="blocked")
        return blocked
    if not hasattr(service.provider, "suggest"):
        raise HTTPException(
            status_code=409,
            detail="The configured provider does not support query suggestions",
        )
    started = time.monotonic()
    suggestions = service.provider.suggest(q, limit=limit)
    metrics.inc("groundwire_search_requests_total", endpoint="suggest", status="ok")
    metrics.observe_duration("groundwire_search_duration_seconds", time.monotonic() - started, endpoint="suggest")
    return SuggestResponse(
        query=q,
        suggestions=suggestions,
        provider=service.provider.name,
    )


@app.post("/v1/search", response_model=SearchResponse)
async def search(
    request: SearchRequest,
    http_request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    blocked = _enforce_access(http_request, x_api_key)
    if blocked is not None:
        metrics.inc("groundwire_search_requests_total", endpoint="search", status="blocked")
        return blocked
    started = time.monotonic()
    try:
        results, cached = await service.search(
            request.query,
            request.limit,
            language=request.language,
        )
    except Exception as exc:
        metrics.inc("groundwire_search_requests_total", endpoint="search", status="error")
        logger.error("Search engine %s failed (%s)", service.provider.name, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Search operation failed") from None
    metrics.inc("groundwire_search_requests_total", endpoint="search", status="ok")
    metrics.inc("groundwire_search_cache_hits_total" if cached else "groundwire_search_cache_misses_total")
    metrics.observe_duration("groundwire_search_duration_seconds", time.monotonic() - started, endpoint="search")
    suggestion = None
    if hasattr(service.provider, "did_you_mean"):
        suggestion = service.provider.did_you_mean(request.query)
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
        did_you_mean=suggestion,
    )


@app.post("/v1/search/passages", response_model=PassageSearchResponse)
async def search_passages(
    request: PassageSearchRequest,
    http_request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    blocked = _enforce_access(http_request, x_api_key)
    if blocked is not None:
        metrics.inc("groundwire_search_requests_total", endpoint="passages", status="blocked")
        return blocked
    if not hasattr(service.provider, "search_passages"):
        raise HTTPException(
            status_code=409,
            detail="The configured provider does not support passage search",
        )
    started = time.monotonic()
    try:
        passages = await service.provider.search_passages(
            request.query,
            limit=request.limit,
            max_chars=request.max_chars,
            max_per_doc=request.max_per_doc,
            token_budget=request.token_budget,
            language=request.language,
        )
    except Exception as exc:
        metrics.inc("groundwire_search_requests_total", endpoint="passages", status="error")
        logger.error("Passage search %s failed (%s)", service.provider.name, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Passage search operation failed") from None
    metrics.inc("groundwire_search_requests_total", endpoint="passages", status="ok")
    metrics.observe_duration("groundwire_search_duration_seconds", time.monotonic() - started, endpoint="passages")

    citations = [
        Citation(
            id=f"[{item.rank}]",
            title=item.title,
            url=item.url,
            source=item.source,
            published_at=item.published_at,
        )
        for item in passages
    ]
    return PassageSearchResponse(
        query=request.query,
        passages=passages,
        citations=citations,
        provider=service.provider.name,
        total_approx_tokens=sum(item.approx_tokens for item in passages),
    )
