"""自定义 HTTP JSON API 服务适配器。

支持私有部署网关或非标协议，可通过 custom_config 指定：
- endpoint_path：附加到 base_url 后的路径（默认为空，即直接请求 base_url）
- auth_header：认证请求头名称（默认 Authorization）
- auth_prefix：认证前缀（默认 'Bearer '；若需裸传密钥可设为空字符串 ''）
- prompt_field / system_field / model_field / max_tokens_field：请求 JSON 字段映射
- response_text_path：点号分隔的响应文本提取路径（如 'data.reply' 或 'choices.0.message.content'）
"""

from __future__ import annotations

from typing import Any

import requests

from finance_workbench.logging_utils import redact_secrets
from finance_workbench.services.ai_adapters.base import (
    RETRIABLE_STATUS_CODES,
    AdapterChatRequest,
    AdapterChatResponse,
    AdapterError,
    ProviderAdapter,
    estimate_token_usage,
)


def _extract_by_path(data: Any, dot_path: str) -> Any:
    current = data
    for segment in [s for s in (dot_path or "").split(".") if s]:
        if isinstance(current, dict):
            current = current.get(segment)
        elif isinstance(current, list) and segment.isdigit():
            idx = int(segment)
            current = current[idx] if 0 <= idx < len(current) else None
        else:
            return None
    return current


def _auto_extract_text(data: Any) -> str:
    if isinstance(data, str):
        return data.strip()
    if not isinstance(data, dict):
        return ""
    for candidate_path in (
        "text",
        "content",
        "reply",
        "result",
        "output.text",
        "data.text",
        "data.reply",
        "data.content",
        "choices.0.message.content",
        "choices.0.text",
    ):
        val = _extract_by_path(data, candidate_path)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


class CustomHTTPAdapter(ProviderAdapter):
    protocol = "custom"

    def complete(self, request: AdapterChatRequest) -> AdapterChatResponse:
        cfg = {**self.custom_config, **(request.custom_config or {})}
        endpoint_path = str(cfg.get("endpoint_path") or "").strip()
        url = f"{self.base_url}/{endpoint_path.lstrip('/')}" if endpoint_path else self.base_url

        auth_header = str(cfg.get("auth_header") or "Authorization").strip()
        auth_prefix = str(cfg.get("auth_prefix")) if "auth_prefix" in cfg else "Bearer "

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key and auth_header:
            headers[auth_header] = f"{auth_prefix}{self.api_key}"
        headers.update(self.extra_headers)
        headers.update(request.extra_headers or {})

        model_field = str(cfg.get("model_field") or "model")
        prompt_field = str(cfg.get("prompt_field") or "prompt")
        system_field = str(cfg.get("system_field") or "system")
        max_tokens_field = str(cfg.get("max_tokens_field") or "max_tokens")

        payload: dict[str, Any] = {
            model_field: request.model,
            prompt_field: request.prompt,
            max_tokens_field: int(request.max_tokens),
        }
        if request.system:
            payload[system_field] = request.system

        # 若自定义服务使用 messages 数组模式也可通过 use_messages_array=True 开启
        if cfg.get("use_messages_array"):
            msgs = []
            if request.system:
                msgs.append({"role": "system", "content": request.system})
            msgs.append({"role": "user", "content": request.prompt})
            payload.pop(prompt_field, None)
            payload["messages"] = msgs

        try:
            resp = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=request.timeout or self.timeout,
            )
        except requests.Timeout as exc:
            raise AdapterError("自定义接口请求超时。", retriable=True) from exc
        except requests.RequestException as exc:
            raise AdapterError(
                f"无法连接自定义服务接口：{redact_secrets(str(exc), [self.api_key])[:200]}",
                retriable=True,
            ) from exc

        if resp.status_code >= 400:
            detail = redact_secrets((resp.text or "").strip().replace("\n", " ")[:240], [self.api_key])
            raise AdapterError(
                f"自定义接口请求失败（HTTP {resp.status_code}）：{detail}",
                status_code=resp.status_code,
                retriable=resp.status_code in RETRIABLE_STATUS_CODES,
            )

        try:
            data = resp.json()
        except ValueError:
            text = (resp.text or "").strip()
            if not text:
                raise AdapterError("自定义接口返回为空。")
            return AdapterChatResponse(
                text=text,
                model=request.model,
                usage=estimate_token_usage(request.prompt, request.system, text),
                raw_meta={"endpoint": url},
            )

        text_path = str(cfg.get("response_text_path") or "").strip()
        extracted = _extract_by_path(data, text_path) if text_path else None
        text = str(extracted).strip() if isinstance(extracted, str) else _auto_extract_text(data)
        if not text:
            raise AdapterError("无法从自定义接口响应中提取文本，请检查 response_text_path 配置。")

        usage = estimate_token_usage(request.prompt, request.system, text)
        return AdapterChatResponse(
            text=text,
            model=request.model,
            usage=usage,
            raw_meta={"endpoint": url},
        )
