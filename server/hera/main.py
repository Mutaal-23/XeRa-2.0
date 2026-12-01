"""Hera integration service.

A thin coordinator: sessions, the event timeline, permissions and Hera-owned
persistence. It is deliberately not an agent runtime.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from hera import __version__
from hera.api import (
    auth,
    avatar,
    behavior,
    documents,
    events,
    health,
    inspect,
    media,
    perception,
    reactions,
    reminders,
    sessions,
    skills,
    speech,
    tools,
    turns,
    workspaces,
)
from hera.auth import AuthMiddleware
from hera.scheduler import Scheduler
from hera.settings import settings
from hera.upstream import UpstreamProxy

log = logging.getLogger("hera.main")

_UI_DIR = Path(__file__).resolve().parents[2] / "app" / "dist"
_RESERVED = ("api/", "health", "ready", "docs", "openapi.json")


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # A delegation that was in flight when the process stopped cannot still be
    # running; say so instead of leaving it "running" forever.
    try:
        from hera.jobs import recover
        from hera.state import get_memory

        recover(get_memory())
    except Exception:
        log.debug("job recovery failed", exc_info=True)
    scheduler = Scheduler()
    task = asyncio.create_task(scheduler.loop())
    task_warm = asyncio.create_task(_warm_embeddings())
    task_asr = asyncio.create_task(_warm_asr())
    task_tts = asyncio.create_task(_warm_tts())
    try:
        yield
    finally:
        for pending in (task, task_warm, task_asr, task_tts):
            pending.cancel()
        for pending in (task, task_warm, task_asr, task_tts):
            try:
                await pending
            except asyncio.CancelledError:
                pass


async def _warm_tts() -> None:
    """Load Piper immediately in the background so the first reply can speak."""
    try:
        from hera.speech import warm

        await asyncio.to_thread(warm)
    except Exception:
        log.debug("background warmup failed", exc_info=True)


async def _warm_asr() -> None:
    """Load the speech recogniser after the server is already answering.

    The first load can download the model, so it must never delay boot. A
    failure is not fatal: the mic simply reports unavailable.
    """
    await asyncio.sleep(20)
    try:
        from hera import asr

        await asyncio.to_thread(asr.warm)
    except Exception:
        log.debug("background warmup failed", exc_info=True)


async def _warm_embeddings() -> None:
    """Load the local embedder after the server is already answering.

    Deferred so a cold model download can never delay the first page load or
    the first request.
    """
    await asyncio.sleep(8)
    try:
        from hera.embeddings import from_settings

        embedder = from_settings()
        if embedder is not None:
            await asyncio.to_thread(embedder.embed, ["warm"])
    except Exception:
        log.debug("background warmup failed", exc_info=True)


def create_app(*, upstream_transport=None) -> FastAPI:
    app = FastAPI(
        title="Hera",
        version=__version__,
        summary="Integration service for the Hera companion",
        lifespan=_lifespan,
    )

    # Shared VM proxy sits inside auth so the local gate still applies, and
    # before routing so upstream-only paths (memory, approvals, agents) work.
    app.add_middleware(UpstreamProxy, transport=upstream_transport)

    # Added before CORS so CORS stays outermost: preflights and auth failures
    # still get their CORS headers in dev.
    app.add_middleware(AuthMiddleware)

    if settings.is_dev:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(sessions.router)
    app.include_router(behavior.router)
    app.include_router(events.router)
    app.include_router(turns.router)
    app.include_router(documents.router)
    app.include_router(reminders.router)
    app.include_router(skills.router)
    app.include_router(perception.router)
    app.include_router(tools.router)
    app.include_router(speech.router)
    app.include_router(inspect.router)
    app.include_router(media.router)
    app.include_router(avatar.router)
    app.include_router(reactions.router)
    app.include_router(workspaces.router)
    _mount_ui(app)
    return app


def _mount_ui(app: FastAPI) -> None:
    """Serve the built SPA from this process, so one command runs everything.

    API and docs routes are registered before this, so they always win. An
    unknown /api path still returns JSON, not the index page.
    """
    index = _UI_DIR / "index.html"
    if not settings.serve_ui or not index.exists():
        return

    assets = _UI_DIR / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith(_RESERVED):
            return JSONResponse({"detail": "not found"}, status_code=404)
        candidate = _UI_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-store"})


app = create_app()
