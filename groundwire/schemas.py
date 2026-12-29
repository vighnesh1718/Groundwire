from datetime import datetime

from pydantic import BaseModel, Field, HttpUrl


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=20)
    language: str | None = Field(default=None, max_length=16)


class SearchResult(BaseModel):
    title: str
    url: HttpUrl
    snippet: str = ""
    source: str = ""
    rank: int = Field(ge=1)
    published_at: datetime | None = None
    score: float | None = None
    language: str | None = None


class Citation(BaseModel):
    id: str
    title: str
    url: HttpUrl
    source: str = ""
    published_at: datetime | None = None


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    citations: list[Citation]
    provider: str
    cached: bool = False
    did_you_mean: str | None = None


class SuggestionItem(BaseModel):
    suggestion: str
    count: int = Field(ge=0)


class SuggestResponse(BaseModel):
    query: str
    suggestions: list[SuggestionItem]
    provider: str


class PassageSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=8, ge=1, le=20)
    max_chars: int = Field(default=600, ge=120, le=2000)
    max_per_doc: int = Field(default=2, ge=1, le=5)
    token_budget: int | None = Field(default=None, ge=50, le=32000)
    language: str | None = Field(default=None, max_length=16)


class PassageResult(BaseModel):
    title: str
    url: HttpUrl
    passage: str
    source: str = ""
    rank: int = Field(ge=1)
    published_at: datetime | None = None
    score: float | None = None
    approx_tokens: int = Field(ge=1)
    language: str | None = None


class PassageSearchResponse(BaseModel):
    query: str
    passages: list[PassageResult]
    citations: list[Citation]
    provider: str
    total_approx_tokens: int = Field(ge=0)
