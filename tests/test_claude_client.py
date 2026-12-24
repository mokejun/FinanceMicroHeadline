import os
from types import SimpleNamespace

import pytest

from finance_workbench import config, db
from finance_workbench.models import settings as settings_repo
from finance_workbench.services import claude_client
from finance_workbench.services.claude_client import (
    ClaudeClient,
    ConnectionTestResult,
    get_configured_client,
    normalize_base_url,
)


class FakeSDK:
    instances: list["FakeSDK"] = []
    response_text = "OK"
    error: Exception | None = None

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = []
        self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id="claude-sonnet-4-6")]))
        self.messages = SimpleNamespace(create=self._create)
        FakeSDK.instances.append(self)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if FakeSDK.error:
            raise FakeSDK.error
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=FakeSDK.response_text)])


@pytest.fixture
def fake_sdk(monkeypatch):
    FakeSDK.instances = []
    FakeSDK.response_text = "OK"
    FakeSDK.error = None
    monkeypatch.setattr(claude_client.anthropic, "Anthropic", FakeSDK)
    return FakeSDK


def test_normalize_base_url():
    assert normalize_base_url("https://x.com/") == "https://x.com"
    assert normalize_base_url("https://x.com/v1") == "https://x.com"
    assert normalize_base_url("https://x.com/v1/messages") == "https://x.com"
    assert normalize_base_url(" https://x.com ") == "https://x.com"


def test_complete_uses_minimal_params(fake_sdk):
    client = ClaudeClient("https://x.com/v1", "key-123", "claude-sonnet-4-6")
    assert client.complete("你好", system="你是助手", max_tokens=64) == "OK"
    sdk = fake_sdk.instances[-1]
    assert sdk.kwargs["base_url"] == "https://x.com"
    assert sdk.kwargs["api_key"] == "key-123"
    call = sdk.calls[0]
    assert call["model"] == "claude-sonnet-4-6"
    assert call["max_tokens"] == 64
    assert call["messages"] == [{"role": "user", "content": "你好"}]
    assert call["system"] == "你是助手"


def test_test_connection_ok(fake_sdk):
    result = ClaudeClient("https://x.com", "key", "claude-sonnet-4-6").test_connection()
    assert isinstance(result, ConnectionTestResult)
    assert result.ok is True
    assert result.sample == "OK"
    assert result.latency_ms >= 0
    # 连接测试使用极短输出，避免浪费额度
    assert fake_sdk.instances[-1].calls[0]["max_tokens"] == 16


def test_test_connection_missing_config(fake_sdk):
    assert not ClaudeClient("https://x.com", "", "m").test_connection().ok
    assert not ClaudeClient("", "key", "m").test_connection().ok
    assert not ClaudeClient("https://x.com", "key", "").test_connection().ok
    assert fake_sdk.instances == []


def test_test_connection_errors(fake_sdk):
    class StatusError(Exception):
        def __init__(self, status_code, message):
            super().__init__(message)
            self.status_code = status_code
            self.message = message

    fake_sdk.error = StatusError(401, "invalid key")
    r = ClaudeClient("https://x.com", "key", "m").test_connection()
    assert not r.ok and "401" in r.message

    fake_sdk.error = StatusError(404, 'Model "克劳德" is not supported')
    r = ClaudeClient("https://x.com", "key", "克劳德").test_connection()
    assert not r.ok and "404" in r.message and "克劳德" in r.message

    fake_sdk.error = TimeoutError("timed out")
    r = ClaudeClient("https://x.com", "key", "m").test_connection()
    assert not r.ok and "连接失败" in r.message


def test_get_configured_client_prefers_db_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    key = config.ApiKeyInfo(key="env-key", source="环境变量", is_configured=True)
    monkeypatch.setattr(config, "get_api_key", lambda: key)
    settings_repo.set_setting(settings_repo.KEY_API_BASE_URL, "https://custom.example/v1")
    settings_repo.set_setting(settings_repo.KEY_API_MODEL, "claude-opus-4-6")
    client = get_configured_client()
    assert client.base_url == "https://custom.example"
    assert client.model == "claude-opus-4-6"
    assert client.api_key == "env-key"


def test_get_configured_client_requires_key(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    monkeypatch.setattr(config, "get_api_key", lambda: config.ApiKeyInfo("", "未配置", False))
    with pytest.raises(claude_client.ClaudeClientError):
        get_configured_client()


@pytest.mark.skipif(
    os.environ.get("FMH_LIVE_TEST") != "1",
    reason="设置 FMH_LIVE_TEST=1 后运行真实 API 连接测试",
)
def test_live_connection(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "live.db")
    db.init_db()
    key_info = config.get_api_key()
    assert key_info.is_configured, "未找到 API Key"
    monkeypatch.setattr(config, "get_api_key", lambda: key_info)
    client = get_configured_client()
    result = client.test_connection()
    assert result.ok, result.message
    models = client.list_models()
    assert client.model in models or models  # 服务端提供模型列表
