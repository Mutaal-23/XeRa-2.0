from fastapi.testclient import TestClient

from hera.main import app
from hera.perception import CaptureError, capture_png, ocr_text, read_screen

client = TestClient(app)


def test_capture_png_passes_region() -> None:
    calls: list[str | None] = []

    def fake(region):
        calls.append(region)
        return b"\x89PNG"

    assert capture_png("0,0 800x600", runner=fake) == b"\x89PNG"
    assert calls == ["0,0 800x600"]


def test_capture_png_without_region() -> None:
    def fake(region):
        assert region is None
        return b"png"

    assert capture_png(runner=fake) == b"png"


def test_ocr_text_uses_lang() -> None:
    def fake(png, lang):
        assert png == b"\x89PNG"
        return f"lang={lang}"

    assert ocr_text(b"\x89PNG", lang="urd", runner=fake) == "lang=urd"


def test_ocr_text_defaults_to_settings_lang() -> None:
    def fake(png, lang):
        return lang

    assert ocr_text(b"x", runner=fake) == "eng"


def test_read_screen_composes() -> None:
    def cap(region):
        return b"frame"

    def ocr(png, lang):
        return f"text[{lang}]"

    assert read_screen(lang="eng", capture=cap, ocr=ocr) == "text[eng]"


def test_screen_endpoint_returns_text(monkeypatch) -> None:
    monkeypatch.setattr(
        "hera.api.perception.read_screen", lambda region=None: "hello screen"
    )
    r = client.post("/api/v1/perception/screen", json={})
    assert r.status_code == 200
    assert r.json() == {"text": "hello screen", "chars": 12}


def test_screen_endpoint_maps_capture_error_to_502(monkeypatch) -> None:
    def boom(region=None):
        raise CaptureError("no display")

    monkeypatch.setattr("hera.api.perception.read_screen", boom)
    r = client.post("/api/v1/perception/screen", json={})
    assert r.status_code == 502


def test_screen_endpoint_ignores_unknown_session(monkeypatch) -> None:
    monkeypatch.setattr("hera.api.perception.read_screen", lambda region=None: "ok")
    r = client.post("/api/v1/perception/screen", json={"session_id": "ses_nope"})
    assert r.status_code == 200
    assert r.json() == {"text": "ok", "chars": 2}
