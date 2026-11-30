"""Configuration.

Every value has a safe default. Local services bind to localhost unless the
owner explicitly configures otherwise. Secrets are `SecretStr` so they never
appear in logs or reprs.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_SERVER_DIR = Path(__file__).resolve().parents[1]
_ENV_FILE = _SERVER_DIR / ".env"
_DATA_DIR = _SERVER_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HERA_", env_file=_ENV_FILE, extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8787
    env: str = "development"
    # Serve the built UI from the same process when app/dist exists.
    serve_ui: bool = True
    # Schedules and prompt context follow the owner, not the server's UTC clock.
    timezone: str = "Asia/Karachi"

    # Optional application authentication. Empty means auth is disabled, which
    # is the local/dev default. When set, /api/** needs a session cookie or
    # `Authorization: Bearer <token>`.
    api_token: SecretStr = SecretStr("")

    # Optional Shared VM mode. Empty keeps every API path local. When set to an
    # http(s) URL, the shared-state paths (see hera.upstream) are streamed to
    # that VM while speech, perception, workspaces and tools stay on the host.
    upstream_url: str = ""
    upstream_timeout: float = 300.0  # per-read timeout; SSE needs headroom

    # Data. Absolute so the server and scripts are location-independent.
    data_dir: str = str(_DATA_DIR)
    db_path: str = ""

    # Runtime selection. Empty means "no runtime configured yet".
    runtime: str = "none"
    runtime_endpoint: str = ""

    # Intelligence API. The key is read from HERA_LLM_API_KEY, never committed.
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: SecretStr = SecretStr("")
    llm_session_header: bool = False
    llm_timeout: float = 60.0
    # Matches HERA_LLM_MAX_TOKENS in .env.example. The old 256 default truncated
    # long work answers; the brain streams its own words on work turns.
    llm_max_tokens: int = 1024
    # Reasoning effort for models that support it ("low", "high", "max").
    # Empty means "do not send the parameter". Complex topics override per turn.
    llm_reasoning_effort: str = ""

    # Scheduler
    scheduler_interval: int = 60  # seconds between reminder checks
    nightly_hour: int = 3  # local hour after which nightly extraction runs once

    # Runtime limits and retained in-memory event replay.
    event_history_size: int = 1000
    max_concurrent_turns: int = 4
    turn_rate_limit: int = 60  # per session per minute
    max_turn_chars: int = 16000
    journal_compact_keep_days: int = 30

    # Worker lanes: Xeno (Groq) and the interns (OpenRouter, one key, three models).
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    forge_model: str = ""
    sage_model: str = ""
    lens_model: str = ""
    groq_api_key: SecretStr = SecretStr("")
    groq_base_url: str = "https://api.groq.com/openai/v1"
    xeno_model: str = ""

    # Intelligence provider (NanoGPT): one key serves the voice, the brain, the
    # vision lane and embeddings. Voice and brain share the key, never the
    # model. ``llm_*`` above may override the brain separately.
    nanogpt_api_key: SecretStr = SecretStr("")
    nanogpt_base_url: str = "https://api.nano-gpt.com/api/v1"

    # Compute lane: Gemini first, NanoGPT DeepSeek only after daily quota.
    gemini_api_key: SecretStr = SecretStr("")
    gemini_key_file: str = ""  # set to ~/.config/xera/gemini.key in the local env
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_model: str = "gemini-3.5-flash-lite"
    brain_fallback_model: str = "deepseek/deepseek-v4.1-flash"
    worker_model: str = ""  # Groq model for Xeno and interns

    # Workers use Groq as primary and Gemini as fallback.

    # Hera voice lane. Renders her spoken reply; never reasons or extracts memory.
    voice_model: str = ""
    # Output cap for the voice lane. 420 tokens (~310 words) leaves room for a
    # full normal answer plus one stage direction without truncating it.
    voice_max_tokens: int = 420

    # A consult brief is a summary for the voice, not an essay. Cap it so the
    # voice can start sooner.
    brief_max_tokens: int = 320

    # Optional vision override so Lens can share the intelligence key while
    # Forge/Sage stay on OpenRouter. Empty means "use OpenRouter".
    lens_base_url: str = ""
    lens_api_key: SecretStr = SecretStr("")

    # Semantic recall. Local embeddings (fastembed, ONNX, CPU) beside FTS5 — no
    # paid endpoint. Optional: without fastembed, keyword recall still works.
    embedding_enabled: bool = True
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: str = ""  # empty -> data/models, kept across restarts

    # Audible voice. Local TTS (Piper, ONNX). Audio never leaves the machine.
    tts_voice: str = ""  # path to a Piper .onnx voice; empty means disabled
    xeno_tts_voice: str = ""  # Xeno's default Piper voice
    voices_config: str = ""  # optional path to voices.yaml
    tts_command: str = ""  # piper binary; empty means auto-detect
    tts_timeout: float = 30.0
    tts_max_chars: int = 2000  # reject oversized synthesis requests

    # Voice input. Local speech-to-text (faster-whisper, CPU) plus a host-side
    # recorder, so the microphone never depends on browser permissions.
    asr_model: str = "base.en"
    asr_language: str = "en"
    asr_cache_dir: str = ""  # empty -> faster-whisper default cache
    record_command: str = ""  # recorder binary; empty means auto-detect
    transcribe_max_bytes: int = 25_000_000  # reject larger uploads while streaming

    # Perception: local screen OCR. tesseract language pack (urdu needs the
    # `tesseract-data-urd` system package installed).
    ocr_lang: str = "eng"
    capture_timeout: float = 15.0  # seconds; a portal prompt must not hang us
    vision_max_image_bytes: int = 8_000_000  # cap base64 and decoded vision images

    # Tools: camera capture, free image generation and public web access.
    camera_device: str = "/dev/video0"
    pollinations_base: str = "https://image.pollinations.ai/prompt"
    image_fallback_timeout: float = 240.0
    web_timeout: float = 15.0
    web_max_bytes: int = 2_000_000
    web_max_redirects: int = 3
    web_max_results: int = 5
    web_max_text_chars: int = 6000
    document_max_bytes: int = 5_000_000
    document_max_extracted_chars: int = 200_000
    document_chunk_chars: int = 1200
    document_chunk_overlap: int = 150
    document_max_chunks: int = 200
    approval_ttl_seconds: int = 300

    def model_post_init(self, /, __context) -> None:
        if not self.db_path:
            self.db_path = str(Path(self.data_dir) / "hera.db")

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        ZoneInfo(value)
        return value

    @field_validator("upstream_url")
    @classmethod
    def validate_upstream_url(cls, value: str) -> str:
        """Accept only an http(s) base URL; empty disables Shared VM mode."""
        value = value.strip()
        if not value:
            return ""
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("HERA_UPSTREAM_URL must be an http:// or https:// URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("HERA_UPSTREAM_URL must not contain credentials, query or fragment")
        return value.rstrip("/")

    @field_validator("upstream_timeout")
    @classmethod
    def validate_upstream_timeout(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("HERA_UPSTREAM_TIMEOUT must be positive")
        return value

    @property
    def gemini_key(self) -> str:
        """Gemini key from the environment, or the protected local key file."""
        explicit = self.gemini_api_key.get_secret_value()
        if explicit:
            return explicit
        try:
            return Path(self.gemini_key_file).expanduser().read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    @property
    def is_dev(self) -> bool:
        return self.env == "development"

    @property
    def upstream_configured(self) -> bool:
        return bool(self.upstream_url)

    @property
    def safe_upstream_url(self) -> str:
        """The configured URL without credentials, query or fragment."""
        if not self.upstream_url:
            return ""
        parsed = urlsplit(self.upstream_url)
        netloc = parsed.hostname or ""
        if parsed.port:
            netloc = f"{netloc}:{parsed.port}"
        return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))

    @property
    def llm_configured(self) -> bool:
        return bool(self.brain_base_url and self.llm_model)

    @property
    def llm_key_present(self) -> bool:
        return bool(self.intelligence_key.get_secret_value())

    @property
    def intelligence_key(self) -> SecretStr:
        """The single intelligence key: explicit brain key first, then NanoGPT."""
        if self.llm_api_key.get_secret_value():
            return self.llm_api_key
        return self.nanogpt_api_key

    @property
    def brain_base_url(self) -> str:
        """Brain base URL: explicit override, else the intelligence provider."""
        return self.llm_base_url or self.nanogpt_base_url


settings = Settings()
