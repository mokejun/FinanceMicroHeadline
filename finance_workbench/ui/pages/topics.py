"""智能选题中心（第二阶段）：AI 选题推荐、五维评分、人工管理与发送到资料研究。"""

from __future__ import annotations

import streamlit as st

from finance_workbench import db
from finance_workbench.models import news, topics
from finance_workbench.services import topic_center
from finance_workbench.services.ai_json import AIOutputError, AIServiceError
from finance_workbench.ui.common import set_flash, show_flash

_STATUS_LABELS = topics.TOPIC_STATUSES
_BUCKET_BADGES = {"priority": "优先推荐", "backup": "备选", "": ""}
_LEVEL_OPTIONS = ["全部", "优先推荐", "值得研究", "暂时备选", "暂缓创作"]


def _run_generate() -> None:
    status = st.empty()
    progress = st.progress(0.0)
    status.info("正在调用 AI 推荐选题并评分，可能需要半分钟到一分钟，请稍候...")

    def _callback(done: int, total: int, title: str) -> None:
        if total:
            progress.progress(min(done / total, 1.0))
        status.caption(f"评分进度 {done}/{total} · {title}")

    try:
        result = topic_center.generate_daily_topics(max_topics=topic_center.RECOMMEND_DEFAULT, progress_callback=_callback)
    except (AIServiceError, AIOutputError, topic_center.TopicCenterError) as exc:
        status.empty()
        progress.empty()
        st.error(str(exc))
        return
    except Exception as exc:  # noqa: BLE001
        status.empty()
        progress.empty()
        st.error(f"生成选题失败：{exc.__class__.__name__}: {str(exc)[:150]}")
        return
    st.session_state["fmh_topic_gen_result"] = result
    progress.empty()
    status.empty()
    if result["created"]:
        set_flash(
            "success" if not result["errors"] else "warning",
            f"今日选题生成完成：新增 {len(result['created'])} 个，优先推荐 {result['priority']} 个，"
            f"备选 {result['backup']} 个，跳过重复 {result['skipped_duplicates']} 个。",
        )
    else:
        set_flash("info", "没有生成新选题（可能全部与今日已有选题重复或模型未返回有效选题）。")
    st.rerun()


def _render_management_tab(topic: dict) -> None:
    topic_id = topic["id"]
    st.markdown("**修改选题标题**")
    with st.form(f"topic_title_form_{topic_id}"):
        new_title = st.text_input("选题标题", value=topic["title"], key=f"topic_title_input_{topic_id}")
        title_saved = st.form_submit_button("保存标题", key=f"topic_title_save_{topic_id}")
    if title_saved:
        try:
            topics.update_topic(topic_id, title=new_title)
            set_flash("success", f"选题 #{topic_id} 标题已更新。")
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))

    st.markdown("**个人备注**")
    with st.form(f"topic_note_form_{topic_id}"):
        note = st.text_area("备注", value=topic["user_note"], height=80, key=f"topic_note_input_{topic_id}")
        note_saved = st.form_submit_button("保存备注", key=f"topic_note_save_{topic_id}")
    if note_saved:
        topics.update_topic(topic_id, user_note=note)
        set_flash("success", f"选题 #{topic_id} 备注已保存。")
        st.rerun()

    st.markdown("**手动修改评分（每项 0-20 分，总分 100）**")
    latest = topic["latest_score"] or {}
    with st.form(f"topic_manual_score_form_{topic_id}"):
        score_inputs: dict[str, float] = {}
        cols = st.columns(5)
        for index, (key, label) in enumerate(topics.SCORE_DIMENSIONS):
            default_value = float(latest.get(key, 0) or 0)
            score_inputs[key] = cols[index].number_input(
                label, min_value=0.0, max_value=20.0, step=0.5, value=default_value, key=f"topic_manual_{key}_{topic_id}"
            )
        reason = st.text_input(
            "调整说明（可选，留空沿用原评分理由）", key=f"topic_manual_reason_{topic_id}", placeholder="如：结合个人判断上调"
        )
        manual_saved = st.form_submit_button("保存人工评分", key=f"topic_manual_save_{topic_id}")
    if manual_saved:
        try:
            score = topic_center.manual_override_score(topic_id, score_inputs, reason=reason)
            set_flash(
                "success",
                f"选题 #{topic_id} 已保存人工评分：总分 {score['total_score']:g} 分（{topics.level_for_score(score['total_score'])}）。",
            )
            st.rerun()
        except (ValueError, topic_center.TopicCenterError) as exc:
            st.error(str(exc))


def _render_topic_card(topic: dict) -> None:
    topic_id = topic["id"]
    status = topic["status"]
    total = topic["total_score"]
    latest = topic["latest_score"] or {}
    with st.container(border=True):
        badge_parts = []
        if topic["recommend_bucket"]:
            badge_parts.append(_BUCKET_BADGES[topic["recommend_bucket"]])
        badge_parts.append(_STATUS_LABELS.get(status, status))
        if topic["score_is_manual"]:
            badge_parts.append("人工评分")
        if topic["sent_to_research_at"]:
            badge_parts.append("已发送资料研究")
        st.markdown(f"`{' · '.join(badge_parts)}`")
        st.markdown(f"### {topic['title']}")
        st.markdown(
            f"**综合评分：{total:g} / 100** · {topic['recommendation_level']}"
            + (f" · 生成于 {topic['recommended_date'] or topic['generated_date']}" if (topic["recommended_date"] or topic["generated_date"]) else "")
        )

        action_cols = st.columns(7)
        fav_label = "取消收藏" if status == "favorited" else "收藏"
        if action_cols[0].button(fav_label, key=f"topic_fav_{topic_id}", use_container_width=True):
            topics.set_topic_status(topic_id, "active" if status == "favorited" else "favorited")
            set_flash("success", f"选题 #{topic_id} 已{'取消收藏' if status == 'favorited' else '收藏'}。")
            st.rerun()

        priority_label = "取消优先创作" if status == "priority" else "优先创作"
        if action_cols[1].button(priority_label, key=f"topic_priority_{topic_id}", use_container_width=True):
            topics.set_topic_status(topic_id, "active" if status == "priority" else "priority")
            set_flash("success", f"选题 #{topic_id} 已{'取消优先创作' if status == 'priority' else '标记为优先创作'}。")
            st.rerun()

        defer_label = "取消暂缓" if status == "deferred" else "暂缓"
        if action_cols[2].button(defer_label, key=f"topic_defer_{topic_id}", use_container_width=True):
            topics.set_topic_status(topic_id, "active" if status == "deferred" else "deferred")
            set_flash("success", f"选题 #{topic_id} 已{'取消暂缓' if status == 'deferred' else '标记为暂缓'}。")
            st.rerun()

        reject_label = "取消不采用" if status == "rejected" else "不采用"
        if action_cols[3].button(reject_label, key=f"topic_reject_{topic_id}", use_container_width=True):
            topics.set_topic_status(topic_id, "active" if status == "rejected" else "rejected")
            set_flash("success", f"选题 #{topic_id} 已{'取消不采用' if status == 'rejected' else '标记为不采用'}。")
            st.rerun()

        if action_cols[4].button("重新评分", key=f"topic_rescore_{topic_id}", use_container_width=True):
            with st.spinner("正在重新调用 AI 评分..."):
                try:
                    score = topic_center.score_topic(topic_id)
                except (AIServiceError, AIOutputError, topic_center.TopicCenterError) as exc:
                    st.error(str(exc))
                else:
                    set_flash(
                        "success",
                        f"选题 #{topic_id} 已重新评分：总分 {score['total_score']:g} 分（{topics.level_for_score(score['total_score'])}）。",
                    )
                    st.rerun()

        send_label = "重发资料研究" if topic["sent_to_research_at"] else "发送到资料研究"
        if action_cols[5].button(send_label, key=f"topic_send_research_{topic_id}", use_container_width=True):
            topics.mark_sent_to_research(topic_id)
            set_flash("success", f"选题 #{topic_id} 已发送到「资料研究」，可在该页面查看。")
            st.rerun()
        if action_cols[6].button("开始研究", key=f"topic_start_research_{topic_id}", use_container_width=True):
            from finance_workbench.services import research_service
            from finance_workbench.ui import nav

            try:
                task_id = research_service.create_task_from_topic(topic_id)
            except research_service.ResearchError as exc:
                st.error(str(exc))
            else:
                topics.mark_sent_to_research(topic_id)
                st.session_state["fmh_research_task_id"] = task_id
                set_flash("success", f"已为选题 #{topic_id} 创建研究任务 #{task_id}，正在打开「资料研究」。")
                st.switch_page(nav.get_page("research"))
        if topic["sent_to_research_at"]:
            st.caption(f"发送到资料研究时间：{topic['sent_to_research_at']}")

        with st.expander(f"选题详情与管理 #{topic_id}"):
            detail_tab, manage_tab = st.tabs(["选题详情", "管理与评分"])
            with detail_tab:
                if latest:
                    st.markdown("**五项分项评分**")
                    for key, label in topics.SCORE_DIMENSIONS:
                        reason = (latest.get("reasons") or {}).get(key, "")
                        st.markdown(f"- **{label}**：{float(latest.get(key, 0)):g} / 20 — {reason or '（无理由）'}")
                    st.caption(
                        f"评分记录时间：{latest.get('created_at', '')} · 模型：{latest.get('model') or '未知'}"
                        + (" · 人工调整" if latest.get("is_manual") else "")
                    )
                else:
                    st.warning("该选题尚未评分，可点击「重新评分」。")

                st.markdown(f"**推荐理由**：{topic['reason'] or '（无）'}")
                st.markdown("**事件核心事实**")
                for fact in topic["core_facts"] or ["（无）"]:
                    st.markdown(f"- {fact}")
                st.markdown(f"**产业链分析方向**：{topic['chain_direction'] or '（无）'}")
                st.markdown("**相关上市公司**")
                if topic["related_companies"]:
                    for company in topic["related_companies"]:
                        if isinstance(company, dict):
                            code = f"（{company['code']}）" if company.get("code") else ""
                            st.markdown(f"- {company.get('name', '')}{code}：{company.get('angle', '')}")
                        else:
                            st.markdown(f"- {company}")
                else:
                    st.markdown("- 暂无明确关联上市公司")
                st.markdown(f"**推荐写作角度**：{topic['writing_angle'] or '（无）'}")
                st.markdown("**需要进一步核实的问题**")
                for question in topic["verification_questions"] or ["（无）"]:
                    st.markdown(f"- {question}")
                st.markdown("**原始新闻来源**")
                if topic["sources"]:
                    for source in topic["sources"]:
                        url = str(source.get("url") or "")
                        title = str(source.get("title") or url)
                        if url.startswith(("http://", "https://")):
                            st.markdown(
                                f"- [{title}]({url}) · {source.get('source') or '未知来源'} · {source.get('published_at') or '时间未知'}"
                            )
                        else:
                            st.markdown(f"- {title} · {source.get('source') or '未知来源'}")
                else:
                    st.markdown("- （无来源记录）")
                if topic["user_note"]:
                    st.markdown(f"**个人备注**：{topic['user_note']}")
            with manage_tab:
                _render_management_tab(topic)


def render() -> None:
    show_flash()
    st.title("智能选题")
    st.caption(
        "根据「新闻采集」中的新闻自动推荐选题，按五个维度各 20 分（总分 100）评分。"
        "AI 评分只是辅助决策，最终由你决定；收藏的选题不会被自动删除。"
    )

    metric_cols = st.columns(5)
    metric_cols[0].metric("今日新增选题", topics.count_topics_today())
    metric_cols[1].metric("今日优先推荐", topics.count_priority_today())
    metric_cols[2].metric("已收藏选题", topics.count_favorited())
    metric_cols[3].metric("选题总数", topics.count_topics())
    metric_cols[4].metric("待分析热点", news.count_pending_analysis())

    action_cols = st.columns([1.6, 4])
    if action_cols[0].button("生成今日选题（最多 5 个）", type="primary", key="topics_generate", use_container_width=True):
        _run_generate()
    action_cols[1].caption("默认生成 5 个：评分最高且 ≥60 分的前 3 个为「优先推荐」，其后最多 2 个为「备选」；60 分以下为「暂缓创作」。")

    gen_result = st.session_state.get("fmh_topic_gen_result")
    if gen_result:
        with st.expander("最近一次生成结果", expanded=bool(gen_result.get("errors"))):
            st.caption(
                f"日期：{gen_result['date']} · 新增 {len(gen_result['created'])} 个 · "
                f"优先推荐 {gen_result['priority']} 个 · 备选 {gen_result['backup']} 个 · "
                f"跳过重复 {gen_result['skipped_duplicates']} 个"
            )
            for entry in gen_result["created"]:
                st.markdown(
                    f"- {entry['title']}：{entry['total_score']:g} 分（{_BUCKET_BADGES.get(entry['bucket']) or '未分层'}）"
                )
            for error in gen_result.get("errors") or []:
                st.markdown(f"- 评分失败：{error.get('title')} — {error.get('error')}")

    st.divider()
    filter_cols = st.columns([1.4, 1.4, 2.2, 1.2])
    status_choice = filter_cols[0].selectbox(
        "状态筛选",
        ["全部"] + list(_STATUS_LABELS),
        format_func=lambda key: "全部" if key == "全部" else _STATUS_LABELS[key],
        key="topics_filter_status",
    )
    level_choice = filter_cols[1].selectbox("推荐等级", _LEVEL_OPTIONS, key="topics_filter_level")
    keyword = filter_cols[2].text_input("搜索选题标题 / 理由 / 角度 / 备注", key="topics_filter_keyword")
    today_only = filter_cols[3].checkbox("只看今日推荐", key="topics_filter_today")

    rows = topics.list_topics(
        status=None if status_choice == "全部" else status_choice,
        level="" if level_choice == "全部" else level_choice,
        date=db.today_str() if today_only else "",
        keyword=keyword,
    )
    st.caption(f"共 {len(rows)} 个选题（按综合评分从高到低）")
    if not rows:
        st.info("暂无符合条件的选题。请先在「新闻采集（原热点雷达）」采集或手动添加新闻并完成 AI 分析，然后点击「生成今日选题」。")
        return
    for topic in rows:
        _render_topic_card(topic)
