"""Reactions: a poke gets a short in-character line, never a turn."""

from dataclasses import dataclass

from fastapi.testclient import TestClient

from hera.main import app

client = TestClient(app)


@dataclass
class FakeCompletion:
    content: str


class FakeLane:
    model = "fake-voice"

    def __init__(self, text: str = "Hey — mind the hair.") -> None:
        self.text = text
        self.calls: list[dict] = []

    def complete(self, messages, max_tokens=None):
        self.calls.append({"messages": messages, "max_tokens": max_tokens})
        return FakeCompletion(self.text)


def test_poke_returns_a_line(monkeypatch) -> None:
    lane = FakeLane('"Hey — hands off the hair."')
    monkeypatch.setattr("hera.api.reactions.build", lambda agent: lane)

    body = client.post("/api/v1/reactions", json={"region": "head"}).json()
    # Quotes are stripped: the line is spoken, not quoted.
    assert body == {"text": "Hey — hands off the hair."}
    assert "poked you on the head" in lane.calls[0]["messages"][1]["content"]


def test_poke_maps_unknown_regions_to_body(monkeypatch) -> None:
    lane = FakeLane("Mm?")
    monkeypatch.setattr("hera.api.reactions.build", lambda agent: lane)
    client.post("/api/v1/reactions", json={"region": "elbow"})
    assert "poked you on the waist" in lane.calls[0]["messages"][1]["content"]


def test_poke_without_a_lane_is_503(monkeypatch) -> None:
    def boom(agent):
        raise RuntimeError("no key")

    monkeypatch.setattr("hera.api.reactions.build", boom)
    assert client.post("/api/v1/reactions", json={"region": "head"}).status_code == 503
