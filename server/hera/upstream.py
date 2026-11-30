"""Optional Shared VM mode.

The desktop service can keep running locally for speech, perception and host
tools while the shared state (sessions, turns, memory, approvals, media...) is
served by a VM. Setting ``HERA_UPSTREAM_URL`` turns on a raw ASGI reverse proxy
for a fixed list of same-origin paths. An empty value leaves everything local.

The proxy is deliberately raw ASGI rather than a Starlette middleware with a
buffered response: request bodies and SSE replies are streamed chunk by chunk,
so a long-lived event stream is never held in memory.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Sequence
from urllib.parse import quote

import httpx
from starlette.responses import JSONResponse

from hera.settings import settings

log = logging.getLogger("hera.upstream")

# Same-origin paths served by the shared VM. Everything else (speech,
# perception, workspaces, tools, health, docs and the UI) stays local.
PROXIED_PREFIXES: tuple[str, ...] = (
    "/api/v1/auth",
    "/api/v1/sessions",
    "/api/v1/turns",
    "/api/v1/behavior",
    "/api/v1/documents",
    "/api/v1/reminders",
    "/api/v1/memory",
    "/api/v1/approvals",
    "/api/v1/media",
    "/api/v1/avatar",
    "/api/v1/reactions",
    "/api/v1/agents",
)

# Hop-by-hop headers, per RFC 7230. ``connection`` may name extra ones.
HOP_BY_HOP = frozenset(
    {
        b"connection",
        b"keep-alive",
        b"proxy-authenticate",
        b"proxy-authorization",
        b"te",
        b"trailer",
        b"transfer-encoding",
        b"upgrade",
    }
)

# Response headers a streaming proxy must not copy verbatim.
_RESPONSE_DROP = HOP_BY_HOP | {b"content-length"}


def should_proxy(path: str) -> bool:
    """True when ``path`` belongs to the shared VM surface."""
    for prefix in PROXIED_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def _connection_tokens(headers: Sequence[tuple[bytes, bytes]]) -> set[bytes]:
    tokens: set[bytes] = set()
    for name, value in headers:
        if name.lower() == b"connection":
            for raw in value.decode("latin-1").split(","):
                token = raw.strip().lower()
                if token:
                    tokens.add(token.encode("latin-1"))
    return tokens


def _forward_request_headers(
    headers: Sequence[tuple[bytes, bytes]],
) -> list[tuple[bytes, bytes]]:
    drop = HOP_BY_HOP | _connection_tokens(headers) | {b"host", b"content-length"}
    return [(name, value) for name, value in headers if name.lower() not in drop]


def _forward_response_headers(
    headers: Sequence[tuple[bytes, bytes]], *, secure_request: bool
) -> list[tuple[bytes, bytes]]:
    drop = _RESPONSE_DROP | _connection_tokens(headers)
    forwarded: list[tuple[bytes, bytes]] = []
    for name, value in headers:
        lowered = name.lower()
        if lowered in drop:
            continue
        if lowered == b"set-cookie" and not secure_request:
            value = _without_secure(value)
        forwarded.append((name, value))
    return forwarded


def _without_secure(value: bytes) -> bytes:
    """Drop the ``Secure`` attribute, keeping HttpOnly/SameSite/Path/Max-Age.

    The VM login cookie arrives through plain localhost HTTP; a Secure cookie
    would never be stored by the browser on that origin.
    """
    text = value.decode("latin-1")
    parts = text.split(";")
    kept = [part for part in parts if part.strip().lower() != "secure"]
    return ";".join(kept).encode("latin-1")


def _upstream_url(base_url: str, scope) -> str:
    raw_path = scope.get("raw_path")
    path = raw_path.decode("latin-1") if raw_path else quote(scope.get("path", "/"))
    query = scope.get("query_string", b"").decode("latin-1")
    url = base_url.rstrip("/") + path
    return f"{url}?{query}" if query else url


def _sanitized_detail(exc: Exception) -> tuple[int, str]:
    if isinstance(exc, httpx.TimeoutException):
        return 504, "upstream timeout"
    return 502, "upstream unavailable"


async def _send_error(scope, receive, send, status_code: int, detail: str) -> None:
    response = JSONResponse({"detail": detail}, status_code=status_code)
    await response(scope, receive, send)


async def _finish(send: Callable) -> None:
    """Close a partially streamed response; a dead client must not raise."""
    try:
        await send({"type": "http.response.body", "body": b"", "more_body": False})
    except Exception:  # noqa: BLE001 - the peer may already be gone
        log.debug("client disconnected while finishing an upstream response")


async def _request_body(receive: Callable, first: bytes, more: bool) -> AsyncIterator[bytes]:
    """Yield the request body as it arrives; never buffer the whole upload."""
    if first:
        yield first
    while more:
        message = await receive()
        if message.get("type") == "http.disconnect":
            return
        chunk = message.get("body", b"")
        if chunk:
            yield chunk
        more = bool(message.get("more_body", False))


class UpstreamProxy:
    """Raw ASGI reverse proxy for the shared-VM paths.

    Reads ``settings.upstream_url`` per request unless a ``base_url`` is given,
    so disabling the mode needs no restart during tests. ``transport`` exists
    for tests; production uses a real per-request ``httpx.AsyncClient``.
    """

    def __init__(
        self,
        app,
        *,
        base_url: str | Callable[[], str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.app = app
        self._base_url = base_url
        self.transport = transport

    def base_url(self) -> str:
        if callable(self._base_url):
            return self._base_url()
        if self._base_url is not None:
            return self._base_url
        return settings.upstream_url

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or not should_proxy(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        base_url = self.base_url()
        if not base_url:
            await self.app(scope, receive, send)
            return
        await self._proxy(scope, receive, send, base_url)

    async def _proxy(self, scope, receive, send, base_url: str) -> None:
        method = scope.get("method", "GET")
        url = _upstream_url(base_url, scope)
        timeout = settings.upstream_timeout
        headers = _forward_request_headers(scope.get("headers", []))

        # Peek one ASGI message: a fully-buffered body can keep an accurate
        # Content-Length, a streaming body must be chunked. Either way nothing
        # is buffered beyond the chunk already handed to us.
        message = await receive()
        body = message.get("body", b"")
        more = bool(message.get("more_body", False))

        if more:
            content: bytes | AsyncIterator[bytes] | None = _request_body(receive, body, more)
        else:
            content = body or None

        client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                connect=min(10.0, timeout),
                read=timeout,
                write=timeout,
                pool=min(10.0, timeout),
            ),
            follow_redirects=False,
            transport=self.transport,
        )
        secure_request = scope.get("scheme") == "https"
        started = False
        try:
            async with client:
                request = client.build_request(method, url, headers=headers, content=content)
                response = await client.send(request, stream=True)
                try:
                    await send(
                        {
                            "type": "http.response.start",
                            "status": response.status_code,
                            "headers": _forward_response_headers(
                                response.headers.raw, secure_request=secure_request
                            ),
                        }
                    )
                    started = True
                    async for chunk in response.aiter_raw():
                        if chunk:
                            await send(
                                {
                                    "type": "http.response.body",
                                    "body": chunk,
                                    "more_body": True,
                                }
                            )
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                    started = False
                finally:
                    await response.aclose()
        except (httpx.HTTPError, OSError) as exc:
            # Only the error class is logged: URLs may carry credentials and
            # headers always carry cookies or bearer tokens.
            log.warning(
                "upstream %s %s failed: %s",
                method,
                scope.get("path"),
                type(exc).__name__,
            )
            if started:
                await _finish(send)
            else:
                status_code, detail = _sanitized_detail(exc)
                await _send_error(scope, receive, send, status_code, detail)
