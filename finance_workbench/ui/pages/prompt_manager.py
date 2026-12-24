"""Prompt 管理系统页面（模块十七）。

支持查看、按阶段/任务筛选、在线编辑保存新版本、启用/停用、查看历史版本、一键回滚与新建自定义 Prompt。
"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import ai_provider_repo, prompts_repo
from finance_workbench.ui.common import set_flash, show_flash


def render() -> None:
    show_flash()
    st.title("Prompt 管理系统")
    st.caption(
        "独立管理热点理解、素材整合、观点提炼、观点评分、微头条/深度长文生成、标题开头优化、润色、事实核查与质量诊断等全部提示词模板；"
        "每次修改自动留存历史版本，支持随时一键回溯，无需修改业务代码。"
    )

    all_templates = prompts_repo.list_templates()
    p3_count = sum(1 for t in all_templates if str(t["name"]).startswith("p3_"))
    enabled_count = sum(1 for t in all_templates if t["is_enabled"])

    m1, m2, m3 = st.columns(3)
    m1.metric("纳管 Prompt 总数", len(all_templates))
    m2.metric("第三阶段写作中心模板", p3_count)
    m3.metric("当前启用模板", enabled_count)

    filter_col1, filter_col2, filter_col3 = st.columns([1.6, 1.8, 2.2])
    scope = filter_col1.segmented_control(
        "范围筛选",
        options=["第三阶段核心", "全部模板", "自定义模板"],
        default="第三阶段核心",
        key="pm_scope_filter",
    )
    task_options = ["全部任务"] + list(ai_provider_repo.TASK_TYPES.keys())
    task_pick = filter_col2.selectbox(
        "适用模型任务",
        task_options,
        format_func=lambda k: "全部模型任务" if k == "全部任务" else f"{ai_provider_repo.TASK_TYPES.get(k, k)} ({k})",
        key="pm_task_filter",
    )
    kw = filter_col3.text_input("搜索模板名称或用途", placeholder="输入如 opinion / 微头条 / 事实核查...", key="pm_kw_filter")

    filtered = all_templates
    if scope == "第三阶段核心":
        filtered = [t for t in filtered if str(t["name"]).startswith("p3_")]
    elif scope == "自定义模板":
        filtered = [t for t in filtered if not t["is_builtin"]]
    if task_pick != "全部任务":
        filtered = [t for t in filtered if t["task_type"] == task_pick]
    if kw.strip():
        q = kw.strip().lower()
        filtered = [
            t
            for t in filtered
            if q in t["name"].lower() or q in t["title"].lower() or q in (t.get("purpose") or "").lower()
        ]

    tab_manage, tab_create = st.tabs(["浏览、编辑与版本回溯", "新建自定义 Prompt"])

    with tab_manage:
        if not filtered:
            st.info("当前筛选条件下没有匹配的 Prompt 模板。")
        else:
            id_map = {int(t["id"]): t for t in filtered}
            default_id = st.session_state.get("pm_selected_id")
            options = list(id_map.keys())
            idx = options.index(default_id) if default_id in options else 0
            picked_id = st.selectbox(
                "选择要查看或调整的 Prompt 模板",
                options,
                index=idx,
                format_func=lambda tid: (
                    f"{'🟢' if id_map[tid]['is_enabled'] else '⚪'} {id_map[tid]['title']} "
                    f"(`{id_map[tid]['name']}` · v{id_map[tid]['version_no']} · {id_map[tid]['current_version']})"
                ),
                key="pm_template_select",
            )
            st.session_state["pm_selected_id"] = picked_id
            tpl = prompts_repo.get_template(int(picked_id))
            if tpl is not None:
                _render_template_editor(tpl)

    with tab_create:
        _render_create_form()


def _render_template_editor(tpl: dict) -> None:
    tid = int(tpl["id"])
    task_label = ai_provider_repo.TASK_TYPES.get(tpl["task_type"], tpl["task_type"] or "通用")

    with st.container(border=True):
        h1, h2, h3 = st.columns([3.5, 1.2, 1.3], vertical_alignment="center")
        status_txt = ":green-badge[已启用（线上优先生效）]" if tpl["is_enabled"] else ":gray-badge[已停用（回退磁盘默认文件）]"
        builtin_txt = ":blue-badge[系统内置]" if tpl["is_builtin"] else ":violet-badge[用户自定义]"
        h1.markdown(f"### {tpl['title']} {status_txt} {builtin_txt}")
        h1.caption(
            f"标识符：`{tpl['name']}` · 适用模型任务：**{task_label}** · 当前版本：**v{tpl['version_no']}** (`{tpl['current_version']}`)\n\n"
            f"创建时间：{tpl['created_at']} · 最后更新：{tpl['updated_at']}"
        )
        toggle_label = "停用数据库覆盖" if tpl["is_enabled"] else "启用此模板"
        if h2.button(toggle_label, key=f"pm_toggle_{tid}", width="stretch"):
            prompts_repo.update_template(
                tid,
                is_enabled=not bool(tpl["is_enabled"]),
                change_note="切换启用状态",
            )
            set_flash("success", f"已更新模板 `{tpl['name']}` 启用状态。")
            st.rerun()

        if tpl["is_builtin"]:
            if h3.button("恢复内置初始版", key=f"pm_reset_{tid}", width="stretch"):
                try:
                    prompts_repo.reset_to_builtin_file(tid)
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc))
                else:
                    set_flash("success", f"已将 `{tpl['name']}` 恢复为磁盘初始模板并生成新版本记录。")
                    st.rerun()

        if tpl.get("variables"):
            st.markdown(
                "**动态上下文占位变量**（修改模板时请保留所需变量名）："
                + " ".join(f"`{{{v}}}`" for v in tpl["variables"])
            )

        with st.form(f"pm_edit_form_{tid}_{tpl['version_no']}"):
            c1, c2 = st.columns(2)
            disp = c1.text_input("模板中文名称", value=tpl["title"], key=f"pm_disp_{tid}")
            task_keys = list(ai_provider_repo.TASK_TYPES.keys())
            t_idx = task_keys.index(tpl["task_type"]) if tpl["task_type"] in task_keys else 0
            new_task = c2.selectbox(
                "适用模型任务路由",
                task_keys,
                index=t_idx,
                format_func=lambda k: f"{ai_provider_repo.TASK_TYPES.get(k, k)} ({k})",
                key=f"pm_task_sel_{tid}",
            )
            purpose_desc = st.text_input("用途说明", value=tpl.get("purpose") or "", key=f"pm_purp_{tid}")
            content = st.text_area(
                "Prompt 正文内容（支持 {变量名} 动态注入账号定位、写作偏好、关联素材与当前观点）",
                value=tpl["content"],
                height=340,
                key=f"pm_content_{tid}_{tpl['version_no']}",
            )
            c3, c4 = st.columns([2, 3])
            v_tag = c3.text_input(
                "新版本标识（可选）",
                value="",
                placeholder=f"留空自动生成，当前为 {tpl['current_version']}",
                key=f"pm_vtag_{tid}_{tpl['version_no']}",
            )
            note = c4.text_input(
                "本次修改说明",
                value="",
                placeholder="记录调整原因，便于后续对比回溯",
                key=f"pm_note_{tid}_{tpl['version_no']}",
            )
            if st.form_submit_button("保存修改并生成新版本", type="primary"):
                try:
                    updated = prompts_repo.update_template(
                        tid,
                        title=disp,
                        purpose=purpose_desc,
                        task_type=new_task,
                        content=content,
                        version_tag=v_tag.strip(),
                        change_note=note.strip() or "人工编辑调整 Prompt",
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc))
                else:
                    set_flash("success", f"已保存 `{updated['name']}` 新版本 v{updated['version_no']}（`{updated['current_version']}`）。")
                    st.rerun()

    versions = prompts_repo.list_versions(tid)
    st.markdown(f"#### 历史版本链（共 {len(versions)} 个版本）")
    for ver in versions:
        with st.expander(
            f"v{ver['version_no']} · {ver['version_tag']} · {ver['created_at']} · {ver.get('change_note') or '版本记录'}"
        ):
            st.code(ver["content"], language="markdown")
            if int(ver["version_no"]) != int(tpl["version_no"]):
                if st.button(
                    f"回滚到 v{ver['version_no']}（保留历史记录并生成新版本）",
                    key=f"pm_rb_{tid}_{ver['id']}",
                ):
                    restored = prompts_repo.rollback_to_version(tid, int(ver["id"]))
                    set_flash("success", f"已回滚到 v{ver['version_no']} 内容，当前最新版本号 v{restored['version_no']}。")
                    st.rerun()


def _render_create_form() -> None:
    st.subheader("新建自定义 Prompt 模板")
    with st.form("pm_create_custom_form"):
        c1, c2 = st.columns(2)
        name = c1.text_input("英文唯一标识（如 custom_sector_brief）", key="pm_new_name")
        display_name = c2.text_input("中文名称", key="pm_new_disp")
        c3, c4 = st.columns(2)
        task_keys = list(ai_provider_repo.TASK_TYPES.keys())
        task_type = c3.selectbox(
            "适用模型任务",
            task_keys,
            format_func=lambda k: f"{ai_provider_repo.TASK_TYPES.get(k, k)} ({k})",
            key="pm_new_task",
        )
        version_tag = c4.text_input("初始版本号标识", value="custom-v1", key="pm_new_vtag")
        purpose_desc = st.text_input("用途说明", key="pm_new_purpose")
        content = st.text_area("Prompt 模板内容", height=240, key="pm_new_content")
        if st.form_submit_button("创建 Prompt 模板", type="primary"):
            try:
                created = prompts_repo.create_template(
                    name=name,
                    title=display_name,
                    purpose=purpose_desc,
                    task_type=task_type,
                    content=content,
                    version_tag=version_tag,
                )
            except Exception as exc:  # noqa: BLE001
                st.error(str(exc))
            else:
                st.session_state["pm_selected_id"] = created["id"]
                set_flash("success", f"已创建自定义 Prompt `{created['name']}`。")
                st.rerun()
