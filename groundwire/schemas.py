from pydantic import BaseModel, Field, HttpUrl


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=20)


class SearchResult(BaseModel):
    title: str
    url: HttpUrl
    snippet: str = ""
    source: str = ""
    rank: int = Field(ge=1)


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    provider: str
    cached: bool = False
