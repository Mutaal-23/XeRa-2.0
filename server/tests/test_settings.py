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


def test_token_caps_match_the_documented_defaults(monkeypatch) -> None:
    for key in ("HERA_LLM_MAX_TOKENS", "HERA_VOICE_MAX_TOKENS", "HERA_BRIEF_MAX_TOKENS"):
        monkeypatch.delenv(key, raising=False)
    config = Settings(_env_file=None)
    # .env.example has always documented 1024 for the brain; the code default
    # used to be 256, which truncated work answers when no .env was present.
    assert config.llm_max_tokens == 1024
    assert config.voice_max_tokens == 420
    assert config.brief_max_tokens == 320
