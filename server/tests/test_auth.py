"""Optional application authentication: login, cookies, bearer and gating."""

from __future__ import annotations

import hashlib
import hmac
import time

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from hera import auth
from hera.auth import COOKIE_NAME, SESSION_MAX_AGE, build_session_value, verify_session_value
from hera.main import app
from hera.settings import settings

TOKEN = "correct-horse-battery-staple"
PROTECTED = "/api/v1/sessions"


def _signature(expires: str, key: str = TOKEN) -> str:
    message = f"hera-session:{expires}".encode()
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()


@pytest.fixture
def client() -> TestClient:
    auth.login_failures.reset()
    return TestClient(app)


@pytest.fixture
def secured(monkeypatch, client: TestClient) -> TestClient:
    monkeypatch.setattr(settings, "api_token", SecretStr(TOKEN))
    auth.login_failures.reset()
    yield client
    auth.login_failures.reset()


def _login(client: TestClient, token: str = TOKEN):
    return client.post("/api/v1/auth/login", json={"token": token})


def _set_cookie(client: TestClient, value: str) -> None:
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, value, domain="testserver", path="/")


# --- disabled auth ---------------------------------------------------------


def test_auth_is_disabled_by_default(client: TestClient) -> None:
    status = client.get("/api/v1/auth/status")
    assert status.status_code == 200
    assert status.json() == {"required": False, "authenticated": True}
    assert client.get(PROTECTED).status_code == 200


def test_login_is_a_noop_when_auth_is_disabled(client: TestClient) -> None:
    response = _login(client)
    assert response.status_code == 200
    assert response.json() == {"required": False, "authenticated": True}
    assert "set-cookie" not in response.headers
    assert client.cookies.get(COOKIE_NAME) is None


# --- status and login ------------------------------------------------------


def test_status_reports_required_and_unauthenticated(secured: TestClient) -> None:
    response = secured.get("/api/v1/auth/status")
    assert response.status_code == 200
    assert response.json() == {"required": True, "authenticated": False}


def test_status_is_public_but_reflects_bearer(secured: TestClient) -> None:
    response = secured.get("/api/v1/auth/status", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    assert response.json() == {"required": True, "authenticated": True}


def test_valid_login_sets_hardened_cookie(secured: TestClient) -> None:
    response = _login(secured)
    assert response.status_code == 200
    assert response.json() == {"required": True, "authenticated": True}

    header = response.headers["set-cookie"].lower()
    assert header.startswith(f"{COOKIE_NAME}=")
    assert "httponly" in header
    assert "samesite=strict" in header
    assert "path=/" in header
    assert f"max-age={SESSION_MAX_AGE}" in header
    # Plain HTTP in tests, so the Secure flag stays off.
    assert "secure" not in header

    assert secured.get(PROTECTED).status_code == 200
    assert secured.get("/api/v1/auth/status").json()["authenticated"] is True


def test_cookie_is_signed_expiry_not_the_token(secured: TestClient) -> None:
    value = _login(secured).cookies.get(COOKIE_NAME)
    assert value is not None
    assert value != TOKEN
    assert TOKEN not in value

    expires, separator, signature = value.partition(".")
    assert separator == "."
    assert expires.isdigit()
    assert signature == _signature(expires)
    assert int(expires) > time.time()


def test_secure_cookie_flag_on_https(monkeypatch) -> None:
    monkeypatch.setattr(settings, "api_token", SecretStr(TOKEN))
    auth.login_failures.reset()
    https = TestClient(app, base_url="https://testserver")
    try:
        response = _login(https)
        assert response.status_code == 200
        assert "secure" in response.headers["set-cookie"].lower()
    finally:
        auth.login_failures.reset()


def test_invalid_login_is_rejected_without_a_cookie(secured: TestClient, caplog) -> None:
    response = _login(secured, "wrong-token")
    assert response.status_code == 401
    assert response.json() == {"detail": "invalid token"}
    assert "set-cookie" not in response.headers
    assert secured.cookies.get(COOKIE_NAME) is None
    # The rejected value must not be echoed, logged or reflected.
    assert "wrong-token" not in response.text
    assert TOKEN not in response.text
    assert "wrong-token" not in caplog.text


def test_oversized_login_token_is_rejected_before_processing(secured: TestClient) -> None:
    response = _login(secured, "x" * 513)
    assert response.status_code == 422
    assert COOKIE_NAME not in response.cookies


def test_near_miss_tokens_are_rejected(secured: TestClient) -> None:
    for candidate in (TOKEN[:-1], TOKEN + "x", f" {TOKEN}", TOKEN.upper()):
        assert _login(secured, candidate).status_code == 401


# --- cookie verification ---------------------------------------------------


def test_verify_session_value_roundtrip_and_expiry() -> None:
    now = 1_000_000.0
    value = build_session_value(TOKEN, now=now)
    assert verify_session_value(value, TOKEN, now=now + 1)
    assert not verify_session_value(value, TOKEN, now=now + SESSION_MAX_AGE + 1)


@pytest.mark.parametrize(
    "value",
    ["", "no-separator", "1234.", ".abcdef", "not-a-number.abcdef", "1234.zzzz"],
)
def test_verify_session_value_rejects_malformed(value: str) -> None:
    assert not verify_session_value(value, TOKEN)


def test_session_cookie_is_bound_to_the_configured_token(secured: TestClient) -> None:
    _set_cookie(secured, build_session_value("other-token"))
    assert secured.get(PROTECTED).status_code == 401


def test_tampered_signature_is_rejected(secured: TestClient) -> None:
    value = _login(secured).cookies.get(COOKIE_NAME)
    expires, _, signature = value.partition(".")
    replacement = "0" if signature[-1] != "0" else "1"
    flipped = signature[:-1] + replacement
    assert flipped != signature
    _set_cookie(secured, f"{expires}.{flipped}")
    assert secured.get(PROTECTED).status_code == 401


def test_tampered_expiry_is_rejected(secured: TestClient) -> None:
    value = _login(secured).cookies.get(COOKIE_NAME)
    expires, _, signature = value.partition(".")
    _set_cookie(secured, f"{int(expires) + 3600}.{signature}")
    assert secured.get(PROTECTED).status_code == 401


def test_expired_cookie_is_rejected(secured: TestClient) -> None:
    stale = build_session_value(TOKEN, now=time.time() - SESSION_MAX_AGE - 60)
    _set_cookie(secured, stale)
    assert secured.get(PROTECTED).status_code == 401


# --- bearer access ---------------------------------------------------------


def test_bearer_token_grants_access(secured: TestClient) -> None:
    response = secured.get(PROTECTED, headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    assert secured.cookies.get(COOKIE_NAME) is None


def test_bearer_scheme_is_case_insensitive(secured: TestClient) -> None:
    response = secured.get(PROTECTED, headers={"Authorization": f"bearer {TOKEN}"})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "header",
    ["Bearer", "Bearer ", "Bearer wrong", f"Basic {TOKEN}", TOKEN],
)
def test_bad_authorization_header_is_rejected(secured: TestClient, header: str) -> None:
    assert secured.get(PROTECTED, headers={"Authorization": header}).status_code == 401


# --- logout ----------------------------------------------------------------


def test_logout_clears_the_cookie(secured: TestClient) -> None:
    _login(secured)
    assert secured.get(PROTECTED).status_code == 200

    response = secured.post("/api/v1/auth/logout")
    assert response.status_code == 200
    assert response.json() == {"required": True, "authenticated": False}
    header = response.headers["set-cookie"].lower()
    assert header.startswith(f"{COOKIE_NAME}=")
    assert "max-age=0" in header or "expires=thu, 01 jan 1970" in header

    assert secured.cookies.get(COOKIE_NAME) is None
    assert secured.get(PROTECTED).status_code == 401
    assert secured.get("/api/v1/auth/status").json()["authenticated"] is False


def test_logout_itself_is_protected(secured: TestClient) -> None:
    assert secured.post("/api/v1/auth/logout").status_code == 401


# --- throttling ------------------------------------------------------------


def test_repeated_failures_are_throttled(secured: TestClient) -> None:
    for _ in range(auth.LOGIN_FAILURE_LIMIT):
        assert _login(secured, "wrong").status_code == 401

    blocked = _login(secured, "wrong")
    assert blocked.status_code == 429
    assert "try again" in blocked.json()["detail"].lower()
    # A correct token is still refused while the window is closed.
    assert _login(secured).status_code == 429
    assert secured.cookies.get(COOKIE_NAME) is None

    auth.login_failures.reset()
    assert _login(secured).status_code == 200


def test_success_resets_the_failure_counter(secured: TestClient) -> None:
    for _ in range(auth.LOGIN_FAILURE_LIMIT - 1):
        assert _login(secured, "wrong").status_code == 401
    assert _login(secured).status_code == 200

    for _ in range(auth.LOGIN_FAILURE_LIMIT):
        assert _login(secured, "wrong").status_code == 401
    assert _login(secured, "wrong").status_code == 429


def test_throttling_is_per_client_ip(secured: TestClient) -> None:
    for _ in range(auth.LOGIN_FAILURE_LIMIT):
        assert _login(secured, "wrong").status_code == 401
    # A different key in the limiter is unaffected by this client's failures.
    assert not auth.login_failures.blocked("10.0.0.9", auth.LOGIN_FAILURE_LIMIT)


# --- protected routes and public surface -----------------------------------


def test_protected_api_route_requires_credentials(secured: TestClient) -> None:
    response = secured.get(PROTECTED)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert TOKEN not in response.text


@pytest.mark.parametrize("path", ["/health", "/ready", "/", "/icon.svg"])
def test_non_api_paths_stay_public(secured: TestClient, path: str) -> None:
    assert secured.get(path).status_code != 401


def test_public_auth_endpoints_are_not_gated(secured: TestClient) -> None:
    assert secured.get("/api/v1/auth/status").status_code == 200
    assert secured.post("/api/v1/auth/login", json={"token": TOKEN}).status_code == 200


def test_unknown_api_path_is_gated_not_404(secured: TestClient) -> None:
    # Unauthenticated probing must not reveal which API paths exist.
    assert secured.get("/api/v1/does-not-exist").status_code == 401


def test_preflight_is_answered_before_the_gate(secured: TestClient) -> None:
    response = secured.options(
        PROTECTED,
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
