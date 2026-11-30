"""Optional application authentication.

The server is single-owner and usually bound to localhost. Setting
`HERA_API_TOKEN` turns on a deliberately small gate: a signed session cookie
or a `Bearer` token on `/api/**`. The cookie never carries the API token
itself; it carries an expiry plus an HMAC-SHA256 signature made with the token
as key. Standard library only, no new dependency.
"""

from __future__ import annotations

import hashlib
import hmac
import time

from starlette.requests import Request
from starlette.responses import JSONResponse

from hera.limits import FailureLimiter
from hera.settings import settings

COOKIE_NAME = "xera_session"
SESSION_MAX_AGE = 12 * 60 * 60  # 12 hours
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW = 60.0

# Public API paths that must stay reachable before a session exists.
PUBLIC_API_PATHS = frozenset({"/api/v1/auth/login", "/api/v1/auth/status"})

login_failures = FailureLimiter(window_seconds=LOGIN_FAILURE_WINDOW)
"""Failed logins per client IP; succeeds reset the counter for that IP."""


def api_token() -> str:
    """The configured token, or an empty string when auth is disabled.

    Shared VM mode authenticates at the upstream. A local token would gate the
    proxy twice and prevent the VM's login cookie from reaching it.
    """
    if settings.upstream_configured:
        return ""
    return settings.api_token.get_secret_value()


def auth_required() -> bool:
    return bool(api_token())


def _sign(expires_at: int, key: str) -> str:
    message = f"hera-session:{expires_at}".encode()
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def build_session_value(key: str, *, now: float | None = None) -> str:
    """Signed `<expiry>.<signature>` payload; never the token itself."""
    current = time.time() if now is None else now
    expires_at = int(current) + SESSION_MAX_AGE
    return f"{expires_at}.{_sign(expires_at, key)}"


def verify_session_value(value: str | None, key: str, *, now: float | None = None) -> bool:
    if not value or not key:
        return False
    expires_raw, separator, signature = value.partition(".")
    if not separator or not expires_raw.isdigit() or not signature:
        return False
    expires_at = int(expires_raw)
    current = time.time() if now is None else now
    if expires_at <= current:
        return False
    return hmac.compare_digest(signature, _sign(expires_at, key))


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    value = value.strip()
    return value or None


def token_matches(candidate: str | None) -> bool:
    """Constant-time comparison against the configured token."""
    if not candidate:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), api_token().encode("utf-8"))


def request_authenticated(request: Request) -> bool:
    """True when auth is disabled, or a valid cookie / bearer token is present."""
    key = api_token()
    if not key:
        return True
    if verify_session_value(request.cookies.get(COOKIE_NAME), key):
        return True
    return token_matches(bearer_token(request))


def client_ip(request: Request) -> str:
    client = request.client
    return client.host if client is not None else "unknown"


def request_is_secure(request: Request) -> bool:
    return request.url.scheme == "https"


def is_public_api_path(path: str) -> bool:
    return path.rstrip("/") in PUBLIC_API_PATHS


class AuthMiddleware:
    """Gate `/api/**` when a token is configured; everything else is untouched.

    Raw ASGI so streaming responses (events, speech) are never buffered. CORS
    must be added after this middleware so preflights are answered before the
    gate.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http" or not auth_required():
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if not path.startswith("/api/") or is_public_api_path(path):
            await self.app(scope, receive, send)
            return
        if request_authenticated(Request(scope)):
            await self.app(scope, receive, send)
            return
        response = JSONResponse(
            {"detail": "authentication required"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        await response(scope, receive, send)
