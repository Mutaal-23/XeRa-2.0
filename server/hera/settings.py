"""Configuration.

Every value has a safe default. Local services bind to localhost unless the
owner explicitly configures otherwise. Secrets are `SecretStr` so they never
appear in logs or reprs.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_SERVER_DIR = Path(__file__).resolve().parents[1]
_ENV_FILE = _SERVER_DIR / ".env"
_DATA_DIR = _SERVER_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HERA_", env_file=_ENV_FILE, extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8787
    env: str = "development"

    # Data. Absolute so the server and scripts are location-independent.
    data_dir: str = str(_DATA_DIR)
    db_path: str = str(_DATA_DIR / "hera.db")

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

    # Scheduler
    scheduler_interval: int = 60  # seconds between reminder checks
    nightly_hour: int = 3  # local hour after which nightly extraction runs once

    # Worker lanes: Xeno (Groq) and the interns (OpenRouter, one key, three models).
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    forge_model: str = ""
    sage_model: str = ""
    lens_model: str = ""
    groq_api_key: SecretStr = SecretStr("")
    groq_base_url: str = "https://api.groq.com/openai/v1"
    xeno_model: str = ""

    # Hera voice lane (Infermatic). The brain stays on the OpenCode Go lane
    # (llm_* above). The voice renders her spoken reply; it is uncensored and
    # must never be used for reasoning or memory extraction.
    infermatic_api_key: SecretStr = SecretStr("")
    infermatic_base_url: str = "https://api.infermatic.ai/v1"
    hera_voice_model: str = ""

    # Perception: local screen OCR. tesseract language pack (urdu needs the
    # `tesseract-data-urd` system package installed).
    ocr_lang: str = "eng"
    capture_timeout: float = 15.0  # seconds; a portal prompt must not hang us

    # Tools: camera capture and free image generation (Pollinations).
    camera_device: str = "/dev/video0"
    pollinations_base: str = "https://image.pollinations.ai/prompt"
    approval_ttl_seconds: int = 300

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
