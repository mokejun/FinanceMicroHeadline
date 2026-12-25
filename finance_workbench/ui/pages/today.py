"""今日选题：打开即看到按写作价值排序的财经热点，一键进入出稿。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.services import today_service, topic_ai_analysis
from finance_workbench.ui.common import go_to

TOP_N = 12


def _go_draft(topic_id: int, angle: str = "") -> None:
    go_to("quick_draft", qd_topic_id=int(topic_id), qd_angle=angle)


def _refresh(label: str) -> None:
    with st.spinner(label):
        res = today_service.refresh_now()
    st.session_state["today_refresh_msg"] = (
        f"新增 {res.new} 条财经资讯，过滤非财经 {res.filtered} 条"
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
            demoted = {"券商评级简讯", "汇总早报"}
            tags = " ".join(f":blue-badge[{r}]" for r in topic["today_reasons"] if r not in demoted)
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

    topics = today_service.ranked_topics(limit=TOP_N)
    if not topics:
        st.info("近三天还没有财经热点。点右上角「刷新」抓取，或到「高级工具 → 信息源配置」检查订阅源。")
        return
    st.caption("按写作价值排序：单事件政策、宏观和产业动向靠前，早报拼盘与券商评级简讯靠后。排序只依据本地规则，不代表平台推荐数据。")
    for i, topic in enumerate(topics, start=1):
        _render_topic(topic, i)
