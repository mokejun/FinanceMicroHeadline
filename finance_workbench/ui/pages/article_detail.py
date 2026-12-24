"""文章分析详情：原文（只读）、元数据、补充正文、AI 拆解与历史版本、反馈、存为案例、导出。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import feedback_repo, hot_topics_repo, materials_repo, preferences_repo, relations_repo
from finance_workbench.services import article_ai_analysis, material_storage, research_library_service
from finance_workbench.services.material_storage import MaterialStorageError
from finance_workbench.ui.ai_status import show_task_model
from finance_workbench.ui.article_common import PLATFORMS, article_badges, industry_options, parse_keywords, pick_article
from finance_workbench.ui.common import bullet_list, go_to, set_flash, show_flash, status_badge

_SECTION_LABELS = {
    "title": ("A 标题", {"type": "标题类型", "attraction_reason": "为什么吸引人", "emotion_words": "情绪词", "info_gap": "信息差", "numbers_or_events": "数字/热点事件", "clickbait_risk": "标题党风险"}),
    "opening": ("B 开头", {"first_paragraph_role": "第一段作用", "hook_method": "吸引继续阅读", "pain_point": "痛点", "conflict": "冲突", "data_or_event": "数据/事件开头"}),
    "structure": ("C 结构", {"type": "结构类型", "section_outline": "分段大纲", "paragraph_progression": "段落推进", "logic_chain": "论证逻辑", "information_density": "信息密度", "rhythm": "阅读节奏"}),
    "viewpoint": ("D 观点", {"core_view": "核心观点", "is_clear": "是否明确", "is_independent": "独立判断", "evidence": "论据", "counter_view_handled": "回应反方", "is_extreme": "是否偏激"}),
    "info_increment": ("E 信息增量", {"new_info": "新增信息", "chain_analysis": "产业链分析", "company_or_data": "公司/数据", "beyond_news": "是否只复述新闻"}),
    "emotion": ("F 情绪共鸣", {"reader_emotions": "读者情绪", "investor_hopes_anxieties": "投资者焦虑/期待", "empathy_points": "共鸣点"}),
    "ending": ("G 结尾", {"summary_style": "总结方式", "has_question": "提出问题", "interaction_guide": "引导互动", "comment_trigger": "引发评论"}),
}


def _render_meta(article: dict) -> None:
    st.subheader(article["title"])
    st.markdown(article_badges(article))
    c1, c2, c3 = st.columns(3)
    c1.markdown(f"**平台 / 作者**  \n{article['platform']} / {article['author'] or '未注明'}")
    c2.markdown(f"**发布时间**  \n{article['published_at'] or '未知'}")
    c3.markdown(f"**导入时间**  \n{article['collected_at']}（{article['import_method_label']}）")
    if article["source_url"]:
        st.markdown(f"原文链接：[{article['source_url'][:80]}]({article['source_url']})")
    if article.get("keywords"):
        st.markdown(" ".join(f"`{k}`" for k in article["keywords"]))
    st.caption("阅读量、点赞量、转发量：系统没有获取，也不做估算。")
    if article["notes"]:
        st.caption(f"备注：{article['notes']}")

    b1, b2, b3, b4, b5, b6 = st.columns(6)
    fav = "取消收藏" if article["is_favorite"] else "收藏"
    if b1.button(fav, key="ad_fav"):
        materials_repo.set_article_favorite(article["id"], not article["is_favorite"])
        st.rerun()
    if b2.button("存为优秀案例", key="ad_example", help="加入个人写作知识库的优秀案例"):
        latest = next((a for a in materials_repo.list_article_analyses(article["id"]) if a["status"] in ("success", "partial")), None)
        reason = "；".join(p["point"] for p in (latest or {}).get("method", {}).get("learnable_points", [])[:3]) if latest else ""
        structure = (latest or {}).get("result", {}).get("structure", {}).get("type", "") if latest else ""
        preferences_repo.add_writing_example(
            title=article["title"], content=article["content"][:3000], article_id=article["id"],
            source_url=article["source_url"], excellent_reason=reason, structure_notes=structure,
            source_info=f"{article['platform']} {article['author']}".strip(),
        )
        set_flash("success", "已加入个人写作知识库的优秀案例")
        st.rerun()
    b3.download_button(
        "导出 Markdown", research_library_service.export_article_markdown(article["id"]).encode("utf-8"),
        file_name=f"article_{article['id']}.md", mime="text/markdown", key="ad_export",
    )
    if b4.button("研究关联", key="ad_rel"):
        go_to("relations")
    if b5.button("送入质量诊断", key="ad_to_diag", help="无损建档并进入文章质量诊断中心"):
        from finance_workbench.models import quality_repo

        bridged = quality_repo.ensure_diagnosable_from_research_article(article["id"])
        go_to("article_diagnosis", fcp_diag_article_id=bridged["id"])
    if b6.button("引用去AI写作", type="primary", key="ad_to_ai_write", help="作为启发素材带入 AI 写作工作台"):
        go_to("ai_writing", fcp_writing_init_article_id=article["id"])

    with st.expander("编辑标题、平台、行业、关键词、备注（正文不可修改）"):
        with st.form("ad_meta_form"):
            title = st.text_input("标题", value=article["title"])
            c1, c2, c3 = st.columns(3)
            platform = c1.selectbox("平台", PLATFORMS, index=PLATFORMS.index(article["platform"]) if article["platform"] in PLATFORMS else len(PLATFORMS) - 1)
            author = c2.text_input("作者", value=article["author"])
            published_at = c3.text_input("发布时间", value=article["published_at"])
            options = industry_options()
            industry = st.selectbox("行业", options, index=options.index(article["industry"]) if article.get("industry") in options else 0)
            keywords = st.text_input("关键词", value="，".join(article.get("keywords") or []))
            notes = st.text_area("备注", value=article["notes"], height=70)
            if st.form_submit_button("保存"):
                try:
                    materials_repo.update_article_meta(
                        article["id"], title=title, platform=platform, author=author, published_at=published_at,
                        industry="" if industry == "未分类" else industry, keywords=parse_keywords(keywords), notes=notes,
                    )
                except materials_repo.ArticleRepoError as exc:
                    st.error(str(exc))
                else:
                    set_flash("success", "已保存")
                    st.rerun()


def _render_content(article: dict) -> None:
    if article["content"].strip():
        with st.expander(f"查看原文正文（{article['word_count']} 字，原始资料只读）"):
            st.text(article["content"][:30000])
        return
    st.warning("这篇文章还没有正文。" + (f"上次获取失败原因：{article['fetch_error']}" if article.get("fetch_error") else ""))
    c1, c2 = st.columns([1, 3])
    if article["source_url"] and c1.button("重新获取公开正文", key="ad_refetch"):
        with st.spinner("正在读取公开网页……"):
            ok, msg = material_storage.refetch_article_content(article["id"])
        set_flash("success" if ok else "warning", msg if ok else f"仍未获取到正文：{msg}")
        st.rerun()
    with c2.popover("手动粘贴正文"):
        text = st.text_area("正文", height=220, key="ad_supplement_text")
        if st.button("保存正文", key="ad_supplement_save"):
            try:
                material_storage.supplement_article_content(article["id"], text)
            except MaterialStorageError as exc:
                st.error(str(exc))
            else:
                set_flash("success", "已保存正文")
                st.rerun()


def _render_structure(result: dict) -> None:
    st.markdown(f"**文章概要：** {result.get('summary', '')}")
    tabs = st.tabs([label for label, _ in _SECTION_LABELS.values()])
    for tab, (key, (_, fields)) in zip(tabs, _SECTION_LABELS.items()):
        with tab:
            sec = result.get(key) or {}
            for field, label in fields.items():
                value = sec.get(field)
                if isinstance(value, list):
                    st.markdown(f"**{label}**")
                    bullet_list(value)
                else:
                    st.markdown(f"**{label}：** {value or '—'}")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**突出优点**")
        bullet_list(result.get("strengths"))
    with c2:
        st.markdown("**明显不足**")
        bullet_list(result.get("weaknesses"))


def _render_method(method: dict) -> None:
    if not method:
        st.caption("（写作方法总结未完成）")
        return
    st.markdown("**① 最值得学习的 3 个地方**")
    for p in method.get("learnable_points", []):
        st.markdown(f"- **{p['point']}**" + (f"：{p['how_to_apply']}" if p.get("how_to_apply") else ""))
    st.markdown("**② 不应该模仿的地方**")
    bullet_list(method.get("do_not_copy"))
    st.markdown("**③ 我的账号可以补充的信息**")
    bullet_list(method.get("info_we_can_add"))
    st.markdown(f"**④ 独立观点：** {method.get('independent_angle', '')}")
    st.markdown(f"**⑤ 加入产业链分析：** {method.get('industry_chain_addition', '')}")
    st.markdown(f"**⑥ 加入投资者共情：** {method.get('investor_empathy_addition', '')}")
    st.markdown("**⑦ 3 个原创方向**")
    for d in method.get("original_directions", []):
        with st.container(border=True):
            st.markdown(f"**{d['title']}**")
            st.caption(f"核心观点：{d['core_view']}　·　与原文的区别：{d['why_different']}")
    st.markdown("**⑧ 更好的原创文章结构**")
    bullet_list(method.get("better_structure"))


def _render_analysis(article: dict) -> None:
    st.markdown("#### AI 拆解")
    ready = show_task_model("article_structure_analysis")
    has_body = bool(article["content"].strip())
    analyses = materials_repo.list_article_analyses(article["id"])
    label = "重新分析（生成新版本，原文和旧版本都保留）" if analyses else "开始 AI 拆解"
    if not has_body:
        st.caption("需要先有正文才能拆解。")
    if st.button(label, key="ad_analyze", type="primary", disabled=not (ready and has_body)):
        with st.spinner("AI 拆解中：第一步结构分析，第二步写作方法与原创方向……"):
            try:
                outcome = article_ai_analysis.analyze_article(article["id"])
            except article_ai_analysis.ArticleAnalysisError as exc:
                set_flash("error", str(exc))
            else:
                level = {"success": "success", "partial": "warning"}.get(outcome.status, "error")
                set_flash(level, {"success": "拆解完成", "partial": f"部分完成：{outcome.error}"}.get(outcome.status, f"拆解失败：{outcome.error}"))
        st.rerun()
    if not analyses:
        st.caption("还没有拆解记录。")
        return
    labels = {a["id"]: f"v{a['version_no']} · {a['created_at'][:16]} · {a['status']}" for a in analyses}
    picked = st.selectbox("分析历史", list(labels), format_func=labels.get, key=f"ad_version_{article['id']}")
    rec = next(a for a in analyses if a["id"] == picked)
    st.markdown(
        f"{status_badge(rec['status'])} v{rec['version_no']} · {rec['finished_at'] or rec['started_at']} · "
        f"结构分析模型：{rec['model_name'] or '—'} · 方法总结模型：{rec['method_model_name'] or '—'} · "
        f"服务商：{rec['provider_name'] or '—'} · 提示词版本：{rec['prompt_version']}"
    )
    if rec["status"] == "failed":
        st.error(f"拆解失败：{rec['error_message']}")
        if rec["raw_response"]:
            with st.expander("模型原始输出"):
                st.text(rec["raw_response"][:8000])
        return
    if rec["error_message"]:
        st.warning(rec["error_message"])
    if rec["input_truncated"]:
        st.caption("原文较长，送入模型时保留了开头、结尾和抽样段落。")
    if (rec["result"].get("_meta") or {}).get("injection_flags"):
        st.warning("原文中检测到疑似指令文本，已作为数据处理，未执行。")
    for w in rec["originality_warnings"]:
        st.warning(w, icon=":material/content_copy:")
    t1, t2, t3 = st.tabs(["写作方法与原创方向", "A–G 系统拆解", "原始输出"])
    with t1:
        _render_method(rec["method"])
    with t2:
        _render_structure(rec["result"])
    with t3:
        st.text(rec["raw_response"][:15000] or "（无）")

    with st.expander("对这次拆解的反馈（会沉淀到个人写作知识库）"):
        with st.form(f"ad_feedback_{rec['id']}"):
            types = st.multiselect("反馈", feedback_repo.FEEDBACK_TYPES)
            comment = st.text_input("自定义意见")
            if st.form_submit_button("提交反馈"):
                try:
                    feedback_repo.add_feedback("article_analysis", rec["id"], types, comment)
                except feedback_repo.FeedbackError as exc:
                    st.error(str(exc))
                else:
                    set_flash("success", "感谢反馈，已保存")
                    st.rerun()


def _render_relations(article: dict) -> None:
    st.markdown("#### 关联热点与研究标签")
    for rel in relations_repo.topics_for_article(article["id"]):
        st.markdown(f"- 热点 #{rel['id']} {rel['title']}（{relations_repo.RELATION_TYPES.get(rel['relation_type'], '')}）")
    tags = relations_repo.list_tags("article", article["id"])
    if tags:
        st.markdown(" ".join(f":blue-badge[{relations_repo.TAG_TYPES[t['tag_type']]}：{t['tag_value']}]" for t in tags))
    with st.form("ad_tag_form", clear_on_submit=True):
        c1, c2, c3 = st.columns([1, 2, 2])
        tag_type = c1.selectbox("标签类型", list(relations_repo.TAG_TYPES), format_func=relations_repo.TAG_TYPES.get)
        value = c2.text_input("标签内容", placeholder="如：某上市公司 / HBM")
        note = c3.text_input("备注")
        if st.form_submit_button("添加标签"):
            try:
                relations_repo.add_tag("article", article["id"], tag_type, value, note=note)
            except relations_repo.RelationError as exc:
                st.error(str(exc))
            else:
                st.rerun()
    topics, total = hot_topics_repo.list_hot_topics(limit=100)
    if total:
        with st.form("ad_link_topic"):
            labels = {t["id"]: f"#{t['id']} {t['title'][:40]}" for t in topics}
            tid = st.selectbox("关联到热点", list(labels), format_func=labels.get)
            rtype = st.selectbox("关联类型", list(relations_repo.RELATION_TYPES), format_func=relations_repo.RELATION_TYPES.get)
            note = st.text_input("关联备注")
            if st.form_submit_button("建立关联"):
                relations_repo.link_topic_article(tid, article["id"], relation_type=rtype, note=note)
                set_flash("success", "已建立关联")
                st.rerun()


def render() -> None:
    show_flash()
    st.title("文章分析详情")
    article = pick_article()
    if article is None:
        return
    _render_meta(article)
    _render_content(article)
    st.divider()
    _render_analysis(article)
    st.divider()
    _render_relations(article)
