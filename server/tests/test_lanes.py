from pydantic import SecretStr

from hera.lanes import OPENROUTER_HEADERS, build, configured
from hera.settings import Settings

CONFIG = Settings(
    _env_file=None,
    nanogpt_api_key="ng_key",  # type: ignore[arg-type]
    nanogpt_base_url="https://api.nano-gpt.com/api/v1",
    voice_model="Sao10K/Euryale-70B",
    llm_model="deepseek-v4.1-flash",
    llm_max_tokens=1024,
    openrouter_api_key="or_key",  # type: ignore[arg-type]
    forge_model="particle-ai/particle-1:free",
    sage_model="nvidia/nemotron-3-ultra-550b-a55b:free",
    lens_model="nvidia/nemotron-3.5-super-vl:free",
    groq_api_key="groq_key",  # type: ignore[arg-type]
    xeno_model="openai/gpt-oss-120b",
)


def test_six_lanes_are_configured() -> None:
    lanes = configured(CONFIG)
    assert set(lanes) == {"hera", "hera-brain", "xeno", "forge", "sage", "lens"}


def test_hera_voice_lane_uses_intelligence_key() -> None:
    lane = configured(CONFIG)["hera"]
    assert lane.model == "Sao10K/Euryale-70B"
    assert lane.base_url == "https://api.nano-gpt.com/api/v1"
    assert lane.api_key == "ng_key"
    # The voice renders; it never carries reasoning flags.
    assert lane.reasoning_effort == ""
    assert lane.session_header is False


def test_voice_cap_is_configurable() -> None:
    # The voice output cap was hard-coded at 300; it now follows settings.
    assert configured(CONFIG)["hera"].max_tokens == CONFIG.voice_max_tokens
    config = CONFIG.model_copy(update={"voice_max_tokens": 512})
    assert configured(config)["hera"].max_tokens == 512


def test_brain_falls_back_to_intelligence_provider() -> None:
    lane = configured(CONFIG)["hera-brain"]
    assert lane.model == "deepseek-v4.1-flash"
    assert lane.base_url == "https://api.nano-gpt.com/api/v1"
    assert lane.api_key == "ng_key"
    assert lane.session_header is False
    assert lane.max_tokens == 1024


def test_explicit_brain_override_wins() -> None:
    config = CONFIG.model_copy(
        update={
            "llm_base_url": "https://opencode.ai/zen/go/v1",
            "llm_api_key": SecretStr("oc_key"),
            "llm_session_header": True,
            "llm_reasoning_effort": "low",
        }
    )
    lane = configured(config)["hera-brain"]
    assert lane.base_url == "https://opencode.ai/zen/go/v1"
    assert lane.api_key == "oc_key"
    assert lane.session_header is True
    assert lane.reasoning_effort == "low"


def test_lens_can_share_the_intelligence_key() -> None:
    config = CONFIG.model_copy(
        update={"lens_base_url": "https://api.nano-gpt.com/api/v1", "lens_api_key": SecretStr("ng_key")}
    )
    lane = configured(config)["lens"]
    assert lane.base_url == "https://api.nano-gpt.com/api/v1"
    assert lane.api_key == "ng_key"
    assert lane.extra_headers == {}


def test_sage_disables_reasoning() -> None:
    lane = configured(CONFIG)["sage"]
    assert lane.reasoning_disable is True
    assert lane.model == "nvidia/nemotron-3-ultra-550b-a55b:free"


def test_openrouter_lanes_share_key_and_headers() -> None:
    lanes = configured(CONFIG)
    for name in ("forge", "sage"):
        assert lanes[name].extra_headers == OPENROUTER_HEADERS
        assert lanes[name].base_url == "https://openrouter.ai/api/v1"


def test_build_returns_provider_for_agent() -> None:
    provider = build("xeno", CONFIG)
    assert provider.model == "openai/gpt-oss-120b"
    assert provider.base_url == "https://api.groq.com/openai/v1"


def test_build_unknown_agent_raises() -> None:
    import pytest

    with pytest.raises(KeyError):
        build("nobody", CONFIG)


def test_default_build_is_cached(monkeypatch) -> None:
    from hera.lanes import _CACHE, Lane

    _CACHE.clear()
    lane = Lane("cached", "https://example.test/v1", "m", "k")
    monkeypatch.setattr("hera.lanes.configured", lambda config=None: {"cached": lane})
    try:
        first = build("cached")
        second = build("cached")
        assert first is second
    finally:
        _CACHE.clear()


def test_gemini_brain_has_nanogpt_fallback() -> None:
    config = CONFIG.model_copy(update={
        "gemini_api_key": SecretStr("gem_key"),
        "gemini_model": "gemini-test",
        "brain_fallback_model": "deepseek/test",
    })
    lane = configured(config)["hera-brain"]
    assert lane.model == "gemini-test"
    assert lane.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert lane.fallback is not None
    assert lane.fallback.model == "deepseek/test"


def test_workers_use_groq_with_gemini_fallback() -> None:
    config = CONFIG.model_copy(update={
        "gemini_api_key": SecretStr("gem_key"),
        "worker_model": "openai/gpt-oss-test",
    })
    lanes = configured(config)
    for name in ("xeno", "forge", "sage"):
        assert lanes[name].model == "openai/gpt-oss-test"
        assert lanes[name].fallback is not None
        assert lanes[name].fallback.model == "gemini-3.5-flash-lite"
    assert lanes["lens"].model == CONFIG.lens_model
    assert lanes["lens"].base_url == CONFIG.openrouter_base_url
    assert lanes["lens"].fallback is None
