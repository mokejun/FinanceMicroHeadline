"""第一阶段文章编辑功能（保留在「微头条创作」页面的「第一阶段文章」标签页中）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import articles
from finance_workbench.ui.common import set_flash


def render() -> None:
    st.caption("第一阶段：手动创作、编辑与保存文章。AI 辅助写作请使用上方「AI 微头条创作」标签页。")

    edit_id = st.session_state.get("fmh_edit_id")
    article = articles.get_article(edit_id) if edit_id else None
    if edit_id and article is None:
        st.session_state.pop("fmh_edit_id", None)

    if article:
        header_cols = st.columns([4, 1])
        header_cols[0].subheader(f"编辑文章 #{article['id']}")
        if header_cols[1].button("新建文章", use_container_width=True, key="fmh_writing_new"):
            st.session_state.pop("fmh_edit_id", None)
            st.session_state["fmh_art_nonce"] = st.session_state.get("fmh_art_nonce", 0) + 1
            st.rerun()
    else:
        st.subheader("新建文章")

    prefix = f"fmh_art_{article['id'] if article else 'new'}_{st.session_state.get('fmh_art_nonce', 0)}"
    title = st.text_input(
        "标题",
        value=article["title"] if article else "",
        max_chars=100,
        key=f"{prefix}_title",
        placeholder="输入微头条标题",
    )
    content = st.text_area(
        "正文",
        value=article["content"] if article else "",
        height=320,
        key=f"{prefix}_content",
        placeholder="输入微头条正文",
    )
    st.caption(f"正文字数：{len(content or '')}")

    col1, col2 = st.columns(2)
    tags = col1.text_input(
        "标签（逗号分隔）",
        value=article["tags"] if article else "",
        key=f"{prefix}_tags",
        placeholder="如：宏观,政策",
    )
    source_url = col2.text_input(
        "参考来源链接（可选）",
        value=article["source_url"] if article else "",
        key=f"{prefix}_source_url",
        placeholder="https://",
    )

    status_keys = list(articles.STATUS_LABELS.keys())
    current_status = article["status"] if article else "draft"
    status = st.radio(
        "状态",
        options=status_keys,
        index=status_keys.index(current_status),
        format_func=lambda key: articles.STATUS_LABELS[key],
        horizontal=True,
        key=f"{prefix}_status",
    )

    if st.button("保存文章", type="primary", key=f"{prefix}_save"):
        try:
            clean_url = (source_url or "").strip()
            if clean_url and not clean_url.startswith(("http://", "https://")):
                st.error("参考来源链接需以 http:// 或 https:// 开头。")
                return
            if article:
                articles.update_article(
                    article["id"],
                    title=title,
                    content=content,
                    tags=tags,
                    source_url=clean_url,
                    status=status,
                )
                if status == "published":
                    set_flash("success", f"文章 #{article['id']} 已保存并标记为已发布。")
                else:
                    set_flash("success", f"文章 #{article['id']} 已保存。")
                # 递增表单版本号，下次渲染时从数据库重新载入字段值
                st.session_state["fmh_art_nonce"] = st.session_state.get("fmh_art_nonce", 0) + 1
                st.rerun()
            else:
                if not (title or "").strip():
                    st.error("请填写文章标题。")
                    return
                new_id = articles.create_article(
                    title=title,
                    content=content,
                    tags=tags,
                    source_url=clean_url,
                    status=status,
                )
                st.session_state["fmh_edit_id"] = new_id
                st.session_state["fmh_art_nonce"] = st.session_state.get("fmh_art_nonce", 0) + 1
                set_flash("success", f"文章已保存（#{new_id}）。")
                st.rerun()
        except ValueError as exc:
            st.error(str(exc))
