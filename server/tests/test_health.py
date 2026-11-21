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


def test_ready_does_not_leak_secrets() -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    text = response.text.lower()
    assert "api_key" not in text.replace("llm_key_present", "")
    assert "sk-" not in text
