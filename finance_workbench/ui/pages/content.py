"""内容管理：文章列表、读取、编辑与删除。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import articles
from finance_workbench.ui.common import set_flash, show_flash

_STATUS_FILTERS = {"全部": None, "草稿": "draft", "已发布": "published"}


def render() -> None:
    show_flash()
    st.title("内容管理")

    col1, col2 = st.columns([3, 1])
    keyword = col1.text_input("搜索标题 / 正文 / 标签", key="fmh_content_keyword")
    status_label = col2.selectbox("状态筛选", list(_STATUS_FILTERS.keys()), key="fmh_content_status")
    rows = articles.list_articles(keyword=keyword, status=_STATUS_FILTERS[status_label])
    st.caption(f"共 {len(rows)} 篇文章")
    if not rows:
        st.info("暂无符合条件的文章，可到「微头条创作」新建。")
        return

    confirm_id = st.session_state.get("fmh_confirm_delete_article")
    for row in rows:
        article_id = row["id"]
        with st.container(border=True):
            head = st.columns([4.4, 1, 1, 1.2, 1])
            status_text = articles.STATUS_LABELS.get(row["status"], row["status"])
            head[0].markdown(f"**{row['title']}** 　`#{article_id}` · {status_text}")

            view_key = f"fmh_view_article_{article_id}"
            if head[1].button("查看", key=f"view_article_{article_id}", width="stretch"):
                st.session_state[view_key] = not st.session_state.get(view_key, False)
                st.rerun()
            if head[2].button("编辑", key=f"edit_article_{article_id}", width="stretch"):
                st.session_state["fmh_edit_id"] = article_id
                from finance_workbench.ui import nav

                st.switch_page(nav.get_page("writing"))
            if head[3].button("质量诊断", key=f"diag_article_{article_id}", width="stretch"):
                from finance_workbench.models import quality_repo
                from finance_workbench.ui.common import go_to

                bridged = quality_repo.ensure_diagnosable_from_legacy_article(article_id)
                go_to("article_diagnosis", fcp_diag_article_id=bridged["id"])
            if head[4].button("删除", key=f"delete_article_{article_id}", width="stretch"):
                st.session_state["fmh_confirm_delete_article"] = article_id
                st.rerun()

            meta = f"更新于 {row['updated_at']}"
            if row["tags"]:
                meta += f" · 标签：{row['tags']}"
            if row["source_url"]:
                meta += f" · 来源：{row['source_url']}"
            st.caption(meta)

            if st.session_state.get(view_key):
                st.markdown(row["content"] or "*（正文为空）*")
                st.caption(f"正文字数：{len(row['content'])}")

            if confirm_id == article_id:
                st.warning("确认删除这篇文章？该操作不可恢复。")
                act1, act2 = st.columns(2)
                if act1.button("确认删除", key=f"confirm_delete_article_{article_id}", type="primary"):
                    articles.delete_article(article_id)
                    st.session_state.pop("fmh_confirm_delete_article", None)
                    st.session_state.pop(view_key, None)
                    set_flash("success", f"文章 #{article_id} 已删除。")
                    st.rerun()
                if act2.button("取消", key=f"cancel_delete_article_{article_id}"):
                    st.session_state.pop("fmh_confirm_delete_article", None)
                    st.rerun()
