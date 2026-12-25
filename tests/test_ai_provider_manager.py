"""测试 AI Provider Manager、五大协议适配器、连接测试准入、主备切换、Token/费用统计与密钥脱敏。"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest
import requests

from finance_workbench import config, db
from finance_workbench.logging_utils import redact_secrets, register_secret_for_redaction
from finance_workbench.models import ai_provider_repo
from finance_workbench.services import ai_json, ai_provider_manager, secret_store
from finance_workbench.services.ai_adapters import (
    AdapterChatRequest,
    AdapterError,
    CustomHTTPAdapter,
    GeminiAdapter,
    OpenAIAdapter,
    OpenAICompatibleAdapter,
    build_adapter,
)
from finance_workbench.services.ai_adapters.openai_adapter import build_openai_endpoints


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "fcp_ai.db")
    monkeypatch.setattr(config, "SECRETS_PATH", tmp_path / "secrets.json")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setenv("FMH_SECRET_BACKEND", "file")
    db.init_db()


def _mock_resp(status_code: int, payload: dict | str):
    class DummyResp:
        def __init__(self):
            self.status_code = status_code
            self.text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)

        def json(self):
            if isinstance(payload, str):
                return json.loads(payload)
            return payload

    return DummyResp()


def test_reserved_five_providers_seeded_without_plaintext_keys():
    providers = ai_provider_repo.list_providers()
    protocols = {p["protocol"] for p in providers}
    assert {"openai", "anthropic", "gemini", "openai_compatible", "custom"}.issubset(protocols)
    # 确认数据库表中没有任何 api_key 列或明文密钥
    with db.connect() as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(ai_providers)").fetchall()]
    assert "api_key" not in cols


def test_secret_store_masking_and_redaction(tmp_path):
    raw_secret = "sk-proj-SuperSecretKey9876543210abcdef"
    backend = secret_store.save_provider_secret("fcp_test_prov", raw_secret)
    assert "0600" in backend
    assert (os.stat(config.SECRETS_PATH).st_mode & 0o777) == 0o600

    status = secret_store.get_secret_status("fcp_test_prov")
    assert status.is_configured is True
    assert raw_secret not in status.masked_value
    assert status.masked_value.startswith("sk-p")
    assert status.masked_value.endswith("cdef")

    register_secret_for_redaction(raw_secret)
    dirty_log = f"Error calling endpoint with Authorization: Bearer {raw_secret} and raw={raw_secret}"
    clean_log = redact_secrets(dirty_log)
    assert raw_secret not in clean_log
    assert "****" in clean_log


def test_openai_and_compatible_endpoints_and_adapter(monkeypatch):
    assert build_openai_endpoints("https://api.openai.com") == (
        "https://api.openai.com/v1/chat/completions",
        "https://api.openai.com/v1/models",
    )
    assert build_openai_endpoints("https://dashscope.aliyuncs.com/compatible-mode/v1") == (
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        "https://dashscope.aliyuncs.com/compatible-mode/v1/models",
    )

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _mock_resp(
            200,
            {
                "model": "deepseek-chat",
                "choices": [{"message": {"content": "财经分析结果"}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200},
            },
        )

    monkeypatch.setattr(requests, "post", fake_post)
    adapter = OpenAICompatibleAdapter(base_url="https://api.deepseek.com/v1", api_key="sk-ds-testkey123456")
    resp = adapter.complete(AdapterChatRequest(model="deepseek-chat", prompt="分析半导体", system="你是分析师", max_tokens=256))
    assert resp.text == "财经分析结果"
    assert resp.usage.prompt_tokens == 120
    assert resp.usage.completion_tokens == 80
    assert resp.usage.is_estimated is False
    assert captured["headers"]["Authorization"] == "Bearer sk-ds-testkey123456"
    assert captured["json"]["messages"][0] == {"role": "system", "content": "你是分析师"}
    assert captured["json"]["thinking"] == {"type": "disabled"}


def test_deepseek_thinking_param_dropped_when_rejected_and_not_sent_to_other_hosts(monkeypatch):
    bodies = []

    def fake_post(url, headers=None, json=None, timeout=None):
        bodies.append(dict(json))
        if "api.deepseek.com" in url and len(bodies) == 1:
            return _mock_resp(400, {"error": {"message": "Unknown parameter: thinking"}})
        return _mock_resp(200, {"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(requests, "post", fake_post)
    ds = OpenAICompatibleAdapter(base_url="https://api.deepseek.com", api_key="sk-ds-testkey123456")
    assert ds.complete(AdapterChatRequest(model="deepseek-flash", prompt="x", max_tokens=16)).text == "OK"
    assert bodies[0]["thinking"] == {"type": "disabled"} and "thinking" not in bodies[1]

    bodies.clear()
    other = OpenAICompatibleAdapter(base_url="https://dashscope.aliyuncs.com/compatible-mode/v1", api_key="sk-qw-test123456")
    assert other.complete(AdapterChatRequest(model="qwen-plus", prompt="x", max_tokens=16)).text == "OK"
    assert len(bodies) == 1 and "thinking" not in bodies[0]


def test_gemini_adapter_uses_header_not_query_key(monkeypatch):
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _mock_resp(
            200,
            {
                "candidates": [{"content": {"parts": [{"text": "OK"}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 2, "totalTokenCount": 12},
            },
        )

    monkeypatch.setattr(requests, "post", fake_post)
    adapter = GeminiAdapter(base_url="https://generativelanguage.googleapis.com", api_key="AIzaSySecretGeminiKey123")
    resp = adapter.complete(AdapterChatRequest(model="models/gemini-2.5-flash", prompt="回复OK", system="简短", max_tokens=16))
    assert resp.text == "OK"
    assert "AIzaSySecretGeminiKey123" not in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "AIzaSySecretGeminiKey123"
    assert captured["url"].endswith("/v1beta/models/gemini-2.5-flash:generateContent")
    assert resp.usage.total_tokens == 12


@pytest.mark.parametrize(
    "message",
    ["Budget 0 is invalid. This model only works in thinking mode.", "Request contains an invalid argument."],
)
def test_gemini_adapter_disables_thinking_and_retries_without_it_when_rejected(monkeypatch, message):
    bodies = []

    def fake_post(url, headers=None, json=None, timeout=None):
        bodies.append(json["generationConfig"].get("thinkingConfig"))
        if len(bodies) == 1:
            return _mock_resp(400, {"error": {"message": message}})
        return _mock_resp(200, {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]})

    monkeypatch.setattr(requests, "post", fake_post)
    adapter = GeminiAdapter(base_url="https://generativelanguage.googleapis.com", api_key="AIzaSySecretGeminiKey123")
    resp = adapter.complete(AdapterChatRequest(model="gemini-3.5-pro", prompt="x", max_tokens=16))
    assert resp.text == "OK"
    assert bodies == [{"thinkingBudget": 0}, None]


def test_custom_http_adapter_extracts_dot_path(monkeypatch):
    def fake_post(url, headers=None, json=None, timeout=None):
        assert headers["X-Custom-Token"] == "Token my-secret-token-999"
        return _mock_resp(200, {"data": {"nested": {"answer": "自定义服务回复"}}})

    monkeypatch.setattr(requests, "post", fake_post)
    adapter = CustomHTTPAdapter(
        base_url="http://localhost:9000",
        api_key="my-secret-token-999",
        custom_config={
            "endpoint_path": "/v2/infer",
            "auth_header": "X-Custom-Token",
            "auth_prefix": "Token ",
            "response_text_path": "data.nested.answer",
        },
    )
    resp = adapter.complete(AdapterChatRequest(model="local-fin-7b", prompt="你好"))
    assert resp.text == "自定义服务回复"
    assert resp.usage.is_estimated is True


def test_only_verified_model_can_be_available_or_assigned(monkeypatch):
    prov_id = ai_provider_repo.create_provider(
        name="测试DeepSeek",
        protocol="openai_compatible",
        base_url="https://api.deepseek.com/v1",
        api_key="sk-test-deepseek-key-123456",
    )
    model_id = ai_provider_repo.create_model(
        provider_id=prov_id,
        model_name="deepseek-chat",
        input_price_per_1m=2.0,
        output_price_per_1m=8.0,
        currency="CNY",
    )

    # 未测试前：不可用，不能设为默认、备用或任务模型
    assert ai_provider_repo.list_models(available_only=True) == []
    with pytest.raises(ValueError, match="连接测试"):
        ai_provider_repo.set_default_model(model_id)
    with pytest.raises(ValueError, match="连接测试"):
        ai_provider_repo.set_task_route("hotspot_analysis", model_id)

    # 模拟真实连接测试成功
    monkeypatch.setattr(
        requests,
        "post",
        lambda *a, **kw: _mock_resp(
            200,
            {
                "model": "deepseek-chat",
                "choices": [{"message": {"content": "OK"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
            },
        ),
    )
    mgr = ai_provider_manager.AIProviderManager(sleep_fn=lambda _: None)
    test_res = mgr.test_model_connection(model_id)
    assert test_res.ok is True
    assert len(ai_provider_repo.list_models(available_only=True)) == 1
    # 首个通过验证的模型已自动成为默认模型
    assert ai_provider_repo.get_default_model()["id"] == model_id

    # 修改服务商 Base URL 后，模型必须自动失效需重新测试
    ai_provider_repo.update_provider(prov_id, base_url="https://new-endpoint.example.com/v1")
    assert ai_provider_repo.get_model(model_id)["is_verified"] == 0
    assert ai_provider_repo.list_models(available_only=True) == []


def test_retry_fallback_task_routing_and_cost_accounting(monkeypatch):
    # 主服务商（设 max_retries=1）
    p1 = ai_provider_repo.create_provider(
        name="主服务OpenAI",
        protocol="openai",
        base_url="https://api.openai.com/v1",
        api_key="sk-primary-secret-key-111111",
        max_retries=1,
    )
    m_primary = ai_provider_repo.create_model(
        provider_id=p1,
        model_name="gpt-4o",
        input_price_per_1m=2.5,
        output_price_per_1m=10.0,
        currency="USD",
    )
    # 备用服务商（无价格配置，验证费用为 None 不虚构）
    p2 = ai_provider_repo.create_provider(
        name="备用Gemini",
        protocol="gemini",
        base_url="https://generativelanguage.googleapis.com",
        api_key="AIzaFallbackSecretKey222222",
        max_retries=0,
    )
    m_fallback = ai_provider_repo.create_model(
        provider_id=p2,
        model_name="gemini-2.5-flash",
        input_price_per_1m=None,
        output_price_per_1m=None,
    )

    # 先让两个模型均通过连接测试
    monkeypatch.setattr(
        requests,
        "post",
        lambda url, **kw: _mock_resp(
            200,
            {"candidates": [{"content": {"parts": [{"text": "OK"}]}}], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2, "totalTokenCount": 7}}
            if "generativelanguage" in url
            else {"choices": [{"message": {"content": "OK"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}},
        ),
    )
    mgr = ai_provider_manager.AIProviderManager(sleep_fn=lambda _: None)
    assert mgr.test_model_connection(m_primary).ok
    assert mgr.test_model_connection(m_fallback).ok

    ai_provider_repo.set_default_model(m_primary)
    ai_provider_repo.set_fallback_model(m_fallback)
    ai_provider_repo.set_task_route("micro_headline_writing", m_primary)

    # 场景 1：主模型第 1 次 503，重试第 2 次成功，精确核算费用
    call_counter = {"openai": 0, "gemini": 0}

    def flaky_then_ok(url, **kw):
        if "openai" in url:
            call_counter["openai"] += 1
            if call_counter["openai"] == 1:
                return _mock_resp(503, {"error": {"message": "service overloaded"}})
            return _mock_resp(
                200,
                {
                    "choices": [{"message": {"content": '{"answer": "主模型重试成功"}'}}],
                    "usage": {"prompt_tokens": 100_000, "completion_tokens": 50_000, "total_tokens": 150_000},
                },
            )
        call_counter["gemini"] += 1
        return _mock_resp(200, {"candidates": [{"content": {"parts": [{"text": '{"answer": "备用成功"}'}]}}]})

    monkeypatch.setattr(requests, "post", flaky_then_ok)
    res1 = mgr.complete_with_meta("写一篇微头条", purpose="micro_headline_writing")
    assert res1.model_name == "gpt-4o"
    assert res1.retry_count == 1
    assert res1.is_fallback_used is False
    # 100k * $2.5/1M + 50k * $10/1M = 0.25 + 0.50 = 0.75 USD
    assert res1.estimated_cost == pytest.approx(0.75)

    # 场景 2：主模型持续 429 失败 -> 自动切换至备用 Gemini 模型成功，且无单价时费用为 None
    def primary_down_fallback_up(url, **kw):
        if "openai" in url:
            return _mock_resp(429, {"error": {"message": "quota exceeded sk-primary-secret-key-111111"}})
        return _mock_resp(
            200,
            {
                "candidates": [{"content": {"parts": [{"text": '{"status": "fallback_ok"}'}]}}],
                "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 20, "totalTokenCount": 60},
            },
        )

    monkeypatch.setattr(requests, "post", primary_down_fallback_up)
    parsed, raw, used_model = ai_json.call_json(
        purpose="micro_headline_writing",
        prompt_name="test_prompt",
        prompt="测试主备切换",
        expect=dict,
    )
    assert parsed == {"status": "fallback_ok"}
    assert used_model == "gemini-2.5-flash"

    logs = ai_provider_repo.list_usage_logs(limit=10)
    # 最新一条为备用成功记录，前一条为主模型失败记录，且日志中绝不包含明文密钥
    assert logs[0]["ok"] == 1
    assert logs[0]["is_fallback_used"] == 1
    assert logs[0]["estimated_cost"] is None
    assert logs[1]["ok"] == 0
    assert "sk-primary-secret-key-111111" not in json.dumps(logs, ensure_ascii=False)

    summary = ai_provider_repo.get_usage_summary()
    assert summary["fallback_calls"] >= 1
    assert summary["costs_by_currency"]["USD"] >= 0.75


def test_optimizer_purpose_routes_to_expression_optimization():
    from finance_workbench.models.ai_provider_repo import resolve_task_type

    assert resolve_task_type("expression_optimize") == "expression_optimization"
