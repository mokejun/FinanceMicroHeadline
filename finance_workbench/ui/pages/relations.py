"""研究关联：热点 ↔ 文章 ↔ 行业 / 上市公司 / 关键词，形成可导出的研究资料集合。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import hot_topics_repo, materials_repo, relations_repo
from finance_workbench.ui.common import publish_time_badge, set_flash, show_flash

_STATE_KEY = "fcp_relation_topic_id"


def _pick_topic() -> dict | None:
    rows, total = hot_topics_repo.list_hot_topics(limit=200)
    if not total:
        st.info("还没有热点。请先到「财经热点雷达」添加热点。", icon=":material/inbox:")
        return None
    current = st.session_state.get(_STATE_KEY) or st.session_state.get("fcp_radar_topic_id")
    ids = [r["id"] for r in rows]
    if current and current not in ids and hot_topics_repo.get_hot_topic(current):
        rows.insert(0, hot_topics_repo.get_hot_topic(current))
        ids.insert(0, current)
    labels = {r["id"]: f"#{r['id']} {r['title'][:50]}" for r in rows}
    picked = st.selectbox("选择热点", ids, index=ids.index(current) if current in ids else 0,
                          format_func=labels.get, key=f"rel_pick_{current}")
    st.session_state[_STATE_KEY] = picked
    return hot_topics_repo.get_hot_topic(picked)


def _linked_articles(topic: dict) -> None:
    st.markdown("#### 已关联文章")
    linked = relations_repo.articles_for_topic(topic["id"])
    if not linked:
        st.caption("还没有关联文章。")
    for a in linked:
        with st.container(border=True):
            c1, c2 = st.columns([6, 1])
            c1.markdown(f"**{a['title']}** :blue-badge[{relations_repo.RELATION_TYPES.get(a['relation_type'], a['relation_type'])}]")
            c1.caption(f"{a['platform']} · 关联于 {a['linked_at'][:16]}" + (f" · 备注：{a['relation_note']}" if a["relation_note"] else ""))
            if c2.button("取消关联", key=f"rel_unlink_{a['relation_id']}"):
                relations_repo.unlink(a["relation_id"])
                st.rerun()

    articles, total = materials_repo.list_articles(limit=300)
    if total:
        with st.form("rel_link_form", clear_on_submit=True):
            labels = {a["id"]: f"#{a['id']} {a['title'][:50]}" for a in articles}
            c1, c2 = st.columns([3, 1])
            aid = c1.selectbox("从资料库选择文章", list(labels), format_func=labels.get)
            rtype = c2.selectbox("关联类型", list(relations_repo.RELATION_TYPES), format_func=relations_repo.RELATION_TYPES.get)
            note = st.text_input("备注")
            if st.form_submit_button("关联"):
                relations_repo.link_topic_article(topic["id"], aid, relation_type=rtype, note=note)
                set_flash("success", "已关联")
                st.rerun()

    suggestions = relations_repo.suggest_articles_for_topic(topic["id"])
    if suggestions:
        st.markdown("#### 可能相关的文章（按行业、关键词、标题相似度本地推荐）")
        for art, score, reasons in suggestions:
            c1, c2 = st.columns([6, 1])
            c1.markdown(f"- {art['title']}　:gray-badge[{'；'.join(reasons)}]")
            if c2.button("关联", key=f"rel_suggest_{art['id']}"):
                relations_repo.link_topic_article(topic["id"], art["id"])
                st.rerun()


def _tags(topic: dict) -> None:
    st.markdown("#### 研究标签（行业 / 上市公司 / 关键词 / 研究主题）")
    tags = relations_repo.list_tags("hot_topic", topic["id"])
    for t in tags:
        c1, c2 = st.columns([6, 1])
        c1.markdown(f":blue-badge[{relations_repo.TAG_TYPES[t['tag_type']]}] {t['tag_value']}" + (f"　{t['note']}" if t["note"] else ""))
        if c2.button("移除", key=f"rel_tag_del_{t['id']}"):
            relations_repo.remove_tag(t["id"])
            st.rerun()
    with st.form("rel_tag_form", clear_on_submit=True):
        c1, c2, c3 = st.columns([1, 2, 2])
        tag_type = c1.selectbox("类型", list(relations_repo.TAG_TYPES), format_func=relations_repo.TAG_TYPES.get)
        value = c2.text_input("内容", placeholder="如：某上市公司名称")
        note = c3.text_input("备注", placeholder="如：资料提及 / 待核实")
        if st.form_submit_button("添加标签"):
            try:
                relations_repo.add_tag("hot_topic", topic["id"], tag_type, value, note=note)
            except relations_repo.RelationError as exc:
                st.error(str(exc))
            else:
                st.rerun()
    st.caption("上市公司标签只是研究线索，与事件的关系请以公告和权威来源为准。")


def _browse_tags() -> None:
    cloud = relations_repo.tag_cloud()
    if not cloud:
        return
    st.markdown("#### 按标签浏览研究积累")
    options = [f"{relations_repo.TAG_TYPES[c['tag_type']]}：{c['tag_value']}（{c['cnt']}）" for c in cloud]
    picked = st.selectbox("标签", range(len(options)), format_func=lambda i: options[i], key="rel_browse")
    tag = cloud[picked]
    found = relations_repo.entities_by_tag(tag["tag_type"], tag["tag_value"])
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**相关热点**")
        for t in found["topics"]:
            st.markdown(f"- #{t['id']} {t['title']}")
    with c2:
        st.markdown("**相关文章**")
        for a in found["articles"]:
            st.markdown(f"- #{a['id']} {a['title']}（{a['platform']}）")


def render() -> None:
    show_flash()
    st.title("研究关联")
    st.caption("把热点、研究文章、行业、上市公司和关键词连起来，逐步积累成研究资料集合。")
    topic = _pick_topic()
    if topic is None:
        return
    st.markdown(f"**{topic['title']}**　{publish_time_badge(topic['published_at'])}")
    if topic["industries"]:
        st.markdown(" ".join(f":gray-badge[{i}]" for i in topic["industries"]))
    st.download_button(
        "导出研究资料集合（Markdown）", relations_repo.research_collection_markdown(topic["id"]).encode("utf-8"),
        file_name=f"research_collection_{topic['id']}.md", mime="text/markdown", key="rel_export",
    )
    _tags(topic)
    st.divider()
    _linked_articles(topic)
    st.divider()
    _browse_tags()
