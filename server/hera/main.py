"""Hera integration service.

A thin coordinator: sessions, the event timeline, permissions and Hera-owned
persistence. It is deliberately not an agent runtime.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from hera import __version__
from hera.api import events, health, inspect, perception, reminders, sessions, speech, tools, turns
from hera.scheduler import Scheduler
from hera.settings import settings


@asynccontextmanager
async def _lifespan(app: FastAPI):
    scheduler = Scheduler()
    task = asyncio.create_task(scheduler.loop())
    task_warm = asyncio.create_task(_warm_embeddings())
    try:
        yield
    finally:
        for pending in (task, task_warm):
            pending.cancel()
        for pending in (task, task_warm):
            try:
                await pending
            except asyncio.CancelledError:
                pass


async def _warm_embeddings() -> None:
    """Load the local embedder at boot so the first turn is not slower."""
    try:
        from hera.embeddings import from_settings

        embedder = from_settings()
        if embedder is not None:
            await asyncio.to_thread(embedder.embed, ["warm"])
    except Exception:  # noqa: BLE001 - warmup must never block startup
        pass


def create_app() -> FastAPI:
    app = FastAPI(
        title="Hera",
        version=__version__,
        summary="Integration service for the Hera companion",
        lifespan=_lifespan,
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
    app.include_router(perception.router)
    app.include_router(tools.router)
    app.include_router(speech.router)
    app.include_router(inspect.router)
    return app


app = create_app()
