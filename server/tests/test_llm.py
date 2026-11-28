import asyncio
import json
import threading

import httpx
import pytest

from hera.llm import Message, OpenAICompatible, ProviderError
from hera.settings import Settings


def provider(**overrides: object) -> OpenAICompatible:
    kwargs = {
        "base_url": "https://example.test/v1",
        "model": "glm-5.3-flash",
        "api_key": "oc_sk_test_key",
    }
    kwargs.update(overrides)
    return OpenAICompatible(**kwargs)


def test_astream_cooperative_cancellation() -> None:
    client = object.__new__(OpenAICompatible)
    cancel_event = threading.Event()

    def stream(messages, *, reasoning_effort=None):
        yield "first"
        cancel_event.wait(1)
        yield "late"

    client.stream = stream

    async def scenario():
        seen = []
        async for delta in client.astream([], cancel_event=cancel_event):
            seen.append(delta)
            cancel_event.set()
            break
        return seen

    assert asyncio.run(scenario()) == ["first"]


def _respond(status: int, body: bytes) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body, request=request)

    return httpx.MockTransport(handler)


def test_request_carries_bearer_key_and_model() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=b'{"choices":[{"message":{"content":""}}]}', request=request
        )

    client = provider(transport=httpx.MockTransport(handler))
    client._client.send(client._request([Message("user", "hi")], stream=False))

    assert seen["auth"] == "Bearer oc_sk_test_key"
    assert seen["body"]["model"] == "glm-5.3-flash"
    assert seen["body"]["stream"] is False


def test_session_header_only_when_enabled() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["session"] = request.headers.get("x-opencode-session", "")
        return httpx.Response(
            200, content=b'{"choices":[{"message":{"content":""}}]}', request=request
        )

    off = provider(transport=httpx.MockTransport(handler), session_header=False)
    off._client.send(off._request([Message("user", "hi")], stream=False))
    assert captured["session"] == ""

    on = provider(transport=httpx.MockTransport(handler), session_header=True)
    on._client.send(on._request([Message("user", "hi")], stream=False))
    assert captured["session"].startswith("hera-")


def test_complete_returns_content() -> None:
    body = json.dumps(
        {"model": "glm-5.3-flash", "choices": [{"message": {"content": "ok"}}]}
    ).encode()
    client = provider(transport=_respond(200, body))
    assert client.complete([Message("user", "hi")]).content == "ok"


def test_complete_error_does_not_leak_key() -> None:
    client = provider(transport=_respond(401, b"invalid key"))
    with pytest.raises(ProviderError) as exc:
        client.complete([Message("user", "hi")])
    assert "oc_sk_test_key" not in str(exc.value)


def test_stream_yields_deltas() -> None:
    sse = (
        b'data: {"choices":[{"delta":{"content":"Hel"}}]}\n\n'
        b'data: {"choices":[{"delta":{"content":"lo"}}]}\n\n'
        b"data: [DONE]\n\n"
    )
    client = provider(transport=_respond(200, sse))
    assert "".join(client.stream([Message("user", "hi")])) == "Hello"


def test_stream_ignores_empty_choices_usage_chunk() -> None:
    sse = (
        b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
        b'data: {"choices":[],"usage":{"completion_tokens":1}}\n\n'
        b"data: [DONE]\n\n"
    )
    client = provider(transport=_respond(200, sse))
    assert "".join(client.stream([Message("user", "hi")])) == "Hi"


def test_reasoning_effort_is_sent_only_when_set() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=b'{"choices":[{"message":{"content":""}}]}', request=request
        )

    no_effort = provider(transport=httpx.MockTransport(handler))
    no_effort._client.send(no_effort._request([Message("user", "hi")], stream=False))
    assert "reasoning_effort" not in captured["body"]

    low = provider(transport=httpx.MockTransport(handler), reasoning_effort="low")
    low._client.send(low._request([Message("user", "hi")], stream=False))
    assert captured["body"]["reasoning_effort"] == "low"

    # A per-turn override wins over the configured default.
    low._client.send(
        low._request([Message("user", "hi")], stream=False, reasoning_effort="high")
    )
    assert captured["body"]["reasoning_effort"] == "high"


def test_reasoning_disable_and_extra_headers_are_applied() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        captured["headers"] = dict(request.headers)
        return httpx.Response(
            200, content=b'{"choices":[{"message":{"content":""}}]}', request=request
        )

    client = provider(
        transport=httpx.MockTransport(handler),
        reasoning_disable=True,
        extra_headers={"X-Title": "XeRa"},
    )
    client._client.send(client._request([Message("user", "hi")], stream=False))
    assert captured["body"]["reasoning"] == {"enabled": False}
    assert captured["headers"].get("x-title") == "XeRa"


def test_from_settings_requires_configuration() -> None:
    empty = Settings(_env_file=None)
    with pytest.raises(ProviderError):
        OpenAICompatible.from_settings(empty)


def test_from_settings_reads_configured_values() -> None:
    config = Settings(
        _env_file=None,
        llm_base_url="https://example.test/v1",
        llm_model="glm-5.3-flash",
        llm_api_key="oc_sk_from_settings",  # type: ignore[arg-type]
        llm_session_header=True,
    )
    client = OpenAICompatible.from_settings(config)
    assert client.model == "glm-5.3-flash"
    assert client.session_header is True


def test_image_content_shapes_multimodal_parts() -> None:
    from hera.llm import image_content

    parts = image_content("describe this", b"\x89PNG")
    assert parts[0] == {"type": "text", "text": "describe this"}
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_multimodal_message_serializes_as_is() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=b'{"choices":[{"message":{"content":""}}]}', request=request
        )

    client = provider(transport=httpx.MockTransport(handler))
    parts = [
        {"type": "text", "text": "hi"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]
    client._client.send(client._request([Message("user", parts)], stream=False))
    assert captured["body"]["messages"][0]["content"] == parts


def test_complete_sends_max_tokens_override() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=b'{"choices":[{"message":{"content":"ok"}}]}', request=request
        )

    client = provider(transport=httpx.MockTransport(handler))
    client.complete([Message("user", "hi")], max_tokens=7)
    assert captured["body"]["max_tokens"] == 7
