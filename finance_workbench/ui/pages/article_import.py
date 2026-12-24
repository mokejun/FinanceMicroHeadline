"""文章导入：粘贴正文 / 标题+链接 / 上传 TXT、MD、DOCX。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import hot_topics_repo
from finance_workbench.services import content_safety, material_storage
from finance_workbench.services.material_storage import MaterialStorageError
from finance_workbench.ui.article_common import ARTICLE_STATE_KEY, PLATFORMS, industry_options, parse_keywords
from finance_workbench.ui.common import go_to, show_flash


def _common_fields(prefix: str, *, title_required: bool = True) -> dict:
    c1, c2 = st.columns([2, 1])
    title = c1.text_input("文章标题" + (" *" if title_required else "（获取不到正文时必填）"), key=f"{prefix}_title")
    platform = c2.selectbox("平台", PLATFORMS, key=f"{prefix}_platform")
    c3, c4, c5 = st.columns(3)
    author = c3.text_input("作者", key=f"{prefix}_author")
    published_at = c4.text_input("发布时间（未知留空）", placeholder="2026-12-23 09:30", key=f"{prefix}_pub")
    industry = c5.selectbox("行业", industry_options(), key=f"{prefix}_industry")
    keywords = st.text_input("关键词（逗号分隔）", key=f"{prefix}_kw")
    notes = st.text_input("备注", key=f"{prefix}_notes")
    return {
        "title": title, "platform": platform, "author": author, "published_at": published_at,
        "industry": "" if industry == "未分类" else industry, "keywords": parse_keywords(keywords), "notes": notes,
    }


def _validate_time(value: str) -> bool:
    if value.strip() and not hot_topics_repo.normalize_time(value):
        st.error("发布时间格式无法识别，请使用 2026-12-23 09:30 格式，或留空")
        return False
    return True


def _done(article: dict, message: str = "") -> None:
    st.session_state["fcp_import_last"] = (article["id"], article["title"], message)


def _show_last() -> None:
    last = st.session_state.get("fcp_import_last")
    if not last:
        return
    aid, title, message = last
    with st.container(border=True):
        if message and "未获取" in message:
            st.warning(f"《{title}》已保存（#{aid}）。{message}")
        else:
            st.success(f"《{title}》已保存到研究资料库（#{aid}）。{message}")
        if st.button("去拆解这篇文章", key="fcp_import_go", type="primary"):
            go_to("article_detail", **{ARTICLE_STATE_KEY: aid})


def render() -> None:
    show_flash()
    st.title("文章导入")
    st.caption(
        "把值得研究的文章存入研究资料库。原文只用于个人研究和学习写作方法；"
        "阅读量、点赞量、转发量系统不获取也不估算。"
    )
    _show_last()
    t1, t2, t3 = st.tabs(["粘贴正文", "标题 + 链接", "上传文件"])
    with t1:
        with st.form("fcp_imp_paste"):
            fields = _common_fields("fcp_imp_p")
            url = st.text_input("原文链接（可选）", placeholder="https://", key="fcp_imp_p_url")
            content = st.text_area("文章正文 *", height=240, key="fcp_imp_p_content")
            submitted = st.form_submit_button("保存", type="primary")
        if submitted and _validate_time(fields["published_at"]):
            if url.strip() and not url.strip().startswith(("http://", "https://")):
                st.error("链接需以 http:// 或 https:// 开头")
            else:
                try:
                    art = material_storage.save_pasted_material(content=content, source_url=url.strip(), **fields)
                except (MaterialStorageError, ValueError) as exc:
                    st.error(str(exc))
                else:
                    _done(art)
                    st.rerun()
    with t2:
        st.caption("系统只读取公开可访问的页面；遇到登录、验证码、权限限制或脚本动态加载时会如实告知没有读到正文，并只保存标题和链接。")
        with st.form("fcp_imp_link"):
            url = st.text_input("文章链接 *", placeholder="https://", key="fcp_imp_l_url")
            fields = _common_fields("fcp_imp_l", title_required=False)
            fetch = st.checkbox("尝试读取公开正文", value=True, key="fcp_imp_l_fetch")
            submitted = st.form_submit_button("保存", type="primary")
        if submitted and _validate_time(fields["published_at"]):
            with st.spinner("正在处理……"):
                try:
                    art, message = material_storage.save_link_article(url=url, fetch=fetch, **fields)
                except (MaterialStorageError, ValueError) as exc:
                    st.error(str(exc))
                else:
                    _done(art, message)
                    st.rerun()
    with t3:
        st.caption(
            f"支持 {'、'.join(content_safety.ALLOWED_UPLOAD_EXTENSIONS)}，单个文件不超过 "
            f"{content_safety.MAX_UPLOAD_BYTES // 1024 // 1024} MB。其他格式可以先转成 TXT 或 DOCX。"
        )
        with st.form("fcp_imp_file"):
            upload = st.file_uploader("选择文件", type=[e.lstrip(".") for e in content_safety.ALLOWED_UPLOAD_EXTENSIONS], key="fcp_imp_f_file")
            fields = _common_fields("fcp_imp_f", title_required=False)
            url = st.text_input("原文链接（可选）", placeholder="https://", key="fcp_imp_f_url")
            submitted = st.form_submit_button("解析并保存", type="primary")
        if submitted and _validate_time(fields["published_at"]):
            if upload is None:
                st.error("请先选择文件")
            else:
                try:
                    art = material_storage.save_uploaded_file_material(
                        filename=upload.name, raw_bytes=upload.getvalue(), source_url=url.strip(), **fields
                    )
                except (MaterialStorageError, ValueError) as exc:
                    st.error(str(exc))
                else:
                    _done(art)
                    st.rerun()
