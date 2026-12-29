from repopilot_shared import Settings


def test_default_settings() -> None:
    settings = Settings()
    assert settings.app_env == "local"
    assert settings.mongodb_db == "repopilot"
