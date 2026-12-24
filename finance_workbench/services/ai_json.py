"""AI 调用封装：结构化 JSON 解析、日志记录、统一错误处理（绝不记录 API Key）。"""

from __future__ import annotations

import json
import re
import time

from finance_workbench.logging_utils import redact_secrets
from finance_workbench.models import ai_logs
from finance_workbench.services import ai_provider_manager, claude_client


class AIServiceError(Exception):
    """模型调用失败（网络/认证/额度等），消息为面向用户的中文说明。"""


class AIOutputError(Exception):
    """模型返回内容无法解析或不符合结构要求。"""

    def __init__(self, message: str, *, raw: str = "", model: str = ""):
        super().__init__(message)
        self.raw = raw
        self.model = model


COMPAT_PROVIDER_LABEL = "原有系统设置（兼容通道）"

_REPAIR_SUFFIX = (
    "\n\n【格式纠正】上一次输出无法解析为合法 JSON。请严格按上面的 JSON 结构重新输出，"
    "只输出一个 JSON 对象，不要输出 Markdown 代码块、解释或其他文字。"
)


def _iter_json_candidates(text: str):
    """按括号配对扫描文本中的 JSON 对象/数组片段。"""
    for start, ch in enumerate(text):
        if ch not in "[{":
            continue
        stack: list[str] = []
        in_str = False
        escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if in_str:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_str = False
                continue
            if char == '"':
                in_str = True
            elif char in "[{":
                stack.append(char)
            elif char in "]}":
                if not stack:
                    break
                opener = stack.pop()
                if (opener == "[" and char != "]") or (opener == "{" and char != "}"):
                    break
                if not stack:
                    yield text[start : index + 1]
                    break


def _try_loads(candidate: str):
    try:
        return json.loads(candidate)
    except ValueError:
        repaired = re.sub(r",\s*([}\]])", r"\1", candidate)
        try:
            return json.loads(repaired)
        except ValueError:
            return None


def extract_json(text: str):
    """从模型返回文本中提取合法 JSON 对象或数组；失败抛出 AIOutputError。

    同时存在多个片段时优先取最长的合法片段，避免被正文中的 [1] 等碎片干扰。
    """
    if not text or not text.strip():
        raise AIOutputError("模型返回为空")
    cleaned = text.strip()
    fenced = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    fenced = re.sub(r"\s*```$", "", fenced)
    best_parsed = None
    best_length = 0
    for source in (cleaned, fenced):
        for candidate in _iter_json_candidates(source):
            parsed = _try_loads(candidate)
            if parsed is not None and len(candidate) > best_length:
                best_parsed = parsed
                best_length = len(candidate)
    if best_parsed is not None:
        return best_parsed
    raise AIOutputError("模型返回内容无法解析为 JSON")


def call_json(
    *,
    purpose: str,
    prompt_name: str,
    prompt: str,
    system: str = "",
    max_tokens: int = 2048,
    expect: type | None = None,
    client=None,
):
    """调用模型并解析 JSON。返回 (parsed, raw_text, model_name)。

    失败时记录日志（不含密钥）并抛出 AIServiceError / AIOutputError。
    """
    started = time.perf_counter()
    model = ""
    base_url = ""
    active_client = client
    try:
        if active_client is None:
            mgr = ai_provider_manager.AIProviderManager()
            if mgr.has_active_model(purpose):
                active_client = mgr.get_client(purpose=purpose, prompt_name=prompt_name)
            else:
                active_client = claude_client.get_configured_client()
        model = getattr(active_client, "model", "") or ""
        base_url = getattr(active_client, "base_url", "") or ""
        raw = active_client.complete(prompt, system=system or None, max_tokens=max_tokens)
        # 若 ManagedAIClient 切换到了备用模型，更新实际生效的模型名
        model = getattr(active_client, "model", model) or model
        base_url = getattr(active_client, "base_url", base_url) or base_url
    except Exception as exc:  # noqa: BLE001 - 统一转换为中文提示并记录日志
        latency_ms = int((time.perf_counter() - started) * 1000)
        if isinstance(exc, ai_provider_manager.AIProviderManagerError):
            message = redact_secrets(str(exc))
        else:
            message = redact_secrets(claude_client.describe_error(exc))
        _safe_log(
            purpose=purpose,
            prompt_name=prompt_name,
            model=model,
            base_url=base_url,
            ok=False,
            latency_ms=latency_ms,
            prompt_chars=len(prompt),
            error=redact_secrets(f"{message} | {str(exc)[:300]}"),
        )
        raise AIServiceError(message) from exc

    latency_ms = int((time.perf_counter() - started) * 1000)
    if not getattr(active_client, "is_managed", False):
        _safe_log(
            purpose=purpose,
            prompt_name=prompt_name,
            model=model,
            base_url=base_url,
            ok=True,
            latency_ms=latency_ms,
            prompt_chars=len(prompt),
            response_chars=len(raw or ""),
            response_excerpt=redact_secrets((raw or "")[:1000]),
        )
    try:
        parsed = extract_json(raw)
    except AIOutputError as exc:
        raise AIOutputError(
            f"AI 返回内容不是合法 JSON（{prompt_name}），已记录调用日志，请重试或检查提示词。「{str(exc)}」",
            raw=raw or "",
            model=model,
        ) from exc
    if expect is not None and not isinstance(parsed, expect):
        raise AIOutputError(
            f"AI 返回结构不符合要求（{prompt_name}）：期望 {expect.__name__}", raw=raw or "", model=model
        )
    return parsed, raw, model


def resolve_client(purpose: str, prompt_name: str = ""):
    """按任务解析可用的 AI 客户端：优先已验证的托管模型，否则回退原有系统设置；均不可用时抛 AIServiceError。"""
    try:
        mgr = ai_provider_manager.AIProviderManager()
        if mgr.has_active_model(purpose):
            return mgr.get_client(purpose=purpose, prompt_name=prompt_name)
        return claude_client.get_configured_client()
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, ai_provider_manager.AIProviderManagerError):
            raise AIServiceError(redact_secrets(str(exc))) from exc
        raise AIServiceError(redact_secrets(claude_client.describe_error(exc))) from exc


def call_json_with_meta(
    *,
    purpose: str,
    prompt_name: str,
    prompt: str,
    system: str = "",
    max_tokens: int = 2048,
    expect: type | None = dict,
    client=None,
    repair_retry: bool = True,
) -> dict:
    """call_json 的增强版：返回 {parsed, raw, model, provider, attempts}；JSON 解析失败时自动纠正重试一次。"""
    active = client if client is not None else resolve_client(purpose, prompt_name)
    attempts = 1
    try:
        parsed, raw, model = call_json(
            purpose=purpose, prompt_name=prompt_name, prompt=prompt, system=system,
            max_tokens=max_tokens, expect=expect, client=active,
        )
    except AIOutputError:
        if not repair_retry:
            raise
        attempts = 2
        parsed, raw, model = call_json(
            purpose=purpose, prompt_name=prompt_name, prompt=prompt + _REPAIR_SUFFIX, system=system,
            max_tokens=max_tokens, expect=expect, client=active,
        )
    provider = getattr(active, "provider_name", "") or COMPAT_PROVIDER_LABEL
    return {"parsed": parsed, "raw": raw, "model": model, "provider": provider, "attempts": attempts}


def _safe_log(**kwargs) -> None:
    try:
        ai_logs.log_ai_call(**kwargs)
    except Exception:  # noqa: BLE001 - 日志失败不影响主流程
        pass
