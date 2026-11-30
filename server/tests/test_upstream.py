"""Optional Shared VM mode: routing, streaming and cookie handling."""

from __future__ import annotations

import asyncio
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from hera import upstream
from hera.main import create_app
from hera.settings import Settings, settings

UPSTREAM = "http://vm.internal:8787"


class StreamingUpstream(httpx.AsyncBaseTransport):
    """Fake VM that records request chunks and returns a streaming response."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.request_chunks: list[list[bytes]] = []
        self.status_code = 200
        self.headers: list[tuple[bytes, bytes]] = [
            (b"content-type", b"application/json"),
        ]
        self.chunks: list[bytes] = [b'{"ok":true}']
        self.failure: Exception | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        chunks: list[bytes] = []
        async for chunk in request.stream:
            if chunk:
                chunks.append(chunk)
        self.request_chunks.append(chunks)
        self.requests.append(request)
        if self.failure is not None:
            raise self.failure

        async def body():
            for chunk in self.chunks:
                yield chunk

        return httpx.Response(self.status_code, headers=self.headers, content=body())


@pytest.fixture
def fake() -> StreamingUpstream:
    return StreamingUpstream()


@pytest.fixture
def shared(monkeypatch, fake: StreamingUpstream) -> TestClient:
    monkeypatch.setattr(settings, "upstream_url", UPSTREAM)
    return TestClient(create_app(upstream_transport=fake))


# --- path routing ----------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/login",
        "/api/v1/auth/status",
        "/api/v1/sessions",
        "/api/v1/sessions/s1/events",
        "/api/v1/turns",
        "/api/v1/behavior",
        "/api/v1/documents/d1",
        "/api/v1/reminders",
        "/api/v1/memory/recall",
        "/api/v1/approvals/a1",
        "/api/v1/media/file.png",
        "/api/v1/avatar/model.vrm",
        "/api/v1/reactions",
        "/api/v1/agents",
        "/api/v1/agents/alpha",
    ],
)
def test_shared_paths_are_proxied(path: str) -> None:
    assert upstream.should_proxy(path)


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/speech/tts",
        "/api/v1/perception/screen",
        "/api/v1/workspaces",
        "/api/v1/tools/camera",
        "/health",
        "/ready",
        "/api/v1/sessionsx",
        "/api/v1/agentsx",
    ],
)
def test_local_paths_are_not_proxied(path: str) -> None:
    assert not upstream.should_proxy(path)


def test_shared_mode_routes_proxied_paths(shared: TestClient, fake) -> None:
    response = shared.get("/api/v1/sessions")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert str(fake.requests[0].url) == f"{UPSTREAM}/api/v1/sessions"


def test_local_token_does_not_gate_the_upstream_proxy(monkeypatch, fake) -> None:
    monkeypatch.setattr(settings, "upstream_url", UPSTREAM)
    monkeypatch.setattr(settings, "api_token", SecretStr("local-only-token"))
    client = TestClient(create_app(upstream_transport=fake))
    assert client.get("/api/v1/sessions").status_code == 200
    assert len(fake.requests) == 1


def test_shared_mode_keeps_local_paths(shared: TestClient, fake) -> None:
    response = shared.get("/api/v1/workspaces")
    assert response.status_code == 200
    assert "workspaces" in response.json()
    assert fake.requests == []


def test_disabled_mode_keeps_everything_local(monkeypatch, fake) -> None:
    monkeypatch.setattr(settings, "upstream_url", "")
    client = TestClient(create_app(upstream_transport=fake))
    response = client.get("/api/v1/sessions")
    assert response.status_code == 200
    assert "sessions" in response.json()
    assert fake.requests == []


# --- request forwarding ----------------------------------------------------


def test_query_and_headers_are_forwarded(shared: TestClient, fake) -> None:
    response = shared.get(
        "/api/v1/sessions?limit=5&cursor=abc",
        headers={
            "Authorization": "Bearer vm-token",
            "Cookie": "xera_session=vm-cookie",
            "Last-Event-ID": "42",
        },
    )
    assert response.status_code == 200
    received = fake.requests[0]
    assert str(received.url) == f"{UPSTREAM}/api/v1/sessions?limit=5&cursor=abc"
    assert received.headers["authorization"] == "Bearer vm-token"
    assert received.headers["cookie"] == "xera_session=vm-cookie"
    assert received.headers["last-event-id"] == "42"
    assert received.headers["host"] == "vm.internal:8787"


def test_method_and_body_are_forwarded(shared: TestClient, fake) -> None:
    response = shared.post("/api/v1/turns", json={"text": "hello"})
    assert response.status_code == 200
    received = fake.requests[0]
    assert received.method == "POST"
    assert received.headers["content-type"] == "application/json"
    assert b"".join(fake.request_chunks[0]) == b'{"text":"hello"}'


def test_streaming_request_body_is_not_buffered(fake) -> None:
    sent = asyncio.run(
        _run_proxy(
            fake,
            method="POST",
            path="/api/v1/documents",
            body_messages=[b'{"part":', b'"one"}'],
        )
    )
    assert [chunk for chunk in fake.request_chunks[0] if chunk] == [b'{"part":', b'"one"}']
    assert sent[0]["status"] == 200


async def _run_proxy(
    transport: StreamingUpstream,
    *,
    method: str = "GET",
    path: str = "/api/v1/sessions",
    query: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
    body_messages: list[bytes] | None = None,
) -> list[dict]:
    sent: list[dict] = []
    messages = body_messages if body_messages is not None else [b""]
    pending = [
        {"type": "http.request", "body": chunk, "more_body": index < len(messages) - 1}
        for index, chunk in enumerate(messages)
    ]

    async def receive() -> dict:
        if pending:
            return pending.pop(0)
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        sent.append(message)

    async def local(scope, receive, send) -> None:  # pragma: no cover - never runs
        raise AssertionError("local app must not handle shared paths")

    proxy = upstream.UpstreamProxy(local, base_url=UPSTREAM, transport=transport)
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "headers": headers or [],
        "client": ("127.0.0.1", 1234),
        "server": ("127.0.0.1", 8787),
        "root_path": "",
    }
    await proxy(scope, receive, send)
    return sent


# --- response streaming ----------------------------------------------------


def test_sse_chunks_and_safe_headers_pass_through(fake) -> None:
    fake.status_code = 200
    fake.headers = [
        (b"content-type", b"text/event-stream"),
        (b"cache-control", b"no-cache"),
        (b"x-accel-buffering", b"no"),
        (b"content-length", b"999"),
        (b"transfer-encoding", b"chunked"),
        (b"connection", b"keep-alive"),
    ]
    fake.chunks = [b"data: one\n\n", b"data: two\n\n", b"data: [DONE]\n\n"]
    sent = asyncio.run(_run_proxy(fake, headers=[(b"last-event-id", b"7")]))

    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == 200
    forwarded = dict(sent[0]["headers"])
    assert forwarded[b"content-type"] == b"text/event-stream"
    assert forwarded[b"cache-control"] == b"no-cache"
    assert forwarded[b"x-accel-buffering"] == b"no"
    assert b"content-length" not in forwarded
    assert b"transfer-encoding" not in forwarded
    assert b"connection" not in forwarded

    bodies = [message for message in sent[1:]]
    assert [message["body"] for message in bodies[:-1]] == fake.chunks
    assert bodies[-1] == {"type": "http.response.body", "body": b"", "more_body": False}
    assert fake.requests[0].headers["last-event-id"] == "7"


def test_upstream_status_is_preserved(shared: TestClient, fake) -> None:
    fake.status_code = 401
    fake.headers = [(b"content-type", b"application/json")]
    fake.chunks = [b'{"detail":"authentication required"}']
    response = shared.get("/api/v1/memory/recall")
    assert response.status_code == 401
    assert response.json() == {"detail": "authentication required"}


def test_no_secure_cookie_on_plain_http(shared: TestClient, fake) -> None:
    fake.headers = [
        (b"content-type", b"application/json"),
        (
            b"set-cookie",
            b"xera_session=abc; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=60",
        ),
        (b"set-cookie", b"xera_vm=1; Path=/; Secure"),
    ]
    response = shared.post("/api/v1/auth/login", json={"token": "abc"})
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2
    assert all("Secure" not in cookie for cookie in cookies)
    assert "HttpOnly" in cookies[0]
    assert "SameSite=Lax" in cookies[0]
    assert "Max-Age=60" in cookies[0]


def test_secure_cookie_kept_on_https(monkeypatch, fake) -> None:
    monkeypatch.setattr(settings, "upstream_url", UPSTREAM)
    client = TestClient(create_app(upstream_transport=fake), base_url="https://testserver")
    fake.headers = [(b"set-cookie", b"xera_session=abc; Path=/; Secure; HttpOnly")]
    response = client.get("/api/v1/auth/status")
    assert "Secure" in response.headers.get_list("set-cookie")[0]


# --- failures --------------------------------------------------------------


def test_connect_failure_is_sanitized(shared: TestClient, fake, caplog) -> None:
    fake.failure = httpx.ConnectError("secret-token-abc at http://user:pw@vm")
    with caplog.at_level(logging.WARNING, logger="hera.upstream"):
        response = shared.get(
            "/api/v1/sessions?token=hidden",
            headers={"Cookie": "xera_session=private", "Authorization": "Bearer private"},
        )
    assert response.status_code == 502
    assert response.json() == {"detail": "upstream unavailable"}
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "secret-token-abc" not in logged
    assert "private" not in logged
    assert "user:pw" not in logged


def test_read_timeout_is_504(shared: TestClient, fake) -> None:
    fake.failure = httpx.ReadTimeout("slow upstream")
    response = shared.get("/api/v1/sessions")
    assert response.status_code == 504
    assert response.json() == {"detail": "upstream timeout"}


# --- settings and readiness ------------------------------------------------


def test_upstream_url_must_be_http_or_https() -> None:
    for value in ("ftp://vm", "vm.internal:8787", "http://", "://vm"):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, upstream_url=value)


def test_upstream_url_is_optional() -> None:
    config = Settings(_env_file=None, upstream_url="")
    assert config.upstream_configured is False
    assert config.safe_upstream_url == ""


def test_upstream_url_rejects_credentials_query_and_fragment() -> None:
    for value in (
        "http://user:pw@vm.internal:8787/",
        "http://vm.internal:8787/?token=secret",
        "http://vm.internal:8787/#fragment",
    ):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, upstream_url=value)


def test_upstream_timeout_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, upstream_timeout=0)


def test_health_reports_upstream_capability(monkeypatch, fake) -> None:
    monkeypatch.setattr(settings, "upstream_url", "http://user:pw@vm.internal:8787")
    client = TestClient(create_app(upstream_transport=fake))
    caps = client.get("/health").json()["capabilities"]
    assert caps["upstream_configured"] is True
    assert caps["upstream_url"] == "http://vm.internal:8787"
    assert "pw" not in caps["upstream_url"]


def test_health_reports_disabled_upstream() -> None:
    caps = TestClient(create_app()).get("/health").json()["capabilities"]
    assert caps["upstream_configured"] is False
    assert caps["upstream_url"] is None


def test_ready_in_upstream_mode_needs_only_local_database(monkeypatch, fake) -> None:
    from hera.lanes import Lane

    empty = {
        "hera-brain": Lane("hera-brain", "", "", ""),
        "hera": Lane("hera", "", "", ""),
    }
    monkeypatch.setattr("hera.lanes.configured", lambda config=None: empty)
    monkeypatch.setattr(settings, "upstream_url", UPSTREAM)
    monkeypatch.setattr("hera.api.health._upstream_ok", lambda: True)
    client = TestClient(create_app(upstream_transport=fake))
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True
    assert body["database"] == "ok"
    assert body["capabilities"]["upstream_configured"] is True


def test_ready_in_upstream_mode_still_needs_database(monkeypatch, fake) -> None:
    monkeypatch.setattr(settings, "upstream_url", UPSTREAM)
    monkeypatch.setattr("hera.api.health._upstream_ok", lambda: True)
    monkeypatch.setattr("hera.api.health._database_ok", lambda: False)
    client = TestClient(create_app(upstream_transport=fake))
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


def test_ready_in_upstream_mode_requires_reachable_vm(monkeypatch, fake) -> None:
    monkeypatch.setattr(settings, "upstream_url", UPSTREAM)
    monkeypatch.setattr("hera.api.health._upstream_ok", lambda: False)
    client = TestClient(create_app(upstream_transport=fake))
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["upstream"] == "unavailable"
