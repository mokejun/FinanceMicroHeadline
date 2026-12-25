"""Google Gemini Generative Language REST API 协议适配器。

注意：API Key 通过 `x-goog-api-key` 请求头传递，绝不拼接到 URL Query 参数中，防止代理或访问日志泄露密钥。
"""

from __future__ import annotations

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


def _normalize_gemini_root(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    for suffix in ("/v1beta/models", "/v1beta", "/v1/models", "/v1"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)]
            break
    return clean


def _clean_gemini_model_id(model_name: str) -> str:
    cleaned = (model_name or "").strip()
    if cleaned.startswith("models/"):
        cleaned = cleaned[len("models/") :]
    return cleaned


class GeminiAdapter(ProviderAdapter):
    protocol = "gemini"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key:
            headers["x-goog-api-key"] = self.api_key
        headers.update(self.extra_headers)
        if extra:
            headers.update(extra)
        return headers

    def complete(self, request: AdapterChatRequest) -> AdapterChatResponse:
        root = _normalize_gemini_root(self.base_url)
        model_id = _clean_gemini_model_id(request.model)
        url = f"{root}/v1beta/models/{model_id}:generateContent"

        payload: dict = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": request.prompt}],
                }
            ],
            "generationConfig": {
                "maxOutputTokens": int(request.max_tokens),
            },
        }
        if request.system:
            payload["systemInstruction"] = {
                "parts": [{"text": request.system}],
            }

        def _post(body: dict):
            try:
                return requests.post(
                    url,
                    headers=self._headers(request.extra_headers),
                    json=body,
                    timeout=request.timeout or self.timeout,
                )
            except requests.Timeout as exc:
                raise AdapterError("Gemini 请求超时，请检查网络连接。", retriable=True) from exc
            except requests.RequestException as exc:
                raise AdapterError(
                    f"无法连接 Gemini 服务：{redact_secrets(str(exc), [self.api_key])[:200]}",
                    retriable=True,
                ) from exc

        # Gemini 3 系列默认开启"思考"，思考 token 会占用 maxOutputTokens，长 JSON 会被截断。
        # 本应用的任务都是按固定格式输出，默认关闭思考；个别模型不允许关闭时自动去掉该参数重试。
        # 有的模型（如 flash-lite）拒绝时只返回笼统的 "invalid argument"，所以任何 400 都去掉再试一次。
        payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
        resp = _post(payload)
        if resp.status_code == 400:
            payload["generationConfig"].pop("thinkingConfig", None)
            resp = _post(payload)

        if resp.status_code >= 400:
            detail = ""
            try:
                err_json = resp.json()
                if isinstance(err_json, dict) and isinstance(err_json.get("error"), dict):
                    detail = str(err_json["error"].get("message") or "")[:260]
            except ValueError:
                pass
            if not detail:
                detail = (resp.text or "").strip().replace("\n", " ")[:240]
            detail = redact_secrets(detail, [self.api_key])
            status = resp.status_code
            raise AdapterError(
                f"Gemini 请求失败（HTTP {status}）：{detail}",
                status_code=status,
                retriable=status in RETRIABLE_STATUS_CODES,
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise AdapterError("Gemini 返回了非 JSON 响应。", status_code=resp.status_code) from exc

        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not isinstance(candidates, list) or not candidates:
            raise AdapterError("Gemini 未返回候选内容（可能触发安全过滤或配额限制）。")

        content_obj = candidates[0].get("content") if isinstance(candidates[0], dict) else {}
        parts = content_obj.get("parts") if isinstance(content_obj, dict) else []
        text_parts = [str(p.get("text", "")) for p in (parts or []) if isinstance(p, dict)]
        text = "".join(text_parts).strip()

        meta = data.get("usageMetadata") if isinstance(data, dict) else None
        if isinstance(meta, dict) and meta.get("promptTokenCount") is not None:
            p_tok = int(meta.get("promptTokenCount") or 0)
            c_tok = int(meta.get("candidatesTokenCount") or 0)
            t_tok = int(meta.get("totalTokenCount") or (p_tok + c_tok))
            usage = TokenUsage(prompt_tokens=p_tok, completion_tokens=c_tok, total_tokens=t_tok, is_estimated=False)
        else:
            usage = estimate_token_usage(request.prompt, request.system, text)

        return AdapterChatResponse(
            text=text,
            model=model_id,
            usage=usage,
            raw_meta={"endpoint": url},
        )

    def list_models(self) -> list[str]:
        root = _normalize_gemini_root(self.base_url)
        url = f"{root}/v1beta/models"
        try:
            resp = requests.get(url, headers=self._headers(), timeout=min(20.0, self.timeout))
        except requests.RequestException as exc:
            raise AdapterError(f"获取 Gemini 模型列表失败：{redact_secrets(str(exc), [self.api_key])[:200]}") from exc
        if resp.status_code >= 400:
            raise AdapterError(f"获取 Gemini 模型列表失败（HTTP {resp.status_code}）", status_code=resp.status_code)
        try:
            data = resp.json()
        except ValueError as exc:
            raise AdapterError("Gemini 模型列表响应不是合法 JSON。") from exc
        models = data.get("models") if isinstance(data, dict) else []
        result: list[str] = []
        for item in models or []:
            if not isinstance(item, dict):
                continue
            methods = item.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            name = _clean_gemini_model_id(str(item.get("name") or ""))
            if name:
                result.append(name)
        return result
