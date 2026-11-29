from hera import voices
from hera.settings import settings


def test_installed_package_resolves_voices_from_data_directory(monkeypatch, tmp_path) -> None:
    config = tmp_path / "config" / "voices.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(
        "voices:\n"
        "  - id: lessac\n"
        "    name: Lessac\n"
        "    agent: hera\n"
        "    path: server/data/voices/en_US-lessac-medium.onnx\n",
        encoding="utf-8",
    )
    model = tmp_path / "data" / "voices" / "en_US-lessac-medium.onnx"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    monkeypatch.setattr(voices, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(settings, "voices_config", "")

    rows = voices.voices()
    assert rows[0]["available"] is True
    assert rows[0]["path"] == str(model)
