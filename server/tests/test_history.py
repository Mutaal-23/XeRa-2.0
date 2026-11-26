"""Conversation history: listing past chats and replaying a transcript."""

from fastapi.testclient import TestClient

from hera.events import bus
from hera.main import app
from hera.memory import MemoryStore

client = TestClient(app)


def _memory(monkeypatch) -> MemoryStore:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.sessions.get_memory", lambda: memory)
    return memory


def test_history_returns_the_transcript_and_reopens(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    memory.message_add("ses_old", "user", "user", "hey, remember the alarm?")
    memory.message_add("ses_old", "hera", "assistant", "Seven, and you snoozed it.")

    bus.close_session("ses_old")
    assert bus.has_session("ses_old") is False

    body = client.get("/api/v1/sessions/ses_old/history").json()
    assert [row["role"] for row in body["messages"]] == ["user", "assistant"]
    assert body["messages"][1]["content"] == "Seven, and you snoozed it."

    # Replaying a chat makes it continuable again.
    assert bus.has_session("ses_old") is True


def test_history_for_a_new_chat_is_empty_not_an_error(monkeypatch) -> None:
    _memory(monkeypatch)
    response = client.get("/api/v1/sessions/ses_new/history")
    assert response.status_code == 200
    assert response.json()["messages"] == []


def test_session_list_is_ordered_and_titled(monkeypatch) -> None:
    memory = _memory(monkeypatch)
    memory.message_add("ses_a", "user", "user", "first conversation about tea")
    memory.message_add("ses_a", "hera", "assistant", "tea it is")
    memory.message_add("ses_b", "user", "user", "second conversation about work")

    sessions = client.get("/api/v1/sessions").json()["sessions"]
    assert [row["session_id"] for row in sessions] == ["ses_b", "ses_a"]
    assert sessions[1]["title"] == "first conversation about tea"
    assert sessions[1]["messages"] == 2


def test_session_list_skips_empty(monkeypatch) -> None:
    _memory(monkeypatch)
    assert client.get("/api/v1/sessions").json() == {"sessions": []}
