"""财经热点雷达：热点列表（筛选/批量操作）、搜索与刷新、手动添加。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import hot_topics_repo, industry_repo, sources_repo
from finance_workbench.services import radar_service, topic_ai_analysis
from finance_workbench.ui.common import go_to, paginate, publish_time_badge, set_flash, show_flash

_SEL_PREFIX = "radar_sel_"
_DAYS_OPTIONS = {"不限": None, "近 1 天": 1, "近 3 天": 3, "近 7 天": 7, "近 30 天": 30}


def _selected(ids: list[int]) -> list[int]:
    return [i for i in ids if st.session_state.get(f"{_SEL_PREFIX}{i}")]


def _clear_selection(ids: list[int]) -> None:
    for i in ids:
        st.session_state.pop(f"{_SEL_PREFIX}{i}", None)


def _render_metrics() -> None:
    stats = hot_topics_repo.radar_stats()
    cols = st.columns(5)
    cols[0].metric("热点总数", stats["total"], border=True)
    cols[1].metric("今日发布/采集", stats["today"], border=True)
    cols[2].metric("未读", stats["unread"], border=True)
    cols[3].metric("已收藏", stats["favorites"], border=True)
    cols[4].metric("已 AI 分析", stats["analyzed"], border=True)


def _render_item(topic: dict) -> None:
    tid = topic["id"]
    with st.container(border=True):
        col_sel, col_body = st.columns([0.05, 0.95])
        with col_sel:
            st.checkbox("选择", key=f"{_SEL_PREFIX}{tid}", label_visibility="collapsed")
        with col_body:
            flags = []
            if not topic["is_read"]:
                flags.append(":blue-badge[未读]")
            if topic["is_favorite"]:
                flags.append(":violet-badge[已收藏]")
            if topic["is_analyzed"]:
                flags.append(":green-badge[已分析]")
            if topic["converted_topic_id"]:
                flags.append(":green-badge[已转选题]")
            st.markdown(f"**{topic['title']}** " + " ".join(flags))
            meta = [publish_time_badge(topic["published_at"])]
            meta.append(f"来源：{topic['source_name'] or '未注明'}")
            meta.append(f"采集：{topic['collected_at'][:16]}")
            if topic["related_links"]:
                meta.append(f"另有 {len(topic['related_links'])} 个来源报道")
            st.markdown(" · ".join(meta))
            tags = [f":gray-badge[{i}]" for i in topic["industries"]] + [f"`{k}`" for k in topic["keywords"][:6]]
            if tags:
                st.markdown(" ".join(tags))
            if topic["summary"]:
                summary = topic["summary"]
                st.caption(summary[:180] + ("…" if len(summary) > 180 else ""))
            if topic["source_url"]:
                st.markdown(f"[查看原文]({topic['source_url']})")
            b1, b2, b3, _ = st.columns([1.3, 1, 1, 3])
            if b1.button("详情与 AI 分析", key=f"radar_open_{tid}", type="primary"):
                hot_topics_repo.mark_read([tid])
                go_to("radar_detail", fcp_radar_topic_id=tid)
            fav_label = "取消收藏" if topic["is_favorite"] else "收藏"
            if b2.button(fav_label, key=f"radar_fav_{tid}"):
                hot_topics_repo.set_favorite([tid], not topic["is_favorite"])
                set_flash("success", f"已{fav_label}：{topic['title'][:30]}")
                st.rerun()
            if not topic["is_read"] and b3.button("标记已读", key=f"radar_read_{tid}"):
                hot_topics_repo.mark_read([tid])
                st.rerun()


def _batch_actions(page_ids: list[int]) -> None:
    selected = _selected(page_ids)
    st.caption(f"已选择 {len(selected)} 条（当前页）")
    c1, c2, c3, c4, c5 = st.columns(5)
    if c1.button("批量收藏", key="radar_batch_fav", disabled=not selected):
        n = hot_topics_repo.set_favorite(selected, True)
        _clear_selection(page_ids)
        set_flash("success", f"已收藏 {n} 条热点")
        st.rerun()
    if c2.button("标记已读", key="radar_batch_read", disabled=not selected):
        n = hot_topics_repo.mark_read(selected, True)
        _clear_selection(page_ids)
        set_flash("success", f"已标记 {n} 条为已读")
        st.rerun()
    if c3.button("批量 AI 分析", key="radar_batch_ai", disabled=not selected, type="primary"):
        if len(selected) > 10:
            st.warning("一次最多分析 10 条，以控制调用量和费用。")
        else:
            bar = st.progress(0.0, text="AI 分析中……")
            results = topic_ai_analysis.analyze_many(
                selected, progress=lambda i, total: bar.progress(i / total, text=f"AI 分析中 {i}/{total}")
            )
            ok = sum(1 for _, o, _ in results if o and o.status == "success")
            partial = sum(1 for _, o, _ in results if o and o.status == "partial")
            failed = [(tid, (o.error if o else err)) for tid, o, err in results if not o or o.status == "failed"]
            msg = f"批量分析完成：成功 {ok} 条，部分完成 {partial} 条，失败 {len(failed)} 条。"
            if failed:
                msg += f" 失败原因示例：{failed[0][1][:120]}"
            _clear_selection(page_ids)
            set_flash("warning" if failed else "success", msg)
            st.rerun()
    if c4.button("归档隐藏", key="radar_batch_archive", disabled=not selected, help="从列表隐藏，不删除数据"):
        n = hot_topics_repo.archive_topics(selected)
        _clear_selection(page_ids)
        set_flash("success", f"已归档 {n} 条（数据仍保留）")
        st.rerun()
    if c5.button("删除", key="radar_batch_delete", disabled=not selected, help="只能删除手动添加的热点"):
        st.session_state["radar_pending_delete"] = selected
    pending = st.session_state.get("radar_pending_delete")
    if pending:
        st.warning(f"确认删除所选 {len(pending)} 条？只会删除其中「用户手动添加」的热点，采集来的热点不会被删除（可用归档隐藏）。删除后不可恢复。")
        d1, d2, _ = st.columns([1, 1, 4])
        if d1.button("确认删除", key="radar_confirm_delete", type="primary"):
            deleted, skipped = hot_topics_repo.delete_user_added(pending)
            st.session_state.pop("radar_pending_delete", None)
            _clear_selection(page_ids)
            set_flash("success", f"已删除 {deleted} 条手动添加的热点" + (f"；{skipped} 条非手动添加，已跳过" if skipped else ""))
            st.rerun()
        if d2.button("取消", key="radar_cancel_delete"):
            st.session_state.pop("radar_pending_delete", None)
            st.rerun()


def _render_list_tab() -> None:
    industries = industry_repo.category_names()
    f1, f2, f3, f4 = st.columns([2.2, 1.4, 1.6, 1.4])
    with f1:
        range_labels = {k: v[0] for k, v in hot_topics_repo.TIME_RANGES.items()}
        time_range = st.segmented_control(
            "时间", options=list(range_labels), format_func=range_labels.get, default="latest", key="radar_f_time"
        ) or "latest"
    with f2:
        industry = st.selectbox("行业", ["全部行业", *industries], key="radar_f_industry")
    with f3:
        keyword = st.text_input("关键词", key="radar_f_kw", placeholder="空格分隔多个词")
    with f4:
        source = st.selectbox("来源", ["全部来源", *hot_topics_repo.list_source_names()], key="radar_f_source")
    t1, t2, _ = st.columns([1, 1, 3])
    favorite_only = t1.toggle("只看收藏", key="radar_f_fav")
    unread_only = t2.toggle("只看未读", key="radar_f_unread")
    filters = dict(
        time_range=time_range,
        industry="" if industry == "全部行业" else industry,
        keyword=keyword.strip(),
        source_name="" if source == "全部来源" else source,
        favorite_only=favorite_only,
        unread_only=unread_only,
    )
    _, total = hot_topics_repo.list_hot_topics(limit=1, **filters)
    if total == 0:
        st.info(
            "没有符合条件的热点。可以在「搜索与刷新」中刷新公开订阅源、导入原新闻采集库，或在「手动添加」中录入热点。",
            icon=":material/inbox:",
        )
        return
    limit, offset = paginate(total, key="radar_list", page_size=15)
    rows, _ = hot_topics_repo.list_hot_topics(limit=limit, offset=offset, **filters)
    _batch_actions([r["id"] for r in rows])
    for topic in rows:
        _render_item(topic)


def _source_label(src: dict) -> str:
    kind = "联网搜索" if src["adapter_type"] in sources_repo.SEARCH_ADAPTERS else "订阅源内匹配"
    return f"{src['name']}（{kind}）"


def _render_search_tab() -> None:
    enabled = sources_repo.list_sources(enabled_only=True)
    search_ready = [s for s in enabled if s["adapter_type"] in sources_repo.SEARCH_ADAPTERS]
    if not search_ready:
        st.info(
            "当前没有启用的搜索 API，关键词搜索只会在已启用的公开订阅源最新条目中匹配，不是全网搜索。"
            "如需联网搜索，请到「信息源配置」填写搜索 API Key 并启用。",
            icon=":material/info:",
        )
    with st.form("radar_search_form"):
        c1, c2, c3 = st.columns([2, 1.3, 1])
        query = c1.text_input("搜索关键词", placeholder="例如：HBM 涨价、人形机器人 订单")
        industry = c2.selectbox("行业", ["不限行业", *industry_repo.category_names()])
        days_label = c3.selectbox("时间范围", list(_DAYS_OPTIONS), index=3)
        picked = st.multiselect(
            "信息源（不选则使用全部已启用来源）", options=[s["id"] for s in enabled],
            format_func=lambda i: _source_label(next(s for s in enabled if s["id"] == i)),
        )
        submitted = st.form_submit_button("搜索并收集", type="primary")
    if submitted:
        with st.spinner("正在搜索……"):
            res = radar_service.search_hotspots(
                query,
                industry="" if industry == "不限行业" else industry,
                days=_DAYS_OPTIONS[days_label],
                source_ids=picked or None,
            )
        _show_run_result(res)

    st.divider()
    st.subheader("刷新与导入")
    c1, c2 = st.columns(2)
    with c1:
        st.caption("从已启用的公开 RSS / 网页热榜拉取最新条目（遇到访问限制会停止，不做绕过）")
        if st.button("刷新全部公开订阅源", key="radar_refresh", type="primary"):
            with st.spinner("正在刷新订阅源……"):
                res = radar_service.refresh_feeds()
            _show_run_result(res)
    with c2:
        st.caption("把原「新闻采集」库中的新闻导入雷达（原数据不变，已导入的不会重复）")
        if st.button("导入原新闻采集库", key="radar_import_legacy"):
            new, skipped = radar_service.import_legacy_news()
            st.success(f"导入完成：新增 {new} 条，与已有热点重复 {skipped} 条。")


def _show_run_result(res: radar_service.RadarRunResult) -> None:
    for note in res.notices:
        st.info(note)
    for name, err in res.errors:
        st.warning(f"{name}：{err}")
    if res.found:
        st.success(f"共获取 {res.found} 条：新增 {res.new} 条，与已有热点合并 {res.merged} 条。请到「热点列表」查看。")
    elif not res.errors and not res.notices:
        st.info("没有获取到新内容。")


def _render_manual_tab() -> None:
    st.caption("手动录入你看到的热点。发布时间、事件时间请按原文填写，不确定就留空，系统会显示为未知。")
    with st.form("radar_manual_form", clear_on_submit=False):
        title = st.text_input("热点标题 *", key="radar_m_title")
        url = st.text_input("原文链接", key="radar_m_url", placeholder="https://")
        c1, c2, c3 = st.columns(3)
        source_name = c1.text_input("来源名称", key="radar_m_source", placeholder="例如：财联社")
        published_at = c2.text_input("新闻发布时间", key="radar_m_pub", placeholder="2026-12-23 09:30")
        event_time = c3.text_input("事件发生时间（可确认时填写）", key="radar_m_event")
        industries = st.multiselect("行业（不选则自动按关键词归类）", industry_repo.category_names(), key="radar_m_ind")
        keywords = st.text_input("关键词（逗号分隔，可留空自动提取）", key="radar_m_kw")
        summary = st.text_area("摘要", key="radar_m_summary", height=80)
        content = st.text_area("正文（可粘贴；留空可尝试从链接获取）", key="radar_m_content", height=140)
        note = st.text_input("备注", key="radar_m_note")
        fetch = st.checkbox("没有粘贴正文时，尝试从原文链接获取公开正文", value=True, key="radar_m_fetch")
        submitted = st.form_submit_button("添加到热点雷达", type="primary")
    if not submitted:
        return
    if not title.strip():
        st.error("热点标题不能为空")
        return
    if url.strip() and not url.strip().startswith(("http://", "https://")):
        st.error("原文链接需以 http:// 或 https:// 开头")
        return
    for label, value in (("新闻发布时间", published_at), ("事件发生时间", event_time)):
        if value.strip() and not hot_topics_repo.normalize_time(value):
            st.error(f"{label}格式无法识别，请使用 2026-12-23 09:30 这样的格式，或留空")
            return
    kw_list = [k.strip() for k in keywords.replace("，", ",").split(",") if k.strip()]
    with st.spinner("正在保存……"):
        tid, created, msg = radar_service.add_manual_hotspot(
            title=title, url=url.strip(), summary=summary, content=content,
            published_at=published_at, event_time=event_time, source_name=source_name,
            industries=industries, keywords=kw_list, note=note, fetch_content=fetch,
        )
    if created:
        st.success(f"已添加热点 #{tid}。{msg}")
    else:
        st.warning(f"该热点与已有热点 #{tid} 重复，已把链接合并到已有条目，没有新建。")


def render() -> None:
    show_flash()
    st.title("财经热点雷达")
    st.caption("集中查看、筛选和分析财经热点。发布时间按原文记录，未知时明确标注，不臆造。")
    _render_metrics()
    tab_list, tab_search, tab_manual = st.tabs(["热点列表", "搜索与刷新", "手动添加"])
    with tab_list:
        _render_list_tab()
    with tab_search:
        _render_search_tab()
    with tab_manual:
        _render_manual_tab()
