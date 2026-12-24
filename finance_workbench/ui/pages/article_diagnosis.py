"""阶段四核心页面：文章质量诊断中心（覆盖 5 类文章体裁动态评分 + 10 大专项诊断子视图 + 历史记录追溯）。

同时保留 `render_diagnosis_report(diag)` 供第三阶段 AI 写作工作台兼容调用。
"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import (
    article_diagnosis_service,
    quality_diagnosis_engine,
    quality_preference_service,
    quality_scoring_service,
    title_style_checks,
)
from finance_workbench.ui import quality_article_picker
from finance_workbench.ui.ai_status import show_task_model
from finance_workbench.ui.common import bullet_list, go_to, set_flash, show_flash
from finance_workbench.ui.pages import factcheck


def render_diagnosis_report(diag: dict) -> None:
    """兼容第三阶段 8 维快速诊断卡片展示。"""
    dims = diag.get("dimensions") or {}
    disclaimer = dims.get("_disclaimer") or article_diagnosis_service.DIAGNOSIS_DISCLAIMER
    st.caption(f"ℹ️ {disclaimer}")
    c1, c2, c3 = st.columns(3)
    c1.metric("综合质量参考分", f"{diag.get('overall_score', 0):.1f} / 100")
    c2.metric("事实准确性状态", "待核实（已限分封顶）" if diag.get("fact_accuracy_capped") else "来源已关联")
    c3.metric("检测到的 AI 套话数", len(diag.get("ai_tone_hits") or []))
    if diag.get("summary"):
        st.info(diag["summary"], title="主编总评")
    dim_rows = []
    for key, label, weight in article_diagnosis_service.DIAGNOSIS_DIMENSIONS:
        entry = dims.get(key) or {}
        dim_rows.append(
            {
                "评价维度": label,
                "权重": f"{int(weight * 100)}%",
                "得分": entry.get("score", "-"),
                "状态标记": entry.get("status_tag", "正常"),
                "评分原因": entry.get("reason", ""),
            }
        )
    st.dataframe(dim_rows, hide_index=True, alt="阶段三8维质量诊断参考表")


def _render_score_overview(art: dict, rep: dict) -> None:
    """子视图 1：100 分制 9 维动态综合评分详情、可信度与逐项定位建议。"""
    st.info(
        quality_scoring_service.SCORE_CREDIBILITY_DISCLAIMER,
        title="评分客观性质说明（非平台流量或推荐预测）",
    )

    conf_lbl = {"high": "高（素材与语义核验较充分）", "medium": "中（部分依据待补充）", "low": "低（缺少外部事实来源或离线规则评估）"}.get(
        rep.get("confidence_level", "medium"), "中等"
    )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("100分制综合质量分", f"{rep.get('overall_score', 0):.1f} / 100")
    c2.metric("评分可信度", f"{float(rep.get('confidence_score', 0.5))*100:.0f}%", help=rep.get("confidence_reason", ""))
    c3.metric("当前适用体裁标准", writing_studio_repo.ARTICLE_TYPES.get(rep.get("article_type", ""), "财经微头条"))
    c4.metric("诊断对应版本", f"v{rep.get('article_version_no', 1)}（报告 #{rep['id']}）")

    st.caption(f"**可信度评估依据**：{conf_lbl} — {rep.get('confidence_reason', '')}")
    if rep.get("error_message"):
        st.warning(rep["error_message"], title="部分子模块降级提示（未影响整体诊断）")

    if rep.get("summary"):
        st.info(rep["summary"], title="综合诊断总评")

    if rep.get("top_issues"):
        with st.container(border=True):
            st.markdown("#### :red[当前文章最突出的核心问题（优先处理）]")
            bullet_list(rep["top_issues"])

    details = rep.get("score_details") or []
    if details:
        st.markdown("#### 9 维加权评分明细表（含得分、满分、评分依据、问题与修改建议）")
        rows = [
            {
                "评价维度": d["dimension_label"],
                "得分 / 满分": f"{d['score']:.2f} / {d['max_score']:.0f}",
                "百分折算": f"{d['raw_score_100']:.0f}",
                "状态标记": d.get("status_tag") or "正常",
                "评分依据": d.get("basis") or "",
                "发现的问题": "；".join(d.get("issues") or []) or "未见明显短板",
                "修改建议": "；".join(d.get("suggestions") or []) or "保持当前水准",
            }
            for d in details
        ]
        st.dataframe(rows, hide_index=True, alt="100分制9维动态质量评分详情表")

    suggestions = (rep.get("sub_reports") or {}).get("actionable_suggestions") or []
    if suggestions:
        st.markdown("#### 定位到原文的可执行修改清单（可一键送入优化器或标记误判）")
        for idx, s in enumerate(suggestions, 1):
            p_no = s.get("paragraph_index", 1)
            loc_str = "文章标题" if p_no == 0 else f"正文第 {p_no} 段"
            with st.container(border=True):
                col_txt, col_act = st.columns([4.2, 1.5], vertical_alignment="center")
                with col_txt:
                    st.markdown(f"**{idx}. [{s.get('category_label', '诊断项')}] 定位：{loc_str}**")
                    if s.get("excerpt"):
                        st.caption(f"原文定位片段：「{s['excerpt']}」")
                    st.markdown(f"- **问题**：{s.get('issue', '')}\n- **建议方案**：:green[{s.get('action', '')}]")
                with col_act:
                    if st.button("去优化该项", key=f"diag_exec_sug_{rep['id']}_{idx}", width="stretch"):
                        quality_repo.record_quality_feedback(
                            feedback_type="accept_fix",
                            generated_article_id=art["id"],
                            report_id=rep["id"],
                            target_module=s.get("category", ""),
                            original_text=s.get("excerpt", ""),
                            comment=s.get("action", ""),
                        )
                        go_to(
                            "quality_optimize_diff",
                            fcp_diag_article_id=art["id"],
                            fcp_opt_prefill_issue=s,
                        )
                    if st.button("标记误判/忽略", key=f"diag_ign_sug_{rep['id']}_{idx}", width="stretch"):
                        quality_repo.record_quality_feedback(
                            feedback_type="inaccurate_diagnosis",
                            generated_article_id=art["id"],
                            report_id=rep["id"],
                            target_module=s.get("category", ""),
                            original_text=s.get("excerpt", ""),
                            inaccurate_reason=f"用户忽略建议：{s.get('issue', '')[:60]}",
                        )
                        set_flash("info", "已记录您的忽略反馈，后续个人偏好学习将减少同类误报。")
                        st.rerun()


def _render_opinion_tab(sub: dict) -> None:
    op = sub.get("opinion_diagnosis") or {}
    if not op:
        st.info("当前报告未包含观点独立性专项结果，请点击上方运行「观点独立性诊断」或「一键完整诊断」。")
        return
    if op.get("insufficient_viewpoint_warning"):
        st.error(op.get("warning_banner") or op.get("warning_message") or "文章目前以新闻信息为主，独立观点不足。", title="观点独立性核心预警")

    c1, c2, c3 = st.columns(3)
    c1.metric("观点独立性得分", f"{op.get('opinion_score_100', 0):.1f} / 100")
    c2.metric("剥离新闻背景后观点留存占比", f"{float(op.get('non_news_viewpoint_ratio', 0))*100:.1f}%")
    c3.metric("核心观点清晰度", "清晰" if op.get("is_clear") else "待提炼")

    st.markdown(f"**识别出的核心观点**：{op.get('core_viewpoint') or '未检出明确独立中心论点'}")
    rem_val = op.get("remaining_after_removing_news") or op.get("remaining_value_after_removing_news")
    if rem_val:
        st.caption(f"**删去新闻背景后的剩余价值评估**：{rem_val}")

    col1, col2 = st.columns(2)
    with col1:
        with st.container(border=True):
            st.markdown("##### 仅停留在新闻复述的段落")
            bullet_list([str(x) for x in (op.get("news_retelling_paragraphs") or [])] or ["未见整段纯复述"])
        with st.container(border=True):
            st.markdown("##### 缺少因果解释的段落")
            bullet_list([str(x) for x in (op.get("lacking_explanation_paragraphs") or op.get("unexplained_paragraphs") or [])] or ["论证衔接基本完整"])
    with col2:
        with st.container(border=True):
            st.markdown("##### 可立即补充的三个独立观点方向（理性非刻意制造争议）")
            bullet_list(op.get("suggested_new_directions") or [])
        with st.container(border=True):
            st.markdown("##### 如何强化个人判断")
            bullet_list(op.get("strengthen_suggestions") or op.get("how_to_strengthen") or [])


def _render_infogain_tab(sub: dict) -> None:
    ig = sub.get("info_gain_diagnosis") or {}
    if not ig:
        st.info("当前报告未包含信息增量专项结果，请运行「信息增量诊断」或「一键完整诊断」。")
        return
    st.metric("信息增量评分", f"{ig.get('info_gain_score_100', 0):.1f} / 100")
    jargon_list = ig.get("unexplained_jargon") or ig.get("shallow_buzzwords_found") or []
    if jargon_list:
        with st.container(border=True):
            st.markdown("#### :orange[检出浅层财经术语空转（只抛概念而未解释传导机制与瓶颈）]")
            st.dataframe(jargon_list, hide_index=True, alt="浅层财经术语空转定位表")

    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
            st.markdown("##### 已提供的有效信息增量")
            bullet_list(ig.get("existing_increments") or [])
        with st.container(border=True):
            st.markdown("##### 缺失的关键信息维度")
            bullet_list(ig.get("missing_information") or [])
    with c2:
        with st.container(border=True):
            st.markdown("##### 建议补充的研究方向")
            bullet_list(ig.get("research_directions") or [])
        with st.container(border=True):
            st.markdown("##### 推荐增加的具体分析内容")
            bullet_list(ig.get("recommended_additions") or [])


def _render_chain_tab(sub: dict) -> None:
    ch = sub.get("industry_chain_diagnosis") or {}
    if not ch:
        st.info("当前报告未包含产业链分析专项结果，请运行「产业链分析深度诊断」或「一键完整诊断」。")
        return
    st.metric("产业链分析深度评分", f"{ch.get('chain_score_100', 0):.1f} / 100")
    if ch.get("ten_checks"):
        st.markdown("#### 10 项产业链深度核查明细")
        st.dataframe(ch["ten_checks"], hide_index=True, alt="产业链分析10项检查明细表")

    if ch.get("company_relevance_checks"):
        st.markdown("#### 文中提及上市公司主营关联与『纯概念蹭热点』风险核验")
        st.dataframe(ch["company_relevance_checks"], hide_index=True, alt="上市公司业务关联度与概念风险核查表")

    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
            st.markdown("##### 缺失的产业链传导与壁垒环节")
            bullet_list(ch.get("missing_links_or_risks") or ch.get("missing_chain_links") or ["上下游要素较完整"])
    with c2:
        with st.container(border=True):
            st.markdown("##### 深化建议")
            bullet_list(ch.get("improvement_suggestions") or ch.get("deepening_suggestions") or [])


def _render_title_opening_tab(art: dict, sub: dict) -> None:
    to_res = sub.get("title_opening_diagnosis") or {}
    if not to_res:
        st.info("当前报告未包含标题与开头诊断，请运行「标题与开头专项诊断」或「一键完整诊断」。")
        return
    tr = to_res.get("title_review") or {}
    op = to_res.get("opening_review") or {}

    st.markdown("### 一、标题质量诊断（10项标准）与 5 个尊重事实优化标题")
    c1, c2 = st.columns([1.2, 2.8])
    c1.metric("当前标题评分", f"{tr.get('current_title_score', 0):.1f} / 100")
    c2.markdown(f"**当前标题**：《{art['title']}》")
    col_s, col_i = st.columns(2)
    with col_s:
        st.markdown("**标题优点**")
        bullet_list(tr.get("strengths") or [])
    with col_i:
        st.markdown("**标题问题**")
        bullet_list(tr.get("issues") or ["未见明显标题党或空泛问题"])

    for idx, cand in enumerate(tr.get("optimized_titles") or [], 1):
        with st.container(border=True):
            l_col, r_col = st.columns([4.2, 1.2], vertical_alignment="center")
            l_col.markdown(f"**备选标题 {idx}（{cand.get('style_type', '优化型')}）**：{cand.get('title', '')}")
            l_col.caption(f"优化理由：{cand.get('optimization_reason', '')}")
            if r_col.button("采用此标题", key=f"diag_apply_title_{art['id']}_{idx}", width="stretch"):
                writing_studio_repo.append_article_version(
                    art["id"],
                    title=cand["title"],
                    content=art["content"],
                    change_type="apply_title",
                    optimization_action="optimize_title",
                    change_note=f"采用诊断中心优化标题：{cand['title'][:22]}",
                )
                set_flash("success", f"已采用新标题并保存为新版本（原稿仍完整保留）。")
                st.rerun()

    st.divider()
    st.markdown("### 二、首段开头吸引力诊断（6项标准）与 3 类替代开头")
    st.metric("当前首段评分", f"{op.get('opening_score_100', 0):.1f} / 100")
    if op.get("issues"):
        bullet_list(op["issues"])

    paras = quality_scoring_service.split_paragraphs(art["content"])
    for idx, alt in enumerate(op.get("alternative_openings") or [], 1):
        with st.container(border=True):
            l_col, r_col = st.columns([4.2, 1.2], vertical_alignment="center")
            l_col.markdown(f"**替代开头 {idx}（{alt.get('style_type', '')}）**")
            l_col.markdown(alt.get("content", ""))
            l_col.caption(f"改写理由：{alt.get('reason', '')}")
            if r_col.button("替换首段(建新版本)", key=f"diag_apply_open_{art['id']}_{idx}", width="stretch"):
                new_paras = [alt["content"].strip(), *paras[1:]] if paras else [alt["content"].strip()]
                writing_studio_repo.append_article_version(
                    art["id"],
                    title=art["title"],
                    lead_paragraph=alt["content"].strip(),
                    content="\n\n".join(new_paras),
                    change_type="apply_opening",
                    optimization_action="optimize_opening",
                    change_note=f"采用诊断中心「{alt.get('style_type', '')}」开头",
                )
                set_flash("success", "已替换首段并生成新版本。")
                st.rerun()


def _render_ai_style_tab(art: dict, rep: dict) -> None:
    aid = int(art["id"])
    rec_id = rep.get("expression_record_id")
    rec = quality_repo.get_expression_record(int(rec_id)) if rec_id else None
    if rec is None:
        recs = quality_repo.list_expression_records(aid, limit=1)
        rec = recs[0] if recs else None

    st.info(title_style_checks.AI_STYLE_DISCLAIMER, title="AI腔写作风格诊断边界说明")

    with st.expander("快速添加个人不喜欢表达至 AI 黑名单（立即生效）", expanded=False):
        with st.form(f"diag_quick_bl_{aid}", clear_on_submit=True):
            bc1, bc2, bc3 = st.columns([1.3, 1.8, 1.8])
            b_cat = bc1.selectbox(
                "黑名单类别",
                ["words", "sentence_patterns", "paragraph_structures"],
                format_func={"words": "不喜欢的词语", "sentence_patterns": "不喜欢的固定句式", "paragraph_structures": "不喜欢的段落结构"}.get,
            )
            b_expr = bc2.text_input("禁用词句", placeholder="如：不容忽视的是 / 赋能")
            b_rep = bc3.text_input("默认自然替换词（可选，留空表示建议删去）", placeholder="如：更关键的是")
            if st.form_submit_button("加入个人黑名单"):
                try:
                    quality_preference_service.add_ai_blacklist_entry(b_cat, b_expr, b_rep)
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc))
                else:
                    set_flash("success", f"已将「{b_expr}」加入个人黑名单。")
                    st.rerun()

    if rec is None:
        st.info("暂无 AI 腔检测记录，请点击上方运行检查。")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("表达自然度得分", f"{rec.get('naturalness_score', 0):.1f} / 100")
    c2.metric("模板化风险等级", {"low": "低（自然平实）", "medium": "中（局部套路）", "high": "高（明显模板化）"}.get(rec.get("style_risk_level", "low"), "低"))
    c3.metric("可替换模板/黑名单项", len(rec.get("replacements") or []))

    if rec.get("summary"):
        st.caption(rec["summary"])

    reps_list = rec.get("replacements") or []
    if reps_list:
        st.markdown("#### 检出的模板化表达与黑名单命中（支持一键全部替换或自定义修改）")
        st.dataframe(reps_list, hide_index=True, alt="AI腔与黑名单表达替换建议表")
        if st.button("一键执行上述替代表达（保护原稿并生成新版本）", type="primary", key=f"diag_1click_style_{rec['id']}"):
            res = title_style_checks.apply_expression_replacements(aid, reps_list)
            set_flash("success", f"已完成去套路替换，生成新版本 v{res['version_no']}。")
            st.rerun()
    else:
        st.success("未检出高频重复套话或个人黑名单表达（偶发单次常规过渡词不作误判）。")


def _render_originality_tab(art: dict, rep: dict) -> None:
    aid = int(art["id"])
    rec_id = rep.get("originality_record_id")
    rec = quality_repo.get_originality_record(int(rec_id)) if rec_id else None
    if rec is None:
        recs = quality_repo.list_originality_records(aid, limit=1)
        rec = recs[0] if recs else None
    if rec is None:
        st.info("尚未运行原创性风险检查，请点击上方运行。")
        return

    st.warning(rec.get("scope_notice"), title="原创性风险比对范围声明（非官方全网查重）")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("整体相似风险", {"low": "低风险", "medium": "中度相似提示", "high": "高相似风险"}.get(rec.get("overall_risk_level", "low"), "低"))
    c2.metric("已对比本地/参考文档", f"{rec.get('compared_doc_count', 0)} 篇")
    c3.metric("单篇最高片段重合率", f"{float(rec.get('max_similarity_ratio') or 0)*100:.1f}%")
    c4.metric("命中相似片段数", len(rec.get("matches") or []))

    if rec.get("over_reliance_doc_title"):
        st.error(f"过度依赖单篇参考文章预警：《{rec['over_reliance_doc_title']}》，建议引入多源材料重塑分析框架。")

    matches = rec.get("matches") or []
    if not matches:
        st.success("在当前比对资料库范围内，未检出连续重复文本、句式换词洗稿或段落结构照搬。")
    else:
        for idx, m in enumerate(matches, 1):
            with st.container(border=True):
                st.markdown(
                    f"**风险项 {idx} · 位置：{m.get('article_position')}** "
                    f"`:orange-badge[{m.get('match_type')}]` · 对照来源：《{m.get('ref_title')}》"
                )
                col_l, col_r = st.columns(2)
                col_l.caption(f"**本文疑似相似片段**：\n{m.get('article_excerpt')}")
                col_r.caption(f"**参考资料对应片段**：\n{m.get('ref_excerpt')}")
                st.markdown(f"- **风险原因**：{m.get('risk_reason')}\n- **修改建议**：:green[{m.get('fix_suggestion')}]")


def _render_logic_tab(art: dict, rep: dict) -> None:
    aid = int(art["id"])
    rec_id = rep.get("logic_record_id")
    rec = quality_repo.get_logic_record(int(rec_id)) if rec_id else None
    if rec is None:
        recs = quality_repo.list_logic_records(aid, limit=1)
        rec = recs[0] if recs else None
    if rec is None:
        st.info("尚未运行逻辑与可读性诊断，请点击上方运行。")
        return

    metrics = rec.get("readability_metrics") or {}
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("逻辑严密性得分", f"{rec.get('logic_score', 0):.1f} / 100")
    c2.metric("可读性得分", f"{rec.get('readability_score', 0):.1f} / 100")
    c3.metric("典型财经逻辑谬误", f"{len(rec.get('finance_fallacies') or [])} 处")
    c4.metric("平均段落字数", f"{metrics.get('avg_paragraph_chars', 0)} 字")

    if rec.get("finance_fallacies"):
        with st.container(border=True):
            st.markdown("#### :red[检出财经文章典型因果与推演谬误]")
            st.dataframe(rec["finance_fallacies"], hide_index=True, alt="6类典型财经逻辑谬误检出表")

    issues = rec.get("issues") or []
    if not issues:
        st.success("全文因果链条自洽，未检出明显逻辑跳跃、重复堆砌或冗长段落。")
    else:
        st.markdown("#### 逻辑与可读性问题清单（附推荐重写示范）")
        for idx, it in enumerate(issues, 1):
            with st.container(border=True):
                st.markdown(f"**问题 {idx}（第 {it.get('paragraph_index', 1)} 段）· {it.get('issue_category', '逻辑问题')}**")
                st.caption(f"原文片段：「{it.get('excerpt', '')}」")
                st.markdown(f"- **原因**：{it.get('reason', '')}\n- **修改建议**：{it.get('suggestion', '')}")
                if it.get("recommended_rewrite"):
                    st.code(it["recommended_rewrite"], language=None)


def _render_empathy_tab(sub: dict) -> None:
    emp = sub.get("empathy_diagnosis") or {}
    if not emp:
        st.info("当前报告未包含共情与读者价值诊断，请运行「共情与读者价值诊断」或「一键完整诊断」。")
        return
    st.caption(f"ℹ️ {emp.get('disclaimer', '')}")
    st.metric("读者共鸣与情绪分寸评分", f"{emp.get('empathy_score_100', 0):.1f} / 100")

    chks = emp.get("checks") or {}
    if chks.get("manufactures_anxiety") or chks.get("empty_chicken_soup") or chks.get("forced_sensationalism"):
        st.warning("检测到文章存在贩卖焦虑、空洞鸡汤或刻意煽情倾向，建议改用平实真实的日常投资决策视角。", title="情绪分寸风险提示")

    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
            st.markdown("##### 读者可能产生的情绪体感（仅供参考）")
            bullet_list(emp.get("likely_reader_feelings") or [])
        with st.container(border=True):
            st.markdown("##### 较易引发理性共鸣的段落")
            bullet_list([f"第{p.get('paragraph_index')}段：{p.get('excerpt')}（{p.get('why', '')}）" if isinstance(p, dict) else str(p) for p in (emp.get("resonant_paragraphs") or [])] or ["暂无突出共鸣段"])
    with c2:
        with st.container(border=True):
            st.markdown("##### 缺乏代入感或分寸失当的段落")
            bullet_list([f"第{p.get('paragraph_index')}段：{p.get('excerpt')}（{p.get('issue', '')}）" if isinstance(p, dict) else str(p) for p in (emp.get("weak_empathy_paragraphs") or [])] or ["未见生硬说教或煽情段"])
        with st.container(border=True):
            st.markdown("##### 推荐优化表达方式")
            bullet_list(emp.get("recommended_expressions") or emp.get("improvement_points") or [])


def render() -> None:
    show_flash()
    st.title("文章质量诊断中心")
    st.caption(
        "覆盖观点型、热点解读型、共情型、产业链分析型微头条与财经深度文章五类体裁 · "
        "融合确定性规则、AI语义分析与可靠事实源核查，发现问题、解释原因、定位段落并联动定向改稿与复检。"
    )

    art = quality_article_picker.select_target_article("diag")
    if art is None:
        return
    aid = int(art["id"])

    with st.expander(f"查看编号定位原文（《{art['title']}》 · v{art['version_no']} · {art['word_count']} 字）", expanded=False):
        st.markdown(f"### {art['title']}")
        st.markdown(quality_scoring_service.format_numbered_paragraphs(art["content"]))

    ai_ok = show_task_model("article_quality_check")
    if not ai_ok:
        st.caption("提示：当前未配置可用 AI API Key，系统将自动使用确定性规则引擎与本地资料库执行完整离线诊断，绝不中断工作流。")

    op1, op2, op3 = st.columns([2.0, 2.2, 1.8], vertical_alignment="bottom")
    use_ext = op3.checkbox("启用合法公开搜索辅助核验", value=False, key=f"diag_ext_{aid}")

    if op1.button("一键运行完整质量诊断（全部模块）", type="primary", key=f"diag_full_run_{aid}", width="stretch"):
        with st.spinner("正在按体裁标准执行 9 维评分、15 项事实核查、观点/增量/产业链、标题开头、AI腔、原创度、逻辑与共情全量诊断..."):
            try:
                quality_diagnosis_engine.run_quality_diagnosis(
                    aid, scope="full", use_external_search=bool(use_ext), allow_ai=ai_ok
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"诊断执行异常：{exc}")
            else:
                set_flash("success", f"已完成《{art['title'][:22]}》（v{art['version_no']}）完整质量诊断，历史诊断档案已独立保存。")
                st.rerun()

    sc_col, btn_col = op2.columns([1.8, 1.1], vertical_alignment="bottom")
    single_keys = [k for k in quality_diagnosis_engine.SINGLE_MODULE_LABELS if k != "full"]
    picked_scope = sc_col.selectbox(
        "或选择单项检查模块",
        single_keys,
        format_func=quality_diagnosis_engine.SINGLE_MODULE_LABELS.get,
        key=f"diag_single_sel_{aid}",
    )
    if btn_col.button("运行单项", key=f"diag_single_btn_{aid}", width="stretch"):
        with st.spinner(f"正在执行「{quality_diagnosis_engine.SINGLE_MODULE_LABELS[picked_scope]}」..."):
            quality_diagnosis_engine.run_quality_diagnosis(
                aid, scope=picked_scope, use_external_search=bool(use_ext), allow_ai=ai_ok
            )
            set_flash("success", f"已完成「{quality_diagnosis_engine.SINGLE_MODULE_LABELS[picked_scope]}」单项检查。")
            st.rerun()

    # 快捷流转导航条
    nav1, nav2, nav3, nav4 = st.columns(4)
    if nav1.button("打开文章优化与版本对比 →", key=f"diag_go_opt_{aid}", width="stretch"):
        go_to("quality_optimize_diff", fcp_diag_article_id=aid)
    if nav2.button("打开财经事实核查专页 →", key=f"diag_go_fc_{aid}", width="stretch"):
        go_to("factcheck", fcp_diag_article_id=aid)
    if nav3.button("进入发布前审核中心 →", key=f"diag_go_pre_{aid}", width="stretch"):
        go_to("pre_publish_review", fcp_diag_article_id=aid)
    if nav4.button("调整诊断规则与质量偏好 →", key=f"diag_go_rule_{aid}", width="stretch"):
        go_to("quality_rules")

    reports = quality_repo.list_quality_reports(generated_article_id=aid, limit=30)
    if not reports:
        st.info("该作品尚无第四阶段质量诊断报告。请点击上方「一键运行完整质量诊断」或选择任意单项检查。")
        return

    st.divider()
    h_col1, h_col2 = st.columns([3.5, 1.5], vertical_alignment="bottom")
    sel_rep_idx = h_col1.selectbox(
        f"查看诊断历史记录（共 {len(reports)} 份独立报告，新诊断绝不覆盖旧报告）",
        list(range(len(reports))),
        format_func=lambda i: (
            f"报告 #{reports[i]['id']} · 范围:{quality_diagnosis_engine.SINGLE_MODULE_LABELS.get(reports[i]['report_scope'], reports[i]['report_scope'])} "
            f"· 版本 v{reports[i]['article_version_no']} · 综合分:{reports[i]['overall_score']:.1f} · {reports[i]['created_at']}"
        ),
        key=f"diag_rep_hist_{aid}",
    )
    active_rep = reports[sel_rep_idx]
    if h_col2.button("认可当前文章质量（记入偏好）", key=f"diag_approve_art_{active_rep['id']}", width="stretch"):
        quality_repo.record_quality_feedback(
            feedback_type="approve_article",
            generated_article_id=aid,
            report_id=active_rep["id"],
            valued_dimensions=["independent_view", "fact_accuracy"],
            comment=f"用户认可《{art['title'][:25]}》v{art['version_no']} 的写作风格与质量",
        )
        set_flash("success", "已记录您对该篇作品质量的认可。")
        st.rerun()

    view = st.segmented_control(
        "选择专项诊断报告视图",
        options=[
            "1. 综合评分详情",
            "2. 事实核查",
            "3. 观点独立性",
            "4. 信息增量",
            "5. 产业链分析",
            "6. 标题与开头",
            "7. AI腔与黑名单",
            "8. 原创性风险",
            "9. 逻辑与可读性",
            "10. 共情诊断",
        ],
        default="1. 综合评分详情",
        key=f"diag_subview_{aid}",
    ) or "1. 综合评分详情"

    sub = active_rep.get("sub_reports") or {}
    if view == "1. 综合评分详情":
        _render_score_overview(art, active_rep)
    elif view == "2. 事实核查":
        fc_id = active_rep.get("fact_check_record_id")
        fc_rec = writing_studio_repo.get_fact_check_record(int(fc_id)) if fc_id else writing_studio_repo.get_latest_fact_check(aid)
        if fc_rec:
            factcheck.render_fact_check_detail(fc_rec)
        else:
            st.info("尚未生成事实核查记录，请运行完整诊断或事实核查。")
    elif view == "3. 观点独立性":
        _render_opinion_tab(sub)
    elif view == "4. 信息增量":
        _render_infogain_tab(sub)
    elif view == "5. 产业链分析":
        _render_chain_tab(sub)
    elif view == "6. 标题与开头":
        _render_title_opening_tab(art, sub)
    elif view == "7. AI腔与黑名单":
        _render_ai_style_tab(art, active_rep)
    elif view == "8. 原创性风险":
        _render_originality_tab(art, active_rep)
    elif view == "9. 逻辑与可读性":
        _render_logic_tab(art, active_rep)
    elif view == "10. 共情诊断":
        _render_empathy_tab(sub)
