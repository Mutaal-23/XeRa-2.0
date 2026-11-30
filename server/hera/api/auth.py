"""Login, logout and status for optional application authentication."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, SecretStr

from hera.auth import (
    COOKIE_NAME,
    LOGIN_FAILURE_LIMIT,
    SESSION_MAX_AGE,
    api_token,
    auth_required,
    build_session_value,
    client_ip,
    login_failures,
    request_authenticated,
    request_is_secure,
    token_matches,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    # SecretStr keeps the value out of reprs, logs and validation errors.
    token: SecretStr = Field(min_length=1, max_length=512)


class AuthStatus(BaseModel):
    required: bool
    authenticated: bool


def _set_session_cookie(response: Response, key: str, secure: bool) -> None:
    response.set_cookie(
        COOKIE_NAME,
        build_session_value(key),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="strict",
        path="/",
        secure=secure,
    )


@router.post("/login", response_model=AuthStatus)
def login(body: LoginRequest, request: Request, response: Response) -> AuthStatus:
    key = api_token()
    if not key:
        # Usable without auth; no session needed and none is issued.
        return AuthStatus(required=False, authenticated=True)

    client = client_ip(request)
    if login_failures.blocked(client, LOGIN_FAILURE_LIMIT):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too many login attempts, try again shortly",
        )
    if not token_matches(body.token.get_secret_value()):
        login_failures.record(client)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    login_failures.reset(client)
    _set_session_cookie(response, key, request_is_secure(request))
    return AuthStatus(required=True, authenticated=True)


@router.post("/logout", response_model=AuthStatus)
def logout(request: Request, response: Response) -> AuthStatus:
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
        secure=request_is_secure(request),
    )
    return AuthStatus(required=auth_required(), authenticated=False)


@router.get("/status", response_model=AuthStatus)
def auth_status(request: Request) -> AuthStatus:
    """Public: reports whether auth is on and whether this caller has a session."""
    if not auth_required():
        return AuthStatus(required=False, authenticated=True)
    return AuthStatus(required=True, authenticated=request_authenticated(request))
