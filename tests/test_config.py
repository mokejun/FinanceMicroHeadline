import os

from finance_workbench import config


def test_api_key_prefers_saved_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SECRETS_PATH", tmp_path / "secrets.json")
    monkeypatch.setenv(config.ENV_API_KEY, "env-key")
    monkeypatch.setenv(config.ENV_API_KEY_ALT, "env-alt-key")
    assert config.has_saved_secret(config.ENV_API_KEY) is False

    config.save_secret(config.ENV_API_KEY, "saved-key")
    assert os.stat(tmp_path / "secrets.json").st_mode & 0o777 == 0o600
    info = config.get_api_key()
    assert info.key == "saved-key" and info.is_configured
    assert info.source == "本地安全配置"


def test_api_key_falls_back_to_env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SECRETS_PATH", tmp_path / "secrets.json")
    monkeypatch.setenv(config.ENV_API_KEY, "env-key")
    info = config.get_api_key()
    assert info.key == "env-key"
    assert "环境变量" in info.source

    monkeypatch.delenv(config.ENV_API_KEY)
    monkeypatch.setenv(config.ENV_API_KEY_ALT, "alt-key")
    assert config.get_api_key().key == "alt-key"

    monkeypatch.delenv(config.ENV_API_KEY_ALT)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert config.get_api_key().is_configured is False


def test_clear_saved_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SECRETS_PATH", tmp_path / "secrets.json")
    config.save_secret(config.ENV_API_KEY, "k")
    config.save_secret(config.ENV_API_KEY, "")
    assert config.has_saved_secret(config.ENV_API_KEY) is False
