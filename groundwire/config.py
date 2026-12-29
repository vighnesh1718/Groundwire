from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", case_sensitive=False, extra="ignore")

    groundwire_provider: str = Field(default="local", alias="GROUNDWIRE_PROVIDER")
    groundwire_index_path: str = Field(default="data/index", alias="GROUNDWIRE_INDEX_PATH")
    groundwire_index_shards: int = Field(default=1, ge=1, le=64, alias="GROUNDWIRE_INDEX_SHARDS")
    groundwire_stem_language: str | None = Field(default=None, alias="GROUNDWIRE_STEM_LANGUAGE")
    groundwire_proximity_rerank: bool = Field(default=False, alias="GROUNDWIRE_PROXIMITY_RERANK")
    groundwire_crawl_db_path: str = Field(default="data/crawl.sqlite3", alias="GROUNDWIRE_CRAWL_DB_PATH")
    groundwire_embed_db_path: str = Field(default="data/embeddings.sqlite3", alias="GROUNDWIRE_EMBED_DB_PATH")
    groundwire_embed_model: str | None = Field(default=None, alias="GROUNDWIRE_EMBED_MODEL")
    groundwire_ollama_url: str = Field(default="http://127.0.0.1:11434", alias="GROUNDWIRE_OLLAMA_URL")
    groundwire_cache_ttl: int = Field(default=30, ge=0, alias="GROUNDWIRE_CACHE_TTL")
    groundwire_cache_max_items: int = Field(default=512, ge=1, alias="GROUNDWIRE_CACHE_MAX_ITEMS")
    groundwire_request_timeout: float = Field(default=15.0, gt=0, le=120, alias="GROUNDWIRE_REQUEST_TIMEOUT")
    groundwire_rate_limit_per_minute: int = Field(default=60, ge=0, alias="GROUNDWIRE_RATE_LIMIT_PER_MINUTE")
    groundwire_api_key: str | None = Field(default=None, alias="GROUNDWIRE_API_KEY")
    groundwire_crawler_user_agent: str = Field(
        default="GroundwireBot/0.1 (+https://github.com/vighnesh1718/Groundwire)",
        alias="GROUNDWIRE_CRAWLER_USER_AGENT",
    )

    brave_api_key: str | None = Field(default=None, alias="BRAVE_API_KEY")
    google_api_key: str | None = Field(default=None, alias="GOOGLE_API_KEY")
    google_cse_id: str | None = Field(default=None, alias="GOOGLE_CSE_ID")
    tavily_api_key: str | None = Field(default=None, alias="TAVILY_API_KEY")
    exa_api_key: str | None = Field(default=None, alias="EXA_API_KEY")


settings = Settings()
