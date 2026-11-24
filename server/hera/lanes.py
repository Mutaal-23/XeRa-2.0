"""Provider lanes.

Each agent gets one lane. Lanes are configuration, not code: adding or
swapping a provider never touches the runtime. The reference for each lane
(OpenRouter, Groq, OpenCode) is a thin adapter on top of ``OpenAICompatible``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hera.llm import OpenAICompatible
from hera.settings import Settings, settings

# OpenRouter free-tier models require attribution headers.
OPENROUTER_HEADERS = {
    "HTTP-Referer": "https://xera.local",
    "X-Title": "XeRa",
}


@dataclass(frozen=True)
class Lane:
    name: str
    base_url: str
    model: str
    api_key: str
    session_header: bool = False
    reasoning_effort: str = ""
    reasoning_disable: bool = False
    max_tokens: int = 256
    extra_headers: dict[str, str] = field(default_factory=dict)

    def build(self) -> OpenAICompatible:
        return OpenAICompatible(
            base_url=self.base_url,
            model=self.model,
            api_key=self.api_key,
            session_header=self.session_header,
            reasoning_effort=self.reasoning_effort,
            reasoning_disable=self.reasoning_disable,
            max_tokens=self.max_tokens,
            extra_headers=self.extra_headers,
        )


_CACHE: dict[str, OpenAICompatible] = {}


def configured(config: Settings | None = None) -> dict[str, Lane]:
    """The lane map. Keys are agent/lane names, matching ``config/agents.yaml``.

    Hera has two lanes: ``hera`` (voice, Infermatic) renders the reply you read
    and hear; ``hera-brain`` (OpenCode Go) reasons, decides and extracts memory.
    """
    config = config or settings
    openrouter_key = config.openrouter_api_key.get_secret_value()
    lens_key = (
        config.lens_api_key.get_secret_value() or openrouter_key
    )
    lens_base = config.lens_base_url or config.openrouter_base_url
    return {
        "hera": Lane(
            "hera-voice",
            config.nanogpt_base_url,
            config.voice_model,
            config.nanogpt_api_key.get_secret_value(),
            max_tokens=512,
        ),
        "hera-brain": Lane(
            "hera-brain",
            config.brain_base_url,
            config.llm_model,
            config.intelligence_key.get_secret_value(),
            session_header=config.llm_session_header,
            reasoning_effort=config.llm_reasoning_effort,
            max_tokens=config.llm_max_tokens,
        ),
        "xeno": Lane(
            "xeno",
            config.groq_base_url,
            config.xeno_model,
            config.groq_api_key.get_secret_value(),
        ),
        "forge": Lane(
            "forge",
            config.openrouter_base_url,
            config.forge_model,
            openrouter_key,
            extra_headers=OPENROUTER_HEADERS,
        ),
        "sage": Lane(
            "sage",
            config.openrouter_base_url,
            config.sage_model,
            openrouter_key,
            extra_headers=OPENROUTER_HEADERS,
            reasoning_disable=True,
        ),
        "lens": Lane(
            "lens",
            lens_base,
            config.lens_model,
            lens_key,
            extra_headers=OPENROUTER_HEADERS if lens_base == config.openrouter_base_url else {},
        ),
    }


def build(agent: str, config: Settings | None = None) -> OpenAICompatible:
    """Build the provider for one agent, or raise if it is not configured.

    With the default settings the provider is cached, so its HTTP client keeps
    the connection alive between turns instead of paying a TLS handshake each
    time. Tests that pass an explicit config always get a fresh client.
    """
    if config is None:
        cached = _CACHE.get(agent)
        if cached is not None:
            return cached

    lane = configured(config).get(agent)
    if lane is None:
        raise KeyError(f"unknown agent: {agent}")
    if not lane.base_url or not lane.model:
        raise RuntimeError(f"lane {agent} is not configured")

    provider = lane.build()
    if config is None:
        _CACHE[agent] = provider
    return provider
