"""文章研究资料库：检索、筛选、收藏、查看、删除、导出。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import materials_repo
from finance_workbench.services import research_library_service
from finance_workbench.ui.article_common import ARTICLE_STATE_KEY, article_badges, industry_options
from finance_workbench.ui.common import go_to, paginate, set_flash, show_flash


def _filters() -> dict:
    c1, c2, c3 = st.columns([2, 1.2, 1.2])
    keyword = c1.text_input("搜索标题 / 正文 / 作者 / 关键词 / 备注", key="al_kw")
    industries = ["全部行业", *sorted(set(industry_options()[1:]) | set(materials_repo.distinct_values("industry")))]
    industry = c2.selectbox("行业", industries, key="al_industry")
    platform = c3.selectbox("平台", ["全部平台", *materials_repo.distinct_values("platform")], key="al_platform")
    c4, c5, c6 = st.columns(3)
    favorite_only = c4.toggle("只看收藏", key="al_fav")
    status = c5.selectbox("正文状态", ["全部", "正文完整", "未获取正文"], key="al_status")
    analyzed = c6.selectbox("拆解状态", ["全部", "已拆解", "未拆解"], key="al_analyzed")
    return dict(
        keyword=keyword.strip(),
        industry="" if industry == "全部行业" else industry,
        platform="" if platform == "全部平台" else platform,
        favorite_only=favorite_only,
        content_status={"正文完整": "full", "未获取正文": "missing"}.get(status, ""),
        analyzed={"已拆解": True, "未拆解": False}.get(analyzed),
    )


def _render_row(art: dict) -> None:
    aid = art["id"]
    with st.container(border=True):
        st.markdown(f"**{art['title']}** {article_badges(art)}")
        st.caption(
            f"{art['platform']} · {art['author'] or '作者未注明'} · 发布 {art['published_at'] or '未知'} · "
            f"导入 {art['collected_at'][:16]} · {art['import_method_label']}"
            + (f" · 上次拆解 {art['last_analyzed_at'][:16]}" if art.get("last_analyzed_at") else "")
        )
        if art.get("keywords"):
            st.markdown(" ".join(f"`{k}`" for k in art["keywords"][:8]))
        if art["summary"]:
            st.caption(art["summary"][:150])
        if art["source_url"]:
            st.markdown(f"[原文链接]({art['source_url']})")
        b1, b2, b3, _ = st.columns([1.3, 1, 1, 3])
        if b1.button("查看与拆解", key=f"al_open_{aid}", type="primary"):
            go_to("article_detail", **{ARTICLE_STATE_KEY: aid})
        if b2.button("取消收藏" if art["is_favorite"] else "收藏", key=f"al_fav_{aid}"):
            materials_repo.set_article_favorite(aid, not art["is_favorite"])
            st.rerun()
        if b3.button("删除", key=f"al_del_{aid}"):
            st.session_state["al_pending_delete"] = aid
        if st.session_state.get("al_pending_delete") == aid:
            st.warning("确认删除这篇文章？原文、本地文件、所有拆解版本和关联都会被删除，不可恢复。")
            d1, d2, _ = st.columns([1, 1, 4])
            if d1.button("确认删除", key=f"al_del_ok_{aid}", type="primary"):
                research_library_service.delete_article(aid)
                st.session_state.pop("al_pending_delete", None)
                set_flash("success", f"已删除《{art['title'][:30]}》")
                st.rerun()
            if d2.button("取消", key=f"al_del_cancel_{aid}"):
                st.session_state.pop("al_pending_delete", None)
                st.rerun()


def render() -> None:
    show_flash()
    st.title("文章研究资料库")
    st.caption("原文与 AI 分析分开保存；重新分析只新增版本，不会改动原文。")
    filters = _filters()
    _, total = materials_repo.list_articles(limit=1, **filters)
    if total == 0:
        st.info("没有符合条件的文章。可以到「文章导入」添加，或在「爆款文章研究中心」搜索后保存。", icon=":material/inbox:")
        return
    export_rows, _ = materials_repo.list_articles(limit=2000, **filters)
    st.download_button(
        f"导出当前筛选结果（{total} 篇，CSV）", research_library_service.export_library_csv(export_rows),
        file_name="research_library.csv", mime="text/csv", key="al_export",
    )
    limit, offset = paginate(total, key="al_list", page_size=15)
    rows, _ = materials_repo.list_articles(limit=limit, offset=offset, **filters)
    for art in rows:
        _render_row(art)
