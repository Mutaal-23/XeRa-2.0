"""In-process scheduler.

Runs alongside the server: checks due reminders every interval and runs nightly
memory extraction once a day, after the configured hour. Data is maintained
here; delivery (nudge, notification, voice) is the frontend's job, so the
scheduler also broadcasts ``reminder.due`` and ``nightly.extracted`` events on
the shared timeline.

Standalone cron/timer equivalents live in ``scripts/`` for owners who prefer
OS-level scheduling.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime

from hera.clock import now as owner_now
from hera.events import EventType, bus
from hera.lanes import build
from hera.nightly import extract_facts
from hera.reminders import fire_due
from hera.settings import settings
from hera.state import get_memory

log = logging.getLogger("hera.scheduler")


class Scheduler:
    def __init__(self, *, interval: int | None = None, nightly_hour: int | None = None) -> None:
        self.interval = interval if interval is not None else settings.scheduler_interval
        self.nightly_hour = nightly_hour if nightly_hour is not None else settings.nightly_hour
        self._last_nightly_date: date | None = None

    def _should_run_nightly(self, now: datetime) -> bool:
        # Once a day, after the configured hour. If the server was off at that
        # hour, the first tick after startup catches up.
        return self._last_nightly_date != now.date() and now.hour >= self.nightly_hour

    async def check_reminders(self, memory=None, _bus=bus) -> int:
        memory = memory if memory is not None else get_memory()
        due = fire_due(memory)
        for row in due:
            await _bus.broadcast(
                EventType.REMINDER_DUE, {"id": row["id"], "text": row["text"]}
            )
        return len(due)

    async def run_nightly(self, memory=None, provider=None, _bus=bus) -> int:
        memory = memory if memory is not None else get_memory()
        provider = provider if provider is not None else build("hera-brain")
        result = await asyncio.to_thread(extract_facts, memory, provider)
        await _bus.broadcast(
            EventType.NIGHTLY_EXTRACTED,
            {"scanned": result.scanned, "written": result.written},
        )
        return result.written

    async def compact_journal(self, memory=None) -> dict:
        """Apply bounded journal retention after nightly extraction."""
        memory = memory if memory is not None else get_memory()
        return await asyncio.to_thread(
            memory.journal_compact,
            keep_days=settings.journal_compact_keep_days,
            dry_run=False,
        )

    async def index_embeddings(self, memory=None) -> int:
        """Embed new journal entries for semantic recall. No-op when disabled."""
        from hera.embeddings import from_settings
        from hera.semantic import index_pending

        embedder = from_settings()
        if embedder is None:
            return 0
        memory = memory if memory is not None else get_memory()
        return await asyncio.to_thread(index_pending, memory, embedder)

    async def index_documents(self, memory=None) -> int:
        """Backfill document chunk vectors. No-op when embeddings are disabled."""
        from hera.embeddings import from_settings
        from hera.semantic import backfill_document_embeddings

        embedder = from_settings()
        if embedder is None:
            return 0
        memory = memory if memory is not None else get_memory()
        return await asyncio.to_thread(backfill_document_embeddings, memory, embedder)

    async def _run_maintenance(self) -> None:
        """Nightly pipeline, run off the reminder loop so checks stay timely."""
        try:
            written = await self.run_nightly()
            log.info("nightly extraction wrote %s facts", written)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("nightly extraction failed; other scheduler tasks continue")
        try:
            compacted = await self.compact_journal()
            if compacted["deleted"]:
                log.info("compacted %s journal rows", compacted["deleted"])
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("journal compaction failed; other scheduler tasks continue")

    async def _index_task(self, state: dict[str, bool]) -> None:
        try:
            indexed = await self.index_embeddings()
            if indexed:
                log.info("embedded %s journal entries", indexed)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("journal embedding failed")
        try:
            chunks = await self.index_documents()
            if chunks:
                log.info("embedded %s document chunks", chunks)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("document embedding failed")
        finally:
            state["running"] = False

    async def loop(self) -> None:
        if self.interval <= 0:
            log.info("scheduler disabled (interval=%s)", self.interval)
            return
        tasks: set[asyncio.Task] = set()
        index_state = {"running": False}

        def spawn(coro) -> None:
            task = asyncio.create_task(coro)
            tasks.add(task)
            task.add_done_callback(tasks.discard)

        try:
            while True:
                now = owner_now()
                if self._should_run_nightly(now):
                    # Mark before starting so a slow run cannot spawn duplicates.
                    self._last_nightly_date = now.date()
                    spawn(self._run_maintenance())
                # Reminder checks stay on the fast path; slow work runs beside it.
                try:
                    await self.check_reminders()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("reminder check failed")
                if not index_state["running"]:
                    index_state["running"] = True
                    spawn(self._index_task(index_state))
                await asyncio.sleep(self.interval)
        finally:
            pending = list(tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
