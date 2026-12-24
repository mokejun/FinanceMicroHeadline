"""资料研究（第三阶段）：研究任务、资料收集与 AI 整理、研究汇总、事实分类。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import news, research, topics
from finance_workbench.services import research_service
from finance_workbench.services.ai_json import AIOutputError, AIServiceError
from finance_workbench.services.page_fetcher import PageFetchError
from finance_workbench.services.research_service import ResearchError
from finance_workbench.ui.common import set_flash, show_flash

_STATUS_LABELS = research.RESEARCH_STATUSES
_STATUS_OPTIONS = ["全部"] + list(_STATUS_LABELS)
_GRADE_OPTIONS = list(research.SOURCE_GRADES)
_FACT_TYPE_OPTIONS = list(research.FACT_TYPES)


def _select_task(task_id: int) -> None:
    st.session_state["fmh_research_task_id"] = task_id


def _render_new_task_form() -> None:
    with st.expander("新建研究任务", expanded=False):
        with st.form("research_new_task_form"):
            title = st.text_input("研究任务名称", key="research_new_title", placeholder="如：储能电池产业链研究")
            col1, col2 = st.columns(2)
            theme = col1.text_input("研究主题（可选）", key="research_new_theme")
            source_info = col2.text_input("任务来源（可选）", key="research_new_source_info", placeholder="如：来自智能选题 / 手动创建")
            note = st.text_area("备注（可选）", key="research_new_note", height=70)
            submitted = st.form_submit_button("创建研究任务", type="primary", key="research_new_submit")
        if submitted:
            try:
                task_id = research.create_task(
                    title,
                    research_theme=theme,
                    source_info=source_info,
                    user_note=note,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state["fmh_research_task_id"] = task_id
                set_flash("success", f"研究任务 #{task_id} 已创建。")
                st.rerun()


def _render_sources_tab(task: dict) -> None:
    task_id = task["id"]
    sources = research.list_sources(task_id)
    st.markdown("**添加研究资料**")
    st.caption(
        "没有接入通用搜索 API：资料通过“公开网页链接读取”或“仅保存链接”“手动粘贴正文”三种方式收集；"
        "网页访问受限（401/403）时会停止读取，不做绕过。"
    )
    add_cols = st.tabs(["公开网页链接 / 仅保存链接", "手动粘贴正文", "从热点新闻导入"])

    with add_cols[0]:
        with st.form(f"research_add_link_form_{task_id}"):
            url = st.text_input("资料链接", key=f"research_link_url_{task_id}", placeholder="https://")
            col1, col2 = st.columns([2, 1])
            link_title = col1.text_input("资料标题（抓取时可选）", key=f"research_link_title_{task_id}")
            fetch = col2.checkbox("尝试读取公开网页正文", value=True, key=f"research_link_fetch_{task_id}")
            col3, col4 = st.columns(2)
            source_name = col3.text_input("来源名称（可选）", key=f"research_link_source_name_{task_id}")
            link_submitted = st.form_submit_button("添加链接资料", key=f"research_add_link_submit_{task_id}")
        if link_submitted:
            try:
                result = research_service.add_link_source(task_id, url, title=link_title, source_name=source_name, fetch=fetch)
            except (PageFetchError, ResearchError, ValueError) as exc:
                st.error(str(exc))
            else:
                message = f"资料 #{result['source_id']} 已添加。"
                if result["fetched"]:
                    message += f" 已读取正文 {result['content_chars']} 字，可点击「AI 整理」提取要点。"
                else:
                    message += " 已仅保存链接。"
                set_flash("success", message)
                st.rerun()

    with add_cols[1]:
        with st.form(f"research_add_paste_form_{task_id}"):
            paste_title = st.text_input("资料标题", key=f"research_paste_title_{task_id}")
            col1, col2, col3 = st.columns([2, 1, 2])
            paste_source = col1.text_input("来源名称（可选）", key=f"research_paste_source_{task_id}")
            paste_grade = col2.selectbox(
                "来源等级",
                _GRADE_OPTIONS,
                index=2,
                format_func=lambda key: research.SOURCE_GRADES[key],
                key=f"research_paste_grade_{task_id}",
            )
            paste_url = col3.text_input("原文链接（可选）", key=f"research_paste_url_{task_id}", placeholder="https://")
            paste_published = st.text_input("发布时间（可选，未知留空）", key=f"research_paste_published_{task_id}", placeholder="如 2026-12-20 08:00")
            paste_content = st.text_area("资料正文", key=f"research_paste_content_{task_id}", height=160)
            paste_submitted = st.form_submit_button("保存资料", key=f"research_add_paste_submit_{task_id}")
        if paste_submitted:
            try:
                source_id = research_service.add_paste_source(
                    task_id,
                    paste_title,
                    paste_content,
                    source_name=paste_source,
                    source_grade=paste_grade,
                    url=paste_url,
                    published_at=paste_published,
                )
            except (ResearchError, ValueError) as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"资料 #{source_id} 已保存。")
                st.rerun()

    with add_cols[2]:
        with st.form(f"research_add_news_form_{task_id}"):
            recent = news.list_news(limit=100)
            options = [item["id"] for item in recent]
            labels = {item["id"]: f"#{item['id']} {item['title']}" for item in recent}
            picked = st.selectbox(
                "选择已采集的热点新闻",
                options,
                format_func=lambda nid: labels.get(nid, str(nid)),
                key=f"research_news_pick_{task_id}",
            ) if options else None
            news_submitted = st.form_submit_button("导入为研究资料", key=f"research_add_news_submit_{task_id}", disabled=not options)
        if not options:
            st.caption("暂无已采集新闻，请先到「新闻采集（原热点雷达）」采集或手动添加。")
        if news_submitted and picked:
            try:
                source_id = research_service.add_news_source(task_id, int(picked))
            except (ResearchError, ValueError) as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"已导入新闻 #{picked} 为资料 #{source_id}。")
                st.rerun()

    st.divider()
    if not sources:
        st.info("还没有研究资料，请从上方添加。")
        return
    st.markdown(f"**研究资料（{len(sources)} 份）**")
    unanalyzed = [s for s in sources if not s.get("ai_analyzed")]
    if st.button(f"批量 AI 整理资料（{len(unanalyzed)} 份未整理）", key=f"research_analyze_all_{task_id}", disabled=not unanalyzed):
        progress = st.progress(0.0)
        status = st.empty()

        def _callback(done: int, total: int, title: str) -> None:
            if total:
                progress.progress(min(done / total, 1.0))
            status.caption(f"AI 整理进度 {done}/{total} · {title}")

        with st.spinner("正在调用 AI 整理资料..."):
            summary_result = research_service.analyze_sources(task_id, only_unanalyzed=True, progress_callback=_callback)
        st.session_state["fmh_research_analyze_result"] = summary_result
        set_flash(
            "success" if not summary_result["errors"] else "warning",
            f"资料整理完成：成功 {summary_result['ok']} 份，失败 {summary_result['failed']} 份。",
        )
        st.rerun()

    for source in sources:
        source_id = source["id"]
        with st.container(border=True):
            grade_label = research.SOURCE_GRADES.get(source["source_grade"], source["source_grade"])
            method_label = research.COLLECTION_METHODS.get(source["collection_method"], source["collection_method"])
            status_text = "已 AI 整理" if source.get("ai_analyzed") else "未整理"
            st.markdown(f"**#{source_id} {source['title']}** 　`{grade_label}` · {method_label} · {status_text}")
            meta = f"来源：{source['source_name'] or '未知'} · 发布时间：{source['published_at'] or '未知'} · 采集时间：{source['collected_at']}"
            if source["url"]:
                st.markdown(f"[原文链接]({source['url']}) · {meta}")
            else:
                st.caption(meta)
            if source.get("summary"):
                st.markdown(f"**摘要**：{source['summary']}")
            if source.get("key_facts"):
                st.markdown("**关键事实**")
                for fact in source["key_facts"]:
                    st.markdown(f"- {fact}")
            if source.get("companies"):
                st.markdown(f"**涉及公司**：{'、'.join(str(x) for x in source['companies'])}")
            if source.get("industries"):
                st.markdown(f"**涉及行业**：{'、'.join(str(x) for x in source['industries'])}")
            if source.get("related_data"):
                st.markdown(f"**相关数据**：{'；'.join(str(x) for x in source['related_data'])}")
            if source.get("credibility_note"):
                st.markdown(f"**可靠性说明**：{source['credibility_note']}")
            if source.get("evidence_gap") and source["evidence_gap"] != "暂无":
                st.warning(f"资料不足：{source['evidence_gap']}")
            if source.get("ai_updated_at"):
                st.caption(f"AI 整理时间：{source['ai_updated_at']}")
            for field, label in (
                ("confirmed_facts", "已确认事实"),
                ("media_reports", "媒体报道"),
                ("unverified_info", "尚待核实"),
                ("reasonable_inferences", "合理推断"),
                ("author_opinions", "作者观点"),
            ):
                values = source.get(field) or []
                if values:
                    st.markdown(f"**{label}**：" + "；".join(str(x) for x in values))

            action_cols = st.columns([1, 1, 3])
            analyze_label = "重新 AI 整理" if source.get("ai_analyzed") else "AI 整理"
            if action_cols[0].button(analyze_label, key=f"research_analyze_source_{source_id}", use_container_width=True):
                with st.spinner("正在调用 AI 整理资料..."):
                    try:
                        research_service.analyze_source(source_id)
                    except (AIServiceError, AIOutputError, ResearchError, ValueError) as exc:
                        st.error(str(exc))
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"整理失败：{exc.__class__.__name__}: {str(exc)[:150]}")
                    else:
                        set_flash("success", f"资料 #{source_id} 已完成 AI 整理。")
                        st.rerun()
            confirm_key = f"fmh_research_confirm_del_source_{source_id}"
            if action_cols[1].button("删除", key=f"research_delete_source_{source_id}", use_container_width=True):
                st.session_state[confirm_key] = True
                st.rerun()
            if st.session_state.get(confirm_key):
                st.warning("确认删除这份资料及其事实条目？")
                confirm_cols = st.columns([1, 1, 4])
                if confirm_cols[0].button("确认删除", key=f"research_confirm_del_source_{source_id}", type="primary"):
                    research.delete_source(source_id)
                    st.session_state.pop(confirm_key, None)
                    set_flash("success", f"资料 #{source_id} 已删除。")
                    st.rerun()
                if confirm_cols[1].button("取消", key=f"research_cancel_del_source_{source_id}"):
                    st.session_state.pop(confirm_key, None)
                    st.rerun()
            with st.expander(f"查看资料正文 #{source_id}"):
                content = source.get("content") or "（无正文）"
                st.text(content[:4000])


def _render_summary_tab(task: dict) -> None:
    task_id = task["id"]
    sources = research.list_sources(task_id)
    if st.button("AI 研究汇总（根据全部资料生成研究摘要与产业链梳理）", type="primary", key=f"research_summarize_{task_id}"):
        with st.spinner("正在调用 AI 汇总研究资料..."):
            try:
                research_service.analyze_task(task_id)
            except (AIServiceError, AIOutputError, ResearchError, ValueError) as exc:
                st.error(str(exc))
            except Exception as exc:  # noqa: BLE001
                st.error(f"研究汇总失败：{exc.__class__.__name__}: {str(exc)[:150]}")
            else:
                set_flash("success", f"研究任务 #{task_id} 已完成 AI 汇总。")
                st.rerun()
    if not task.get("research_summary") and not task.get("industry_chain"):
        st.info("尚未进行 AI 研究汇总。可先添加并整理资料，再点击上方按钮生成研究摘要、产业链梳理和待核实问题。")
        return

    st.markdown(f"**研究摘要**：{task.get('research_summary') or '（无）'}")
    chain = task.get("industry_chain") or {}
    if isinstance(chain, dict) and chain:
        st.markdown("**产业链梳理**")
        for key, label in (("upstream", "上游"), ("midstream", "中游"), ("downstream", "下游")):
            values = chain.get(key) or []
            if values:
                st.markdown(f"- {label}：" + "；".join(str(x) for x in values))
        if chain.get("description"):
            st.markdown(f"- 说明：{chain['description']}")
        elif chain.get("summary"):
            st.markdown(f"- 说明：{chain['summary']}")
    if task.get("open_questions"):
        st.markdown("**需要继续核实的问题**")
        for question in task["open_questions"]:
            st.markdown(f"- {question}")
    if task.get("research_risks"):
        st.markdown("**研究风险提示**")
        for risk in task["research_risks"]:
            st.markdown(f"- {risk}")
    if task.get("research_gaps"):
        st.markdown(f"**研究缺口**：{task['research_gaps']}")
    if task.get("suggested_companies"):
        st.markdown("**建议关注的公司（仅来自资料）**")
        for company in task["suggested_companies"]:
            if isinstance(company, dict):
                code = f"（{company['code']}）" if company.get("code") else ""
                st.markdown(f"- **{company.get('name', '')}**{code}：{company.get('reason', '')}")
            else:
                st.markdown(f"- {company}")
    if task.get("analysis_updated_at"):
        st.caption(f"AI 汇总时间：{task['analysis_updated_at']} · 资料 {len(sources)} 份")


def _render_facts_tab(task: dict) -> None:
    task_id = task["id"]
    facts = research.list_facts(task_id)
    if not facts:
        st.info("暂无事实分类条目。资料完成「AI 整理」后会自动生成已确认事实、媒体报道、尚待核实、合理推断、作者观点分类。")
        return
    st.caption(f"共 {len(facts)} 条事实分类（来自 AI 资料整理，可按需人工补充/核对）")
    st.markdown("**手动添加一条事实**")
    with st.form(f"research_add_fact_form_{task_id}"):
        col1, col2 = st.columns([1, 3])
        fact_type = col1.selectbox(
            "事实类型",
            _FACT_TYPE_OPTIONS,
            format_func=lambda key: research.FACT_TYPES[key],
            key=f"research_fact_type_{task_id}",
        )
        content = col2.text_input("事实内容", key=f"research_fact_content_{task_id}")
        fact_submitted = st.form_submit_button("添加事实", key=f"research_fact_submit_{task_id}")
    if fact_submitted:
        try:
            research.add_fact(task_id, None, fact_type, content, note="人工添加")
        except ValueError as exc:
            st.error(str(exc))
        else:
            set_flash("success", "事实条目已添加。")
            st.rerun()

    for fact_type in _FACT_TYPE_OPTIONS:
        items = [fact for fact in facts if fact["fact_type"] == fact_type]
        if not items:
            continue
        st.markdown(f"**{research.FACT_TYPES[fact_type]}（{len(items)}）**")
        for fact in items:
            cols = st.columns([8, 1])
            meta = f"（{fact['source_name'] or '未知来源'}）" if fact.get("source_name") else ""
            note = f" — {fact['note']}" if fact.get("note") else ""
            cols[0].markdown(f"- {fact['content']}{meta}{note}")
            if cols[1].button("删除", key=f"research_fact_delete_{fact['id']}", use_container_width=True):
                research.delete_fact(fact["id"])
                set_flash("success", "事实条目已删除。")
                st.rerun()


def _render_task_detail(task: dict) -> None:
    task_id = task["id"]
    st.markdown(f"## 研究任务 #{task_id}：{task['title']}")
    status_label = _STATUS_LABELS.get(task["status"], task["status"])
    source_count = research.count_sources(task_id)
    facts_count = len(research.list_facts(task_id))
    st.caption(
        f"状态：{status_label} · 来源：{task['source_info'] or '手动创建'} · 资料 {source_count} 份 · 事实条目 {facts_count} 条"
        + (f" · 关联选题 #{task['topic_id']}" if task.get("topic_id") else "")
    )

    with st.expander("任务信息与编辑", expanded=False):
        with st.form(f"research_task_edit_form_{task_id}"):
            new_title = st.text_input("任务名称", value=task["title"], key=f"research_edit_title_{task_id}")
            new_theme = st.text_input("研究主题", value=task["research_theme"], key=f"research_edit_theme_{task_id}")
            new_status = st.selectbox(
                "研究状态",
                list(_STATUS_LABELS),
                index=list(_STATUS_LABELS).index(task["status"]),
                format_func=lambda key: _STATUS_LABELS[key],
                key=f"research_edit_status_{task_id}",
            )
            new_note = st.text_area("备注", value=task["user_note"], height=70, key=f"research_edit_note_{task_id}")
            keywords_text = st.text_input(
                "研究关键词（逗号分隔）",
                value="，".join(str(x) for x in (task.get("keywords") or [])),
                key=f"research_edit_keywords_{task_id}",
            )
            saved = st.form_submit_button("保存任务信息", key=f"research_task_edit_save_{task_id}")
        if saved:
            try:
                keywords = [
                    part.strip() for part in (keywords_text or "").replace("，", ",").split(",") if part.strip()
                ]
                research.update_task(
                    task_id,
                    title=new_title,
                    research_theme=new_theme,
                    status=new_status,
                    user_note=new_note,
                    keywords=keywords,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"研究任务 #{task_id} 已保存。")
                st.rerun()
        confirm_key = f"fmh_research_confirm_del_task_{task_id}"
        if st.button("删除整个研究任务", key=f"research_delete_task_{task_id}"):
            st.session_state[confirm_key] = True
            st.rerun()
        if st.session_state.get(confirm_key):
            st.warning("确认删除该研究任务？任务下的资料与事实条目会一并删除，不可恢复。")
            cc = st.columns([1, 1, 4])
            if cc[0].button("确认删除任务", key=f"research_confirm_del_task_{task_id}", type="primary"):
                research.delete_task(task_id)
                st.session_state.pop(confirm_key, None)
                st.session_state.pop("fmh_research_task_id", None)
                set_flash("success", f"研究任务 #{task_id} 已删除。")
                st.rerun()
            if cc[1].button("取消", key=f"research_cancel_del_task_{task_id}"):
                st.session_state.pop(confirm_key, None)
                st.rerun()

    if task.get("topic_id"):
        topic = topics.get_topic(task["topic_id"])
        if topic:
            with st.expander("关联智能选题详情", expanded=False):
                st.markdown(f"**{topic['title']}** · 综合评分 {topic['total_score']:g} · {topic['recommendation_level']}")
                if topic["core_facts"]:
                    st.markdown("事件核心事实")
                    for fact in topic["core_facts"]:
                        st.markdown(f"- {fact}")
                if topic["verification_questions"]:
                    st.markdown("需要核实的问题")
                    for question in topic["verification_questions"]:
                        st.markdown(f"- {question}")

    tabs = st.tabs(["研究资料", "AI 研究汇总", "事实分类"])
    with tabs[0]:
        _render_sources_tab(task)
    with tabs[1]:
        _render_summary_tab(task)
    with tabs[2]:
        _render_facts_tab(task)


def _render_sent_topics() -> None:
    st.subheader("来自智能选题的研究任务")
    sent_topics = topics.list_sent_to_research()
    if not sent_topics:
        st.info("暂无研究任务。可在「智能选题」页面选择选题并点击「发送到资料研究」。")
        return
    st.caption(f"共 {len(sent_topics)} 个选题已发送到资料研究")
    for topic in sent_topics:
        with st.container(border=True):
            st.markdown(f"**{topic['title']}**")
            latest = topics.get_latest_score(topic["id"]) or {}
            st.caption(
                f"来自智能选题 #{topic['id']} · 综合评分 {topic['total_score']:g}/100 · "
                f"{topic['recommendation_level']} · 发送时间：{topic['sent_to_research_at']}"
            )
            existing = research.find_task_by_topic(topic["id"])
            act = st.columns([1.4, 3])
            if existing:
                act[0].button(
                    f"打开研究任务 #{existing['id']}",
                    key=f"research_open_from_topic_{topic['id']}",
                    on_click=_select_task,
                    args=(existing["id"],),
                    use_container_width=True,
                )
            else:
                if act[0].button("创建研究任务", key=f"research_from_topic_{topic['id']}", type="primary", use_container_width=True):
                    try:
                        task_id = research_service.create_task_from_topic(topic["id"])
                        topics.mark_sent_to_research(topic["id"])
                    except ResearchError as exc:
                        st.error(str(exc))
                    else:
                        st.session_state["fmh_research_task_id"] = task_id
                        set_flash("success", f"已为选题 #{topic['id']} 创建研究任务 #{task_id}，并导入关联热点新闻作为资料。")
                        st.rerun()
            if topic["reason"]:
                st.markdown(f"**推荐理由**：{topic['reason']}")
            if topic["core_facts"]:
                st.markdown("**事件核心事实**")
                for fact in topic["core_facts"]:
                    st.markdown(f"- {fact}")
            if topic["chain_direction"]:
                st.markdown(f"**产业链分析方向**：{topic['chain_direction']}")
            if topic["verification_questions"]:
                st.markdown("**需要进一步核实的问题**")
                for question in topic["verification_questions"]:
                    st.markdown(f"- {question}")
            if latest.get("reasons"):
                with st.expander("查看五维评分理由"):
                    for key, label in topics.SCORE_DIMENSIONS:
                        st.markdown(
                            f"- **{label}**：{float(latest.get(key, 0)):g}/20 — {(latest['reasons'] or {}).get(key, '')}"
                        )


def render() -> None:
    show_flash()
    st.title("资料研究")
    st.caption("收集研究资料 → AI 整理资料并分类事实 → AI 研究汇总 → 用于微头条创作。所有资料与结论均可追溯来源。")

    task_count = research.count_tasks()
    all_sources = 0
    completed = sum(1 for task in research.list_tasks() if task["status"] == "completed")
    pending = sum(1 for task in research.list_tasks() if task["status"] == "pending")
    for task in research.list_tasks():
        all_sources += research.count_sources(task["id"])

    metric_cols = st.columns(4)
    metric_cols[0].metric("研究任务", task_count)
    metric_cols[1].metric("研究资料", all_sources)
    metric_cols[2].metric("已完成任务", completed)
    metric_cols[3].metric("待研究任务", pending)

    _render_new_task_form()

    st.divider()
    st.subheader("研究任务列表")
    filter_cols = st.columns([1.2, 2.5, 2])
    status_choice = filter_cols[0].selectbox(
        "状态筛选", _STATUS_OPTIONS, format_func=lambda key: "全部" if key == "全部" else _STATUS_LABELS[key], key="research_filter_status"
    )
    keyword = filter_cols[1].text_input("搜索任务名称 / 主题 / 摘要 / 备注", key="research_filter_keyword")
    tasks = research.list_tasks(status=None if status_choice == "全部" else status_choice, keyword=keyword)
    filter_cols[2].caption("资料整理采用「来源分级 + 事实分类」，不虚构资料中没有的信息。")

    if not tasks:
        st.info("暂无研究任务。可点击上方「新建研究任务」，或在下方「来自智能选题的研究任务」中为选题创建研究任务。")
    else:
        selected_task_id = st.session_state.get("fmh_research_task_id")
        for task in tasks:
            task_id = task["id"]
            with st.container(border=True):
                cols = st.columns([6, 1.2])
                cols[0].markdown(
                    f"**#{task_id} {task['title']}** 　`{_STATUS_LABELS.get(task['status'], task['status'])}` · 资料 {research.count_sources(task_id)} 份"
                )
                meta = f"主题：{task['research_theme'] or '未填写'} · 来源：{task['source_info'] or '手动创建'} · 更新于 {task['updated_at']}"
                if task.get("research_summary"):
                    meta += f"\n\n摘要：{task['research_summary'][:160]}"
                cols[0].caption(meta)
                cols[1].button(
                    "查看" if selected_task_id != task_id else "正在查看",
                    key=f"research_open_task_{task_id}",
                    on_click=_select_task,
                    args=(task_id,),
                    use_container_width=True,
                )

        selected = research.get_task(selected_task_id) if selected_task_id else None
        if selected_task_id and selected is None:
            st.session_state.pop("fmh_research_task_id", None)
        if selected:
            st.divider()
            _render_task_detail(selected)
        else:
            st.caption("点击任务上的「查看」展开任务详情、资料与 AI 汇总。")

    st.divider()
    _render_sent_topics()
