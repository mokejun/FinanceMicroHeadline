"""AI 智能写作工作台（第三阶段核心创作中心：模块一至模块十全链路工作台）。

采用专业、简洁的 Mac 桌面财经创作工作台设计（非聊天窗口）：
顶部常驻项目态势栏 + 8 步分阶段创作面板 + SQLite 会话草稿自动保存恢复 + 完整任务追踪与重试。
"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import (
    companies,
    hot_topics_repo,
    industry_repo,
    materials_repo,
    preferences_repo,
    writing_studio_repo,
)
from finance_workbench.services import (
    article_diagnosis_service,
    article_generator,
    article_optimizer,
    fact_check_service,
    material_integrator,
    opinion_engine,
    outline_engine,
    style_learning_service,
    title_opening_optimizer,
    works_export_service,
    writing_strategies,
)
from finance_workbench.ui.ai_status import show_task_model
from finance_workbench.ui.common import bullet_list, go_to, publish_time_badge, set_flash, show_flash
from finance_workbench.ui.pages import article_diagnosis, factcheck

CORE_INDUSTRY_PRESETS: list[str] = [
    "A股",
    "半导体",
    "AI",
    "AI算力",
    "光通信",
    "存储芯片",
    "机器人",
    "商业航天",
    "新能源",
    "医药",
    "AI制药",
    "汽车产业链",
    "消费",
    "宏观经济",
]

STUDIO_STEPS: list[str] = [
    "1. 立项与类型",
    "2. 素材整合",
    "3. 观点引擎",
    "4. 文章大纲",
    "5. 文章生成与对比",
    "6. 编辑与段落重写",
    "7. 标题开头与优化",
    "8. 核查·诊断·保存",
]

_ROLE_BADGE = {
    "fact": ":green-badge[事实素材（支撑论据）]",
    "opinion": ":blue-badge[观点素材（启发分析）]",
    "style_case": ":violet-badge[案例素材（仅学结构禁抄）]",
}


def _all_industry_options() -> list[str]:
    dynamic = industry_repo.category_names(enabled_only=False)
    return list(dict.fromkeys([*CORE_INDUSTRY_PRESETS, *dynamic]))


def _bootstrap_from_incoming_jump() -> None:
    """支持从财经热点雷达或爆款文章研究中心一键带素材进入写作工作台。"""
    incoming_topic_id = st.session_state.pop("fcp_writing_init_topic_id", None)
    incoming_art_id = st.session_state.pop("fcp_writing_init_article_id", None)
    if incoming_topic_id:
        topic = hot_topics_repo.get_hot_topic(int(incoming_topic_id))
        if topic:
            ind = (topic.get("industries") or ["A股"])[0]
            proj = writing_studio_repo.create_project(
                title=f"热点深评：{topic['title'][:36]}",
                article_type="viewpoint_micro",
                industry=ind,
                theme_input=topic["title"],
                hot_topic_id=int(topic["id"]),
            )
            material_integrator.auto_associate_materials(proj["id"])
            st.session_state["fcp_writing_project_id"] = proj["id"]
            st.session_state["fcp_studio_step"] = "2. 素材整合"
            set_flash("success", f"已基于热点《{topic['title'][:28]}》创建创作项目并自动关联研究素材。")
    elif incoming_art_id:
        mat = materials_repo.get_material(int(incoming_art_id))
        if mat:
            proj = writing_studio_repo.create_project(
                title=f"延伸创作：{mat['title'][:36]}",
                article_type="viewpoint_micro",
                industry=mat.get("industry") or "A股",
                theme_input=mat["title"],
                related_article_ids=[int(mat["id"])],
            )
            material_integrator.auto_associate_materials(proj["id"])
            st.session_state["fcp_writing_project_id"] = proj["id"]
            st.session_state["fcp_studio_step"] = "2. 素材整合"
            set_flash("success", f"已关联研究文章《{mat['title'][:28]}》创建创作项目。")


def _resolve_active_project() -> dict | None:
    projects = writing_studio_repo.list_projects(limit=80)
    if not projects:
        return None
    cur_pid = st.session_state.get("fcp_writing_project_id")
    valid_ids = [int(p["id"]) for p in projects]
    if cur_pid and int(cur_pid) in valid_ids:
        return writing_studio_repo.get_project(int(cur_pid))
    st.session_state["fcp_writing_project_id"] = valid_ids[0]
    return writing_studio_repo.get_project(valid_ids[0])


def _resolve_active_article(proj: dict) -> dict | None:
    explicit_aid = st.session_state.get("fcp_writing_active_article_id")
    if explicit_aid:
        art = writing_studio_repo.get_generated_article(int(explicit_aid))
        if art and art.get("project_id") == proj["id"]:
            return art
    if proj.get("active_article_id"):
        art = writing_studio_repo.get_generated_article(int(proj["active_article_id"]))
        if art:
            return art
    arts, _ = writing_studio_repo.list_generated_articles(project_id=proj["id"], limit=1)
    return arts[0] if arts else None


def _switch_step(step_name: str) -> None:
    st.session_state["fcp_studio_step"] = step_name
    st.rerun()


def render() -> None:
    show_flash()
    _bootstrap_from_incoming_jump()

    st.title("AI 智能写作工作台")
    st.caption(
        "从真实财经热点与研究资料出发 → 提炼独立观点 → 拆解产业链传导 → 生成多风格版本 → 12项事实核查与8维质量诊断"
    )

    projects = writing_studio_repo.list_projects(limit=80)
    top_c1, top_c2, top_c3 = st.columns([3.4, 1.3, 1.3], vertical_alignment="bottom")
    if projects:
        pmap = {int(p["id"]): p for p in projects}
        p_ids = list(pmap.keys())
        cur_pid = st.session_state.get("fcp_writing_project_id")
        idx = p_ids.index(int(cur_pid)) if cur_pid and int(cur_pid) in p_ids else 0
        picked_pid = top_c1.selectbox(
            "当前创作项目（关闭或刷新页面后自动恢复未完成进度）",
            p_ids,
            index=idx,
            format_func=lambda pid: (
                f"#{pid} {pmap[pid]['title'][:36]} · {pmap[pid]['article_type_label']} · {pmap[pid].get('industry') or '未设行业'}"
            ),
            key="fcp_studio_proj_picker",
        )
        if picked_pid != cur_pid:
            st.session_state["fcp_writing_project_id"] = picked_pid
            st.session_state.pop("fcp_writing_active_article_id", None)
            st.rerun()
    else:
        top_c1.info("欢迎进入 AI 智能写作中心！请先在下方创建您的第一个财经创作项目。")

    if top_c2.button("＋ 新建空白创作项目", key="studio_quick_new_btn", width="stretch"):
        st.session_state["fcp_studio_create_mode"] = True
        st.session_state["fcp_studio_step"] = "1. 立项与类型"
        st.rerun()
    if top_c3.button("打开作品管理中心", key="studio_goto_works_btn", width="stretch"):
        go_to("works_center")

    proj = _resolve_active_project()
    if proj is None or st.session_state.get("fcp_studio_create_mode"):
        _render_create_project_panel(has_existing=proj is not None)
        return

    active_art = _resolve_active_article(proj)
    _render_studio_status_bar(proj, active_art)

    cur_step = st.session_state.get("fcp_studio_step", "1. 立项与类型")
    if cur_step not in STUDIO_STEPS:
        cur_step = "1. 立项与类型"
    chosen_step = st.segmented_control(
        "创作阶段导航",
        options=STUDIO_STEPS,
        default=cur_step,
        key="fcp_studio_step_ctrl",
    ) or cur_step
    if chosen_step != cur_step:
        st.session_state["fcp_studio_step"] = chosen_step
        cur_step = chosen_step

    st.divider()
    if cur_step == "1. 立项与类型":
        _render_step1_setup(proj)
    elif cur_step == "2. 素材整合":
        _render_step2_materials(proj)
    elif cur_step == "3. 观点引擎":
        _render_step3_opinions(proj)
    elif cur_step == "4. 文章大纲":
        _render_step4_outline(proj)
    elif cur_step == "5. 文章生成与对比":
        _render_step5_generation(proj, active_art)
    elif cur_step == "6. 编辑与段落重写":
        _render_step6_editor(proj, active_art)
    elif cur_step == "7. 标题开头与优化":
        _render_step7_title_and_optimizer(proj, active_art)
    elif cur_step == "8. 核查·诊断·保存":
        _render_step8_audit_and_save(proj, active_art)


def _render_studio_status_bar(proj: dict, active_art: dict | None) -> None:
    """工作台顶部态势总览：一目了然展示主题、类型、素材、核心观点、版本、质量与保存/执行状态。"""
    pid = int(proj["id"])
    mats = writing_studio_repo.list_materials(pid, enabled_only=True)
    fact_n = sum(1 for m in mats if m["material_role"] == "fact")
    op_n = sum(1 for m in mats if m["material_role"] == "opinion")
    case_n = sum(1 for m in mats if m["material_role"] == "style_case")

    opinions = writing_studio_repo.list_opinions(pid)
    sel_op = next((o for o in opinions if o.get("is_selected")), None)
    sess = writing_studio_repo.get_or_create_session(pid)
    logs = writing_studio_repo.list_task_logs(project_id=pid, limit=3)
    latest_log = logs[0] if logs else None

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([2.2, 1.8, 2.2, 1.8])
        c1.markdown(
            f"**创作主题**：{proj.get('theme_input') or proj['title']}  \n"
            f"**创作类型**：`:violet-badge[{proj['article_type_label']}]` · **行业**：`:blue-badge[{proj.get('industry') or '综合财经'}]`"
        )
        c2.markdown(
            f"**已启用素材**：共 **{len(mats)}** 条  \n"
            f":green-badge[事实 {fact_n}] :blue-badge[观点 {op_n}] :violet-badge[案例 {case_n}]"
        )
        if sel_op:
            c3.markdown(
                f"**已确认观点**：:green-badge[已锁定]  \n{sel_op['title'][:42]}"
            )
        else:
            c3.markdown("**已确认观点**：:orange-badge[待在「3. 观点引擎」确认]")

        if active_art:
            q_str = f"参考分 `{active_art['quality_score']:.1f}`" if active_art.get("quality_score") is not None else "待诊断"
            fc_str = active_art.get("fact_check_status") or "待核查"
            c4.markdown(
                f"**当前主稿**：`v{active_art['version_no']}`（{active_art['word_count']}字 · {active_art['publish_status_label']}）  \n"
                f"**质量/核查**：{q_str} · `{fc_str}` · 已保存 `{active_art['updated_at'][11:19]}`"
            )
        else:
            c4.markdown(
                f"**当前主稿**：尚未生成正文  \n**项目自动保存**：`{proj['updated_at'][11:19]}`"
            )

        # 任务状态与取消/失败提示条
        if latest_log:
            st_col1, st_col2 = st.columns([4.5, 1.5], vertical_alignment="center")
            status_map = {
                "running": ":blue-badge[AI执行中]",
                "success": ":green-badge[最近AI任务完成]",
                "failed": ":red-badge[最近AI任务失败（可在对应步骤直接点击重试）]",
                "cancelled": ":orange-badge[已取消]",
            }
            badge = status_map.get(latest_log["status"], f":gray-badge[{latest_log['status']}]")
            detail = latest_log.get("output_summary") or latest_log.get("error_message") or latest_log.get("input_summary") or ""
            st_col1.caption(
                f"{badge} 步骤 `{latest_log['step_name']}` · 模型 `{latest_log.get('model_name') or '-'}` · {detail[:90]}"
            )
            if sess.get("cancel_requested"):
                if st_col2.button("清除取消标记并恢复执行", key=f"studio_clr_cancel_{pid}", width="stretch"):
                    writing_studio_repo.update_session(pid, cancel_requested=False)
                    st.rerun()
            elif latest_log["status"] == "running":
                if st_col2.button("请求中断任务", key=f"studio_req_cancel_{pid}", width="stretch"):
                    writing_studio_repo.update_session(pid, cancel_requested=True)
                    set_flash("warning", "已发出中断指令，当前阶段完成后将立即停止后续生成并保留已有中间成果。")
                    st.rerun()


def _render_create_project_panel(*, has_existing: bool) -> None:
    st.subheader("新建财经创作项目")
    topics_rows, _ = hot_topics_repo.list_hot_topics(limit=80)
    art_rows = materials_repo.list_materials()[:80]
    industries = _all_industry_options()

    with st.form("studio_new_project_form"):
        c1, c2 = st.columns([2, 1])
        title = c1.text_input("项目名称 / 创作主题", placeholder="例如：从北美云厂商资本开支看1.6T光模块上下游分化", key="np_title")
        atype = c2.selectbox(
            "选择创作类型（不同体裁启用专属写作策略）",
            list(writing_studio_repo.ARTICLE_TYPES.keys()),
            format_func=writing_studio_repo.ARTICLE_TYPES.get,
            key="np_atype",
        )
        c3, c4 = st.columns([1.2, 1.8])
        industry = c3.selectbox("所属行业领域", industries, key="np_ind")
        custom_ind = c4.text_input("或直接输入新行业分类（自动加入可扩展行业库）", placeholder="如：固态电池 / 低空经济 / 量子计算", key="np_new_ind")

        theme_input = st.text_area(
            "核心事件背景或您的初步思考（支持一句话切入或详细线索）",
            height=90,
            placeholder="输入您想分析的财经新闻、市场现象、产业逻辑或投资者真实痛点...",
            key="np_theme",
        )
        topic_opts = [0] + [int(t["id"]) for t in topics_rows]
        topic_labels = {0: "（不关联热点，纯手动/自由选题）", **{int(t["id"]): f"#{t['id']} {t['title'][:52]}" for t in topics_rows}}
        picked_topic = st.selectbox("关联第二阶段「财经热点雷达」热点（可选）", topic_opts, format_func=topic_labels.get, key="np_topic")

        art_map = {int(a["id"]): f"#{a['id']} 《{a['title'][:45]}》（{a.get('industry') or '综合'}）" for a in art_rows}
        picked_arts = st.multiselect("关联第二阶段「研究资料库」文章（可选）", list(art_map.keys()), format_func=art_map.get, key="np_arts")

        auto_link = st.checkbox("创建后自动检索并关联匹配的热点原文、爆款拆解、上市公司卡片与优秀案例", value=True, key="np_autolink")
        b1, b2 = st.columns([1.6, 1.2])
        submitted = b1.form_submit_button("创建项目并进入工作台", type="primary")
        cancelled = b2.form_submit_button("返回已有项目") if has_existing else False

    if cancelled:
        st.session_state.pop("fcp_studio_create_mode", None)
        st.rerun()

    if submitted:
        if not title.strip() and not theme_input.strip():
            st.error("请至少填写创作主题或核心事件背景。")
            return
        final_ind = custom_ind.strip() or industry
        if custom_ind.strip() and custom_ind.strip() not in industries:
            try:
                industry_repo.add_category(custom_ind.strip(), custom_ind.strip())
            except Exception:  # noqa: BLE001
                pass
        proj = writing_studio_repo.create_project(
            title=title.strip() or theme_input.strip()[:40],
            article_type=atype,
            industry=final_ind,
            theme_input=theme_input.strip() or title.strip(),
            hot_topic_id=int(picked_topic) if picked_topic else None,
            related_article_ids=[int(x) for x in picked_arts],
        )
        if auto_link:
            material_integrator.auto_associate_materials(proj["id"])
        st.session_state.pop("fcp_studio_create_mode", None)
        st.session_state["fcp_writing_project_id"] = proj["id"]
        st.session_state.pop("fcp_writing_active_article_id", None)
        st.session_state["fcp_studio_step"] = "2. 素材整合"
        set_flash("success", f"已创建创作项目 #{proj['id']}《{proj['title']}》。")
        st.rerun()


def _render_step1_setup(proj: dict) -> None:
    pid = int(proj["id"])
    st.subheader("步骤一：创作类型、主题定位与篇幅策略")

    strat = writing_strategies.get_strategy(proj["article_type"])
    with st.container(border=True):
        st.markdown(f"#### 当前创作策略：{strat['label']}")
        st.caption(strat["positioning"])
        sc1, sc2 = st.columns(2)
        with sc1:
            st.markdown("**核心写作要求**")
            bullet_list(strat.get("must_have", [])[:5])
        with sc2:
            st.markdown("**反模板与防套话红线**")
            bullet_list(strat["taboos"][:5])

    topics_rows, _ = hot_topics_repo.list_hot_topics(limit=100)
    art_rows = materials_repo.list_materials()[:100]
    industries = _all_industry_options()
    if proj.get("industry") and proj["industry"] not in industries:
        industries.insert(0, proj["industry"])

    with st.form(f"step1_edit_proj_{pid}"):
        c1, c2, c3 = st.columns([2.2, 1.4, 1.4])
        new_title = c1.text_input("项目标题", value=proj["title"], key=f"s1_title_{pid}")
        type_keys = list(writing_studio_repo.ARTICLE_TYPES.keys())
        new_type = c2.selectbox(
            "创作类型",
            type_keys,
            index=type_keys.index(proj["article_type"]) if proj["article_type"] in type_keys else 0,
            format_func=writing_studio_repo.ARTICLE_TYPES.get,
            key=f"s1_type_{pid}",
        )
        new_ind = c3.selectbox(
            "所属行业",
            industries,
            index=industries.index(proj["industry"]) if proj.get("industry") in industries else 0,
            key=f"s1_ind_{pid}",
        )
        ext_ind = st.text_input("扩展新行业分类（选填，填写后自动存入行业库并应用）", key=f"s1_ext_ind_{pid}")

        new_theme = st.text_area("创作主题与背景描述", value=proj.get("theme_input") or "", height=100, key=f"s1_theme_{pid}")

        presets = (
            writing_studio_repo.LENGTH_PRESETS_DEEP
            if new_type == "deep_article"
            else writing_studio_repo.LENGTH_PRESETS_MICRO
        )
        p_keys = list(presets.keys())
        cur_preset = proj.get("length_preset") if proj.get("length_preset") in p_keys else "medium"
        lc1, lc2 = st.columns(2)
        new_preset = lc1.selectbox(
            "篇幅档位",
            p_keys,
            index=p_keys.index(cur_preset),
            format_func=lambda k: presets[k][0],
            key=f"s1_preset_{pid}",
        )
        new_len = lc2.number_input(
            "自定义目标字数",
            min_value=150,
            max_value=8000,
            value=int(proj.get("target_length") or presets[cur_preset][1]),
            step=50,
            key=f"s1_len_{pid}",
        )

        topic_opts = [0] + [int(t["id"]) for t in topics_rows]
        cur_tid = int(proj["hot_topic_id"]) if proj.get("hot_topic_id") else 0
        if cur_tid and cur_tid not in topic_opts:
            t_extra = hot_topics_repo.get_hot_topic(cur_tid)
            if t_extra:
                topics_rows.insert(0, t_extra)
                topic_opts.insert(1, cur_tid)
        t_labels = {0: "（未关联热点）", **{int(t["id"]): f"#{t['id']} {t['title'][:55]}" for t in topics_rows}}
        sel_tid = st.selectbox(
            "关联财经热点",
            topic_opts,
            index=topic_opts.index(cur_tid) if cur_tid in topic_opts else 0,
            format_func=t_labels.get,
            key=f"s1_tid_{pid}",
        )

        art_map = {int(a["id"]): f"#{a['id']} 《{a['title'][:45]}》" for a in art_rows}
        default_aids = [int(x) for x in (proj.get("related_article_ids") or []) if int(x) in art_map]
        sel_aids = st.multiselect("关联研究资料库文章", list(art_map.keys()), default=default_aids, format_func=art_map.get, key=f"s1_aids_{pid}")
        style_notes = st.text_input("本篇特定语气或补充要求（选填）", value=proj.get("style_notes") or "", key=f"s1_snotes_{pid}")

        if st.form_submit_button("保存项目设置并同步关联素材", type="primary"):
            final_industry = ext_ind.strip() or new_ind
            if ext_ind.strip() and ext_ind.strip() not in industries:
                try:
                    industry_repo.add_category(ext_ind.strip(), ext_ind.strip())
                except Exception:  # noqa: BLE001
                    pass
            writing_studio_repo.update_project(
                pid,
                title=new_title.strip() or proj["title"],
                article_type=new_type,
                industry=final_industry,
                theme_input=new_theme.strip(),
                length_preset=new_preset,
                target_length=int(new_len),
                hot_topic_id=int(sel_tid) if sel_tid else None,
                related_article_ids=[int(x) for x in sel_aids],
                style_notes=style_notes.strip(),
            )
            if sel_tid:
                material_integrator.add_hot_topic_materials(pid, int(sel_tid))
            for aid in sel_aids:
                material_integrator.add_research_article_materials(pid, int(aid))
            set_flash("success", "项目设置与关联源已保存。")
            _switch_step("2. 素材整合")


def _render_step2_materials(proj: dict) -> None:
    pid = int(proj["id"])
    st.subheader("步骤二：创作素材整合与分类管理")
    st.caption(
        "严格区分「事实素材（支撑文章论据）」与「观点素材（启发分析视角）」，「优秀文章案例」仅注入结构与表达方法，绝不复制内容。"
    )

    b1, b2, b3 = st.columns([1.8, 1.8, 1.8])
    if b1.button("一键自动关联匹配研究资料", type="primary", key=f"s2_auto_{pid}", width="stretch"):
        res = material_integrator.auto_associate_materials(pid)
        cnts = res.get("counts") or {}
        set_flash(
            "success",
            f"自动关联完成：事实素材 {cnts.get('fact', 0)} 条、观点素材 {cnts.get('opinion', 0)} 条、"
            f"优秀案例方法 {cnts.get('style_case', 0)} 条（当前共启用 {res.get('total_enabled', 0)} 条素材）。",
        )
        st.rerun()

    ai_ok, _ = show_task_model("material_synthesis"), None
    if b2.button("AI 梳理多源素材脉络与待补数据", disabled=not ai_ok, key=f"s2_synth_{pid}", width="stretch"):
        with st.spinner("正在梳理已关联事实与观点分歧..."):
            try:
                syn = material_integrator.synthesize_materials_with_ai(pid)
            except Exception as exc:  # noqa: BLE001
                st.error(f"素材梳理失败：{exc}")
            else:
                st.session_state[f"s2_syn_res_{pid}"] = syn

    if b3.button("下一步：进入观点引擎 →", key=f"s2_next_{pid}", width="stretch"):
        _switch_step("3. 观点引擎")

    syn_res = st.session_state.get(f"s2_syn_res_{pid}")
    if syn_res:
        with st.container(border=True):
            st.markdown("#### AI 多源素材脉络梳理")
            if syn_res.get("event_timeline"):
                st.markdown("**关键事实时间线**")
                bullet_list([f"{x.get('time', '')}：{x.get('fact', '')}（来源：{x.get('source', '')}）" for x in syn_res["event_timeline"] if isinstance(x, dict)])
            if syn_res.get("missing_evidence"):
                st.warning("待补充核实的信息缺口：" + "；".join(str(x) for x in syn_res["missing_evidence"]), title="证据缺口提示")

    with st.expander("手动添加外部素材 / 关联本地上市公司研究卡片"):
        mc1, mc2 = st.columns([2, 1])
        with mc1:
            with st.form(f"s2_manual_mat_{pid}", clear_on_submit=True):
                m_title = st.text_input("素材标题", key=f"s2_mt_{pid}")
                r_col, rel_col = st.columns(2)
                m_role = r_col.selectbox(
                    "素材性质（决定在写作中的用途）",
                    list(writing_studio_repo.MATERIAL_ROLES.keys()),
                    format_func=writing_studio_repo.MATERIAL_ROLES.get,
                    key=f"s2_mr_{pid}",
                )
                m_rel = rel_col.selectbox(
                    "来源可靠性评估",
                    ["A", "B", "C", "D"],
                    format_func={"A": "A级（官方公告/权威财报）", "B": "B级（主流财经媒体）", "C": "C级（行业评论分析）", "D": "D级（待核实传闻）"}.get,
                    key=f"s2_mrel_{pid}",
                )
                s_col, t_col = st.columns(2)
                m_src = s_col.text_input("来源名称", placeholder="如：上交所公告 / 财联社", key=f"s2_msrc_{pid}")
                m_pub = t_col.text_input("发布时间", placeholder="如：2026-12-24 09:00", key=f"s2_mpub_{pid}")
                m_body = st.text_area("素材内容原文或核心数据摘录", height=120, key=f"s2_mbody_{pid}")
                if st.form_submit_button("加入当前创作项目"):
                    if not m_title.strip() or not m_body.strip():
                        st.error("请填写素材标题与内容。")
                    else:
                        writing_studio_repo.add_material(
                            project_id=pid,
                            source_type="manual",
                            material_role=m_role,
                            title=m_title.strip(),
                            summary=m_body.strip()[:200],
                            content_excerpt=m_body.strip()[:500],
                            full_content=m_body.strip(),
                            source_name=m_src.strip(),
                            published_at=m_pub.strip(),
                            reliability_grade=m_rel,
                        )
                        set_flash("success", "已添加手动素材。")
                        st.rerun()
        with mc2:
            comps = companies.list_companies()
            if comps:
                cmap = {int(c["id"]): f"{c['name']} ({c.get('stock_code') or '无代码'})" for c in comps}
                picked_cid = st.selectbox("从上市公司库添加档案", list(cmap.keys()), format_func=cmap.get, key=f"s2_comp_{pid}")
                if st.button("关联该公司公开研究卡片", key=f"s2_add_comp_{pid}", width="stretch"):
                    material_integrator.add_company_material(pid, int(picked_cid))
                    set_flash("success", f"已关联公司研究卡片：{cmap[picked_cid]}")
                    st.rerun()
            else:
                st.caption("本地上市公司库暂无卡片，可在「上市公司研究」中建立。")

    mats = writing_studio_repo.list_materials(pid, enabled_only=False)
    if not mats:
        st.info("当前项目尚未关联素材，建议点击上方「一键自动关联匹配研究资料」或手动录入事实依据。")
        return

    st.markdown(f"#### 当前项目素材池（共 {len(mats)} 条）")
    for m in mats:
        mid = int(m["id"])
        role_badge = _ROLE_BADGE.get(m["material_role"], m["material_role"])
        en_badge = ":green-badge[已启用]" if m["is_enabled"] else ":gray-badge[已停用]"
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([3.8, 1.3, 0.9, 0.8], vertical_alignment="center")
            c1.markdown(f"**{m['title']}** 　{role_badge} {en_badge}")
            c1.caption(
                f"来源：{m.get('source_name') or '未注明'} · {publish_time_badge(m.get('published_at') or '')} "
                f"· 可靠性等级：`{m.get('reliability_grade') or 'B'}`"
            )
            role_keys = list(writing_studio_repo.MATERIAL_ROLES.keys())
            new_role = c2.selectbox(
                "调整素材角色",
                role_keys,
                index=role_keys.index(m["material_role"]) if m["material_role"] in role_keys else 0,
                format_func=lambda r: {"fact": "事实素材", "opinion": "观点素材", "style_case": "案例素材"}[r],
                key=f"s2_role_{mid}",
                label_visibility="collapsed",
            )
            if new_role != m["material_role"]:
                writing_studio_repo.update_material_role(mid, new_role)
                st.rerun()
            if c3.button("停用" if m["is_enabled"] else "启用", key=f"s2_tog_{mid}", width="stretch"):
                writing_studio_repo.set_material_enabled(mid, not bool(m["is_enabled"]))
                st.rerun()
            if c4.button("移除", key=f"s2_del_{mid}", width="stretch"):
                writing_studio_repo.delete_material(mid)
                st.rerun()
            with st.expander("查看素材原文 / 结构摘要"):
                st.text(m.get("full_content") or m.get("content_excerpt") or m.get("summary") or "（无内容）")


def _render_step3_opinions(proj: dict) -> None:
    pid = int(proj["id"])
    st.subheader("步骤三：观点引擎（先立独立观点，再动笔写正文）")
    st.caption(
        "系统在生成正文前先完成 7 项深度问题剖析，提出至少 5 个差异化观点方向并按 7 维权重辅助评分；"
        "您可以任选其一并自由修改，确认观点后才进入大纲与正文生成。"
    )

    ai_ok = show_task_model("opinion_extraction")
    b1, b2 = st.columns([2.2, 2.2])
    if b1.button("AI 提炼 5+ 多角度观点并执行 7 维评分", type="primary", disabled=not ai_ok, key=f"s3_gen_{pid}", width="stretch"):
        with st.spinner("正在执行两阶段观点提炼与 7 维独立性/信息增量评分..."):
            try:
                res = opinion_engine.generate_opinions_for_project(pid)
            except Exception as exc:  # noqa: BLE001
                st.error(f"观点提炼失败：{exc}")
            else:
                st.session_state[f"s3_extraction_{pid}"] = res["extraction"]
                set_flash("success", f"成功生成 {len(res['opinions'])} 个差异化观点方向并完成评分。")
                st.rerun()

    sess = writing_studio_repo.get_or_create_session(pid)
    extraction = st.session_state.get(f"s3_extraction_{pid}") or (sess.get("intermediate") or {}).get("latest_extraction")
    if extraction and isinstance(extraction, dict):
        with st.expander("展开查看 7 项事件深度剖析（被普通新闻忽略的地方与核心研究问题）", expanded=True):
            st.markdown(f"**1. 最值得关注的地方**：{extraction.get('most_noteworthy') or '-'}")
            ec1, ec2 = st.columns(2)
            with ec1:
                st.markdown("**2. 普通新闻容易忽略的地方**")
                bullet_list(extraction.get("overlooked_by_news"))
                st.markdown("**3. 背后真正值得研究的问题**")
                bullet_list(extraction.get("core_research_questions"))
                st.markdown("**4. 可形成的独立判断**")
                bullet_list(extraction.get("independent_judgments"))
            with ec2:
                st.markdown("**5. 具有讨论价值的角度**")
                bullet_list(extraction.get("discussion_angles"))
                st.markdown("**6. 具有产业研究价值的角度**")
                bullet_list(extraction.get("industry_research_angles"))
                st.markdown("**7. 具有普通读者共情价值的角度**")
                bullet_list(extraction.get("reader_empathy_angles"))

    with st.expander("不依赖 AI，直接手动撰写我的独立核心观点"):
        with st.form(f"s3_manual_op_{pid}", clear_on_submit=True):
            mo_title = st.text_input("核心观点标题", placeholder="一句话亮明您的独立判断", key=f"s3_mot_{pid}")
            mo_judg = st.text_area("核心判断与边界条件", height=80, key=f"s3_moj_{pid}")
            mo_fact = st.text_input("事实依据", key=f"s3_mof_{pid}")
            mo_logic = st.text_area("分析逻辑（为什么会出现这种变化/谁真正受益）", height=80, key=f"s3_mol_{pid}")
            if st.form_submit_button("保存并设为当前确认观点"):
                if not mo_title.strip() or not mo_judg.strip():
                    st.error("请填写观点标题与核心判断。")
                else:
                    writing_studio_repo.create_manual_opinion(
                        pid,
                        title=mo_title.strip(),
                        core_judgment=mo_judg.strip(),
                        fact_basis=mo_fact.strip(),
                        analysis_logic=mo_logic.strip(),
                        select_now=True,
                    )
                    set_flash("success", "已保存并确认您的手动独立观点！")
                    st.rerun()

    opinions = writing_studio_repo.list_opinions(pid)
    if not opinions:
        st.info("尚未生成候选观点。请点击上方按钮让 AI 提炼，或展开手动录入您的观点。")
        return

    st.caption(f"ℹ️ {opinion_engine.SCORE_DISCLAIMER}")
    for op in opinions:
        oid = int(op["id"])
        is_sel = bool(op.get("is_selected"))
        border_tag = ":green-badge[✅ 当前已确认采用]" if is_sel else f":blue-badge[{op.get('direction_type') or '候选方向'}]"
        with st.container(border=True):
            hc1, hc2 = st.columns([4.2, 1.4], vertical_alignment="center")
            hc1.markdown(f"#### {op['title']} 　{border_tag} 　**综合辅助分：`{float(op.get('weighted_score') or 0):.1f}`**")
            if is_sel:
                next_target = "4. 文章大纲" if proj["article_type"] == "deep_article" else "5. 文章生成与对比"
                if hc2.button(f"进入 {next_target} →", type="primary", key=f"s3_go_{oid}", width="stretch"):
                    _switch_step(next_target)
            else:
                if hc2.button("选定此观点为主立意", key=f"s3_pick_{oid}", width="stretch"):
                    writing_studio_repo.select_opinion(pid, oid)
                    set_flash("success", f"已选定核心观点：《{op['title'][:28]}》，可进一步微调或直接生成文章。")
                    st.rerun()

            st.markdown(f"- **核心判断**：{op['core_judgment']}")
            st.markdown(f"- **事实依据**：{op.get('fact_basis') or '待补充'} 　｜　**内容价值**：{op.get('content_value') or '-'}")
            st.markdown(f"- **分析逻辑**：{op.get('analysis_logic') or '-'}")
            if op.get("to_verify"):
                st.caption("待核实信息：" + "；".join(str(x) for x in op["to_verify"]))

            with st.expander("查看 7 维评分理由 / 手动编辑打磨此观点"):
                raw_scores = op.get("scores") or {}
                dims = raw_scores.get("dimensions") if isinstance(raw_scores.get("dimensions"), dict) else raw_scores
                if dims:
                    d_rows = [
                        {
                            "评价维度": label,
                            "权重": f"{int(w * 100)}%",
                            "得分": (dims.get(k) or {}).get("score", "-"),
                            "评分理由": (dims.get(k) or {}).get("reason", ""),
                        }
                        for k, label, w in opinion_engine.OPINION_SCORE_DIMENSIONS
                        if k in dims
                    ]
                    if d_rows:
                        st.dataframe(d_rows, hide_index=True, alt=f"观点{oid}七维评分明细")

                with st.form(f"s3_edit_op_{oid}"):
                    e_title = st.text_input("修改观点标题", value=op["title"], key=f"s3_et_{oid}")
                    e_judg = st.text_area("修改核心判断", value=op["core_judgment"], height=75, key=f"s3_ej_{oid}")
                    e_logic = st.text_area("修改分析逻辑", value=op.get("analysis_logic") or "", height=75, key=f"s3_el_{oid}")
                    e_fact = st.text_input("修改事实依据说明", value=op.get("fact_basis") or "", key=f"s3_ef_{oid}")
                    if st.form_submit_button("保存修改并确认选定此观点"):
                        writing_studio_repo.update_opinion(
                            oid,
                            title=e_title.strip(),
                            core_judgment=e_judg.strip(),
                            analysis_logic=e_logic.strip(),
                            fact_basis=e_fact.strip(),
                        )
                        writing_studio_repo.select_opinion(pid, oid)
                        set_flash("success", "已保存您修改后的观点并设为当前确认立意。")
                        st.rerun()


def _render_step4_outline(proj: dict) -> None:
    pid = int(proj["id"])
    st.subheader("步骤四：文章大纲生成与编辑确认")
    st.caption("支持先生成文章结构大纲，自由调整各部分核心观点、预期字数与事实支撑点，确认后再生成全文（杜绝车轱辘话凑字数）。")

    ai_ok = show_task_model("outline_generation")
    c1, c2, c3 = st.columns([1.8, 1.5, 1.8], vertical_alignment="bottom")
    target_words = c1.number_input(
        "目标总字数",
        min_value=250,
        max_value=8000,
        value=int(proj.get("target_length") or (2200 if proj["article_type"] == "deep_article" else 450)),
        step=100,
        key=f"s4_tlen_{pid}",
    )
    if c2.button("AI 生成结构化大纲", type="primary", disabled=not ai_ok, key=f"s4_gen_{pid}", width="stretch"):
        with st.spinner("正在围绕已确认核心观点设计文章脉络..."):
            try:
                outline_engine.generate_outline_for_project(pid, target_length=int(target_words))
            except Exception as exc:  # noqa: BLE001
                st.error(f"大纲生成失败：{exc}")
            else:
                set_flash("success", "已生成文章大纲，请在下方审阅或修改后点击确认。")
                st.rerun()

    if c3.button("跳过/直接进入正文生成 →", key=f"s4_skip_{pid}", width="stretch"):
        _switch_step("5. 文章生成与对比")

    outlines = writing_studio_repo.list_outlines(pid)
    if not outlines:
        st.info("当前尚未生成大纲。深度文章强烈建议先生成并确认大纲；微头条也可直接进入下一步生成 A/B/C 三版本。")
        return

    cur_outline = (
        writing_studio_repo.get_outline(int(proj["selected_outline_id"]))
        if proj.get("selected_outline_id")
        else outlines[0]
    ) or outlines[0]
    oid = int(cur_outline["id"])
    conf_badge = ":green-badge[已确认生效]" if cur_outline.get("is_confirmed") else ":orange-badge[待用户确认]"
    st.markdown(f"#### 当前大纲：《{cur_outline.get('title_suggestion') or proj['title']}》 {conf_badge}")

    sections = cur_outline.get("sections") or []
    with st.form(f"s4_confirm_form_{oid}"):
        o_title = st.text_input("拟定文章总标题", value=cur_outline.get("title_suggestion") or proj["title"], key=f"s4_ot_{oid}")
        o_lead = st.text_area("导语切入构思", value=cur_outline.get("lead_idea") or "", height=70, key=f"s4_ol_{oid}")

        edited_secs: list[dict] = []
        st.markdown("**章节结构编排（可逐节修改小标题与核心展开要点）**")
        for idx, sec in enumerate(sections):
            sc1, sc2, sc3 = st.columns([2.2, 3.0, 1.0])
            h = sc1.text_input(f"第 {idx + 1} 节标题", value=sec.get("heading", ""), key=f"s4_sh_{oid}_{idx}")
            pts_str = "；".join(sec.get("key_points") or [])
            pts = sc2.text_input(f"第 {idx + 1} 节核心论点（分号分隔）", value=pts_str, key=f"s4_sp_{oid}_{idx}")
            w = sc3.number_input(f"预计字数 #{idx + 1}", min_value=60, max_value=3000, value=int(sec.get("target_words") or 350), step=50, key=f"s4_sw_{oid}_{idx}")
            edited_secs.append(
                {
                    "heading": h.strip(),
                    "purpose": sec.get("purpose", ""),
                    "key_points": [x.strip() for x in pts.replace(";", "；").split("；") if x.strip()],
                    "evidence_needed": sec.get("evidence_needed") or [],
                    "target_words": int(w),
                }
            )
        o_end = st.text_input("收尾方向", value=cur_outline.get("closing_idea") or "", key=f"s4_oe_{oid}")
        if st.form_submit_button("保存修改并确认大纲，进入正文生成 →", type="primary"):
            writing_studio_repo.update_outline(
                oid,
                title_suggestion=o_title.strip(),
                lead_idea=o_lead.strip(),
                sections=edited_secs,
                closing_idea=o_end.strip(),
                confirm=True,
            )
            set_flash("success", "已确认文章大纲！")
            _switch_step("5. 文章生成与对比")


def _render_step5_generation(proj: dict, active_art: dict | None) -> None:
    pid = int(proj["id"])
    is_deep = proj["article_type"] == "deep_article"
    opinions = writing_studio_repo.list_opinions(pid)
    has_confirmed_op = any(o.get("is_selected") for o in opinions)

    if not has_confirmed_op:
        st.warning(
            "当前项目尚未在「3. 观点引擎」中确认核心观点。为确保文章具备真正独立的观点而非新闻改写，建议先确认观点。",
            title="观点先行提醒",
        )

    if not is_deep:
        _render_micro_generation_and_compare(proj, has_confirmed_op)
    else:
        _render_deep_article_generation(proj, active_art)


def _render_micro_generation_and_compare(proj: dict, has_confirmed_op: bool) -> None:
    pid = int(proj["id"])
    st.subheader("步骤五：微头条三版本差异化创作与并排对比")
    st.caption(
        "一次生成 A（观点鲜明型）、B（深度分析型）、C（共情表达型）三个切入点与表达方式截然不同的版本；"
        "自动保护您已手动修改过的版本不被覆盖。"
    )
    ai_ok = show_task_model("micro_headline_generation")

    c1, c2, c3 = st.columns([1.4, 2.2, 1.4], vertical_alignment="bottom")
    t_len = c1.number_input("目标字数", min_value=150, max_value=1500, value=int(proj.get("target_length") or 400), step=50, key=f"s5_mlen_{pid}")
    extra_req = c2.text_input("本次生成补充指示（选填）", placeholder="如：第一句直接引用集采价格，少用形容词", key=f"s5_mreq_{pid}")
    allow_fallback = c3.checkbox("允许未选观点直接按主题生成", value=False, key=f"s5_fb_{pid}")

    gb1, gb2, gb3, gb4 = st.columns(4)
    if gb1.button("生成 A/B/C 三风格版本", type="primary", disabled=not ai_ok, key=f"s5_gen_abc_{pid}", width="stretch"):
        with st.spinner("正在分别按观点鲜明、深度拆解、读者共情三种切入点创作..."):
            try:
                gen_res = article_generator.generate_micro_headlines(
                    pid,
                    target_length=int(t_len),
                    extra_instructions=extra_req,
                    allow_theme_fallback=bool(allow_fallback or has_confirmed_op),
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"生成微头条失败：{exc}")
            else:
                arts = gen_res["articles"]
                st.session_state["fcp_writing_active_article_id"] = arts[0]["id"]
                set_flash("success", f"成功生成 {len(arts)} 个差异化版本！请在下方对比择优或合并。")
                st.rerun()

    for idx, (vk, vlabel) in enumerate(writing_studio_repo.MICRO_VARIANTS.items()):
        col = [gb2, gb3, gb4][idx]
        if col.button(f"单独重生成 {vk}（{vlabel[:4]}）", disabled=not ai_ok, key=f"s5_regen_{vk}_{pid}", width="stretch"):
            with st.spinner(f"正在重新生成版本 {vk}（{vlabel}）..."):
                try:
                    gen_res = article_generator.generate_micro_headlines(
                        pid,
                        target_length=int(t_len),
                        extra_instructions=extra_req,
                        single_variant=vk,
                        allow_theme_fallback=bool(allow_fallback or has_confirmed_op),
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(f"重生成版本 {vk} 失败：{exc}")
                else:
                    arts = gen_res["articles"]
                    st.session_state["fcp_writing_active_article_id"] = arts[0]["id"]
                    set_flash("success", f"已生成新版 {vk}（{vlabel}）。")
                    st.rerun()

    proj_arts, _ = writing_studio_repo.list_generated_articles(project_id=pid, limit=20)
    if not proj_arts:
        return

    # 7维度对比表
    st.markdown("#### 多版本 7 维横向对比")
    comp_rows = []
    for a in proj_arts[:6]:
        cd = a.get("comparison_dimensions") or {}
        comp_rows.append(
            {
                "作品ID": f"#{a['id']}",
                "版本类型": f"{a.get('variant_key', '')} {a.get('variant_label') or a['article_type_label']}",
                "字数": a["word_count"],
                "核心观点": a.get("core_viewpoint") or "-",
                "开头吸引力": cd.get("opening_attraction", "-"),
                "事实支撑": cd.get("fact_support", "-"),
                "信息增量": cd.get("info_increment", "-"),
                "逻辑完整性": cd.get("logic_completeness", "-"),
                "读者共鸣": cd.get("reader_resonance", "-"),
                "表达自然度": cd.get("natural_expression", "-"),
            }
        )
    st.dataframe(comp_rows, hide_index=True, alt="微头条多版本七维对比表")

    # 并排展示最新 3 个版本卡片
    show_cards = proj_arts[:3]
    cols = st.columns(len(show_cards))
    cur_active_id = proj.get("active_article_id")
    for col, a in zip(cols, show_cards):
        aid = int(a["id"])
        is_cur = cur_active_id == aid
        with col:
            with st.container(border=True):
                tag = ":green-badge[当前主稿]" if is_cur else f":blue-badge[版本 {a.get('variant_key') or '候选'}]"
                manual_tag = " :orange-badge[已人工修改保护]" if a.get("is_manual_edited") else ""
                st.markdown(f"**{a.get('variant_label') or '候选稿'}** {tag}{manual_tag}")
                st.markdown(f"**《{a['title']}》**（v{a['version_no']} · {a['word_count']}字）")
                st.text_area(
                    f"版本 #{aid} 正文预览",
                    value=a["content"],
                    height=240,
                    disabled=True,
                    key=f"s5_prev_{aid}_{a['version_no']}",
                    label_visibility="collapsed",
                )
                if st.button("选定为主稿并去精修 →", type="primary" if not is_cur else "secondary", key=f"s5_pick_main_{aid}", width="stretch"):
                    writing_studio_repo.update_project(pid, active_article_id=aid)
                    st.session_state["fcp_writing_active_article_id"] = aid
                    _switch_step("6. 编辑与段落重写")

    if len(proj_arts) >= 2:
        with st.expander("多版本择优合并（将多个版本的开头、产业拆解或结尾融合成新作品，不覆盖原版本）"):
            amap = {int(a["id"]): f"#{a['id']} [{a.get('variant_label') or a.get('variant_key')}] {a['title'][:28]}" for a in proj_arts}
            pick_merge = st.multiselect(
                "勾选要合并的 2~3 个版本",
                list(amap.keys()),
                default=list(amap.keys())[:2],
                format_func=amap.get,
                key=f"s5_merge_ids_{pid}",
            )
            merge_inst = st.text_input(
                "合并指令",
                value="保留版本A的犀利开头，融合版本B的产业链传导逻辑，并以版本C的自然语气收尾",
                key=f"s5_merge_inst_{pid}",
            )
            mc1, mc2 = st.columns(2)
            if mc1.button("AI 智能融合生成新稿", disabled=not ai_ok, key=f"s5_ai_merge_{pid}", width="stretch"):
                if len(pick_merge) < 2:
                    st.error("请至少勾选 2 个版本。")
                else:
                    try:
                        merged = article_generator.merge_article_variants(
                            pid, [int(x) for x in pick_merge], merge_instructions=merge_inst, use_ai=True
                        )
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"合并失败：{exc}")
                    else:
                        st.session_state["fcp_writing_active_article_id"] = merged["id"]
                        set_flash("success", f"已融合生成新作品 #{merged['id']}《{merged['title']}》！")
                        _switch_step("6. 编辑与段落重写")
            if mc2.button("离线拼接为草稿后手动精修", key=f"s5_raw_merge_{pid}", width="stretch"):
                if len(pick_merge) < 2:
                    st.error("请至少勾选 2 个版本。")
                else:
                    merged = article_generator.merge_article_variants(
                        pid, [int(x) for x in pick_merge], merge_instructions=merge_inst, use_ai=False
                    )
                    st.session_state["fcp_writing_active_article_id"] = merged["id"]
                    _switch_step("6. 编辑与段落重写")


def _render_deep_article_generation(proj: dict, active_art: dict | None) -> None:
    pid = int(proj["id"])
    st.subheader("步骤五：财经深度长文生成引擎")
    st.caption("支持按已确认大纲直接生成全文、超长文自动分段接力生成（避免上下文截断与重复注水）、基于半成稿继续写作及局部章节重写。")

    ai_ok = show_task_model("deep_article_generation")
    c1, c2, c3 = st.columns([1.5, 1.5, 2.0])
    mode_map = {
        "full": "按大纲/观点生成完整深度长文",
        "chunked": "长文分段接力生成（>=2500字推荐）",
        "continue": "基于已有草稿继续向下续写",
    }
    gen_mode = c1.selectbox("生成方式", list(mode_map.keys()), format_func=mode_map.get, key=f"s5_dmode_{pid}")
    d_len = c2.number_input("目标总字数", min_value=800, max_value=8000, value=int(proj.get("target_length") or 2200), step=200, key=f"s5_dlen_{pid}")
    d_req = c3.text_input("深度研究补充要求", placeholder="如：重点对比头部两家公司的毛利率差异与海外认证风险", key=f"s5_dreq_{pid}")

    existing_seed = active_art["content"] if (gen_mode == "continue" and active_art) else ""
    if gen_mode == "continue":
        existing_seed = st.text_area("已有前半部分草稿（AI 将顺着结尾逻辑严密续写）", value=existing_seed, height=160, key=f"s5_dseed_{pid}")

    if st.button("启动深度文章生成", type="primary", disabled=not ai_ok, key=f"s5_drun_{pid}"):
        with st.spinner("正在调取事实素材、产业链资料与大纲撰写深度研判文章..."):
            try:
                is_chunked = gen_mode == "chunked"
                actual_mode = "full" if is_chunked else gen_mode
                seed_art_id = active_art["id"] if (actual_mode == "continue" and active_art) else None
                if actual_mode == "continue" and seed_art_id is None and existing_seed.strip():
                    seed_created = writing_studio_repo.create_generated_article(
                        project_id=pid,
                        article_type="deep_article",
                        industry=proj.get("industry") or "",
                        title=proj["title"],
                        content=existing_seed.strip(),
                        change_type="user_edit",
                    )
                    seed_art_id = seed_created["id"]
                deep_res = article_generator.generate_deep_article(
                    pid,
                    write_mode=actual_mode,
                    existing_article_id=seed_art_id,
                    target_length=int(d_len),
                    extra_instructions=d_req,
                    chunked=True if is_chunked else None,
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"深度文章生成失败：{exc}")
            else:
                art = deep_res["article"]
                st.session_state["fcp_writing_active_article_id"] = art["id"]
                set_flash("success", f"深度文章《{art['title']}》（{art['word_count']} 字）已生成！")
                st.rerun()

    if active_art:
        st.markdown(f"#### 当前深度文章：《{active_art['title']}》（v{active_art['version_no']} · {active_art['word_count']} 字）")
        if active_art.get("lead_paragraph"):
            st.info(active_art["lead_paragraph"], title="文章导语")
        st.markdown(active_art["content"])
        if st.button("进入编辑器局部精修与重写 →", type="primary", key=f"s5_d_to_edit_{active_art['id']}"):
            _switch_step("6. 编辑与段落重写")


def _render_step6_editor(proj: dict, active_art: dict | None) -> None:
    pid = int(proj["id"])
    st.subheader("步骤六：工作台精修编辑、草稿自动防丢与指定段落重写")

    proj_arts, _ = writing_studio_repo.list_generated_articles(project_id=pid, limit=30)
    if not proj_arts and active_art is None:
        st.info("当前项目还没有生成草稿。您可以在此直接手写初稿，或返回「5. 文章生成与对比」生成。")
        with st.form(f"s6_manual_init_{pid}"):
            t = st.text_input("文章标题", value=proj["title"], key=f"s6_mit_{pid}")
            b = st.text_area("文章正文", height=260, key=f"s6_mib_{pid}")
            if st.form_submit_button("保存为项目首版草稿", type="primary"):
                if not b.strip():
                    st.error("正文不能为空。")
                else:
                    created = writing_studio_repo.create_generated_article(
                        project_id=pid,
                        article_type=proj["article_type"],
                        industry=proj.get("industry") or "",
                        hot_topic_id=proj.get("hot_topic_id"),
                        related_article_ids=proj.get("related_article_ids"),
                        title=t.strip() or proj["title"],
                        content=b.strip(),
                        change_type="user_edit",
                    )
                    st.session_state["fcp_writing_active_article_id"] = created["id"]
                    st.rerun()
        return

    if proj_arts:
        amap = {int(a["id"]): f"#{a['id']} [{a.get('variant_label') or a['article_type_label']}] 《{a['title'][:32]}》 (v{a['version_no']})" for a in proj_arts}
        cur_aid = active_art["id"] if active_art else proj_arts[0]["id"]
        opts = list(amap.keys())
        picked_aid = st.selectbox(
            "切换当前正在编辑的作品版本分支",
            opts,
            index=opts.index(int(cur_aid)) if int(cur_aid) in opts else 0,
            format_func=amap.get,
            key=f"s6_branch_pick_{pid}",
        )
        if int(picked_aid) != int(cur_aid):
            writing_studio_repo.update_project(pid, active_article_id=int(picked_aid))
            st.session_state["fcp_writing_active_article_id"] = int(picked_aid)
            st.rerun()
        active_art = writing_studio_repo.get_generated_article(int(picked_aid))

    if active_art is None:
        return
    aid = int(active_art["id"])
    sess = writing_studio_repo.get_or_create_session(pid)
    buffered = (sess.get("intermediate") or {}).get(f"autosave_art_{aid}")
    initial_title = buffered["title"] if isinstance(buffered, dict) and buffered.get("ver") == active_art["version_no"] else active_art["title"]
    initial_lead = buffered.get("lead", active_art.get("lead_paragraph") or "") if isinstance(buffered, dict) and buffered.get("ver") == active_art["version_no"] else (active_art.get("lead_paragraph") or "")
    initial_body = buffered["content"] if isinstance(buffered, dict) and buffered.get("ver") == active_art["version_no"] else active_art["content"]

    if isinstance(buffered, dict) and buffered.get("ver") == active_art["version_no"] and buffered.get("content") != active_art["content"]:
        st.info("已自动恢复您上次未提交成新版本的实时编辑草稿缓冲（刷新浏览器不会丢失）。", title="自动草稿恢复")

    ed_title = st.text_input("文章标题", value=initial_title, key=f"s6_ed_title_{aid}_{active_art['version_no']}")
    ed_lead = st.text_input("导语摘要（选填）", value=initial_lead, key=f"s6_ed_lead_{aid}_{active_art['version_no']}")
    ed_body = st.text_area("正文编辑区（每次修改实时写入本地会话缓冲；点击「保存为正式新版本」永久留痕）", value=initial_body, height=340, key=f"s6_ed_body_{aid}_{active_art['version_no']}")
    ed_note = st.text_input("版本修改备注（选填）", placeholder="例如：核对了三季报毛利率数字，精简了结尾", key=f"s6_ed_note_{aid}_{active_art['version_no']}")

    # 实时写入 SQLite writing_sessions 草稿缓冲，支持刷新页面或重启后恢复
    if ed_body != active_art["content"] or ed_title != active_art["title"]:
        writing_studio_repo.update_session(
            pid,
            current_step="editing",
            draft_buffer=ed_body,
            intermediate_patch={
                f"autosave_art_{aid}": {
                    "ver": active_art["version_no"],
                    "title": ed_title,
                    "lead": ed_lead,
                    "content": ed_body,
                }
            },
        )

    eb1, eb2, eb3 = st.columns([1.8, 1.6, 1.6])
    if eb1.button("保存人工修改为正式新版本", type="primary", key=f"s6_save_ver_{aid}", width="stretch"):
        updated = writing_studio_repo.append_article_version(
            aid,
            title=ed_title,
            lead_paragraph=ed_lead,
            content=ed_body,
            change_type="user_edit",
            change_note=ed_note.strip() or "作者工作台手动精修",
            mark_manual=True,
        )
        writing_studio_repo.update_session(
            pid,
            draft_buffer="",
            intermediate_patch={f"autosave_art_{aid}": None},
        )
        set_flash("success", f"已保存为正式版本 v{updated['version_no']}（标记为人工定稿保护，后续重新生成其他版本不会覆盖本稿）。")
        st.rerun()

    if eb2.button("下一步：标题开头与优化 →", key=f"s6_to_s7_{aid}", width="stretch"):
        _switch_step("7. 标题开头与优化")
    if eb3.button("直接去事实核查与诊断 →", key=f"s6_to_s8_{aid}", width="stretch"):
        _switch_step("8. 核查·诊断·保存")

    # 局部重写指定自然段
    paras = [p.strip() for p in active_art["content"].split("\n\n") if p.strip()]
    if paras:
        with st.expander("AI 重新生成指定自然段（局部重写，其余段落一字不动并生成新版本）"):
            ai_ok = show_task_model("article_optimization")
            p_opts = list(range(len(paras)))
            p_idx = st.selectbox(
                "选择要重写的段落",
                p_opts,
                format_func=lambda i: f"第 {i + 1} 段：{paras[i][:48]}...",
                key=f"s6_para_idx_{aid}",
            )
            p_inst = st.text_input(
                "局部重写要求",
                value="用更通俗直观的产业链例子重写本段，删掉套话",
                key=f"s6_para_inst_{aid}",
            )
            if st.button("重写所选段落并保存新版本", disabled=not ai_ok, key=f"s6_para_btn_{aid}"):
                with st.spinner("正在局部重写指定段落..."):
                    try:
                        article_generator.regenerate_paragraph(aid, int(p_idx), instructions=p_inst)
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"段落重写失败：{exc}")
                    else:
                        set_flash("success", f"已完成第 {int(p_idx) + 1} 段局部重写并保存新版本。")
                        st.rerun()

    versions = writing_studio_repo.list_article_versions(aid)
    with st.expander(f"历史版本切换与回溯（共 {len(versions)} 个版本）"):
        for v in versions:
            vc1, vc2 = st.columns([4.5, 1.3], vertical_alignment="center")
            vc1.markdown(
                f"**v{v['version_no']}** · `{v['change_type']}` · {v['word_count']}字 · {v['created_at']} · {v.get('change_note') or ''}"
            )
            if int(v["version_no"]) != int(active_art["version_no"]):
                if vc2.button(f"恢复此版 (v{v['version_no']})", key=f"s6_restore_{aid}_{v['version_no']}", width="stretch"):
                    restored = writing_studio_repo.restore_article_version(aid, int(v["version_no"]))
                    set_flash("success", f"已基于 v{v['version_no']} 恢复内容并生成最新记录 v{restored['version_no']}。")
                    st.rerun()


def _render_step7_title_and_optimizer(proj: dict, active_art: dict | None) -> None:
    if active_art is None:
        st.info("请先在「5. 文章生成与对比」或「6. 编辑与段落重写」生成文章正文。")
        return
    aid = int(active_art["id"])
    st.subheader(f"步骤七：标题备选、黄金开头与 14 项 AI 文章优化器（当前《{active_art['title'][:30]}》v{active_art['version_no']}）")

    t_title, t_open, t_opt = st.tabs(["5+ 备选标题优化", "3+ 黄金开头生成", "14 项 AI 单项优化器"])

    with t_title:
        ai_ok = show_task_model("title_generation")
        if st.button("生成 5+ 多风格备选标题（含反标题党与数字核验）", type="primary", disabled=not ai_ok, key=f"s7_gen_t_{aid}"):
            with st.spinner("正在拟定观点型、悬念型、信息差型、产业分析型、情绪共鸣型标题..."):
                try:
                    title_opening_optimizer.generate_titles_for_article(aid)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"标题生成失败：{exc}")
                else:
                    set_flash("success", "已生成备选标题！")
                    st.rerun()

        titles = writing_studio_repo.list_title_items(aid, item_kind="title")
        for item in titles:
            tid = int(item["id"])
            with st.container(border=True):
                c1, c2 = st.columns([4.5, 1.3], vertical_alignment="center")
                sel_tag = " :green-badge[已采用]" if item.get("is_selected") else ""
                c1.markdown(f"**{item['content']}** 　`:blue-badge[{item['style_type']}]`{sel_tag}")
                c1.caption(
                    f"核心吸引点：{item.get('attraction_point') or '-'} ｜ 适用风格：{item.get('applicable_style') or '-'} "
                    + (f"｜ 注意事项：{item['potential_issue']}" if item.get("potential_issue") else "")
                )
                if item.get("compliance_warnings"):
                    c1.warning("；".join(item["compliance_warnings"]), title="防夸大/数字一致性提醒")
                if c2.button("采用此标题", key=f"s7_use_t_{tid}", width="stretch"):
                    writing_studio_repo.apply_title_or_opening(aid, tid)
                    set_flash("success", f"已应用新标题并保存为新版本：《{item['content']}》")
                    st.rerun()

    with t_open:
        ai_ok = show_task_model("opening_optimization")
        if st.button("生成 3+ 差异化切入开头（事件/观点/反差共情）", type="primary", disabled=not ai_ok, key=f"s7_gen_o_{aid}"):
            with st.spinner("正在打磨开门见山的三种切入开头..."):
                try:
                    title_opening_optimizer.generate_openings_for_article(aid)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"开头生成失败：{exc}")
                else:
                    set_flash("success", "已生成候选开头！")
                    st.rerun()

        openings = writing_studio_repo.list_title_items(aid, item_kind="opening")
        for item in openings:
            oid = int(item["id"])
            with st.container(border=True):
                c1, c2 = st.columns([4.5, 1.3], vertical_alignment="center")
                c1.markdown(f"`:violet-badge[{item['style_type']}]` {item['content']}")
                c1.caption(f"吸引点：{item.get('attraction_point') or '-'} ｜ 适用：{item.get('applicable_style') or '-'}")
                if item.get("compliance_warnings"):
                    c1.warning("；".join(item["compliance_warnings"]))
                if c2.button("替换首段采用", key=f"s7_use_o_{oid}", width="stretch"):
                    writing_studio_repo.apply_title_or_opening(aid, oid)
                    set_flash("success", "已替换首段并生成新版本（原稿完整保留在历史版本中）。")
                    st.rerun()

    with t_opt:
        opt_ok = show_task_model("article_optimization")
        act_keys = list(article_optimizer.OPTIMIZATION_ACTIONS.keys())
        oc1, oc2, oc3 = st.columns([1.8, 2.2, 1.2], vertical_alignment="bottom")
        act_pick = oc1.selectbox(
            "选择优化动作（14项专项能力 + 自定义）",
            act_keys,
            format_func=lambda k: article_optimizer.OPTIMIZATION_ACTIONS[k][0],
            key=f"s7_opt_key_{aid}",
        )
        custom_txt = oc2.text_input(
            "补充要求（自定义时必填）",
            placeholder=article_optimizer.OPTIMIZATION_ACTIONS[act_pick][1][:30],
            key=f"s7_opt_cust_{aid}",
        )
        opt_len = oc3.number_input("参考字数", min_value=150, max_value=8000, value=int(active_art.get("word_count") or 420), step=50, key=f"s7_opt_len_{aid}")

        if st.button("执行 AI 单项优化（自动生成新版本，绝不覆盖原稿）", type="primary", disabled=not opt_ok, key=f"s7_run_opt_{aid}"):
            with st.spinner(f"正在执行「{article_optimizer.OPTIMIZATION_ACTIONS[act_pick][0]}」..."):
                try:
                    res = article_optimizer.optimize_article(
                        aid,
                        act_pick,
                        custom_instructions=custom_txt,
                        target_length=int(opt_len),
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(f"单项优化失败：{exc}")
                else:
                    st.session_state[f"s7_last_opt_{aid}"] = res
                    set_flash("success", f"已完成「{res['action_label']}」，生成新版本 v{res['article']['version_no']}！")
                    st.rerun()

        last_opt = st.session_state.get(f"s7_last_opt_{aid}")
        if last_opt:
            st.info(f"改动说明：{last_opt['change_summary']}（模型：`{last_opt['model']}`）", title="本次优化摘要")
            bc, ac = st.columns(2)
            bc.text_area("修改前内容", value=last_opt["before_content"], height=220, disabled=True, key=f"s7_bf_{aid}")
            ac.text_area("修改后新版本", value=last_opt["after_content"], height=220, disabled=True, key=f"s7_af_{aid}")


def _render_step8_audit_and_save(proj: dict, active_art: dict | None) -> None:
    if active_art is None:
        st.info("请先生成或录入文章初稿，再执行事实核查、质量诊断与定稿导出。")
        return
    aid = int(active_art["id"])
    st.subheader(f"步骤八：12项财经事实核查 · 8维质量诊断 · 风格学习反馈与成稿导出（《{active_art['title'][:32]}》v{active_art['version_no']}）")

    fc_ok = show_task_model("fact_check_assist")
    ac1, ac2, ac3, ac4 = st.columns(4)
    if ac1.button("① 执行 12 项事实核查", type="primary", disabled=not fc_ok, key=f"s8_fc_{aid}", width="stretch"):
        with st.spinner("正在执行 12 项财经事实核查与合规红线扫描..."):
            try:
                fact_check_service.run_fact_check(aid)
            except Exception as exc:  # noqa: BLE001
                st.error(f"事实核查失败：{exc}")
            else:
                set_flash("success", "已完成 12 项财经事实核查。")
                st.rerun()

    if ac2.button("② 执行 8 维质量诊断", type="primary", disabled=not fc_ok, key=f"s8_diag_{aid}", width="stretch"):
        with st.spinner("正在评估 8 维文章质量、原创性与 AI 套话..."):
            try:
                article_diagnosis_service.diagnose_article(aid)
            except Exception as exc:  # noqa: BLE001
                st.error(f"质量诊断失败：{exc}")
            else:
                set_flash("success", "已完成 8 维文章质量诊断。")
                st.rerun()

    txt_out = works_export_service.export_article_txt(aid, include_audit_appendix=True)
    ac3.download_button(
        "③ 导出 TXT 审校成稿",
        data=txt_out.encode("utf-8"),
        file_name=works_export_service.safe_export_filename(active_art["title"], "txt"),
        mime="text/plain;charset=utf-8",
        key=f"s8_dl_txt_{aid}",
        width="stretch",
    )
    docx_out = works_export_service.export_article_docx_bytes(aid, include_audit_appendix=True)
    ac4.download_button(
        "④ 导出 DOCX 审校成稿",
        data=docx_out,
        file_name=works_export_service.safe_export_filename(active_art["title"], "docx"),
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        key=f"s8_dl_docx_{aid}",
        width="stretch",
    )

    # 发布状态与一键复制区
    with st.container(border=True):
        sc1, sc2, _ = st.columns([1.8, 1.4, 2.5], vertical_alignment="bottom")
        st_keys = list(writing_studio_repo.PUBLISH_STATUSES.keys())
        cur_ps = active_art.get("publish_status", "draft")
        new_ps = sc1.selectbox(
            "作品归档状态",
            st_keys,
            index=st_keys.index(cur_ps) if cur_ps in st_keys else 0,
            format_func=writing_studio_repo.PUBLISH_STATUSES.get,
            key=f"s8_pub_status_{aid}",
        )
        if new_ps != cur_ps:
            writing_studio_repo.set_article_publish_status(aid, new_ps)
            set_flash("success", f"已保存作品状态为「{writing_studio_repo.PUBLISH_STATUSES[new_ps]}」。")
            st.rerun()
        if sc2.button("收藏此作品" if not active_art.get("is_favorite") else "取消收藏", key=f"s8_fav_{aid}", width="stretch"):
            writing_studio_repo.set_article_favorite(aid, not bool(active_art.get("is_favorite")))
            st.rerun()

        with st.expander("展开一键复制定稿全文"):
            st.code(f"{active_art['title']}\n\n{active_art['content']}", language=None)

        p4_c1, p4_c2, p4_c3 = st.columns(3)
        if p4_c1.button("进入全量质量诊断中心（10大专项）→", key=f"s8_go_p4_diag_{aid}", width="stretch"):
            go_to("article_diagnosis", fcp_diag_article_id=aid)
        if p4_c2.button("进入优化与版本对比中心 →", key=f"s8_go_p4_opt_{aid}", width="stretch"):
            go_to("quality_optimize_diff", fcp_diag_article_id=aid)
        if p4_c3.button("进入正式发布前审核中心 →", key=f"s8_go_p4_prepub_{aid}", width="stretch"):
            go_to("pre_publish_review", fcp_diag_article_id=aid)

    tab_fc, tab_diag, tab_fb = st.tabs(["12 项事实核查报告", "8 维文章质量诊断", "提交个人写作风格反馈"])
    with tab_fc:
        fcs = writing_studio_repo.list_fact_check_records(generated_article_id=aid, limit=5)
        if fcs:
            factcheck.render_fact_check_detail(fcs[0])
        else:
            st.caption("尚未运行事实核查，请点击上方「① 执行 12 项事实核查」。")

    with tab_diag:
        diags = writing_studio_repo.list_diagnostic_records(generated_article_id=aid, limit=5)
        if diags:
            article_diagnosis.render_diagnosis_report(diags[0])
        else:
            st.caption("尚未运行质量诊断，请点击上方「② 执行 8 维质量诊断」。")

    with tab_fb:
        st.markdown("#### 评价本篇作品（持续沉淀个人写作风格，未经您的确认绝不篡改全局偏好）")
        with st.form(f"s8_fb_form_{aid}", clear_on_submit=True):
            tags = st.multiselect(
                "选择评价反馈标签（可多选）",
                writing_studio_repo.WRITING_FEEDBACK_TAGS,
                key=f"s8_fb_tags_{aid}",
            )
            fc1, fc2 = st.columns(2)
            liked = fc1.text_input("本篇您认可的开头/观点/表达优点（选填）", key=f"s8_fb_like_{aid}")
            disliked = fc2.text_input("本篇您不喜欢的 AI 表达或禁用词（顿号分隔，选填）", key=f"s8_fb_dislike_{aid}")
            other = st.text_area("其他具体修改意见（后续同主题创作将优先读取参考）", height=80, key=f"s8_fb_other_{aid}")
            save_pos = st.checkbox("同时将本作品沉淀到「个人写作知识库 · 优秀案例库」（仅学习结构与方法）", value=False, key=f"s8_fb_pos_{aid}")
            if st.form_submit_button("保存创作反馈", type="primary"):
                try:
                    style_learning_service.submit_article_feedback(
                        generated_article_id=aid,
                        project_id=proj["id"],
                        feedback_tags=tags,
                        other_comment=other,
                        liked_elements=liked,
                        disliked_expressions=disliked,
                        save_as_positive_case=bool(save_pos),
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc))
                else:
                    set_flash("success", "反馈已保存到个人风格学习库！您可在「个人写作知识库 → 个人风格学习演进」中审阅或同步到全局偏好。")
                    st.rerun()
