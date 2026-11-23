"""Hera integration service.

A thin coordinator: sessions, the event timeline, permissions and Hera-owned
persistence. It is deliberately not an agent runtime.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from hera import __version__
from hera.api import events, health, reminders, sessions, turns
from hera.settings import settings


def create_app() -> FastAPI:
    app = FastAPI(
        title="Hera",
        version=__version__,
        summary="Integration service for the Hera companion",
    )

    if settings.is_dev:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(health.router)
    app.include_router(sessions.router)
    app.include_router(events.router)
    app.include_router(turns.router)
    app.include_router(reminders.router)
    return app


app = create_app()
