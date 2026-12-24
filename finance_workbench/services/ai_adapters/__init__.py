"""可插拔 AI 服务商协议适配器注册表。"""

from __future__ import annotations

from finance_workbench.services.ai_adapters.anthropic_adapter import AnthropicAdapter
from finance_workbench.services.ai_adapters.base import (
    AdapterChatRequest,
    AdapterChatResponse,
    AdapterError,
    ProviderAdapter,
    TokenUsage,
)
from finance_workbench.services.ai_adapters.custom_adapter import CustomHTTPAdapter
from finance_workbench.services.ai_adapters.gemini_adapter import GeminiAdapter
from finance_workbench.services.ai_adapters.openai_adapter import OpenAIAdapter, OpenAICompatibleAdapter

ADAPTER_REGISTRY: dict[str, type[ProviderAdapter]] = {
    "openai": OpenAIAdapter,
    "anthropic": AnthropicAdapter,
    "gemini": GeminiAdapter,
    "openai_compatible": OpenAICompatibleAdapter,
    "custom": CustomHTTPAdapter,
}


def register_adapter(protocol: str, adapter_cls: type[ProviderAdapter]) -> None:
    ADAPTER_REGISTRY[protocol] = adapter_cls


def build_adapter(
    protocol: str,
    *,
    base_url: str,
    api_key: str,
    extra_headers: dict[str, str] | None = None,
    custom_config: dict | None = None,
    timeout: float = 60.0,
) -> ProviderAdapter:
    adapter_cls = ADAPTER_REGISTRY.get(protocol)
    if adapter_cls is None:
        raise AdapterError(f"未注册的 AI 协议适配器：{protocol}")
    return adapter_cls(
        base_url=base_url,
        api_key=api_key,
        extra_headers=extra_headers,
        custom_config=custom_config,
        timeout=timeout,
    )


__all__ = [
    "ADAPTER_REGISTRY",
    "AdapterChatRequest",
    "AdapterChatResponse",
    "AdapterError",
    "AnthropicAdapter",
    "CustomHTTPAdapter",
    "GeminiAdapter",
    "OpenAIAdapter",
    "OpenAICompatibleAdapter",
    "ProviderAdapter",
    "TokenUsage",
    "build_adapter",
    "register_adapter",
]
