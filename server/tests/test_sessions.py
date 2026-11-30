from fastapi.testclient import TestClient

from hera.events import bus
from hera.main import app

client = TestClient(app)


def test_create_and_close_session() -> None:
    created = client.post("/api/v1/sessions", json={"client": "pytest"})
    assert created.status_code == 201
    session_id = created.json()["session_id"]
    assert session_id.startswith("ses_")

    assert client.get(f"/api/v1/sessions/{session_id}/exists").json() == {"exists": True}

    closed = client.delete(f"/api/v1/sessions/{session_id}")
    assert closed.status_code == 204
    assert client.get(f"/api/v1/sessions/{session_id}/exists").json() == {"exists": False}


def test_close_unknown_session_is_404() -> None:
    assert client.delete("/api/v1/sessions/ses_missing").status_code == 404


def test_two_sessions_are_isolated() -> None:
    first = client.post("/api/v1/sessions", json={}).json()["session_id"]
    second = client.post("/api/v1/sessions", json={}).json()["session_id"]
    assert first != second
    assert bus.has_session(first) and bus.has_session(second)
    client.delete(f"/api/v1/sessions/{first}")
    client.delete(f"/api/v1/sessions/{second}")


def test_last_session_is_server_authoritative_per_client() -> None:
    first = client.post("/api/v1/sessions", json={"client": "persist"}).json()["session_id"]
    second = client.post("/api/v1/sessions", json={"client": "persist"}).json()["session_id"]
    assert client.get("/api/v1/sessions/last/persist").json()["session_id"] == second

    history = client.get(f"/api/v1/sessions/{first}/history?client=persist")
    assert history.status_code == 200
    assert client.get("/api/v1/sessions/last/persist").json()["session_id"] == first
    client.delete(f"/api/v1/sessions/{first}")
    client.delete(f"/api/v1/sessions/{second}")


def test_invalid_client_is_rejected_before_opening_session(monkeypatch) -> None:
    opened: list[tuple] = []
    monkeypatch.setattr(
        "hera.api.sessions.bus.open_session", lambda *args, **kwargs: opened.append(args)
    )
    response = client.post("/api/v1/sessions", json={"client": "Bad Client!"})
    assert response.status_code == 422
    assert opened == []


def test_history_rejects_invalid_client_before_opening(monkeypatch) -> None:
    opened: list[tuple] = []
    monkeypatch.setattr(
        "hera.api.sessions.bus.open_session", lambda *args, **kwargs: opened.append(args)
    )
    response = client.get("/api/v1/sessions/ses_any/history?client=Bad Client!")
    assert response.status_code == 422
    assert opened == []


def test_session_list_limit_is_bounded() -> None:
    assert client.get("/api/v1/sessions?limit=0").status_code == 422
    assert client.get("/api/v1/sessions?limit=9999").status_code == 422
    assert client.get("/api/v1/sessions?limit=5").status_code == 200


def test_session_history_limit_is_bounded() -> None:
    assert client.get("/api/v1/sessions/ses_any/history?limit=0").status_code == 422
    assert client.get("/api/v1/sessions/ses_any/history?limit=1001").status_code == 422
