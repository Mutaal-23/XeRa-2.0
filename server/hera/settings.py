"""Configuration.

Every value has a safe default. Local services bind to localhost unless the
owner explicitly configures otherwise. Secrets are `SecretStr` so they never
appear in logs or reprs.
"""

from __future__ import annotations

from pydantic import SecretStr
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

    # Intelligence API. The key is read from HERA_LLM_API_KEY, never committed.
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_session_header: bool = False
    llm_timeout: float = 60.0
    llm_max_tokens: int = 256
    # Reasoning effort for models that support it ("low", "high", "max").
    # Empty means "do not send the parameter". Complex topics override per turn.
    llm_reasoning_effort: str = ""

    @property
    def is_dev(self) -> bool:
        return self.env == "development"

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)

    @property
    def llm_key_present(self) -> bool:
        return bool(self.llm_api_key.get_secret_value())


settings = Settings()
