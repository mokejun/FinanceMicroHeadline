"""热点详情与 AI 分析。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import feedback_repo, hot_topics_repo, industry_repo
from finance_workbench.services import radar_service, topic_ai_analysis
from finance_workbench.ui.ai_status import show_task_model
from finance_workbench.ui.common import bullet_list, go_to, publish_time_badge, set_flash, show_flash, status_badge

_STATE_KEY = "fcp_radar_topic_id"


def _pick_topic() -> dict | None:
    rows, total = hot_topics_repo.list_hot_topics(limit=200)
    if not total:
        st.info("热点雷达里还没有热点。请先到「财经热点雷达」刷新订阅源、搜索或手动添加。", icon=":material/inbox:")
        return None
    current = st.session_state.get(_STATE_KEY)
    options = [r["id"] for r in rows]
    if current and current not in options:
        topic = hot_topics_repo.get_hot_topic(current)
        if topic:
            rows.insert(0, topic)
            options.insert(0, current)
    labels = {r["id"]: f"#{r['id']} {r['title'][:50]}" for r in rows}
    index = options.index(current) if current in options else 0
    # key 随当前热点变化，保证从列表页跳转过来时选中正确条目
    picked = st.selectbox("选择热点", options, index=index, format_func=labels.get, key=f"radar_detail_pick_{current}")
    if picked != current:
        st.session_state[_STATE_KEY] = picked
        hot_topics_repo.mark_read([picked])
    return hot_topics_repo.get_hot_topic(picked)


def _render_info(topic: dict) -> None:
    st.subheader(topic["title"])
    st.markdown(publish_time_badge(topic["published_at"]))
    c1, c2, c3 = st.columns(3)
    c1.markdown(f"**事件发生时间**  \n{topic['event_time'] or '未确认'}")
    c2.markdown(f"**系统采集时间**  \n{topic['collected_at']}")
    c3.markdown(f"**来源**  \n{topic['source_name'] or '未注明'}（{hot_topics_repo.ORIGIN_LABELS.get(topic['origin'], topic['origin'])}）")
    if topic["source_url"]:
        st.markdown(f"原文链接：[{topic['source_url'][:80]}]({topic['source_url']})")
    for link in topic["related_links"]:
        st.markdown(f"- 其他来源：{link.get('source_name', '')} [{link.get('title', '')[:40]}]({link.get('url', '')})")
    tags = [f":gray-badge[{i}]" for i in topic["industries"]] + [f"`{k}`" for k in topic["keywords"]]
    if tags:
        st.markdown(" ".join(tags))
    if topic["summary"]:
        st.markdown(f"> {topic['summary']}")
    if topic["user_note"]:
        st.caption(f"备注：{topic['user_note']}")

    b1, b2, b3, b4, _ = st.columns([1, 1, 1.1, 1.5, 1.2])
    fav = "取消收藏" if topic["is_favorite"] else "收藏"
    if b1.button(fav, key="rd_fav"):
        hot_topics_repo.set_favorite([topic["id"]], not topic["is_favorite"])
        set_flash("success", f"已{fav}")
        st.rerun()
    if topic["converted_topic_id"]:
        b2.markdown(f":green-badge[已转为选题 #{topic['converted_topic_id']}]")
    elif b2.button("转为选题", key="rd_convert", help="写入「智能选题」，可继续走原有研究与写作流程"):
        legacy_id = radar_service.convert_to_writing_topic(topic["id"])
        set_flash("success", f"已转为选题 #{legacy_id}，可在「智能选题」中查看")
        st.rerun()
    if b3.button("研究关联", key="rd_rel", help="关联文章、行业、公司与关键词"):
        go_to("relations", fcp_relation_topic_id=topic["id"])
    if b4.button("进入 AI 写作工作台", type="primary", key="rd_ai_write", help="携带本热点及关联研究素材进入第三阶段 AI 写作中心"):
        go_to("ai_writing", fcp_writing_init_topic_id=topic["id"])

    with st.expander("编辑行业、关键词、事件时间与备注"):
        with st.form("rd_edit_form"):
            names = industry_repo.category_names(enabled_only=False)
            industries = st.multiselect("行业", names, default=[i for i in topic["industries"] if i in names])
            keywords = st.text_input("关键词（逗号分隔）", value="，".join(topic["keywords"]))
            event_time = st.text_input("事件发生时间（可确认时填写）", value=topic["event_time"])
            note = st.text_area("备注", value=topic["user_note"], height=80)
            if st.form_submit_button("保存"):
                if event_time.strip() and not hot_topics_repo.normalize_time(event_time):
                    st.error("事件时间格式无法识别，请使用 2026-12-23 09:30 格式或留空")
                else:
                    kws = [k.strip() for k in keywords.replace("，", ",").split(",") if k.strip()]
                    hot_topics_repo.update_topic(topic["id"], industries=industries, keywords=kws, event_time=event_time, user_note=note)
                    set_flash("success", "已保存")
                    st.rerun()


def _render_content(topic: dict) -> None:
    st.markdown(f"#### 原文正文 · {hot_topics_repo.CONTENT_STATUS_LABELS.get(topic['content_status'], topic['content_status'])}")
    if topic["content_status"] == "unavailable":
        st.warning(f"正文无法获取：{topic['fetch_error'] or '未知原因'}。AI 分析将只基于标题和摘要，可手动粘贴正文。")
    if topic["raw_content"]:
        with st.expander(f"查看正文（{len(topic['raw_content'])} 字）"):
            st.text(topic["raw_content"][:20000])
    c1, c2 = st.columns([1, 3])
    if topic["source_url"] and c1.button("从原文链接获取正文", key="rd_fetch"):
        with st.spinner("正在读取公开网页……"):
            res = radar_service.fetch_topic_content(topic["id"])
        set_flash("success" if res.ok else "warning", "已获取正文" if res.ok else f"正文未获取：{res.error}")
        st.rerun()
    with c2.popover("手动粘贴正文"):
        text = st.text_area("正文", key="rd_manual_text", height=200)
        if st.button("保存正文", key="rd_manual_save"):
            try:
                radar_service.save_manual_content(topic["id"], text)
            except hot_topics_repo.HotTopicError as exc:
                st.error(str(exc))
            else:
                set_flash("success", "已保存手动粘贴的正文")
                st.rerun()


def _render_angles(angles: list[dict]) -> None:
    if not angles:
        st.caption("（无写作角度）")
        return
    for idx, a in enumerate(angles, 1):
        with st.container(border=True):
            st.markdown(f"**角度 {idx} · :blue-badge[{a['angle_type']}] {a['title']}**")
            st.markdown(f"**核心观点：** {a['core_view']}")
            st.markdown(f"**为什么值得写：** {a['why_worth_writing']}")
            st.markdown("**建议结构：**")
            bullet_list(a["structure"])
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**需补充的事实**")
                bullet_list(a["facts_needed"])
            with c2:
                st.markdown("**需补充的数据**")
                bullet_list(a["data_needed"])


def _render_result(rec: dict) -> None:
    result = rec["result"] or {}
    st.markdown(
        f"{status_badge(rec['status'])} 版本 v{rec['version_no']} · {rec['finished_at'] or rec['started_at']} · "
        f"模型：{rec['model_name'] or '—'} · 服务商：{rec['provider_name'] or '—'} · 提示词版本：{rec['prompt_version']}"
    )
    if rec["status"] == "failed":
        st.error(f"分析失败：{rec['error_message']}")
        if rec["raw_response"]:
            with st.expander("模型原始输出"):
                st.text(rec["raw_response"][:8000])
        return
    if rec["error_message"]:
        st.warning(rec["error_message"])
    notes = result.get("quality_notes", {})
    for note in notes.get("guard_notes", []):
        st.warning(note, icon=":material/gpp_maybe:")
    if notes.get("injection_flags"):
        st.warning("原文中检测到疑似指令文本，已作为数据处理，未执行。")
    if notes.get("input_truncated"):
        st.caption("原文较长，送入模型时保留了开头、结尾和抽样段落。")
    if notes.get("content_status") in ("not_fetched", "unavailable"):
        st.caption("本次分析没有正文，只基于标题和摘要。")

    event = result.get("event", {})
    fv = result.get("financial_value", {})
    cv = result.get("creation_value", {})
    fc = result.get("fact_check", {})
    t1, t2, t3, t4, t5, t6 = st.tabs(["写作角度", "事件本身", "财经价值", "创作价值", "事实核查", "原始输出"])
    with t1:
        _render_angles(result.get("writing_angles", []))
    with t2:
        st.markdown(f"**发生了什么：** {event.get('what_happened', '')}")
        st.markdown(f"**时间：** {event.get('when', '')}")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown("**涉及公司（资料中出现）**")
            bullet_list(event.get("involved_companies"))
        with c2:
            st.markdown("**涉及行业**")
            bullet_list(event.get("involved_industries"))
        with c3:
            st.markdown("**涉及政策**")
            bullet_list(event.get("involved_policies"))
        st.markdown("**已确认信息**")
        bullet_list(event.get("confirmed_info"))
        st.markdown("**尚未确认的信息**")
        bullet_list(event.get("unconfirmed_info"))
    with t3:
        st.markdown(f"**为什么重要：** {fv.get('why_important', '')}")
        st.markdown(f"**可能影响的市场：** {fv.get('market_impact', '')}")
        st.markdown(f"**影响周期：** {fv.get('time_horizon', '')}")
        st.markdown("**可能影响的产业链环节**")
        bullet_list(fv.get("chain_segments"))
        st.markdown("**可能受影响的公司**")
        companies = fv.get("possible_affected_companies", [])
        if not companies:
            st.caption("（无）")
        for c in companies:
            badge = ":green-badge[资料提及]" if c.get("in_source") else ":orange-badge[推测，需核实]"
            st.markdown(f"- {badge} **{c['name']}**：{c.get('relation', '')}（依据：{c.get('basis', '') or '未说明'}）")
        st.markdown("**潜在风险**")
        bullet_list(fv.get("risks"))
    with t4:
        for label, key in (("适合写微头条", "micro_headline_fit"), ("适合写深度文章", "deep_article_fit")):
            v = cv.get(key, {})
            st.markdown(f"**{label}：** {v.get('level', '') or '—'} · {v.get('reason', '')}")
        for label, key in (
            ("独立观点空间", "viewpoint_space"), ("读者共鸣", "reader_resonance"),
            ("信息增量", "info_increment"), ("上市公司研究延伸", "company_research_fit"),
        ):
            st.markdown(f"**{label}：** {cv.get(key, '')}")
    with t5:
        st.markdown("**① 有来源的事实**")
        facts = fc.get("sourced_facts", [])
        if not facts:
            st.caption("（无）")
        for f in facts:
            st.markdown(f"- {f['fact']}　:gray-badge[出处：{f['source']}]")
        st.markdown("**② AI 推理（不是事实）**")
        bullet_list(fc.get("ai_inferences"))
        st.markdown("**③ 尚未证实的信息**")
        bullet_list(fc.get("unverified"))
        st.markdown("**④ 需要进一步搜索的数据**")
        bullet_list(fc.get("need_search"))
    with t6:
        st.text(rec["raw_response"][:15000] or "（无）")


def _render_feedback(rec: dict) -> None:
    with st.expander("对这次分析的反馈（会沉淀到个人写作知识库）"):
        with st.form(f"rd_feedback_{rec['id']}"):
            types = st.multiselect("反馈", feedback_repo.FEEDBACK_TYPES)
            comment = st.text_input("自定义意见")
            if st.form_submit_button("提交反馈"):
                try:
                    feedback_repo.add_feedback("topic_analysis", rec["id"], types, comment)
                except feedback_repo.FeedbackError as exc:
                    st.error(str(exc))
                else:
                    set_flash("success", "感谢反馈，已保存")
                    st.rerun()
        for fb in feedback_repo.list_feedback(target_type="topic_analysis", target_id=rec["id"], limit=10):
            st.caption(f"{fb['created_at']}：{'、'.join(fb['feedback_types'])} {fb['comment']}")


def _render_analysis(topic: dict) -> None:
    st.markdown("#### AI 深度分析")
    ready = show_task_model("hotspot_analysis")
    analyses = hot_topics_repo.list_analyses(topic["id"])
    label = "重新分析（生成新版本，保留旧版本）" if analyses else "开始 AI 深度分析"
    if st.button(label, key="rd_analyze", type="primary", disabled=not ready):
        with st.spinner("AI 分析中：第一步新闻解读与事实核查，第二步财经价值与写作角度……"):
            outcome = topic_ai_analysis.analyze_hot_topic(topic["id"])
        level = {"success": "success", "partial": "warning"}.get(outcome.status, "error")
        set_flash(level, {"success": "分析完成", "partial": f"分析部分完成：{outcome.error}"}.get(outcome.status, f"分析失败：{outcome.error}"))
        st.rerun()
    if not analyses:
        st.caption("还没有分析记录。")
        return
    labels = {a["id"]: f"v{a['version_no']} · {a['created_at'][:16]} · {a['status']}" for a in analyses}
    picked = st.selectbox("分析版本", list(labels), format_func=labels.get, key=f"rd_version_{topic['id']}")
    rec = next(a for a in analyses if a["id"] == picked)
    _render_result(rec)
    _render_feedback(rec)


def render() -> None:
    show_flash()
    st.title("热点详情与AI分析")
    topic = _pick_topic()
    if topic is None:
        return
    _render_info(topic)
    st.divider()
    _render_content(topic)
    st.divider()
    _render_analysis(topic)
