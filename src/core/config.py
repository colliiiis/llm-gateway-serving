from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gateway_mode: Literal["live", "mock"] = "mock"
    upstream_base_url: str = "http://localhost:11434/v1"
    upstream_api_key: str = "ollama"
    fast_model: str = "qwen2.5:1.5b"
    strong_model: str = "qwen2.5:3b"

    cache_similarity_threshold: float = 0.94
    cache_max_entries: int = 10000
    cache_ttl_seconds: int = 3600
    max_prompt_tokens: int = 4096

    rate_limit_rps: float = 20.0
    rate_limit_burst: int = 40
    rate_limit_tpm: int = 60000

    cb_failure_threshold: int = 3
    cb_recovery_timeout_sec: float = 30.0


settings = Settings()
