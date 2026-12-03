"""Projects and tasks: the record that makes progress answers honest."""

from __future__ import annotations

from hera import tasks
from hera.classify import needs_progress_check
from hera.memory import MemoryStore


def _memory() -> MemoryStore:
    store = MemoryStore(":memory:")
    store.message_add("ses", "user", "user", "hi")
    return store


def test_a_task_records_goal_next_step_and_artifacts() -> None:
    memory = _memory()
    row = tasks.create(
        memory,
        title="TikTok clip",
        goal="one 30s vertical clip",
        next_step="generate 6 glitch stills",
        session_id="ses",
    )
    assert row["status"] == "active"
    assert row["id"] in tasks.render(row)
    assert "generate 6 glitch stills" in tasks.render(row)

    updated = tasks.update(
        memory, row["id"], next_step="assemble with ffmpeg", artifact="stills/01.png"
    )
    assert updated["next_step"] == "assemble with ffmpeg"
    assert updated["artifacts"] == ["stills/01.png"]

    again = tasks.get(memory, row["id"])
    assert again is not None and again["artifacts"] == ["stills/01.png"]


def test_only_active_tasks_are_open() -> None:
    memory = _memory()
    open_task = tasks.create(memory, title="open one")
    done_task = tasks.create(memory, title="finished one")
    tasks.update(memory, done_task["id"], status="done")
    assert [row["id"] for row in tasks.active(memory)] == [open_task["id"]]


def test_an_unknown_status_is_rejected() -> None:
    memory = _memory()
    row = tasks.create(memory, title="t")
    try:
        tasks.update(memory, row["id"], status="almost")
    except ValueError as exc:
        assert "status must be" in str(exc)
    else:  # pragma: no cover - the call must fail
        raise AssertionError("expected ValueError")


def test_progress_questions_are_detected() -> None:
    for text in (
        "whats the update sir",
        "what update on the tiktok project",
        "how far have u gone with the video",
        "any progress?",
        "good news?",
    ):
        assert needs_progress_check(text), text
    for text in ("hi", "open the browser", "what do you think of jazz"):
        assert not needs_progress_check(text), text


def test_a_job_completion_is_recorded_on_its_task(monkeypatch) -> None:
    import asyncio

    from hera import jobs

    memory = _memory()
    task = tasks.create(memory, title="clip", next_step="render")

    def fake_run(prompt, **kwargs):
        return {"text": "rendered 6 stills", "model": "fake/free", "duration_s": 3.0}

    async def fake_publish(*args, **kwargs):
        return None

    monkeypatch.setattr("hera.opencode.run", fake_run)
    monkeypatch.setattr("hera.events.bus.publish", fake_publish)

    async def scenario():
        row = jobs.start(
            memory,
            session_id="ses",
            agent="hera",
            prompt="render",
            task_id=task["id"],
        )
        await jobs._RUNNING[row["id"]]

    asyncio.run(scenario())
    saved = tasks.get(memory, task["id"])
    assert saved is not None
    assert saved["artifacts"]
    assert "rendered 6 stills" in saved["artifacts"][0]
