"""系统设置：Claude API 兼容配置、连接测试、数据库备份与恢复。"""

from __future__ import annotations

import streamlit as st

from finance_workbench import config
from finance_workbench.models import settings as settings_repo
from finance_workbench.services import backup_service, claude_client
from finance_workbench.services.claude_client import ClaudeClientError
from finance_workbench.ui.common import set_flash, show_flash


def _show_result(result: claude_client.ConnectionTestResult) -> None:
    if result.ok:
        st.success(f"{result.message}（耗时 {result.latency_ms} ms）")
        st.caption(f"模型：{result.model} · Base URL：{result.base_url} · 返回示例：{result.sample or '（空）'}")
    else:
        st.error(result.message)
        st.caption(f"模型：{result.model} · Base URL：{result.base_url} · 耗时 {result.latency_ms} ms")


def render() -> None:
    show_flash()
    st.title("系统设置")
    st.info(
        "提示：Finance Creator Pro 已上线独立的「AI 模型管理」中心（左侧导航栏），"
        "支持同时配置 OpenAI、Anthropic、Google Gemini、OpenAI 兼容接口与自定义服务商，并为不同创作任务分配专属模型。"
        "下方保留原有单接口兼容配置。"
    )
    st.caption(
        "API Key 优先从本地安全配置文件读取，其次从环境变量读取（ANTHROPIC_AUTH_TOKEN / ANTHROPIC_API_KEY），"
        "不会保存到数据库或代码中。"
    )

    eff = claude_client.get_effective_config()
    st.subheader("当前生效配置")
    key_text = f"已配置（来源：{eff.key_info.source}）" if eff.key_info.is_configured else "未配置"
    st.markdown(
        f"- API Base URL：`{eff.base_url}`（{eff.base_url_source}）\n"
        f"- 模型：`{eff.model}`（{eff.model_source}）\n"
        f"- API Key：{key_text}"
    )
    st.caption(f"本地安全配置文件：{config.SECRETS_PATH}")

    st.divider()
    st.subheader("更新 API 配置")
    with st.form("fmh_api_settings_form"):
        base_url = st.text_input(
            "API Base URL",
            value=eff.base_url,
            placeholder="https://api.anthropic.com",
            help="支持任何兼容 Anthropic Messages API 的服务地址，末尾带 /v1 会自动规范化。",
            key="fmh_set_base_url",
        )
        model = st.text_input(
            "模型名称",
            value=eff.model,
            placeholder="claude-sonnet-4-6",
            help="请填写服务端实际支持的模型 ID，可从下方「拉取服务端模型列表」中选择。",
            key="fmh_set_model",
        )
        new_key = st.text_input(
            "API Key（留空表示保持现有密钥不变）",
            type="password",
            placeholder="输入新的 API Key",
            help="保存后写入本地安全配置文件（权限 600），不写入数据库。",
            key="fmh_set_key",
        )
        col1, col2 = st.columns(2)
        save_clicked = col1.form_submit_button("保存配置", type="primary", use_container_width=True, key="fmh_set_save")
        save_test_clicked = col2.form_submit_button("保存并测试连接", use_container_width=True, key="fmh_set_save_test")

    if save_clicked or save_test_clicked:
        clean_url = claude_client.normalize_base_url(base_url)
        clean_model = (model or "").strip()
        if not clean_url.startswith(("http://", "https://")):
            st.error("API Base URL 需以 http:// 或 https:// 开头。")
        elif not clean_model:
            st.error("模型名称不能为空。")
        else:
            settings_repo.set_setting(settings_repo.KEY_API_BASE_URL, clean_url)
            settings_repo.set_setting(settings_repo.KEY_API_MODEL, clean_model)
            if (new_key or "").strip():
                config.save_secret(config.ENV_API_KEY, new_key.strip())
            if save_test_clicked:
                try:
                    client = claude_client.get_configured_client()
                    _show_result(client.test_connection())
                except ClaudeClientError as exc:
                    st.error(str(exc))
            else:
                set_flash("success", "API 配置已保存。")
                st.rerun()

    st.divider()
    st.subheader("连接测试")
    st.caption("测试会向模型发送一条极短消息（最多 16 token），仅使用 model / max_tokens / messages 最小参数集。")
    if st.button("测试当前已保存配置", key="fmh_set_test_saved"):
        try:
            client = claude_client.get_configured_client()
            _show_result(client.test_connection())
        except ClaudeClientError as exc:
            st.error(str(exc))

    st.divider()
    st.subheader("服务端模型列表")
    if st.button("拉取服务端模型列表"):
        try:
            client = claude_client.get_configured_client()
            models = client.list_models()
            st.session_state["fmh_models"] = models
            st.success(f"已获取 {len(models)} 个模型。")
        except ClaudeClientError as exc:
            st.error(str(exc))
        except Exception as exc:  # noqa: BLE001 - 中转服务可能不支持 /v1/models
            st.error(f"获取模型列表失败：{exc}")

    models = st.session_state.get("fmh_models") or []
    if models:
        default_index = models.index(eff.model) if eff.model in models else 0
        choice = st.selectbox("选择模型", models, index=default_index, key="fmh_model_choice")
        if st.button("使用所选模型"):
            settings_repo.set_setting(settings_repo.KEY_API_MODEL, choice)
            set_flash("success", f"已将模型设置为 {choice}。")
            st.rerun()

    if config.has_saved_secret(config.ENV_API_KEY) or config.has_saved_secret(config.ENV_API_KEY_ALT):
        st.divider()
        with st.expander("清除本地保存的 API Key"):
            st.caption("仅清除本地安全配置文件中的密钥，不影响环境变量。")
            if st.button("清除已保存的 API Key"):
                config.save_secret(config.ENV_API_KEY, "")
                config.save_secret(config.ENV_API_KEY_ALT, "")
                set_flash("success", "已清除本地保存的 API Key。")
                st.rerun()

    _render_backups()


def _render_backups() -> None:
    st.divider()
    st.subheader("数据库备份与恢复")
    st.caption(f"备份目录：{backup_service.backup_dir()}。数据库结构升级前系统会自动备份。")
    if st.button("立即备份数据库", key="fmh_bk_create"):
        try:
            dest = backup_service.create_backup("manual")
        except backup_service.BackupError as exc:
            st.error(str(exc))
        else:
            set_flash("success", f"已备份到 {dest.name}")
            st.rerun()
    backups = backup_service.list_backups()
    if not backups:
        st.info("还没有备份。", icon=":material/inbox:")
        return
    st.dataframe(
        [{"文件": b.name, "时间": b.created_at, "大小(KB)": round(b.size_bytes / 1024, 1)} for b in backups],
        hide_index=True, width="stretch",
    )
    with st.expander("从备份恢复（会覆盖当前数据库）"):
        name = st.selectbox("选择备份", [b.name for b in backups], key="fmh_bk_pick")
        if st.button("检查并准备恢复", key="fmh_bk_prepare"):
            try:
                info = backup_service.verify_backup(name)
            except backup_service.BackupError as exc:
                st.error(str(exc))
            else:
                st.session_state["fmh_bk_pending"] = {"name": name, "counts": info["counts"]}
        pending = st.session_state.get("fmh_bk_pending")
        if pending and pending["name"] == name:
            counts = "，".join(f"{k} {v} 条" for k, v in pending["counts"].items())
            st.warning(
                f"即将用「{name}」覆盖当前数据库（备份内：{counts}）。"
                "恢复前会自动把当前数据库再备份一份，可随时恢复回来。"
            )
            c1, c2, _ = st.columns([1, 1, 3])
            if c1.button("确认恢复", type="primary", key="fmh_bk_confirm"):
                try:
                    safety = backup_service.restore_backup(name)
                except backup_service.BackupError as exc:
                    st.error(str(exc))
                else:
                    st.session_state.pop("fmh_bk_pending", None)
                    set_flash("success", f"已恢复。恢复前的数据库已备份为 {safety.name if safety else '（无）'}")
                    st.rerun()
            if c2.button("取消", key="fmh_bk_cancel"):
                st.session_state.pop("fmh_bk_pending", None)
                st.rerun()
