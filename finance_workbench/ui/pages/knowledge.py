"""个人知识库与文章素材中心：个人写作偏好配置、文章素材本地存储（粘贴/链接/TXT/DOCX）、正反案例与修改意见。"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from finance_workbench import config
from finance_workbench.models import feedback_repo, materials_repo, preferences_repo, writing_studio_repo
from finance_workbench.services import material_storage, preference_service, style_learning_service
from finance_workbench.services.material_storage import MaterialStorageError
from finance_workbench.ui.common import set_flash, show_flash


def _render_preferences_tab() -> None:
    st.subheader("个人写作风格与账号定位偏好")
    st.caption("保存后将持久存储在本地 SQLite `writing_preferences` 表中，并在微头条与深度文章生成时自动读取注入。")

    all_prefs = preferences_repo.list_preferences()
    active_pref = preferences_repo.get_active_preference()

    if all_prefs:
        with st.container(border=True):
            c1, c2, c3 = st.columns([3, 1.2, 1.2])
            pref_map = {int(p["id"]): p for p in all_prefs}
            sel_id = c1.selectbox(
                "已保存的写作偏好方案",
                list(pref_map.keys()),
                format_func=lambda pid: (
                    f"{pref_map[pid]['profile_name']}（当前激活生效）"
                    if pref_map[pid]["is_active"]
                    else pref_map[pid]["profile_name"]
                ),
                key="fcp_pref_select_id",
            )
            selected_pref = pref_map[int(sel_id)]
            if c2.button(
                "设为当前激活",
                key="fcp_pref_activate_btn",
                disabled=bool(selected_pref["is_active"]),
                width="stretch",
            ):
                preferences_repo.set_active_preference(int(sel_id))
                set_flash("success", f"已切换激活偏好方案：「{selected_pref['profile_name']}」。")
                st.rerun()
            if c3.button("删除所选方案", key="fcp_pref_delete_btn", width="stretch"):
                preferences_repo.delete_preference(int(sel_id))
                set_flash("info", f"已删除偏好方案：「{selected_pref['profile_name']}」。")
                st.rerun()
    else:
        selected_pref = None

    seed = selected_pref or active_pref or {}
    seed_id = seed.get("id", "new")

    with st.form("fcp_save_preference_form"):
        col1, col2 = st.columns(2)
        profile_name = col1.text_input(
            "偏好方案名称（同名保存即更新，改名保存即新建方案）",
            value=seed.get("profile_name", "今日头条主力财经号"),
            key=f"fcp_pf_name_{seed_id}",
        )
        account_pos = col2.text_input(
            "账号定位",
            value=seed.get("account_positioning", ""),
            placeholder="如：专注A股硬科技、AI与半导体产业链拆解的实战派财经创作者",
            key=f"fcp_pf_pos_{seed_id}",
        )
        col3, col4 = st.columns(2)
        audience = col3.text_input(
            "目标读者画像",
            value=seed.get("target_audience", ""),
            placeholder="如：关注产业趋势与公司基本面的个人投资者、科技从业者",
            key=f"fcp_pf_aud_{seed_id}",
        )
        tone = col4.text_input(
            "人设与表达语气",
            value=seed.get("persona_tone", ""),
            placeholder="如：客观犀利、通俗接地气、不讲官话套话",
            key=f"fcp_pf_tone_{seed_id}",
        )
        default_sectors = [s for s in (seed.get("preferred_sectors") or []) if s in preferences_repo.FOCUS_SECTORS_PRESET]
        sectors = st.multiselect(
            "重点深耕赛道",
            preferences_repo.FOCUS_SECTORS_PRESET,
            default=default_sectors or ["A股市场", "AI产业链", "半导体"],
            key=f"fcp_pf_sectors_{seed_id}",
        )
        style = st.text_area(
            "行文与段落风格偏好",
            value=seed.get("writing_style", ""),
            height=80,
            placeholder="如：短句分段（每段不超过3行），开头第一句直击反差或核心事件，用大白话解释专业术语",
            key=f"fcp_pf_style_{seed_id}",
        )
        structure = st.text_input(
            "文章结构偏好",
            value=seed.get("structure_template", ""),
            placeholder="如：真实新闻切入 → 独立个人判断 → 产业链上下游传导 → 风险提示 → 结尾提问互动",
            key=f"fcp_pf_struct_{seed_id}",
        )
        col5, col6 = st.columns(2)
        citation = col5.text_input(
            "数据引用原则",
            value=seed.get("data_citation_rule", "所有数据必须交代公告或权威媒体来源与报告期，不确定绝不编造"),
            key=f"fcp_pf_cite_{seed_id}",
        )
        ending = col6.text_input(
            "结尾互动设计偏好",
            value=seed.get("ending_style", "用一个贴近读者切身观察的具体问题收尾，引发评论区讨论"),
            key=f"fcp_pf_end_{seed_id}",
        )
        forbidden_str = st.text_input(
            "禁用词 / 反 AI 腔黑名单（逗号分隔）",
            value="，".join(seed.get("forbidden_phrases") or preferences_repo.DEFAULT_FORBIDDEN_PHRASES),
            key=f"fcp_pf_forbid_{seed_id}",
        )
        custom_inst = st.text_area(
            "其他长期个人写作要求（可选）",
            value=seed.get("custom_instructions", ""),
            height=68,
            key=f"fcp_pf_custom_{seed_id}",
        )
        st.markdown("**账号目标与风格偏好**")
        goals = st.multiselect(
            "账号目标",
            preferences_repo.ACCOUNT_GOALS_PRESET,
            default=[g for g in (seed.get("account_goals") or []) if g in preferences_repo.ACCOUNT_GOALS_PRESET],
            key=f"fcp_pf_goals_{seed_id}",
        )
        col7, col8 = st.columns(2)
        liked = col7.text_area("喜欢的写作风格", value=seed.get("liked_styles", ""), height=68, key=f"fcp_pf_liked_{seed_id}")
        disliked = col8.text_area("不喜欢的写作风格", value=seed.get("disliked_styles", ""), height=68, key=f"fcp_pf_disliked_{seed_id}")
        common_structures = st.text_input("常用文章结构", value=seed.get("common_structures", ""), key=f"fcp_pf_common_{seed_id}")
        col9, col10 = st.columns(2)
        title_pref = col9.text_input("标题偏好", value=seed.get("title_preference", ""), key=f"fcp_pf_titlepref_{seed_id}")
        opening_pref = col10.text_input("开头偏好", value=seed.get("opening_preference", ""), key=f"fcp_pf_openpref_{seed_id}")
        set_as_active = st.checkbox("保存后立即设为当前激活生效方案", value=True, key=f"fcp_pf_active_{seed_id}")
        saved = st.form_submit_button("保存个人写作偏好", type="primary", width="stretch", key="fcp_pf_submit")

    if saved:
        try:
            pref_id = preferences_repo.save_preference(
                profile_name=profile_name,
                account_positioning=account_pos,
                target_audience=audience,
                persona_tone=tone,
                writing_style=style,
                preferred_sectors=sectors,
                structure_template=structure,
                forbidden_phrases=forbidden_str,
                data_citation_rule=citation,
                ending_style=ending,
                custom_instructions=custom_inst,
                is_active=bool(set_as_active),
            )
            preferences_repo.update_preference_extras(
                pref_id,
                account_goals=goals,
                liked_styles=liked,
                disliked_styles=disliked,
                common_structures=common_structures,
                title_preference=title_pref,
                opening_preference=opening_pref,
            )
        except ValueError as exc:
            st.error(str(exc))
        else:
            set_flash("success", f"个人写作偏好「{profile_name.strip()}」（#{pref_id}）已保存。")
            st.rerun()

    prompt_preview = preference_service.build_preference_prompt_block()
    if prompt_preview:
        with st.expander("查看当前生效的 AI 写作提示词注入内容预览", expanded=False):
            st.code(prompt_preview, language=None)


def _render_materials_tab() -> None:
    st.subheader("文章素材本地存储库")
    st.caption(
        f"本地文件持久化目录：`{config.MATERIALS_DIR}` · "
        "支持手动粘贴、公开链接读取、TXT/MD 上传与 DOCX 上传（保留原文件 + UTF-8 标准文本 + 数据库索引）。"
    )

    import_mode = st.segmented_control(
        "选择素材入库方式",
        ["手动粘贴正文", "公开文章链接导入", "上传 TXT / DOCX 文件"],
        default="手动粘贴正文",
        key="fcp_mat_mode",
    )

    if import_mode == "手动粘贴正文":
        with st.form("fcp_mat_paste_form"):
            c1, c2, c3 = st.columns([2.5, 1.2, 1.2])
            title = c1.text_input("文章标题（必填）", key="fcp_mp_title")
            platform = c2.selectbox("来源平台", ["今日头条", "微信公众号", "雪球", "华尔街见闻", "财联社", "其他"], key="fcp_mp_plat")
            author = c3.text_input("作者 / 账号名", key="fcp_mp_author")
            c4, c5, c6 = st.columns([2, 1.2, 1.5])
            source_url = c4.text_input("原始链接（可选）", placeholder="https://...", key="fcp_mp_url")
            published_at = c5.text_input("文章发布时间（未知留空）", placeholder="2026-12-23", key="fcp_mp_pub")
            tags = c6.text_input("分类标签（逗号分隔）", placeholder="半导体,爆款样本", key="fcp_mp_tags")
            content = st.text_area("粘贴文章正文（必填）", height=200, key="fcp_mp_content")
            notes = st.text_input("研究备注（可选）", key="fcp_mp_notes")
            sub = st.form_submit_button("保存素材到本地文件与数据库", type="primary", width="stretch", key="fcp_mp_submit")
        if sub:
            try:
                saved_mat = material_storage.save_pasted_material(
                    title=title,
                    content=content,
                    author=author,
                    platform=platform,
                    source_url=source_url,
                    published_at=published_at,
                    tags=tags,
                    notes=notes,
                )
            except (MaterialStorageError, ValueError) as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"文章素材《{saved_mat['title']}》已保存到本地：`{saved_mat['local_file_path']}`")
                st.rerun()

    elif import_mode == "公开文章链接导入":
        with st.form("fcp_mat_url_form"):
            url = st.text_input("公开文章链接（仅读取合法公开页面，遇访问限制自动停止）", placeholder="https://...", key="fcp_mu_url")
            c1, c2, c3 = st.columns(3)
            title = c1.text_input("自定义标题（留空自动提取网页标题）", key="fcp_mu_title")
            platform = c2.selectbox("来源平台", ["今日头条", "微信公众号", "雪球", "财经媒体", "其他"], key="fcp_mu_plat")
            tags = c3.text_input("标签（逗号分隔）", key="fcp_mu_tags")
            notes = st.text_input("研究备注（可选）", key="fcp_mu_notes")
            sub_url = st.form_submit_button("提取公开正文并保存到本地", type="primary", width="stretch", key="fcp_mu_submit")
        if sub_url:
            with st.spinner("正在读取公开页面并写入本地素材库..."):
                try:
                    saved_mat = material_storage.save_url_material(
                        url=url,
                        title=title,
                        platform=platform,
                        tags=tags,
                        notes=notes,
                    )
                except (MaterialStorageError, ValueError) as exc:
                    st.error(str(exc))
                else:
                    set_flash("success", f"已抓取并保存《{saved_mat['title']}》（{saved_mat['word_count']} 字）。")
                    st.rerun()

    else:
        with st.form("fcp_mat_upload_form"):
            uploaded = st.file_uploader(
                "选择本地文章文件（支持 .txt / .md / .docx）",
                type=["txt", "md", "docx"],
                key="fcp_mf_file",
            )
            c1, c2, c3 = st.columns(3)
            title = c1.text_input("素材标题（留空自动使用文件名）", key="fcp_mf_title")
            platform = c2.selectbox("来源平台", ["今日头条", "微信公众号", "雪球", "本地文稿", "其他"], key="fcp_mf_plat")
            author = c3.text_input("作者（可选）", key="fcp_mf_author")
            tags = st.text_input("标签（逗号分隔）", key="fcp_mf_tags")
            sub_file = st.form_submit_button("解析文件并存入本地素材库", type="primary", width="stretch", key="fcp_mf_submit")
        if sub_file:
            if uploaded is None:
                st.error("请先选择一个 .txt、.md 或 .docx 文件。")
            else:
                try:
                    saved_mat = material_storage.save_uploaded_file_material(
                        filename=uploaded.name,
                        raw_bytes=uploaded.getvalue(),
                        title=title,
                        author=author,
                        platform=platform,
                        tags=tags,
                    )
                except (MaterialStorageError, ValueError) as exc:
                    st.error(str(exc))
                else:
                    set_flash("success", f"文件《{uploaded.name}》已解析并保存（#{saved_mat['id']}，{saved_mat['word_count']} 字）。")
                    st.rerun()

    st.divider()
    f1, f2, f3 = st.columns([2.2, 1.2, 1.2])
    kw = f1.text_input("搜索素材标题 / 正文 / 作者 / 标签", key="fcp_mat_search_kw")
    plat_filter = f2.selectbox(
        "平台筛选",
        ["全部", "今日头条", "微信公众号", "雪球", "华尔街见闻", "财联社", "财经媒体", "本地文稿", "其他"],
        key="fcp_mat_filter_plat",
    )
    method_opts = ["全部"] + list(materials_repo.VALID_IMPORT_METHODS)
    method_filter = f3.selectbox(
        "导入方式筛选",
        method_opts,
        format_func=lambda k: "全部" if k == "全部" else materials_repo.IMPORT_METHOD_LABELS.get(k, k),
        key="fcp_mat_filter_method",
    )

    items = materials_repo.list_materials(keyword=kw, platform=plat_filter, import_method=method_filter)
    st.caption(f"当前共检索到 {len(items)} 篇本地素材")

    for item in items:
        mid = int(item["id"])
        with st.container(border=True):
            top = st.columns([5, 1, 1])
            top[0].markdown(
                f"**#{mid} {item['title']}** 　`{item['platform']}` · `{item['import_method_label']}` · `{item['word_count']} 字`"
            )
            local_exists = bool(item["local_file_path"] and Path(item["local_file_path"]).exists())
            file_status = "本地文件正常" if local_exists else "仅数据库副本"
            top[0].caption(
                f"作者：{item['author'] or '未填'} · 发布时间：{item['published_at'] or '未知'} · "
                f"采集时间：{item['collected_at']} · {file_status}"
            )
            if item["tags"]:
                top[0].caption("标签：" + "、".join(item["tags"]))

            view_k = f"fcp_view_mat_{mid}"
            if top[1].button("查看正文", key=f"fcp_btn_view_mat_{mid}", width="stretch"):
                st.session_state[view_k] = not st.session_state.get(view_k, False)
                st.rerun()

            del_k = f"fcp_del_mat_confirm_{mid}"
            if top[2].button("删除", key=f"fcp_btn_del_mat_{mid}", width="stretch"):
                st.session_state[del_k] = True
                st.rerun()

            if st.session_state.get(view_k):
                body_txt = material_storage.read_material_content(mid)
                st.caption(f"本地文件路径：`{item['local_file_path']}` ｜ SHA-256：`{item['content_hash'][:16]}...`")
                st.text_area("素材正文内容", value=body_txt, height=220, disabled=True, key=f"fcp_mat_body_view_{mid}")

            if st.session_state.get(del_k):
                st.warning(f"确认删除文章素材《{item['title']}》及其本地磁盘文件？")
                dc1, dc2 = st.columns(2)
                if dc1.button("确认删除素材", key=f"fcp_yes_del_mat_{mid}", type="primary", width="stretch"):
                    material_storage.delete_material_and_files(mid, remove_files=True)
                    st.session_state.pop(del_k, None)
                    st.session_state.pop(view_k, None)
                    set_flash("info", f"素材 #{mid} 已删除。")
                    st.rerun()
                if dc2.button("取消", key=f"fcp_no_del_mat_{mid}", width="stretch"):
                    st.session_state.pop(del_k, None)
                    st.rerun()


def _render_examples_tab() -> None:
    st.subheader("写作正反案例与人工修改意见沉淀")
    st.caption("记录满意的优秀范文、不满意的反面案例与人工修改心得，自动反哺未来的 AI 创作。")

    with st.expander("添加优秀 / 不满意写作案例", expanded=False):
        with st.form("fcp_add_example_form"):
            c1, c2 = st.columns([2.5, 1.5])
            ex_title = c1.text_input("案例标题", key="fcp_ex_title")
            ex_type = c2.selectbox(
                "案例性质",
                ["positive", "negative"],
                format_func=lambda k: "优秀文章案例（值得学习）" if k == "positive" else "不满意案例（需要避坑）",
                key="fcp_ex_type",
            )
            ex_url = st.text_input("文章链接（可选）", placeholder="https://", key="fcp_ex_url")
            ex_content = st.text_area("文章或片段原文", height=120, key="fcp_ex_content")
            ex_note = st.text_input("亮点总结或问题剖析（将直接注入提示词参考）", key="fcp_ex_note")
            ex_reason = st.text_input("为什么优秀", key="fcp_ex_reason")
            c3, c4 = st.columns(2)
            ex_structure = c3.text_input("文章结构", key="fcp_ex_structure")
            ex_expression = c4.text_input("表达方式", key="fcp_ex_expression")
            ex_types = st.multiselect("适合的内容类型", preferences_repo.APPLICABLE_CONTENT_TYPES, key="fcp_ex_types")
            sub_ex = st.form_submit_button("保存案例到知识库", type="primary", width="stretch", key="fcp_ex_submit")
        if sub_ex:
            try:
                preferences_repo.add_writing_example(
                    title=ex_title,
                    content=ex_content,
                    example_type=ex_type,
                    highlights_or_issues=ex_note,
                    source_url=ex_url,
                    excellent_reason=ex_reason,
                    structure_notes=ex_structure,
                    expression_notes=ex_expression,
                    applicable_types=ex_types,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"已保存写作案例《{ex_title.strip()}》。")
                st.rerun()

    with st.expander("记录一条人工修改意见", expanded=False):
        with st.form("fcp_add_feedback_form"):
            fb_title = st.text_input("关联文章或主题名称", key="fcp_fb_title")
            fb_text = st.text_area("修改意见总结（如：开头太啰嗦，以后直接写业绩变化数字）", height=80, key="fcp_fb_text")
            sub_fb = st.form_submit_button("保存修改意见", type="primary", width="stretch", key="fcp_fb_submit")
        if sub_fb:
            if not fb_text.strip():
                st.error("修改意见内容不能为空。")
            else:
                preferences_repo.add_revision_record(
                    title=fb_title or "日常写作复盘意见",
                    original_content="",
                    user_feedback=fb_text.strip(),
                )
                set_flash("success", "已记录修改意见，将在后续写作中自动提醒模型注意。")
                st.rerun()

    examples = preferences_repo.list_writing_examples()
    if examples:
        st.markdown("#### 已保存案例")
        for ex in examples:
            eid = int(ex["id"])
            badge = ":green-badge[优秀案例]" if ex["example_type"] == "positive" else ":red-badge[避坑案例]"
            with st.container(border=True):
                ec = st.columns([6, 1])
                ec[0].markdown(f"**{ex['title']}** {badge}")
                if ex.get("highlights_or_issues"):
                    ec[0].caption(f"要点：{ex['highlights_or_issues']}")
                details = [
                    f"为什么优秀：{ex['excellent_reason']}" if ex.get("excellent_reason") else "",
                    f"结构：{ex['structure_notes']}" if ex.get("structure_notes") else "",
                    f"表达：{ex['expression_notes']}" if ex.get("expression_notes") else "",
                    f"适合：{'、'.join(ex['applicable_types'])}" if ex.get("applicable_types") else "",
                ]
                if any(details):
                    ec[0].caption("　".join(d for d in details if d))
                if ex.get("source_url"):
                    ec[0].markdown(f"[原文链接]({ex['source_url']})")
                if ec[1].button("删除", key=f"fcp_del_ex_{eid}", width="stretch"):
                    preferences_repo.delete_writing_example(eid)
                    st.rerun()

    revs = preferences_repo.list_revision_records(limit=15)
    if revs:
        st.markdown("#### 最近修改意见记录")
        for rev in revs:
            if rev.get("user_feedback"):
                st.markdown(f"- **{rev['title'] or '未命名'}**（{rev['created_at']}）：{rev['user_feedback']}")


def _render_feedback_tab() -> None:
    st.subheader("AI 分析反馈")
    st.caption("在热点分析和文章拆解详情页提交的反馈会汇总在这里，并自动写入之后的分析提示词。")
    summary = feedback_repo.feedback_summary()
    if summary:
        st.markdown(" ".join(f":blue-badge[{k} × {v}]" for k, v in sorted(summary.items(), key=lambda kv: -kv[1])))
    with st.form("fcp_general_feedback_form", clear_on_submit=True):
        types = st.multiselect("反馈类型", feedback_repo.FEEDBACK_TYPES, key="fcp_gf_types")
        comment = st.text_input("自定义意见", key="fcp_gf_comment")
        if st.form_submit_button("保存一条通用反馈", key="fcp_gf_submit"):
            try:
                feedback_repo.add_feedback("other", 0, types, comment)
            except feedback_repo.FeedbackError as exc:
                st.error(str(exc))
            else:
                set_flash("success", "已保存反馈")
                st.rerun()
    items = feedback_repo.list_feedback(limit=50)
    if not items:
        st.info("还没有反馈记录。")
        return
    for fb in items:
        with st.container(border=True):
            c1, c2 = st.columns([6, 1])
            target = feedback_repo.TARGET_LABELS.get(fb["target_type"], fb["target_type"])
            c1.markdown(
                f"**{target}** #{fb['target_id']} · {fb['created_at']}  \n"
                + " ".join(f":gray-badge[{t}]" for t in fb["feedback_types"])
                + (f"  {fb['comment']}" if fb["comment"] else "")
            )
            if c2.button("删除", key=f"fcp_fb_del_{fb['id']}"):
                feedback_repo.delete_feedback(fb["id"])
                st.rerun()


def _render_style_learning_tab() -> None:
    st.subheader("个人写作风格学习演进（第三阶段）")
    st.caption(
        "系统自动汇总您在每次作品完成后提交的评价反馈、认可优点与禁用表达，在后续相近主题写作时动态读取；"
        "全局写作偏好配置仅在您下方勾选并明确点击确认后才会更新。"
    )
    insights = style_learning_service.summarize_style_learning()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("累计作品反馈", insights["total_feedback_count"])
    c2.metric("标记满意作品", insights["satisfied_count"])
    c3.metric("正向代表案例", insights["positive_case_count"])
    c4.metric("反面避坑样本", insights["negative_case_count"])

    if insights["tag_counts"]:
        st.markdown(
            "**历史反馈标签分布**："
            + " ".join(f":blue-badge[{k} × {v}]" for k, v in insights["tag_counts"].items())
        )

    col_l, col_r = st.columns(2)
    with col_l:
        with st.container(border=True):
            st.markdown("#### 您历史认可的表达亮点")
            if insights["liked_highlights"]:
                for x in insights["liked_highlights"]:
                    st.markdown(f"- {x}")
            else:
                st.caption("暂无记录，可在 AI 写作工作台定稿后提交反馈积累。")
    with col_r:
        with st.container(border=True):
            st.markdown("#### 待审阅同步的风格进化建议")
            if insights["suggested_custom_rules"]:
                for r in insights["suggested_custom_rules"]:
                    st.markdown(f"- {r}")
            else:
                st.caption("提交过不足标签（如缺少产业链分析、文章太像新闻）后将自动提炼针对性规则建议。")

    with st.container(border=True):
        st.markdown("#### 经您确认后写入全局激活写作偏好")
        active_pref = insights.get("active_preference")
        st.caption(
            f"当前激活全局偏好方案：**{active_pref['profile_name'] if active_pref else '（尚未创建，确认后自动初始化默认方案）'}**"
        )
        with st.form("fcp_apply_style_learning_form"):
            pick_forbidden = st.multiselect(
                "勾选要正式加入全局「禁用套话清单」的词句",
                insights["new_forbidden_candidates"],
                default=insights["new_forbidden_candidates"],
                key="fcp_sl_forb",
            )
            default_rule_txt = "\n".join(insights["suggested_custom_rules"][:3])
            rule_txt = st.text_area(
                "勾选/编辑要追加到全局「自定义写作要求」的经验法则",
                value=default_rule_txt,
                height=100,
                key="fcp_sl_rules",
            )
            open_pref = st.text_input(
                "更新偏好的开头方式（留空则保持原设置不变）",
                value=active_pref.get("opening_preference", "") if active_pref else "",
                key="fcp_sl_open",
            )
            confirm_chk = st.checkbox("我已审阅以上调整，确认将其写入我的全局写作偏好配置", value=False, key="fcp_sl_confirm")
            if st.form_submit_button("确认同步至全局写作偏好", type="primary"):
                try:
                    style_learning_service.apply_learned_suggestions_to_global_preference(
                        active_pref["id"] if active_pref else None,
                        user_confirmed=bool(confirm_chk),
                        append_forbidden_phrases=pick_forbidden,
                        append_custom_instructions=rule_txt,
                        opening_preference=open_pref if open_pref.strip() else None,
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc))
                else:
                    set_flash("success", "已按您的确认更新全局写作偏好配置！")
                    st.rerun()

    recent_fbs = writing_studio_repo.list_writing_feedback(limit=20)
    if recent_fbs:
        with st.expander(f"最近作品写作反馈明细（共 {len(recent_fbs)} 条）"):
            for fb in recent_fbs:
                st.markdown(
                    f"- `{fb['created_at']}` · 作品 #{fb.get('generated_article_id') or '-'} · "
                    f"行业 `{fb.get('industry') or '综合'}` · 标签：{'、'.join(fb['feedback_tags']) or '无'} · {fb.get('comment') or ''}"
                )


def render() -> None:
    show_flash()
    st.title("个人写作知识库")
    st.caption("Finance Creator Pro 个人创作资产沉淀中心 · 写作偏好管理、风格学习演进、本地文章素材存储与案例库。")

    m1, m2, m3 = st.columns(3)
    active_p = preferences_repo.get_active_preference()
    m1.metric("当前激活写作偏好", active_p["profile_name"] if active_p else "未配置")
    m2.metric("本地存储文章素材", materials_repo.count_materials())
    m3.metric("知识库正反案例", len(preferences_repo.list_writing_examples()))

    t1, t2, t3, t4, t5 = st.tabs(
        ["账号定位与写作偏好", "个人风格学习演进", "优秀案例与修改意见", "AI 分析反馈", "文章素材本地存储"]
    )
    with t1:
        _render_preferences_tab()
    with t2:
        _render_style_learning_tab()
    with t3:
        _render_examples_tab()
    with t4:
        _render_feedback_tab()
    with t5:
        _render_materials_tab()
