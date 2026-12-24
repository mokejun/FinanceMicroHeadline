"""界面上展示某类 AI 任务将使用哪个模型（不发起网络请求、不显示密钥）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.services import ai_json, ai_provider_manager


def describe_task_model(purpose: str) -> tuple[bool, str]:
    try:
        primary, fallback, _ = ai_provider_manager.AIProviderManager().resolve_models_for_task(purpose)
    except Exception:  # noqa: BLE001
        primary, fallback = None, None
    if primary:
        text = f"将使用已验证模型：{primary.get('provider_name', '')} / {primary.get('model_name', '')}"
        if fallback:
            text += f"（备用：{fallback.get('model_name', '')}）"
        return True, text
    try:
        client = ai_json.resolve_client(purpose)
    except ai_json.AIServiceError as exc:
        return False, f"尚未配置可用的 AI 模型：{exc}。请到「AI 模型管理」配置并完成连接测试。"
    return True, f"将使用{ai_json.COMPAT_PROVIDER_LABEL}：{getattr(client, 'model', '')}"


def show_task_model(purpose: str) -> bool:
    ok, text = describe_task_model(purpose)
    if ok:
        st.caption(text)
    else:
        st.warning(text)
    return ok
