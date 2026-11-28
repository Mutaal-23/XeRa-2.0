from hera.settings import Settings


def test_data_dir_controls_default_database_path(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HERA_DATA_DIR", str(tmp_path))
    config = Settings(_env_file=None)
    assert config.db_path == str(tmp_path / "hera.db")


def test_explicit_database_path_is_preserved(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HERA_DATA_DIR", str(tmp_path / "data"))
    explicit = tmp_path / "custom.db"
    config = Settings(_env_file=None, db_path=str(explicit))
    assert config.db_path == str(explicit)
