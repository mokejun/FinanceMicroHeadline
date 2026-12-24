"""Claude API 客户端：支持自定义 Base URL、API Key 与模型名。

兼容性说明：中转服务不一定支持全部 Anthropic 参数，这里只使用最小稳妥参数集
（model / max_tokens / messages / system），连接测试只发一条极短消息。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import anthropic

from finance_workbench import config
from finance_workbench.models import settings as settings_repo


class ClaudeClientError(Exception):
    """面向用户展示的客户端错误。"""


@dataclass
class ConnectionTestResult:
    ok: bool
    message: str
    latency_ms: int
    model: str
    base_url: str
    sample: str = ""


def normalize_base_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    if url.endswith("/v1/messages"):
        url = url[: -len("/v1/messages")]
    return url


def _extract_detail(exc: Exception) -> str:
    detail = str(getattr(exc, "message", "") or exc).strip().replace("\n", " ")
    return detail[:300] or exc.__class__.__name__


def _describe_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if isinstance(exc, anthropic.APIConnectionError):
        return "无法连接 API 服务，请检查 Base URL 与网络连接。"
    if isinstance(exc, anthropic.AuthenticationError) or status == 401:
        return "认证失败（401）：API Key 无效或无权限。"
    if status == 403:
        return f"无权限（403）：{_extract_detail(exc)}"
    if status == 404:
        return f"接口或模型不存在（404）：{_extract_detail(exc)}"
    if status == 429:
        return f"请求过于频繁或额度不足（429）：{_extract_detail(exc)}"
    if status:
        return f"请求失败（HTTP {status}）：{_extract_detail(exc)}"
    return f"连接失败：{_extract_detail(exc)}"


def describe_error(exc: Exception) -> str:
    """对外暴露的中文错误说明，供上层服务与界面复用。"""
    return _describe_error(exc)


class ClaudeClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 60.0,
        max_retries: int = 1,
    ) -> None:
        self.base_url = normalize_base_url(base_url)
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        self.timeout = timeout
        self.max_retries = max_retries

    def _sdk(self) -> anthropic.Anthropic:
        return anthropic.Anthropic(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=self.timeout,
            max_retries=self.max_retries,
        )

    def complete(self, prompt: str, *, system: str | None = None, max_tokens: int = 1024) -> str:
        """最小参数集调用，供后续选题/研究/写作功能复用。"""
        kwargs: dict = {}
        if system:
            kwargs["system"] = system
        response = self._sdk().messages.create(
            model=self.model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
            **kwargs,
        )
        parts = [getattr(block, "text", "") for block in response.content if getattr(block, "type", None) == "text"]
        return "".join(parts).strip()

    def list_models(self) -> list[str]:
        response = self._sdk().models.list()
        return [model.id for model in response.data]

    def test_connection(self) -> ConnectionTestResult:
        if not self.api_key:
            return ConnectionTestResult(False, "尚未配置 API Key。", 0, self.model, self.base_url)
        if not self.base_url:
            return ConnectionTestResult(False, "尚未配置 API Base URL。", 0, self.model, self.base_url)
        if not self.model:
            return ConnectionTestResult(False, "尚未配置模型名称。", 0, self.model, self.base_url)

        started = time.perf_counter()
        try:
            sample = self.complete("请只回复两个字母：OK", max_tokens=16)
        except Exception as exc:  # noqa: BLE001 - 统一转换为中文错误说明
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ConnectionTestResult(False, _describe_error(exc), latency_ms, self.model, self.base_url)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return ConnectionTestResult(
            True,
            "连接成功，模型已正常返回内容。",
            latency_ms,
            self.model,
            self.base_url,
            sample=sample,
        )


def get_configured_client():
    """优先返回多模型 AI Provider Manager 已验证的默认客户端；若尚未启用新模型，平滑回退至原有配置。"""
    try:
        from finance_workbench.services.ai_provider_manager import AIProviderManager

        mgr = AIProviderManager()
        if mgr.has_active_model():
            return mgr.get_client()
    except Exception:  # noqa: BLE001
        pass

    eff = get_effective_config()
    if not eff.key_info.is_configured:
        raise ClaudeClientError("尚未配置 API Key，请到「AI 模型管理」或「系统设置」保存，或设置环境变量。")
    return ClaudeClient(base_url=eff.base_url, api_key=eff.key_info.key, model=eff.model)


@dataclass(frozen=True)
class EffectiveConfig:
    base_url: str
    model: str
    base_url_source: str
    model_source: str
    key_info: config.ApiKeyInfo


def get_effective_config() -> EffectiveConfig:
    stored_url = settings_repo.get_setting(settings_repo.KEY_API_BASE_URL).strip()
    stored_model = settings_repo.get_setting(settings_repo.KEY_API_MODEL).strip()
    base_url = normalize_base_url(stored_url) if stored_url else normalize_base_url(config.get_default_base_url())
    return EffectiveConfig(
        base_url=base_url,
        model=stored_model or config.get_default_model(),
        base_url_source="系统设置" if stored_url else "环境变量/默认值",
        model_source="系统设置" if stored_model else "默认值",
        key_info=config.get_api_key(),
    )
