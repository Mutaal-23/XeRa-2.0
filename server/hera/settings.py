"""Configuration.

Every value has a safe default. Local services bind to localhost unless the
owner explicitly configures otherwise.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HERA_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8787
    env: str = "development"

    # Data
    data_dir: str = "data"
    db_path: str = "data/hera.db"

    # Runtime selection. Empty means "no runtime configured yet".
    runtime: str = "none"
    runtime_endpoint: str = ""

    # Intelligence API. Keys are read from the environment, never committed.
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key_env: str = "HERA_LLM_API_KEY"

    @property
    def is_dev(self) -> bool:
        return self.env == "development"


settings = Settings()
