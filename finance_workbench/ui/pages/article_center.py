"""爆款文章研究中心：概览、自动搜索文章、搜索结果处理。"""

from __future__ import annotations

import streamlit as st

from finance_workbench import db
from finance_workbench.models import industry_repo, search_results_repo, sources_repo
from finance_workbench.services import article_search_service
from finance_workbench.services.material_storage import MaterialStorageError
from finance_workbench.ui.article_common import ARTICLE_STATE_KEY
from finance_workbench.ui.common import go_to, paginate, set_flash, show_flash

_DAYS = {"不限": None, "近 1 天": 1, "近 7 天": 7, "近 30 天": 30, "近一年": 365}


def _metrics() -> None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, SUM(CASE WHEN analysis_count > 0 THEN 1 ELSE 0 END) AS analyzed, "
            "SUM(CASE WHEN content_status = 'missing' THEN 1 ELSE 0 END) AS missing, SUM(is_favorite) AS fav "
            "FROM research_articles WHERE status = 'active'"
        ).fetchone()
    pending = search_results_repo.list_results(status="new", limit=1)[1]
    cols = st.columns(5)
    cols[0].metric("资料库文章", int(row["total"] or 0), border=True)
    cols[1].metric("已拆解", int(row["analyzed"] or 0), border=True)
    cols[2].metric("未获取正文", int(row["missing"] or 0), border=True)
    cols[3].metric("收藏", int(row["fav"] or 0), border=True)
    cols[4].metric("待处理搜索结果", pending, border=True)


def _search_tab() -> None:
    enabled = sources_repo.list_sources(enabled_only=True, adapter_types=sources_repo.SEARCH_ADAPTERS)
    if not enabled:
        st.info(
            "当前没有启用的搜索 API，自动搜索不可用（系统不会生成模拟结果）。"
            "可到「信息源配置」填写博查 / Tavily / Brave 的 API Key 并启用，或直接使用「文章导入」。",
            icon=":material/info:",
        )
    with st.form("ac_search_form"):
        c1, c2 = st.columns(2)
        keyword = c1.text_input("关键词", placeholder="例如：HBM 涨价")
        topic = c2.text_input("主题", placeholder="例如：存储周期 拐点")
        c3, c4, c5 = st.columns(3)
        industry = c3.selectbox("行业", ["不限", *industry_repo.category_names()])
        platform = c4.selectbox("平台（按链接域名筛选）", ["不限", *article_search_service.PLATFORM_DOMAINS])
        days = c5.selectbox("时间", list(_DAYS), index=2)
        picked = st.multiselect(
            "搜索服务", [s["id"] for s in enabled],
            format_func=lambda i: next(s["name"] for s in enabled if s["id"] == i),
        )
        submitted = st.form_submit_button("搜索", type="primary", disabled=not enabled)
    if submitted:
        with st.spinner("搜索中……"):
            res = article_search_service.search_articles(
                keyword=keyword, topic=topic, industry="" if industry == "不限" else industry,
                platform="" if platform == "不限" else platform, days=_DAYS[days], source_ids=picked or None,
            )
        for n in res.notices:
            st.info(n)
        for name, err in res.errors:
            st.warning(f"{name}：{err}")
        if res.result_ids:
            st.success(f"找到 {len(res.result_ids)} 条（新增 {res.new} 条），已保存到「搜索结果」，可以选择存入资料库。")


def _results_tab() -> None:
    c1, c2 = st.columns([1, 2])
    status_label = c1.selectbox("状态", ["未处理", "已存入资料库", "已忽略", "全部"], key="ac_res_status")
    query = c2.text_input("在结果中查找", key="ac_res_q")
    status = {v: k for k, v in search_results_repo.STATUS_LABELS.items()}.get(status_label, "")
    _, total = search_results_repo.list_results(status=status, query=query.strip(), limit=1)
    if total == 0:
        st.info("没有搜索结果。", icon=":material/inbox:")
        return
    st.caption("搜索结果只包含标题、链接和摘要片段；阅读量、点赞量等指标无法获取，系统不展示也不估算。")
    limit, offset = paginate(total, key="ac_res", page_size=15)
    rows, _ = search_results_repo.list_results(status=status, query=query.strip(), limit=limit, offset=offset)
    for r in rows:
        with st.container(border=True):
            st.markdown(f"**{r['title']}** :gray-badge[{search_results_repo.STATUS_LABELS[r['status']]}]")
            st.caption(
                f"{r['site_name'] or r['source_name']} · 发布 {r['published_at'] or '未知'} · 搜索于 {r['searched_at'][:16]} · 关键词：{r['query']}"
            )
            if r["snippet"]:
                st.caption(r["snippet"][:200])
            st.markdown(f"[打开原文]({r['url']})")
            if r["status"] == "saved" and r["saved_article_id"]:
                if st.button("查看资料库中的文章", key=f"ac_view_{r['id']}"):
                    go_to("article_detail", **{ARTICLE_STATE_KEY: r["saved_article_id"]})
                continue
            b1, b2, b3, _ = st.columns([1.4, 1.4, 1, 2])
            for btn, fetch, label in ((b1, True, "存入资料库并获取正文"), (b2, False, "只存标题和链接")):
                if btn.button(label, key=f"ac_save_{int(fetch)}_{r['id']}"):
                    with st.spinner("保存中……"):
                        try:
                            art, msg = article_search_service.save_result_to_library(r["id"], fetch_body=fetch)
                        except MaterialStorageError as exc:
                            set_flash("error", str(exc))
                        else:
                            set_flash("warning" if "未获取" in msg else "success", f"已保存《{art['title'][:30]}》。{msg}")
                    st.rerun()
            if r["status"] == "new" and b3.button("忽略", key=f"ac_ignore_{r['id']}"):
                search_results_repo.set_status(r["id"], "ignored")
                st.rerun()


def render() -> None:
    show_flash()
    st.title("爆款文章研究中心")
    st.caption("收集值得研究的文章，系统拆解写作方法，帮助形成自己的原创表达。不做仿写，不复制原文的独特表达。")
    _metrics()
    c1, c2, c3, _ = st.columns([1, 1, 1, 2])
    if c1.button("文章导入", key="ac_go_import"):
        go_to("article_import")
    if c2.button("研究资料库", key="ac_go_lib"):
        go_to("article_library")
    if c3.button("文章分析详情", key="ac_go_detail"):
        go_to("article_detail")
    t1, t2 = st.tabs(["自动搜索文章", "搜索结果"])
    with t1:
        _search_tab()
    with t2:
        _results_tab()
