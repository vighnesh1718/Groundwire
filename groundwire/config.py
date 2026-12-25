from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", case_sensitive=False, extra="ignore")

    groundwire_provider: str = Field(default="demo", alias="GROUNDWIRE_PROVIDER")
    groundwire_cache_ttl: int = Field(default=60, alias="GROUNDWIRE_CACHE_TTL")
    groundwire_cache_max_items: int = Field(default=256, alias="GROUNDWIRE_CACHE_MAX_ITEMS")
    brave_api_key: str | None = Field(default=None, alias="BRAVE_API_KEY")


settings = Settings()
