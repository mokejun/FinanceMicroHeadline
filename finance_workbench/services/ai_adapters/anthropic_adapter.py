"""Anthropic Messages API 协议适配器（兼容官方 API 与 Messages 协议网关）。"""

from __future__ import annotations

import anthropic

from finance_workbench.logging_utils import redact_secrets
from finance_workbench.services.ai_adapters.base import (
    RETRIABLE_STATUS_CODES,
    AdapterChatRequest,
    AdapterChatResponse,
    AdapterError,
    ProviderAdapter,
    TokenUsage,
    estimate_token_usage,
)


def normalize_anthropic_base_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if url.endswith("/v1/messages"):
        url = url[: -len("/v1/messages")]
    elif url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


class AnthropicAdapter(ProviderAdapter):
    protocol = "anthropic"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.base_url = normalize_anthropic_base_url(self.base_url)

    def _client(self, timeout: float | None = None, extra_headers: dict[str, str] | None = None) -> anthropic.Anthropic:
        merged_headers = dict(self.extra_headers)
        if extra_headers:
            merged_headers.update(extra_headers)
        kwargs: dict = {
            "base_url": self.base_url,
            "api_key": self.api_key,
            "timeout": timeout or self.timeout,
            "max_retries": 0,  # 由上层 AIProviderManager 统一控制重试与备用模型切换
        }
        if merged_headers:
            kwargs["default_headers"] = merged_headers
        return anthropic.Anthropic(**kwargs)

    def complete(self, request: AdapterChatRequest) -> AdapterChatResponse:
        sdk = self._client(timeout=request.timeout or self.timeout, extra_headers=request.extra_headers)
        call_kwargs: dict = {}
        if request.system:
            call_kwargs["system"] = request.system
        try:
            response = sdk.messages.create(
                model=request.model,
                max_tokens=int(request.max_tokens),
                messages=[{"role": "user", "content": request.prompt}],
                **call_kwargs,
            )
        except Exception as exc:  # noqa: BLE001
            status = getattr(exc, "status_code", None)
            detail = redact_secrets(str(getattr(exc, "message", "") or exc).strip().replace("\n", " "), [self.api_key])[:260]
            if isinstance(exc, anthropic.APITimeoutError) or isinstance(exc, TimeoutError):
                raise AdapterError("请求超时，请检查网络连接或服务商负载。", status_code=status, retriable=True) from exc
            if isinstance(exc, anthropic.APIConnectionError):
                raise AdapterError("无法连接 Anthropic 服务，请检查 Base URL 与网络。", status_code=status, retriable=True) from exc
            if isinstance(exc, anthropic.AuthenticationError) or status == 401:
                raise AdapterError("认证失败（401）：API Key 无效或无权限。", status_code=401, retriable=False) from exc
            if status == 403:
                raise AdapterError(f"无权限（403）：{detail}", status_code=403, retriable=False) from exc
            if status == 404:
                raise AdapterError(f"接口或模型不存在（404）：{detail}", status_code=404, retriable=False) from exc
            if status == 429:
                raise AdapterError(f"请求过于频繁或额度不足（429）：{detail}", status_code=429, retriable=True) from exc
            retriable = status in RETRIABLE_STATUS_CODES if status is not None else False
            prefix = f"请求失败（HTTP {status}）" if status else "连接失败"
            raise AdapterError(f"{prefix}：{detail}", status_code=status, retriable=retriable) from exc

        parts = [
            getattr(block, "text", "")
            for block in getattr(response, "content", [])
            if getattr(block, "type", None) == "text"
        ]
        text = "".join(parts).strip()

        usage_obj = getattr(response, "usage", None)
        in_tok = getattr(usage_obj, "input_tokens", None) if usage_obj is not None else None
        out_tok = getattr(usage_obj, "output_tokens", None) if usage_obj is not None else None
        if in_tok is not None or out_tok is not None:
            p_tok = int(in_tok or 0)
            c_tok = int(out_tok or 0)
            usage = TokenUsage(
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                total_tokens=p_tok + c_tok,
                is_estimated=False,
            )
        else:
            usage = estimate_token_usage(request.prompt, request.system, text)

        return AdapterChatResponse(
            text=text,
            model=str(getattr(response, "model", None) or request.model),
            usage=usage,
            raw_meta={"base_url": self.base_url},
        )

    def list_models(self) -> list[str]:
        try:
            response = self._client(timeout=min(20.0, self.timeout)).models.list()
            return [str(m.id) for m in getattr(response, "data", []) if getattr(m, "id", None)]
        except Exception as exc:  # noqa: BLE001
            detail = redact_secrets(str(exc), [self.api_key])[:240]
            raise AdapterError(f"获取 Anthropic 模型列表失败：{detail}") from exc
