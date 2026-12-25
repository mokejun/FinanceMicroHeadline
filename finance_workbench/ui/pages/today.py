"""今日选题：打开即看到按写作价值排序的财经热点，一键进入出稿。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.services import today_service, topic_ai_analysis, toutiao_hot_service
from finance_workbench.ui.common import go_to

TOP_N = 12


def _go_draft(topic_id: int, angle: str = "") -> None:
    go_to("quick_draft", qd_topic_id=int(topic_id), qd_angle=angle)


def _refresh(label: str) -> None:
    with st.spinner(label):
        res = today_service.refresh_now()
    st.session_state["today_refresh_msg"] = (
        f"新增 {res.new} 条财经资讯，过滤非财经 {res.filtered} 条"
        + "".join(f"；{n}" for n in res.notices if n.startswith("头条热榜"))
        + (f"；{len(res.errors)} 个源失败：" + "、".join(n for n, _ in res.errors) if res.errors else "")
    )


def _render_topic(topic: dict, rank: int) -> None:
    with st.container(border=True):
        head, actions = st.columns([5, 2], vertical_alignment="center")
        with head:
            title = f"**{rank}. {topic['title']}**"
            if topic.get("source_url"):
                title = f"**{rank}. [{topic['title']}]({topic['source_url']})**"
            st.markdown(title)
            demoted = {"券商评级简讯", "汇总早报", "头条热榜", "只有标题"}
            tags = ""
            if heat := topic.get("toutiao_heat"):
                trend = f"·{heat['trend']}" if heat["trend"] else ""
                tags += f":red-badge[头条热榜 {toutiao_hot_service.format_heat(heat['hot_value'])}{trend}] "
            tags += " ".join(f":blue-badge[{r}]" for r in topic["today_reasons"] if r not in demoted)
            if "只有标题" in topic["today_reasons"]:
                tags += " :orange-badge[只有标题，无原文]"
            for d in ("汇总早报", "券商评级简讯"):
                if d in topic["today_reasons"]:
                    tags += f" :gray-badge[{d}]"
            meta = f"{topic.get('source_name') or '未知来源'} · {topic.get('published_at') or topic.get('collected_at', '')[:16]}"
            st.caption(f"{meta}　{tags}")
            if topic.get("summary"):
                st.write(topic["summary"][:140] + ("…" if len(topic["summary"]) > 140 else ""))
        with actions:
            if st.button("一键出稿", key=f"today_draft_{topic['id']}", type="primary", width="stretch"):
                _go_draft(topic["id"])
            if st.button("看写作角度", key=f"today_angle_{topic['id']}", width="stretch"):
                with st.spinner("AI 正在分析这条热点的写作角度（约 20–60 秒）…"):
                    out = topic_ai_analysis.analyze_hot_topic(int(topic["id"]))
                if out.status == "failed":
                    st.error(f"分析失败：{out.error}")
                else:
                    st.session_state[f"today_open_{topic['id']}"] = True

        angles = today_service.latest_angles(int(topic["id"]))
        if angles:
            with st.expander(f"推荐写作角度（{len(angles)}）", expanded=st.session_state.get(f"today_open_{topic['id']}", False)):
                for i, ang in enumerate(angles[:3]):
                    st.markdown(f"**{ang.get('angle_type', '')}｜{ang.get('title', '')}**")
                    if ang.get("core_view"):
                        st.write(ang["core_view"])
                    if ang.get("why_worth_writing"):
                        st.caption(f"为什么值得写：{ang['why_worth_writing']}")
                    if st.button("用这个角度出稿", key=f"today_use_{topic['id']}_{i}"):
                        _go_draft(topic["id"], ang.get("core_view") or ang.get("title", ""))


def render() -> None:
    st.title("今日选题")

    if not st.session_state.get("today_auto_checked"):
        st.session_state["today_auto_checked"] = True
        if today_service.needs_auto_refresh():
            _refresh("正在抓取最新财经资讯…")

    last = today_service.last_refresh_at()
    info, btn = st.columns([5, 1], vertical_alignment="center")
    with info:
        st.caption(
            f"上次刷新：{last:%m-%d %H:%M}" if last else "尚未刷新"
        )
        if msg := st.session_state.get("today_refresh_msg"):
            st.caption(msg)
    with btn:
        if st.button("刷新", width="stretch"):
            _refresh("正在抓取最新财经资讯…")
            st.rerun()

    picks_tab, heat_tab = st.tabs(["今日选题", "头条财经热度"])
    with picks_tab:
        topics = today_service.ranked_topics(limit=TOP_N)
        if not topics:
            st.info("近三天还没有财经热点。点右上角「刷新」抓取，或到「高级工具 → 信息源配置」检查订阅源。")
        else:
            st.caption(
                "排序：正在头条热榜上的财经话题优先（热度越高越靠前），其次是单事件政策、宏观和产业动向；"
                "早报拼盘与券商评级简讯靠后。热度是头条给出的话题热度，不是单篇文章的阅读量。"
            )
            for i, topic in enumerate(topics, start=1):
                _render_topic(topic, i)
    with heat_tab:
        _render_heat()


def _render_heat() -> None:
    last = toutiao_hot_service.last_capture_at()
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(
            (f"头条热榜上次抓取：{last:%m-%d %H:%M}。" if last else "还没有抓取过头条热榜，点右上角「刷新」。")
            + "应用开着时每小时自动抓一次；只保留政策、市场和民生钱包类财经话题，企业和人物动态已过滤。"
        )
        if st.button("去看同行高赞文章与 AI 进化", key="today_go_viral", icon=":material/auto_awesome:"):
            go_to("viral_learning")
    heat = [h for h in toutiao_hot_service.current_heat() if h["on_board"]]
    if heat:
        st.markdown("**现在在榜的财经话题**")
        st.dataframe(
            [
                {"名次": h["rank"], "话题": h["title"], "热度": h["hot_value"], "趋势": h["trend"], "子领域": h["subfield"]}
                for h in heat
            ],
            hide_index=True,
            width="stretch",
            column_config={"热度": st.column_config.NumberColumn(format="localized")},
        )

    days = st.segmented_control("统计范围", [7, 14, 30], default=7, format_func=lambda d: f"近 {d} 天")
    stats = toutiao_hot_service.subfield_stats(days=int(days or 7))
    if not stats["rows"]:
        st.info("还没有积累到热榜数据。")
        return
    st.markdown("**哪些财经子领域更容易上热榜**")
    st.caption(
        f"基于近 {days} 天里 {stats['captures']} 次抓取（覆盖 {stats['days_covered']} 天）。每个话题按它的峰值热度只算一次。"
        + ("数据不足一周时只能当参考，攒满一两周再看更准。" if stats["days_covered"] < 7 else "")
    )
    st.bar_chart(stats["rows"], x="子领域", y="峰值热度合计", horizontal=True, sort="-峰值热度合计")
    st.dataframe(
        stats["rows"],
        hide_index=True,
        width="stretch",
        column_config={
            "峰值热度合计": st.column_config.NumberColumn(format="localized"),
            "平均峰值热度": st.column_config.NumberColumn(format="localized"),
        },
    )
    if dropped := toutiao_hot_service.dropped_today():
        with st.expander(f"今天被过滤的企业/人物动态（{len(dropped)}）"):
            st.caption("按你的设定不进选题。如果发现误杀了政策或市场类话题，告诉我调整规则。")
            for t in dropped:
                st.markdown(f"- {t}")
