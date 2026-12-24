"""AI 模型管理中心：多服务商配置、模型连接测试、主备模型切换、按创作任务分配模型及 Token/费用审计。"""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from finance_workbench.models import ai_provider_repo
from finance_workbench.services.ai_provider_manager import (
    AIProviderManager,
    AIProviderManagerError,
    ModelTestResult,
)
from finance_workbench.ui.common import set_flash, show_flash


def _format_model_option(model: dict) -> str:
    return f"[{model['provider_name']}] {model['model_name']}（{model['protocol_label']}）"


def _render_test_banner(result: ModelTestResult) -> None:
    if result.ok:
        st.success(
            f"模型「{result.model_name}」连接测试通过（耗时 {result.latency_ms} ms），已解锁为可用状态。"
            + (f" 返回示例：{result.sample}" if result.sample else ""),
            title="连接测试成功",
        )
    else:
        st.error(
            f"模型「{result.model_name}」连接测试失败（耗时 {result.latency_ms} ms）：{result.message}",
            title="连接测试未通过",
        )


def _render_overview_metrics(providers: list[dict], all_models: list[dict], available_models: list[dict]) -> None:
    default_m = ai_provider_repo.get_default_model()
    fallback_m = ai_provider_repo.get_fallback_model()

    cols = st.columns(5)
    cols[0].metric("已注册服务商", len(providers))
    cols[1].metric("已添加模型", len(all_models))
    cols[2].metric("已验证可用模型", len(available_models))
    cols[3].metric("默认主模型", default_m["model_name"] if default_m else "未设置（回退旧配置）")
    cols[4].metric("全局备用模型", fallback_m["model_name"] if fallback_m else "未设置")


def _render_providers_and_models_tab(providers: list[dict], all_models: list[dict]) -> None:
    last_test: ModelTestResult | None = st.session_state.pop("fcp_last_model_test", None)
    if last_test is not None:
        _render_test_banner(last_test)

    with st.expander("添加新的 AI 服务商", expanded=False):
        with st.form("fcp_add_provider_form"):
            c1, c2 = st.columns(2)
            name = c1.text_input("服务商名称", placeholder="如：DeepSeek 官方 / 硅基流动 / 本地 Ollama", key="fcp_new_prov_name")
            protocol = c2.selectbox(
                "API 协议类型",
                list(ai_provider_repo.PROTOCOLS.keys()),
                format_func=lambda k: ai_provider_repo.PROTOCOLS[k],
                index=3,
                key="fcp_new_prov_protocol",
            )
            c3, c4 = st.columns(2)
            base_url = c3.text_input(
                "API Base URL",
                placeholder="https://api.deepseek.com/v1",
                key="fcp_new_prov_url",
            )
            env_key_name = c4.text_input(
                "回退环境变量名（可选，多个用逗号分隔）",
                placeholder="如：DEEPSEEK_API_KEY",
                key="fcp_new_prov_env",
            )
            api_key = st.text_input(
                "API Key（优先存入 macOS Keychain 或 0600 本地安全文件，绝不入库）",
                type="password",
                placeholder="输入该服务商独立的 API Key",
                key="fcp_new_prov_key",
            )
            c5, c6, c7 = st.columns([1, 1, 2])
            timeout_sec = c5.number_input("超时时间（秒）", min_value=5.0, max_value=300.0, value=60.0, step=5.0, key="fcp_new_prov_timeout")
            max_retries = c6.number_input("失败自动重试次数", min_value=0, max_value=5, value=2, step=1, key="fcp_new_prov_retries")
            notes = c7.text_input("备注说明（可选）", key="fcp_new_prov_notes")
            custom_json_raw = st.text_area(
                "自定义协议配置 JSON（仅「其他自定义 API 服务」按需填写，留空为 {}）",
                value="{}",
                height=68,
                key="fcp_new_prov_custom_cfg",
            )
            submitted = st.form_submit_button("添加服务商", type="primary", width="stretch", key="fcp_new_prov_submit")

        if submitted:
            try:
                custom_cfg = json.loads(custom_json_raw.strip() or "{}")
                if not isinstance(custom_cfg, dict):
                    raise ValueError("自定义协议配置必须是 JSON 对象")
                prov_id = ai_provider_repo.create_provider(
                    name=name,
                    protocol=protocol,
                    base_url=base_url,
                    api_key=api_key,
                    env_key_name=env_key_name,
                    custom_config=custom_cfg,
                    timeout_seconds=float(timeout_sec),
                    max_retries=int(max_retries),
                    enabled=True,
                    notes=notes,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"已添加服务商「{name.strip()}」（#{prov_id}）。请继续添加模型并执行连接测试。")
                st.rerun()

    st.subheader("已配置服务商与模型列表")
    st.caption("安全规则：前端仅显示脱敏密钥掩码与存储后端；只有实际完成连接测试并成功的模型才会显示为「可用」。")

    models_by_prov: dict[int, list[dict]] = {}
    for m in all_models:
        models_by_prov.setdefault(int(m["provider_id"]), []).append(m)

    for prov in providers:
        pid = int(prov["id"])
        prov_models = models_by_prov.get(pid, [])
        avail_cnt = sum(1 for m in prov_models if m["is_available"])

        with st.container(border=True):
            h_cols = st.columns([5, 1.5])
            status_tag = "已启用" if prov["enabled"] else "已停用"
            key_desc = (
                f"{prov['masked_api_key']}（来源：{prov['key_backend']}）"
                if prov["is_key_configured"]
                else "未配置密钥"
            )
            h_cols[0].markdown(
                f"### {prov['name']} 　`{prov['protocol_label']}` · `{status_tag}`"
            )
            h_cols[0].caption(
                f"Base URL：`{prov['base_url']}` · API Key：{key_desc} · "
                f"超时 {int(prov['timeout_seconds'])}s / 重试 {prov['max_retries']} 次 · "
                f"模型 {len(prov_models)} 个（可用 {avail_cnt} 个）"
            )
            if prov.get("notes"):
                h_cols[0].caption(f"说明：{prov['notes']}")

            if h_cols[1].button(
                "停用服务商" if prov["enabled"] else "启用服务商",
                key=f"fcp_toggle_prov_{pid}",
                width="stretch",
            ):
                ai_provider_repo.update_provider(pid, enabled=not bool(prov["enabled"]))
                set_flash("info", f"服务商「{prov['name']}」状态已更新。")
                st.rerun()

            # 编辑 / 密钥更新 / 拉取模型 / 删除服务商
            with st.expander(f"编辑服务商「{prov['name']}」配置与密钥", expanded=False):
                with st.form(f"fcp_edit_prov_form_{pid}"):
                    ec1, ec2 = st.columns(2)
                    e_name = ec1.text_input("服务商名称", value=prov["name"], key=f"fcp_ep_name_{pid}")
                    proto_keys = list(ai_provider_repo.PROTOCOLS.keys())
                    e_proto = ec2.selectbox(
                        "API 协议类型",
                        proto_keys,
                        index=proto_keys.index(prov["protocol"]) if prov["protocol"] in proto_keys else 0,
                        format_func=lambda k: ai_provider_repo.PROTOCOLS[k],
                        key=f"fcp_ep_proto_{pid}",
                    )
                    ec3, ec4 = st.columns(2)
                    e_url = ec3.text_input("API Base URL", value=prov["base_url"], key=f"fcp_ep_url_{pid}")
                    e_env = ec4.text_input("环境变量名", value=prov["env_key_name"], key=f"fcp_ep_env_{pid}")
                    e_key = st.text_input(
                        "更新 API Key（留空保持现有密钥不变）",
                        type="password",
                        placeholder="输入新密钥以替换现有密钥",
                        key=f"fcp_ep_key_{pid}",
                    )
                    ec5, ec6, ec7 = st.columns([1, 1, 2])
                    e_timeout = ec5.number_input(
                        "超时（秒）", min_value=5.0, max_value=300.0, value=float(prov["timeout_seconds"]), step=5.0, key=f"fcp_ep_to_{pid}"
                    )
                    e_retries = ec6.number_input(
                        "失败重试次数", min_value=0, max_value=5, value=int(prov["max_retries"]), step=1, key=f"fcp_ep_rt_{pid}"
                    )
                    e_notes = ec7.text_input("备注", value=prov["notes"], key=f"fcp_ep_notes_{pid}")
                    e_clear_key = st.checkbox("清除已保存的本地/钥匙串 API Key", value=False, key=f"fcp_ep_clr_{pid}")
                    save_prov = st.form_submit_button("保存服务商修改", type="primary", width="stretch", key=f"fcp_ep_save_{pid}")

                if save_prov:
                    try:
                        ai_provider_repo.update_provider(
                            pid,
                            name=e_name,
                            protocol=e_proto,
                            base_url=e_url,
                            api_key=e_key,
                            clear_api_key=bool(e_clear_key),
                            env_key_name=e_env,
                            timeout_seconds=float(e_timeout),
                            max_retries=int(e_retries),
                            notes=e_notes,
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        set_flash("success", f"服务商「{e_name.strip()}」配置已更新。")
                        st.rerun()

                d_cols = st.columns([1.5, 1.5, 3])
                if d_cols[0].button("拉取服务端模型列表", key=f"fcp_fetch_models_{pid}", width="stretch"):
                    try:
                        remote_models = AIProviderManager().fetch_provider_models(pid)
                        st.session_state[f"fcp_remote_models_{pid}"] = remote_models
                        st.success(f"成功获取 {len(remote_models)} 个远端模型 ID。")
                    except AIProviderManagerError as exc:
                        st.error(str(exc))

                confirm_prov_key = f"fcp_confirm_del_prov_{pid}"
                if d_cols[1].button("删除此服务商", key=f"fcp_del_prov_{pid}", width="stretch"):
                    st.session_state[confirm_prov_key] = True
                    st.rerun()

                if st.session_state.get(confirm_prov_key):
                    st.warning(f"确认删除服务商「{prov['name']}」及其下属的 {len(prov_models)} 个模型配置？历史调用日志将保留。")
                    cf1, cf2 = st.columns(2)
                    if cf1.button("确认删除服务商", key=f"fcp_confirm_del_prov_yes_{pid}", type="primary", width="stretch"):
                        ai_provider_repo.delete_provider(pid)
                        st.session_state.pop(confirm_prov_key, None)
                        set_flash("success", f"服务商「{prov['name']}」已删除。")
                        st.rerun()
                    if cf2.button("取消", key=f"fcp_confirm_del_prov_no_{pid}", width="stretch"):
                        st.session_state.pop(confirm_prov_key, None)
                        st.rerun()

                remote_list = st.session_state.get(f"fcp_remote_models_{pid}") or []
                if remote_list:
                    sel_remote = st.selectbox("从远端列表快速选用模型 ID", remote_list, key=f"fcp_sel_remote_{pid}")
                    if st.button("添加所选远端模型", key=f"fcp_add_remote_btn_{pid}"):
                        try:
                            ai_provider_repo.create_model(provider_id=pid, model_name=sel_remote)
                        except ValueError as exc:
                            st.error(str(exc))
                        else:
                            set_flash("success", f"已添加模型「{sel_remote}」，请点击「测试连接」验证可用性。")
                            st.rerun()

            # 添加模型表单
            with st.expander(f"为「{prov['name']}」手动添加模型", expanded=False):
                with st.form(f"fcp_add_model_form_{pid}"):
                    mc1, mc2, mc3 = st.columns([2, 2, 1.2])
                    m_name = mc1.text_input("模型 ID（必填）", placeholder="如：gpt-4o / claude-sonnet-4-6 / deepseek-chat", key=f"fcp_nm_id_{pid}")
                    m_disp = mc2.text_input("显示名称（可选）", placeholder="留空默认同模型 ID", key=f"fcp_nm_disp_{pid}")
                    m_max_out = mc3.number_input("最大输出 Token", min_value=64, max_value=65536, value=4096, step=256, key=f"fcp_nm_out_{pid}")

                    pc1, pc2, pc3, pc4 = st.columns([1.2, 1.5, 1.5, 1])
                    has_price = pc1.checkbox("配置可靠官方单价", value=False, key=f"fcp_nm_has_price_{pid}")
                    in_price = pc2.number_input("输入单价（每百万 Token）", min_value=0.0, value=0.0, step=0.1, format="%.4f", key=f"fcp_nm_in_p_{pid}")
                    out_price = pc3.number_input("输出单价（每百万 Token）", min_value=0.0, value=0.0, step=0.1, format="%.4f", key=f"fcp_nm_out_p_{pid}")
                    currency = pc4.selectbox("币种", ["USD", "CNY"], key=f"fcp_nm_curr_{pid}")
                    add_m_btn = st.form_submit_button("保存新模型（初始为待验证状态）", type="primary", width="stretch", key=f"fcp_nm_submit_{pid}")

                if add_m_btn:
                    try:
                        ai_provider_repo.create_model(
                            provider_id=pid,
                            model_name=m_name,
                            display_name=m_disp,
                            max_output_tokens=int(m_max_out),
                            input_price_per_1m=float(in_price) if has_price else None,
                            output_price_per_1m=float(out_price) if has_price else None,
                            currency=currency,
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        set_flash("success", f"已添加模型「{m_name.strip()}」。请执行连接测试以激活可用状态。")
                        st.rerun()

            # 模型明细行
            if not prov_models:
                st.caption("当前服务商尚未添加模型。")
            else:
                for model in prov_models:
                    mid = int(model["id"])
                    with st.container(border=True):
                        row_cols = st.columns([4.2, 1.1, 1.1, 1.1, 0.9])
                        badges: list[str] = []
                        if model["is_available"]:
                            badges.append(":green-badge[可用 · 已验证]")
                        elif model["last_tested_at"] and not model["last_test_ok"]:
                            badges.append(":red-badge[不可用 · 测试失败]")
                        else:
                            badges.append(":orange-badge[不可用 · 待测试验证]")
                        if model["is_default"]:
                            badges.append(":blue-badge[默认主模型]")
                        if model["is_fallback"]:
                            badges.append(":violet-badge[备用模型]")

                        row_cols[0].markdown(f"**`{model['model_name']}`** {' '.join(badges)}")
                        price_txt = (
                            f"输入 {model['input_price_per_1m']}/{model['currency']} · 输出 {model['output_price_per_1m']}/{model['currency']} (每1M)"
                            if model["has_reliable_pricing"]
                            else "未配置单价（不估算虚构费用）"
                        )
                        test_txt = (
                            f"最近测试：{model['last_tested_at']}（{model['last_latency_ms']} ms）· {model['last_test_message']}"
                            if model["last_tested_at"]
                            else "尚未执行连接测试"
                        )
                        row_cols[0].caption(f"{price_txt} ｜ {test_txt}")

                        if row_cols[1].button("测试连接", key=f"fcp_test_model_{mid}", type="primary", width="stretch"):
                            with st.spinner(f"正在测试 {model['model_name']} 连接..."):
                                res = AIProviderManager().test_model_connection(mid)
                            st.session_state["fcp_last_model_test"] = res
                            st.rerun()

                        if row_cols[2].button(
                            "设为默认",
                            key=f"fcp_set_def_{mid}",
                            disabled=not model["is_available"] or bool(model["is_default"]),
                            width="stretch",
                        ):
                            try:
                                ai_provider_repo.set_default_model(mid)
                                set_flash("success", f"已将「{model['model_name']}」设为默认主模型。")
                                st.rerun()
                            except ValueError as exc:
                                st.error(str(exc))

                        if row_cols[3].button(
                            "设为备用",
                            key=f"fcp_set_fb_{mid}",
                            disabled=not model["is_available"] or bool(model["is_fallback"]),
                            width="stretch",
                        ):
                            try:
                                ai_provider_repo.set_fallback_model(mid)
                                set_flash("success", f"已将「{model['model_name']}」设为全局备用模型。")
                                st.rerun()
                            except ValueError as exc:
                                st.error(str(exc))

                        if row_cols[4].button("删除", key=f"fcp_del_model_{mid}", width="stretch"):
                            ai_provider_repo.delete_model(mid)
                            set_flash("info", f"模型「{model['model_name']}」已删除。")
                            st.rerun()


def _render_routing_tab(available_models: list[dict]) -> None:
    st.subheader("主备模型与分任务路由配置")
    st.caption("准入保护：下方下拉框仅列出**已完成连接测试并验证通过**的可用模型。")

    if not available_models:
        st.info(
            "当前暂无已通过连接测试的可用模型。请先在「服务商与模型配置」标签页填写 API Key 并点击「测试连接」。",
            title="需要先完成模型连接测试",
        )
        return

    id_to_model = {int(m["id"]): m for m in available_models}
    avail_ids = list(id_to_model.keys())
    default_m = ai_provider_repo.get_default_model()
    fallback_m = ai_provider_repo.get_fallback_model()
    current_routes = ai_provider_repo.get_task_routes()

    with st.form("fcp_routing_form"):
        st.markdown("#### 1. 全局主模型与备用模型")
        c1, c2 = st.columns(2)
        def_idx = avail_ids.index(int(default_m["id"])) if default_m and int(default_m["id"]) in avail_ids else 0
        chosen_default = c1.selectbox(
            "全局默认主模型",
            avail_ids,
            index=def_idx,
            format_func=lambda mid: _format_model_option(id_to_model[mid]),
            key="fcp_route_default_select",
        )

        fb_options: list[int | None] = [None] + avail_ids
        fb_idx = fb_options.index(int(fallback_m["id"])) if fallback_m and int(fallback_m["id"]) in avail_ids else 0
        chosen_fallback = c2.selectbox(
            "全局备用模型（主模型重试失败后自动切换）",
            fb_options,
            index=fb_idx,
            format_func=lambda mid: "不启用备用模型" if mid is None else _format_model_option(id_to_model[mid]),
            key="fcp_route_fallback_select",
        )

        st.divider()
        st.markdown("#### 2. 不同创作任务专属模型分配")
        st.caption("可为不同业务环节指定最擅长的模型；选择「跟随全局默认主模型」时自动使用上方默认主模型。")

        task_choices: dict[str, int | None] = {}
        route_options: list[int | None] = [None] + avail_ids
        for task_key, task_label in ai_provider_repo.TASK_TYPES.items():
            bound = current_routes.get(task_key)
            r_idx = route_options.index(int(bound["id"])) if bound and int(bound["id"]) in avail_ids else 0
            task_choices[task_key] = st.selectbox(
                task_label,
                route_options,
                index=r_idx,
                format_func=lambda mid: "跟随全局默认主模型" if mid is None else _format_model_option(id_to_model[mid]),
                key=f"fcp_route_task_{task_key}",
            )

        save_routes = st.form_submit_button("保存模型切换与任务路由配置", type="primary", width="stretch", key="fcp_save_routes_btn")

    if save_routes:
        try:
            ai_provider_repo.set_default_model(int(chosen_default))
            ai_provider_repo.set_fallback_model(int(chosen_fallback) if chosen_fallback is not None else None)
            for task_key, selected_mid in task_choices.items():
                ai_provider_repo.set_task_route(task_key, int(selected_mid) if selected_mid is not None else None)
        except ValueError as exc:
            st.error(str(exc))
        else:
            set_flash("success", "全局主备模型与五大创作任务模型路由已保存生效。")
            st.rerun()


def _render_usage_tab(providers: list[dict]) -> None:
    st.subheader("Token 用量、API 费用与历史调用记录")
    summary = ai_provider_repo.get_usage_summary()

    m_cols = st.columns(5)
    m_cols[0].metric("总调用次数", summary["total_calls"])
    m_cols[1].metric("成功 / 失败", f"{summary['success_calls']} / {summary['failed_calls']}")
    m_cols[2].metric("备用模型接管次数", summary["fallback_calls"])
    m_cols[3].metric("累计总 Token", f"{summary['total_tokens']:,}")
    if summary["costs_by_currency"]:
        cost_str = " / ".join(f"{curr} {amt:.4f}" for curr, amt in summary["costs_by_currency"].items())
    else:
        cost_str = "暂无（未配置单价）"
    m_cols[4].metric("已知单价累计费用", cost_str)

    st.caption(
        f"输入 Token：{summary['prompt_tokens']:,} · 输出 Token：{summary['completion_tokens']:,} · "
        f"具备可靠单价记录：{summary['priced_calls']} 次（未配置单价的模型调用不虚构估算金额）。"
    )

    f1, f2, f3 = st.columns([1.5, 1.5, 1])
    prov_filter_opts: list[int | None] = [None] + [int(p["id"]) for p in providers]
    prov_names = {int(p["id"]): p["name"] for p in providers}
    sel_prov = f1.selectbox(
        "按服务商筛选",
        prov_filter_opts,
        format_func=lambda pid: "全部服务商" if pid is None else prov_names.get(pid, str(pid)),
        key="fcp_log_filter_prov",
    )
    task_opts = ["全部"] + ["connection_test", "general"] + list(ai_provider_repo.PURPOSE_TO_TASK_TYPE.keys())
    sel_task = f2.selectbox("按任务类型筛选", list(dict.fromkeys(task_opts)), key="fcp_log_filter_task")
    limit = f3.selectbox("显示条数", [50, 100, 200], index=0, key="fcp_log_filter_limit")

    logs = ai_provider_repo.list_usage_logs(
        limit=int(limit),
        task_type=None if sel_task == "全部" else sel_task,
        provider_id=sel_prov,
    )
    if not logs:
        st.info("暂无符合筛选条件的 AI 调用记录。")
        return

    df = pd.DataFrame(
        [
            {
                "ID": row["id"],
                "时间": row["created_at"],
                "服务商": row["provider_name"],
                "协议": row["protocol"],
                "模型": row["model_name"],
                "任务用途": row["task_type"],
                "状态": "成功" if row["ok"] else "失败",
                "备用接管": "是" if row["is_fallback_used"] else "否",
                "重试": row["retry_count"],
                "耗时(ms)": row["latency_ms"],
                "Prompt Tokens": row["prompt_tokens"],
                "Completion Tokens": row["completion_tokens"],
                "Total Tokens": row["total_tokens"],
                "Token来源": "估算" if row["tokens_estimated"] else "实测",
                "费用": (
                    f"{row['currency']} {row['estimated_cost']:.6f}"
                    if row["estimated_cost"] is not None
                    else "未配置单价"
                ),
                "错误或响应摘要": row["error_message"] if not row["ok"] else row["response_excerpt"][:120],
            }
            for row in logs
        ]
    )
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        alt="AI 模型历史调用记录、Token 用量与费用明细表",
    )


def render() -> None:
    show_flash()
    st.title("AI 模型管理")
    st.caption(
        "Finance Creator Pro 统一多模型服务中心 · 支持 OpenAI / Anthropic / Gemini / OpenAI 兼容 / 自定义协议、"
        "连接测试准入、主备自动容错与分任务路由。"
    )

    providers = ai_provider_repo.list_providers()
    all_models = ai_provider_repo.list_models()
    available_models = [m for m in all_models if m["is_available"]]

    _render_overview_metrics(providers, all_models, available_models)

    tab_cfg, tab_route, tab_logs = st.tabs(
        ["服务商与模型配置", "主备切换与任务路由", "调用日志与 Token 费用"]
    )
    with tab_cfg:
        _render_providers_and_models_tab(providers, all_models)
    with tab_route:
        _render_routing_tab(available_models)
    with tab_logs:
        _render_usage_tab(providers)
