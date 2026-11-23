from fastapi.testclient import TestClient

from hera.llm import Completion
from hera.main import app
from hera.vision import describe_image

client = TestClient(app)


class FakeVision:
    model = "lens-model"

    def __init__(self, content: str = "a cat") -> None:
        self.content = content
        self.messages = None

    def complete(self, messages, *, reasoning_effort=None) -> Completion:
        self.messages = messages
        return Completion(model=self.model, content=self.content)


def test_describe_image_sends_image_part() -> None:
    provider = FakeVision()
    out = describe_image(b"\x89PNG", "what is this", provider)

    assert out == "a cat"
    assert provider.messages[0].role == "system"
    user = provider.messages[1]
    assert user.role == "user"
    assert isinstance(user.content, list)
    assert user.content[0] == {"type": "text", "text": "what is this"}
    assert user.content[1]["type"] == "image_url"


def test_describe_endpoint_uses_image_b64(monkeypatch) -> None:
    monkeypatch.setattr("hera.api.perception._lens", lambda: object())
    monkeypatch.setattr(
        "hera.api.perception.describe_image", lambda img, prompt, prov: "a diagram"
    )
    r = client.post(
        "/api/v1/perception/describe",
        json={"image_b64": "aGVsbG8=", "prompt": "what is this"},
    )
    assert r.status_code == 200
    assert r.json() == {"text": "a diagram"}


def test_describe_endpoint_requires_exactly_one_source() -> None:
    assert client.post("/api/v1/perception/describe", json={}).status_code == 422
    both = client.post(
        "/api/v1/perception/describe",
        json={"image_b64": "aGVsbG8=", "region": "0,0 1x1"},
    )
    assert both.status_code == 422


def test_describe_endpoint_rejects_bad_base64() -> None:
    r = client.post("/api/v1/perception/describe", json={"image_b64": "not b64!!!"})
    assert r.status_code == 422
