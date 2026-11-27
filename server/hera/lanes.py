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
    fallback: Lane | None = None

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
    """Lane map: NanoGPT voice, Gemini compute, Grok workers.

    Gemini is the brain whenever its key is available; NanoGPT DeepSeek is the
    same-day fallback after quota exhaustion. Workers use Grok when
    ``worker_model`` is set, with Gemini as their fallback. Explicit test
    configs without those keys keep the legacy lanes.
    """
    config = config or settings
    openrouter_key = config.openrouter_api_key.get_secret_value()
    nano_key = config.nanogpt_api_key.get_secret_value()
    gemini_key = config.gemini_key
    lens_key = config.lens_api_key.get_secret_value() or openrouter_key
    lens_base = config.lens_base_url or config.openrouter_base_url

    gemini = Lane(
        "gemini",
        config.gemini_base_url,
        config.gemini_model,
        gemini_key,
        reasoning_effort="low",
        max_tokens=config.llm_max_tokens,
    )

    if gemini_key:
        brain = Lane(
            "hera-brain",
            gemini.base_url,
            gemini.model,
            gemini.api_key,
            reasoning_effort="low",
            max_tokens=gemini.max_tokens,
            fallback=Lane(
                "hera-brain-fallback",
                config.nanogpt_base_url,
                config.brain_fallback_model,
                nano_key,
                max_tokens=config.llm_max_tokens,
            ),
        )
    else:
        brain = Lane(
            "hera-brain",
            config.brain_base_url,
            config.llm_model,
            config.intelligence_key.get_secret_value(),
            session_header=config.llm_session_header,
            reasoning_effort=config.llm_reasoning_effort,
            max_tokens=config.llm_max_tokens,
        )

    if config.worker_model:
        if config.xai_api_key.get_secret_value():
            worker = Lane(
                "grok",
                config.xai_base_url,
                config.xai_model or config.worker_model,
                config.xai_api_key.get_secret_value(),
                max_tokens=config.llm_max_tokens,
            )
        else:
            worker = Lane(
                "grok",
                config.nanogpt_base_url,
                config.worker_model,
                nano_key,
                max_tokens=config.llm_max_tokens,
            )
        worker_fallback = gemini if gemini_key else None
        workers = {
            name: Lane(
                name,
                worker.base_url,
                worker.model,
                worker.api_key,
                max_tokens=worker.max_tokens,
                fallback=worker_fallback,
            )
            for name in ("xeno", "forge", "sage", "lens")
        }
    else:
        workers = {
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

    return {
        "hera": Lane(
            "hera-voice",
            config.nanogpt_base_url,
            config.voice_model,
            nano_key,
            max_tokens=300,
        ),
        "hera-brain": brain,
        **workers,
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
    if lane.fallback is not None:
        from hera.fallback import DailyFallback, fallback_state_path

        provider = DailyFallback(  # type: ignore[assignment]
            provider,
            lane.fallback.build(),
            fallback_state_path(lane.name),
        )
    if config is None:
        _CACHE[agent] = provider
    return provider
