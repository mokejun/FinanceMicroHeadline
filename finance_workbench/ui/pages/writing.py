"""微头条创作（第三阶段）：从研究任务生成微头条草稿、AI 修改预览确认、历史版本与恢复。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import research, writing
from finance_workbench.services import writing_service
from finance_workbench.services.ai_json import AIOutputError, AIServiceError
from finance_workbench.services.writing_service import WritingError
from finance_workbench.ui.common import set_flash, show_flash
from finance_workbench.ui.pages import writing_legacy

_GEN_STYLE_LABELS = writing.STYLE_VERSIONS
_TITLE_STYLE_OPTIONS = list(writing.TITLE_STYLES)

_ACTION_OPTIONS = [
    ("polish", "AI 润色", "优化表达，不改事实与观点"),
    ("expand", "AI 扩写", "补充分析，目标字数可调"),
    ("shorten", "AI 精简", "压缩冗余，保留核心"),
    ("adjust_viewpoint", "AI 调整观点", "需填写修改要求"),
    ("adjust_style", "AI 调整风格", "需填写修改要求"),
    ("regenerate", "AI 重新生成", "按原创作角度重写一版"),
]


def _select_draft(draft_id: int) -> None:
    st.session_state["fmh_writing_draft_id"] = draft_id


def _render_generate_section() -> None:
    st.subheader("从研究任务生成微头条")
    tasks = research.list_tasks()
    if not tasks:
        st.info("暂无可用的研究任务。请先到「资料研究」创建任务并添加资料，再回来生成微头条。")
        st.caption("也可在下方只创建空白草稿手动撰写：")
        _render_blank_form()
        return
    labels = {task["id"]: f"#{task['id']} {task['title']}" for task in tasks}
    with st.form("writing_generate_form"):
        col1, col2, col3 = st.columns([3, 1.4, 1.4])
        task_id = col1.selectbox("研究任务（AI 将只使用该任务的资料与汇总）", list(labels), format_func=lambda key: labels[key], key="writing_gen_task")
        version_style = col2.selectbox("创作角度", list(_GEN_STYLE_LABELS), format_func=lambda key: _GEN_STYLE_LABELS[key], key="writing_gen_style")
        length_preset = col3.selectbox(
            "文章长度",
            ["200字左右", "300字左右", "400字左右（默认）", "500字左右", "自定义"],
            index=2,
            key="writing_gen_length_preset",
        )
        custom_length = st.number_input(
            "自定义字数（选择“自定义”时生效）", min_value=100, max_value=3000, value=writing.DEFAULT_LENGTH, step=50, key="writing_gen_length"
        )
        title_style = st.radio("标题风格偏好", _TITLE_STYLE_OPTIONS, format_func=lambda key: writing.TITLE_STYLES[key], horizontal=True, key="writing_gen_title_style")
        extra = st.text_input("补充要求（可选）", key="writing_gen_extra", placeholder="如：更加口语化，面向普通投资者")
        submitted = st.form_submit_button("生成微头条草稿", type="primary", key="writing_gen_submit")
    if submitted:
        length_map = {"200字左右": 200, "300字左右": 300, "400字左右（默认）": 400, "500字左右": 500}
        target_length = int(custom_length) if length_preset == "自定义" else length_map[length_preset]
        with st.spinner("正在调用 AI 生成微头条草稿，可能需要半分钟..."):
            try:
                result = writing_service.generate_draft(
                    int(task_id),
                    version_style=version_style,
                    target_length=int(target_length),
                    title_style=title_style,
                    extra_instructions=extra,
                )
            except (AIServiceError, AIOutputError, WritingError, ValueError) as exc:
                st.error(str(exc))
            except Exception as exc:  # noqa: BLE001
                st.error(f"生成失败：{exc.__class__.__name__}: {str(exc)[:150]}")
            else:
                st.session_state["fmh_writing_draft_id"] = result["draft_id"]
                st.session_state.pop("fmh_writing_preview", None)
                set_flash("success", f"微头条草稿 #{result['draft_id']} 已生成（版本 v1）。")
                st.rerun()

    st.caption("也可只创建空白草稿手动撰写：")
    _render_blank_form()


def _render_blank_form() -> None:
    with st.form("writing_blank_form"):
        blank_title = st.text_input("草稿标题", key="writing_blank_title")
        blank_submitted = st.form_submit_button("新建空白草稿", key="writing_blank_submit")
    if blank_submitted:
        try:
            draft_id = writing_service.WritingService().create_blank_draft(blank_title)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state["fmh_writing_draft_id"] = draft_id
            set_flash("success", f"空白草稿 #{draft_id} 已创建。")
            st.rerun()


def _render_preview(preview: dict, draft_id: int) -> None:
    with st.container(border=True):
        st.markdown(f"**AI 修改预览 · {preview['action_label']}**")
        if preview.get("change_note"):
            st.info(f"修改说明：{preview['change_note']}")
        st.markdown(f"**标题**：{preview['title']}")
        st.markdown(f"**核心观点**：{preview['core_viewpoint'] or '（无）'}")
        st.text_area("预览正文（尚未写入草稿）", value=preview["content"], height=260, disabled=True, key=f"writing_preview_body_{draft_id}")
        st.caption(f"预览字数：{preview.get('word_count', 0)} · 确认应用后才会更新草稿并追加版本")
        if preview.get("interaction_question"):
            st.markdown(f"**互动问题**：{preview['interaction_question']}")
        if preview.get("uncertainties"):
            st.markdown("**需要留意的不确定项**：" + "；".join(preview["uncertainties"]))
        cols = st.columns([1.2, 1.2, 4])
        if cols[0].button("确认应用修改", type="primary", key=f"writing_preview_apply_{draft_id}"):
            try:
                result = writing_service.apply_rewrite(draft_id, preview)
            except WritingError as exc:
                st.error(str(exc))
            else:
                st.session_state.pop("fmh_writing_preview", None)
                set_flash("success", f"已应用 {preview['action_label']}，生成版本 v{result['version_no']}。")
                st.rerun()
        if cols[1].button("放弃预览", key=f"writing_preview_discard_{draft_id}"):
            st.session_state.pop("fmh_writing_preview", None)
            st.rerun()


def _render_draft_detail(draft: dict) -> None:
    draft_id = draft["id"]
    st.markdown(f"## 草稿 #{draft_id}：{draft['title']}")
    style_label = writing.STYLE_VERSIONS.get(draft["version_style"], draft["version_style"])
    meta = (
        f"创作角度：{style_label} · 目标字数：{draft['target_length']} · 当前字数：{draft['word_count']} · "
        f"版本数：{draft['version_count']} · 状态：{draft['status']} · 更新于 {draft['updated_at']}"
    )
    if draft.get("task_id"):
        meta += f" · 来自研究任务 #{draft['task_id']}"
    st.caption(meta)

    if draft.get("prep_answers"):
        with st.expander("写作前回答的 5 个问题", expanded=False):
            for item in draft["prep_answers"]:
                if isinstance(item, dict):
                    if item.get("question"):
                        st.markdown(f"**{item['question']}**")
                    st.markdown(f"- {item.get('answer', '')}")
                else:
                    st.markdown(f"- {item}")

    if draft.get("title_options"):
        st.markdown("**AI 标题候选**")
        for option in draft["title_options"]:
            if isinstance(option, dict):
                label = writing.TITLE_STYLES.get(option.get("style", ""), option.get("style", ""))
                st.markdown(f"- `{label}`：{option.get('title', '')}")

    # ---------- 编辑 ----------
    nonce = st.session_state.get(f"fmh_writing_nonce_{draft_id}", 0)
    st.markdown("**编辑草稿**")
    title = st.text_input("标题", value=draft["title"], key=f"writing_edit_title_{draft_id}_{nonce}")
    core_viewpoint = st.text_input("核心观点", value=draft["core_viewpoint"], key=f"writing_edit_viewpoint_{draft_id}_{nonce}")
    content = st.text_area("正文", value=draft["content"], height=320, key=f"writing_edit_content_{draft_id}_{nonce}")
    interaction_question = st.text_input("结尾互动问题", value=draft["interaction_question"], key=f"writing_edit_question_{draft_id}_{nonce}")
    st.caption(f"当前编辑正文字数：{writing.count_chars(content)}")
    with st.expander("复制正文", expanded=False):
        st.code(draft["content"] or "（正文为空）", language=None)
        st.caption("点击代码块右上角的复制按钮即可复制当前已保存的正文。")
    if st.button("保存人工编辑", key=f"writing_edit_save_{draft_id}"):
        try:
            result = writing_service.save_user_edit(
                draft_id,
                title=title,
                content=content,
                core_viewpoint=core_viewpoint,
                interaction_question=interaction_question,
            )
        except (WritingError, ValueError) as exc:
            st.error(str(exc))
        else:
            st.session_state[f"fmh_writing_nonce_{draft_id}"] = nonce + 1
            st.session_state.pop("fmh_writing_preview", None)
            if result["changed"]:
                set_flash("success", f"草稿 #{draft_id} 已保存人工编辑，生成版本 v{result['version_no']}。")
            else:
                set_flash("info", "内容与当前保存一致，未新增版本。")
            st.rerun()

    st.divider()
    st.markdown("**AI 修改（先生成预览，确认后才写入草稿并追加版本）**")
    action_labels = {key: label for key, label, _ in _ACTION_OPTIONS}
    a_cols = st.columns([1.5, 1, 2])
    action = a_cols[0].selectbox(
        "修改动作",
        [key for key, _, _ in _ACTION_OPTIONS],
        format_func=lambda key: action_labels[key],
        key=f"writing_action_{draft_id}",
    )
    length = a_cols[1].number_input(
        "目标字数", min_value=150, max_value=2000, value=int(draft.get("target_length") or writing.DEFAULT_LENGTH), step=50,
        key=f"writing_action_length_{draft_id}"
    )
    instructions = a_cols[2].text_input("修改要求（调整观点/调整风格时必填）", key=f"writing_action_instructions_{draft_id}")
    action_hint = {key: hint for key, _, hint in _ACTION_OPTIONS}.get(action, "")
    st.caption(f"「{action_labels[action]}」：{action_hint}")
    if st.button("生成 AI 修改预览", key=f"writing_action_preview_{draft_id}"):
        with st.spinner("正在调用 AI 生成修改预览..."):
            try:
                preview = writing_service.preview_rewrite(
                    draft_id, action, instructions=instructions, target_length=int(length)
                )
            except (AIServiceError, AIOutputError, WritingError, ValueError) as exc:
                st.error(str(exc))
            except Exception as exc:  # noqa: BLE001
                st.error(f"生成预览失败：{exc.__class__.__name__}: {str(exc)[:150]}")
            else:
                st.session_state["fmh_writing_preview"] = preview
                st.rerun()
    preview = st.session_state.get("fmh_writing_preview")
    if preview and preview.get("draft_id") == draft_id:
        _render_preview(preview, draft_id)
    elif preview:
        st.session_state.pop("fmh_writing_preview", None)

    st.divider()
    # ---------- 历史版本 ----------
    versions = writing.list_versions(draft_id)
    st.markdown(f"**历史版本（{len(versions)} 个，旧版本永不删除）**")
    for version in versions:
        with st.container(border=True):
            current_tag = "（当前草稿）" if version["version_no"] == draft["latest_version_no"] else ""
            cols = st.columns([7, 1.4])
            cols[0].markdown(
                f"**v{version['version_no']}** `{writing.CHANGE_TYPES.get(version['change_type'], version['change_type'])}`"
                + (f" · {version['change_note']}" if version["change_note"] else "")
                + f" · {version['created_at']} {current_tag}"
            )
            cols[0].caption(f"标题：{version['title']} · 字数：{writing.count_chars(version['content'])}")
            if cols[1].button(
                "恢复到此版本",
                key=f"writing_restore_{draft_id}_{version['id']}",
                disabled=version["version_no"] == draft["latest_version_no"],
                use_container_width=True,
            ):
                try:
                    result = writing_service.restore_version(draft_id, version["id"])
                except WritingError as exc:
                    st.error(str(exc))
                else:
                    st.session_state.pop("fmh_writing_preview", None)
                    st.session_state[f"fmh_writing_nonce_{draft_id}"] = nonce + 1
                    set_flash("success", f"已恢复 v{result['restored_from']} 的内容，并追加为新版本 v{result['version_no']}。")
                    st.rerun()
            with st.expander(f"查看 v{version['version_no']} 内容", expanded=False):
                st.markdown(f"**标题**：{version['title']}")
                st.text(version["content"][:3000] or "（正文为空）")
                if version.get("snapshot"):
                    snapshot = version["snapshot"]
                    if snapshot.get("key_facts"):
                        st.markdown("关键事实：" + "；".join(str(x) for x in snapshot["key_facts"]))
                    if snapshot.get("uncertainties"):
                        st.markdown("不确定项：" + "；".join(str(x) for x in snapshot["uncertainties"]))

    # ---------- 元信息 ----------
    with st.expander("草稿要点、来源与不确定项", expanded=False):
        if draft.get("key_facts"):
            st.markdown("**关键事实**")
            for fact in draft["key_facts"]:
                st.markdown(f"- {fact}")
        if draft.get("sources"):
            st.markdown("**参考资料**")
            for source in draft["sources"]:
                if isinstance(source, dict):
                    url = str(source.get("url") or "")
                    title_text = source.get("title") or url or "（无标题）"
                    line = f"- [{title_text}]({url})" if url.startswith(("http://", "https://")) else f"- {title_text}"
                    if source.get("source"):
                        line += f" · {source['source']}"
                    st.markdown(line)
                else:
                    st.markdown(f"- {source}")
        if draft.get("uncertainties"):
            st.markdown("**不确定项**")
            for item in draft["uncertainties"]:
                st.markdown(f"- {item}")
        if draft.get("prep_answers"):
            st.markdown("**写作前准备**")
            for item in draft["prep_answers"]:
                st.markdown(f"- {item}")

    with st.expander("同步到内容管理 / 删除草稿", expanded=False):
        st.caption("可将当前草稿正文同步为第一阶段的「文章」，在内容管理页统一查看、删除。")
        if st.button("同步为文章", key=f"writing_sync_article_{draft_id}"):
            from finance_workbench.models import articles

            try:
                article_id = articles.create_article(
                    title=draft["title"],
                    content=draft["content"],
                    tags=writing.STYLE_VERSIONS.get(draft["version_style"], ""),
                    source_url=next((s.get("url") for s in draft.get("sources") or [] if isinstance(s, dict) and str(s.get("url", "")).startswith("http")), ""),
                    status="draft",
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"已同步为文章 #{article_id}，可在「内容管理」查看。")
                st.rerun()
        confirm_key = f"fmh_writing_confirm_del_draft_{draft_id}"
        if st.button("删除整篇草稿", key=f"writing_delete_draft_{draft_id}"):
            st.session_state[confirm_key] = True
            st.rerun()
        if st.session_state.get(confirm_key):
            st.warning("确认删除整篇草稿？其全部历史版本将一并删除，不可恢复。")
            cc = st.columns([1.1, 1, 4])
            if cc[0].button("确认删除整篇草稿", key=f"writing_confirm_del_draft_{draft_id}", type="primary"):
                writing_service.WritingService().delete_draft(draft_id)
                st.session_state.pop(confirm_key, None)
                st.session_state.pop("fmh_writing_draft_id", None)
                st.session_state.pop("fmh_writing_preview", None)
                set_flash("success", f"草稿 #{draft_id} 及其历史版本已删除。")
                st.rerun()
            if cc[1].button("取消", key=f"writing_cancel_del_draft_{draft_id}"):
                st.session_state.pop(confirm_key, None)
                st.rerun()


def _render_ai_tab() -> None:
    drafts = writing.list_drafts()
    metric_cols = st.columns(4)
    metric_cols[0].metric("草稿总数", len(drafts))
    metric_cols[1].metric("今日更新草稿", sum(1 for d in drafts if d["updated_at"].startswith(writing.db.today_str())))
    metric_cols[2].metric("研究任务", research.count_tasks())
    metric_cols[3].metric("历史版本", sum(d["version_count"] for d in drafts))

    _render_generate_section()
    st.divider()
    st.subheader("草稿列表")
    cols = st.columns([1.4, 2.5, 2])
    style_options = ["全部"] + list(writing.STYLE_VERSIONS)
    style_filter = cols[0].selectbox("创作角度筛选", style_options, format_func=lambda key: "全部" if key == "全部" else writing.STYLE_VERSIONS[key], key="writing_filter_style")
    keyword = cols[1].text_input("搜索标题 / 正文 / 核心观点", key="writing_filter_keyword")
    rows = [
        draft
        for draft in writing.list_drafts(keyword=keyword)
        if style_filter == "全部" or draft["version_style"] == style_filter
    ]
    cols[2].caption("草稿只保存人工编辑和确认应用的 AI 修改；预览不会覆盖草稿。")

    if not rows:
        st.info("暂无草稿。可在上方从研究任务生成，或新建空白草稿。")
    else:
        selected_id = st.session_state.get("fmh_writing_draft_id")
        for draft in rows:
            draft_id = draft["id"]
            with st.container(border=True):
                cols2 = st.columns([6, 1.2])
                cols2[0].markdown(
                    f"**#{draft_id} {draft['title']}** 　`{writing.STYLE_VERSIONS.get(draft['version_style'], draft['version_style'])}` · "
                    f"{draft['word_count']} 字 · v{draft['latest_version_no']} · {draft['updated_at']}"
                )
                cols2[0].caption((draft["content"][:120].replace("\n", " ") + ("…" if len(draft["content"]) > 120 else "")) or "（正文为空）")
                cols2[1].button(
                    "查看" if selected_id != draft_id else "正在查看",
                    key=f"writing_open_draft_{draft_id}",
                    on_click=_select_draft,
                    args=(draft_id,),
                    use_container_width=True,
                )

        selected = writing.get_draft(selected_id) if selected_id else None
        if selected_id and selected is None:
            st.session_state.pop("fmh_writing_draft_id", None)
        if selected:
            st.divider()
            _render_draft_detail(selected)
        else:
            st.caption("点击草稿上的「查看」展开编辑、AI 修改与历史版本。")


def render() -> None:
    show_flash()
    st.title("微头条创作")
    st.caption("第三阶段：从研究资料生成微头条草稿，支持 AI 润色/扩写/精简/调整观点/调整风格/重新生成（先预览后确认）与历史版本恢复。")

    ai_tab, legacy_tab = st.tabs(["AI 微头条创作", "第一阶段文章"])
    with ai_tab:
        _render_ai_tab()
    with legacy_tab:
        writing_legacy.render()
