"""可插拔 AI 服务商协议适配器基类与公共数据结构。"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    is_estimated: bool = False


def estimate_token_usage(prompt: str, system: str | None, completion: str) -> TokenUsage:
    """当上游接口未返回标准 usage 字段时，按中英文混合字符做保守估算并明确标记 is_estimated=True。"""
    in_text = f"{system or ''}\n{prompt or ''}"
    out_text = completion or ""
    p_tok = max(1, math.ceil(len(in_text) * 0.65)) if in_text else 0
    c_tok = max(1, math.ceil(len(out_text) * 0.65)) if out_text else 0
    return TokenUsage(
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
        total_tokens=p_tok + c_tok,
        is_estimated=True,
    )


@dataclass
class AdapterChatRequest:
    model: str
    prompt: str
    system: str | None = None
    max_tokens: int = 1024
    timeout: float = 60.0
    extra_headers: dict[str, str] = field(default_factory=dict)
    custom_config: dict = field(default_factory=dict)


@dataclass
class AdapterChatResponse:
    text: str
    model: str
    usage: TokenUsage
    raw_meta: dict = field(default_factory=dict)


class AdapterError(Exception):
    """统一的协议适配器调用异常（保证消息中不含敏感密钥）。"""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retriable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retriable = retriable


RETRIABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


class ProviderAdapter(ABC):
    """不同 AI 服务商 API 协议的可插拔适配器抽象接口。"""

    protocol: str = "base"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        extra_headers: dict[str, str] | None = None,
        custom_config: dict | None = None,
        timeout: float = 60.0,
    ) -> None:
        self.base_url = (base_url or "").strip().rstrip("/")
        self.api_key = (api_key or "").strip()
        self.extra_headers = dict(extra_headers or {})
        self.custom_config = dict(custom_config or {})
        self.timeout = float(timeout)

    @abstractmethod
    def complete(self, request: AdapterChatRequest) -> AdapterChatResponse:
        """发送一次对话生成请求并解析文本与 Token 用量。"""

    def list_models(self) -> list[str]:
        """拉取服务端公开支持的模型 ID 列表（不支持时抛出 AdapterError）。"""
        raise AdapterError(f"当前协议适配器（{self.protocol}）未提供模型列表自动拉取接口。")
