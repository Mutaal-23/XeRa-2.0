import base64

from fastapi.testclient import TestClient

from hera.main import app
from hera.media import detect_image, save_image
from hera.memory import MemoryStore
from hera.settings import settings

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z6p8AAAAASUVORK5CYII="
)


def test_detect_and_save_image(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    artifact = save_image(PNG)
    assert artifact["media_type"] == "image/png"
    assert artifact["bytes"] == len(PNG)
    assert artifact["url"] == f"/api/v1/media/{artifact['id']}"
    assert detect_image(b"\xff\xd8\xffrest") == ("jpg", "image/jpeg")


def test_media_endpoint_serves_only_recorded_images(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    memory = MemoryStore(tmp_path / "hera.db")
    artifact = save_image(PNG)
    memory.media_add(
        artifact["id"],
        agent="hera",
        prompt="portrait",
        alt="Hera",
        path=artifact["path"],
        mime_type=artifact["media_type"],
        bytes_count=artifact["bytes"],
    )
    monkeypatch.setattr("hera.api.media.get_memory", lambda: memory)
    client = TestClient(app)

    response = client.get(artifact["url"])
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == PNG
    listing = client.get("/api/v1/media").json()["media"]
    assert listing[0]["id"] == artifact["id"]
    assert "path" not in listing[0]
    memory.message_add("ses_media", "hera", "assistant", "Here you go.", media_id=artifact["id"])
    stored = memory.conversation("ses_media")[0]
    assert stored["media_id"] == artifact["id"]
    assert stored["media_alt"] == "Hera"
    assert client.get("/api/v1/media/not-an-id").status_code == 404
    assert client.get("/api/v1/media/" + "a" * 32).status_code == 404


def test_media_endpoint_rejects_paths_outside_image_directory(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    memory = MemoryStore(tmp_path / "hera.db")
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    memory.media_add(
        "a" * 32,
        agent="hera",
        prompt="bad",
        alt="bad",
        path=str(outside),
        mime_type="text/plain",
        bytes_count=6,
    )
    monkeypatch.setattr("hera.api.media.get_memory", lambda: memory)
    assert TestClient(app).get("/api/v1/media/" + "a" * 32).status_code == 404
