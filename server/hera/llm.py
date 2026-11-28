"""One OpenAI-compatible provider for every intelligence lane.

The runtime never imports a vendor SDK. Providers differ only by configuration:
base URL, model, key, and whether the host expects a session header.

OpenCode Go requires an ``x-opencode-session`` header to keep its prompt cache
warm; that is the ``session_header`` flag and nothing else.

The key is never logged and never placed in the request body.
"""

from __future__ import annotations

import asyncio
import base64
import json
import threading
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass

import httpx

from hera.settings import Settings, settings

__all__ = ["Message", "OpenAICompatible", "ProviderError", "image_content"]


class ProviderError(RuntimeError):
    """A provider call failed. The message never contains the key."""


@dataclass(frozen=True)
class Message:
    role: str
    content: str | list[dict]


@dataclass(frozen=True)
class Completion:
    model: str
    content: str


def image_content(
    text: str, image_bytes: bytes, mime_type: str = "image/png"
) -> list[dict]:
    """OpenAI-compatible multimodal content: text plus one base64 image.

    Returns the list form for ``Message.content``. Raw pixels leave the device
    only when a caller builds a vision request; this helper just shapes them.
    """
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
    ]


class OpenAICompatible:
    """Thin OpenAI-compatible chat client with streaming."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str,
        session_header: bool = False,
        timeout: float = 60.0,
        max_tokens: int = 256,
        reasoning_effort: str = "",
        extra_headers: dict[str, str] | None = None,
        reasoning_disable: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.session_header = session_header
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        self.extra_headers = dict(extra_headers or {})
        self.reasoning_disable = reasoning_disable
        self._session_id = f"hera-{uuid.uuid4().hex[:16]}"
        self._client = httpx.Client(timeout=timeout, transport=transport)

    @classmethod
    def from_settings(cls, config: Settings | None = None) -> OpenAICompatible:
        config = config or settings
        if not config.llm_configured:
            raise ProviderError("intelligence API is not configured")
        return cls(
            base_url=config.llm_base_url,
            model=config.llm_model,
            api_key=config.llm_api_key.get_secret_value(),
            session_header=config.llm_session_header,
            timeout=config.llm_timeout,
            max_tokens=config.llm_max_tokens,
            reasoning_effort=config.llm_reasoning_effort,
        )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.session_header:
            headers["x-opencode-session"] = self._session_id
        headers.update(self.extra_headers)
        return headers

    def _request(
        self,
        messages: list[Message],
        *,
        stream: bool,
        reasoning_effort: str | None = None,
        max_tokens: int | None = None,
    ) -> httpx.Request:
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens or self.max_tokens,
            "stream": stream,
        }
        if self.reasoning_disable:
            # OpenRouter reasoning models otherwise spend the whole token cap
            # thinking and return a truncated answer.
            payload["reasoning"] = {"enabled": False}
        effort = reasoning_effort if reasoning_effort is not None else self.reasoning_effort
        if effort:
            payload["reasoning_effort"] = effort
        return self._client.build_request(
            "POST",
            f"{self.base_url}/chat/completions",
            headers=self._headers(),
            json=payload,
        )

    def complete(
        self,
        messages: list[Message],
        *,
        reasoning_effort: str | None = None,
        max_tokens: int | None = None,
    ) -> Completion:
        response = self._client.send(
            self._request(
                messages,
                stream=False,
                reasoning_effort=reasoning_effort,
                max_tokens=max_tokens,
            )
        )
        if response.status_code != 200:
            raise ProviderError(
                f"intelligence API error {response.status_code}: "
                f"{response.text[:200]}"
            )
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        return Completion(model=data.get("model", self.model), content=content)

    def stream(
        self, messages: list[Message], *, reasoning_effort: str | None = None
    ) -> Iterator[str]:
        """Yield text deltas as they arrive over Server-Sent Events."""
        response = self._client.send(
            self._request(messages, stream=True, reasoning_effort=reasoning_effort),
            stream=True,
        )
        try:
            if response.status_code != 200:
                raise ProviderError(
                    f"intelligence API error {response.status_code}: "
                    f"{response.read().decode(errors='replace')[:200]}"
                )
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[len("data:") :].strip()
                if data == "[DONE]":
                    break
                try:
                    payload = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = payload.get("choices") or []
                if not choices:
                    # A final chunk can carry usage with an empty choices list.
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content")
                if content:
                    yield content
        finally:
            response.close()

    async def astream(
        self,
        messages: list[Message],
        *,
        reasoning_effort: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> AsyncIterator[str]:
        """Async view of ``stream`` with cooperative producer cancellation."""
        queue: asyncio.Queue[str | BaseException | None] = asyncio.Queue()

        loop = asyncio.get_running_loop()

        def produce() -> None:
            try:
                for delta in self.stream(messages, reasoning_effort=reasoning_effort):
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    loop.call_soon_threadsafe(queue.put_nowait, delta)
            except BaseException as exc:  # noqa: BLE001
                loop.call_soon_threadsafe(queue.put_nowait, exc)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        threading.Thread(target=produce, daemon=True).start()
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return
            try:
                item = await asyncio.wait_for(queue.get(), timeout=0.2)
            except TimeoutError:
                continue
            if item is None:
                return
            if isinstance(item, BaseException):
                raise item
            yield item
