from datetime import datetime

from fastapi.testclient import TestClient

from hera import wardrobe
from hera.wardrobe import resolve, sync, url
from hera.main import app
from hera.memory import MemoryStore

client = TestClient(app)

NOON = datetime(2026, 11, 25, 12, 0)
NIGHT = datetime(2026, 11, 25, 23, 0)


def test_night_is_casual() -> None:
    memory = MemoryStore(":memory:")
    assert wardrobe.resolve(memory, NIGHT) == "casual"


def test_day_is_blue_or_a_special() -> None:
    memory = MemoryStore(":memory:")
    key = wardrobe.resolve(memory, NOON)
    assert key in wardrobe.OUTFITS
    assert key != "casual"
    assert wardrobe.label(key)


def test_choice_is_stable_within_a_day() -> None:
    memory = MemoryStore(":memory:")
    first = wardrobe.resolve(memory, datetime(2026, 11, 25, 8, 0))
    second = wardrobe.resolve(memory, datetime(2026, 11, 25, 19, 0))
    assert first == second


def test_explicit_request_overrides_for_the_day() -> None:
    memory = MemoryStore(":memory:")
    key, changed = wardrobe.sync(memory, NOON, "wear the red dress tonight")
    assert key == "red-dress"
    assert changed is True
    assert wardrobe.resolve(memory, datetime(2026, 11, 25, 20, 0)) == "red-dress"


def test_request_is_ignored_without_a_change_verb() -> None:
    assert wardrobe.detect_request("I bought a red dress yesterday") is None
    assert wardrobe.detect_request("what are you wearing?") is None
    assert wardrobe.detect_request("put on something casual") == "casual"


def test_sync_reports_change_once() -> None:
    memory = MemoryStore(":memory:")
    _, first = wardrobe.sync(memory, NOON, "change into the white shirt")
    _, second = wardrobe.sync(memory, NOON)
    assert first is True
    assert second is False


def test_avatar_endpoint_shape(monkeypatch) -> None:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.avatar.get_memory", lambda: memory)
    body = client.get("/api/v1/avatar").json()
    assert set(body) == {"agent", "outfit", "label", "url", "night"}
    assert body["agent"] == "hera"
    assert body["url"].startswith("/models/hera/")


def test_xeno_has_his_own_wardrobe(monkeypatch) -> None:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.avatar.get_memory", lambda: memory)
    day = datetime(2026, 5, 4, 12, 0)

    key, _ = sync(memory, now=day, agent="xeno")
    assert key == "suited"

    night = datetime(2026, 5, 4, 23, 0)
    key, _ = sync(memory, now=night, agent="xeno")
    assert key == "casual"
    assert url(key, "xeno") == "/models/xeno/black-hoodie.vrm"

    # His outfit never leaks into hers.
    assert resolve(memory, now=day, agent="hera") == "blue-dress"


def test_avatar_endpoint_serves_xeno(monkeypatch) -> None:
    memory = MemoryStore(":memory:")
    monkeypatch.setattr("hera.api.avatar.get_memory", lambda: memory)
    body = client.get("/api/v1/avatar?agent=xeno").json()
    assert body["agent"] == "xeno"
    assert body["url"].startswith("/models/xeno/")
    assert client.get("/api/v1/avatar?agent=nobody").status_code == 404
