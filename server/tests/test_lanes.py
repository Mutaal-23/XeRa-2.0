from hera.lanes import OPENROUTER_HEADERS, build, configured
from hera.settings import Settings

CONFIG = Settings(
    _env_file=None,
    llm_base_url="https://opencode.ai/zen/go/v1",
    llm_model="deepseek-v4.1-flash",
    llm_api_key="hera_key",  # type: ignore[arg-type]
    llm_session_header=True,
    llm_reasoning_effort="low",
    openrouter_api_key="or_key",  # type: ignore[arg-type]
    forge_model="particle-ai/particle-1:free",
    sage_model="nvidia/nemotron-3-ultra-550b-a55b:free",
    lens_model="nvidia/nemotron-3.5-super-vl:free",
    groq_api_key="groq_key",  # type: ignore[arg-type]
    xeno_model="openai/gpt-oss-120b",
    infermatic_api_key="inf_key",  # type: ignore[arg-type]
    infermatic_base_url="https://api.infermatic.ai/v1",
    hera_voice_model="TheDrummer/Cydonia-24B-v4.3",
)


def test_six_lanes_are_configured() -> None:
    lanes = configured(CONFIG)
    assert set(lanes) == {"hera", "hera-brain", "xeno", "forge", "sage", "lens"}


def test_hera_voice_lane_uses_infermatic() -> None:
    lane = configured(CONFIG)["hera"]
    assert lane.model == "TheDrummer/Cydonia-24B-v4.3"
    assert lane.base_url == "https://api.infermatic.ai/v1"
    # The voice renders; it never carries reasoning flags.
    assert lane.reasoning_effort == ""
    assert lane.session_header is False


def test_hera_brain_lane_carries_session_and_reasoning() -> None:
    lane = configured(CONFIG)["hera-brain"]
    assert lane.model == "deepseek-v4.1-flash"
    assert lane.base_url == "https://opencode.ai/zen/go/v1"
    assert lane.session_header is True
    assert lane.reasoning_effort == "low"


def test_sage_disables_reasoning() -> None:
    lane = configured(CONFIG)["sage"]
    assert lane.reasoning_disable is True
    assert lane.model == "nvidia/nemotron-3-ultra-550b-a55b:free"


def test_openrouter_lanes_share_key_and_headers() -> None:
    lanes = configured(CONFIG)
    for name in ("forge", "sage", "lens"):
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
