from fastapi.testclient import TestClient

from hera.main import app

client = TestClient(app)


def test_health_reports_version_and_capabilities() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "hera-server"
    caps = body["capabilities"]
    assert caps["runtime_configured"] is False
    assert "llm_key_present" in caps
    assert "avatar" in caps


def test_ready_reports_unavailable_without_a_conversation_lane(monkeypatch) -> None:
    monkeypatch.setattr(
        "hera.api.health._capabilities",
        lambda: {"brain_ready": False, "voice": "not_configured"},
    )
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["ready"] is False


def test_ready_does_not_leak_secrets() -> None:
    response = client.get("/ready")
    assert response.status_code in (200, 503)
    text = response.text.lower()
    assert "api_key" not in text.replace("llm_key_present", "")
    assert "sk-" not in text


def test_ready_rejects_empty_credentials(monkeypatch) -> None:
    from hera.lanes import Lane

    empty = {
        "hera-brain": Lane("hera-brain", "", "", ""),
        "hera": Lane("hera", "", "", ""),
    }
    monkeypatch.setattr("hera.lanes.configured", lambda config=None: empty)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["ready"] is False
    assert response.json()["capabilities"]["brain_ready"] is False
    assert response.json()["capabilities"]["voice"] == "not_configured"


def test_ready_requires_database_access(monkeypatch) -> None:
    monkeypatch.setattr(
        "hera.api.health._capabilities",
        lambda: {"brain_ready": True, "voice": "configured"},
    )
    monkeypatch.setattr("hera.api.health._database_ok", lambda: False)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["ready"] is False
    assert response.json()["database"] == "unavailable"
