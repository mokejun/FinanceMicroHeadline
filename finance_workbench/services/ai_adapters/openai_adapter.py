"""OpenAI 官方与 OpenAI 兼容协议（DeepSeek / 通义千问 / 硅基流动 / 智谱 / Ollama / vLLM 等）适配器。"""

from __future__ import annotations

from urllib.parse import urlparse

import requests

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


def build_openai_endpoints(base_url: str) -> tuple[str, str]:
    """智能构建 OpenAI 协议的 chat/completions 与 models 端点。

    支持：
    - https://api.openai.com -> /v1/chat/completions
    - https://api.openai.com/v1 -> /v1/chat/completions
    - https://dashscope.aliyuncs.com/compatible-mode/v1 -> /compatible-mode/v1/chat/completions
    - https://open.bigmodel.cn/api/paas/v4 -> /api/paas/v4/chat/completions
    - https://example.com/v1/chat/completions -> 原样保留
    """
    clean = (base_url or "").strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        root = clean[: -len("/chat/completions")]
        return clean, f"{root}/models"
    parsed = urlparse(clean)
    path = (parsed.path or "").rstrip("/")
    if not path:
        return f"{clean}/v1/chat/completions", f"{clean}/v1/models"
    return f"{clean}/chat/completions", f"{clean}/models"


def _is_deepseek(model: str, base_url: str) -> bool:
    return "deepseek" in (model or "").lower() or "deepseek.com" in (base_url or "").lower()


def _extract_error_detail(resp: requests.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])[:260]
            if isinstance(err, str):
                return err[:260]
            if data.get("message"):
                return str(data["message"])[:260]
    except ValueError:
        pass
    return (resp.text or "").strip().replace("\n", " ")[:240] or f"HTTP {resp.status_code}"


class OpenAIAdapter(ProviderAdapter):
    protocol = "openai"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.extra_headers)
        if extra:
            headers.update(extra)
        return headers

    def complete(self, request: AdapterChatRequest) -> AdapterChatResponse:
        chat_url, _ = build_openai_endpoints(self.base_url)
        messages: list[dict[str, str]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages.append({"role": "user", "content": request.prompt})

        payload: dict = {
            "model": request.model,
            "messages": messages,
            "max_tokens": int(request.max_tokens),
        }

        def _post(body: dict) -> requests.Response:
            try:
                return requests.post(
                    chat_url,
                    headers=self._headers(request.extra_headers),
                    json=body,
                    timeout=request.timeout or self.timeout,
                )
            except requests.Timeout as exc:
                raise AdapterError("请求超时，请检查网络连接或增大超时时间。", retriable=True) from exc
            except requests.RequestException as exc:
                raise AdapterError(
                    f"无法连接服务商接口：{redact_secrets(str(exc), [self.api_key])[:200]}",
                    retriable=True,
                ) from exc

        # DeepSeek 新模型默认开启思考，推理 token 计入 max_tokens，常把结构化 JSON 挤到截断甚至为空。
        # 与 Gemini 一致默认关闭；接口不认该参数时去掉重试。
        if _is_deepseek(request.model, self.base_url):
            payload["thinking"] = {"type": "disabled"}
        resp = _post(payload)
        if "thinking" in payload and resp.status_code == 400 and "thinking" in (resp.text or "").lower():
            payload.pop("thinking", None)
            resp = _post(payload)

        if resp.status_code >= 400:
            detail = redact_secrets(_extract_error_detail(resp), [self.api_key])
            status = resp.status_code
            if status == 401:
                msg = f"认证失败（401）：API Key 无效或已过期（{detail}）"
            elif status == 403:
                msg = f"无访问权限（403）：{detail}"
            elif status == 404:
                msg = f"端点或模型不存在（404）：{detail}"
            elif status == 429:
                msg = f"请求限流或余额不足（429）：{detail}"
            else:
                msg = f"请求失败（HTTP {status}）：{detail}"
            raise AdapterError(msg, status_code=status, retriable=status in RETRIABLE_STATUS_CODES)

        try:
            data = resp.json()
        except ValueError as exc:
            raise AdapterError("服务商返回了非 JSON 响应，请确认 Base URL 协议类型。", status_code=resp.status_code) from exc

        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise AdapterError("服务商响应中缺少 choices 内容字段。")

        msg_obj = choices[0].get("message") if isinstance(choices[0], dict) else {}
        content = msg_obj.get("content", "") if isinstance(msg_obj, dict) else ""
        if isinstance(content, list):
            parts = [str(part.get("text", "")) for part in content if isinstance(part, dict)]
            text = "".join(parts).strip()
        else:
            text = str(content or "").strip()

        usage_raw = data.get("usage") if isinstance(data, dict) else None
        if isinstance(usage_raw, dict) and (
            usage_raw.get("prompt_tokens") is not None or usage_raw.get("completion_tokens") is not None
        ):
            p_tok = int(usage_raw.get("prompt_tokens") or 0)
            c_tok = int(usage_raw.get("completion_tokens") or 0)
            t_tok = int(usage_raw.get("total_tokens") or (p_tok + c_tok))
            usage = TokenUsage(prompt_tokens=p_tok, completion_tokens=c_tok, total_tokens=t_tok, is_estimated=False)
        else:
            usage = estimate_token_usage(request.prompt, request.system, text)

        return AdapterChatResponse(
            text=text,
            model=str(data.get("model") or request.model),
            usage=usage,
            raw_meta={"endpoint": chat_url},
        )

    def list_models(self) -> list[str]:
        _, models_url = build_openai_endpoints(self.base_url)
        try:
            resp = requests.get(models_url, headers=self._headers(), timeout=min(20.0, self.timeout))
        except requests.RequestException as exc:
            raise AdapterError(f"获取模型列表失败：{redact_secrets(str(exc), [self.api_key])[:200]}") from exc
        if resp.status_code >= 400:
            raise AdapterError(
                f"获取模型列表失败（HTTP {resp.status_code}）：{redact_secrets(_extract_error_detail(resp), [self.api_key])}",
                status_code=resp.status_code,
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise AdapterError("模型列表响应不是合法 JSON。") from exc
        items = data.get("data") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return []
        return [str(item["id"]) for item in items if isinstance(item, dict) and item.get("id")]


class OpenAICompatibleAdapter(OpenAIAdapter):
    protocol = "openai_compatible"
