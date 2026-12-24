"""第一阶段简易热点（保留原功能与交互，迁移自原热点雷达页面）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import hotspots
from finance_workbench.ui.common import set_flash, show_flash


def _safe_url(url: str) -> str:
    url = (url or "").strip()
    return url if url.startswith(("http://", "https://")) else ""


def _validate_url(url: str) -> bool:
    return not url or url.startswith(("http://", "https://"))


def render_legacy() -> None:
    show_flash()
    st.caption("第一阶段：手动录入与维护热点素材。")

    with st.expander("录入新热点", expanded=not hotspots.count_hotspots()):
        with st.form("fmh_hotspot_create_form", clear_on_submit=True):
            title = st.text_input("热点标题", max_chars=150, placeholder="必填", key="fmh_new_hs_title")
            col1, col2 = st.columns(2)
            source_url = col1.text_input("来源链接", placeholder="https://", key="fmh_new_hs_url")
            published_at = col2.text_input(
                "发布时间", placeholder="如 2026-12-22 09:30（可留空）", key="fmh_new_hs_published"
            )
            summary = st.text_area("摘要", height=100, placeholder="用几句话概括热点要点（可留空）", key="fmh_new_hs_summary")
            submitted = st.form_submit_button("保存热点", type="primary", key="fmh_new_hs_submit")
        if submitted:
            if not _validate_url(source_url.strip()):
                st.error("来源链接需以 http:// 或 https:// 开头。")
            else:
                try:
                    hotspot_id = hotspots.create_hotspot(
                        title=title,
                        source_url=source_url,
                        published_at=published_at,
                        summary=summary,
                    )
                    set_flash("success", f"热点已保存（#{hotspot_id}）。")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

    st.divider()
    keyword = st.text_input("搜索热点", key="fmh_hotspot_keyword")
    rows = hotspots.list_hotspots(keyword=keyword)
    st.caption(f"共 {len(rows)} 条热点")
    if not rows:
        st.info("暂无热点素材。")
        return

    confirm_id = st.session_state.get("fmh_confirm_delete_hotspot")
    for row in rows:
        hotspot_id = row["id"]
        with st.container(border=True):
            url = _safe_url(row["source_url"])
            if url:
                st.markdown(f"**{row['title']}** 　[来源链接]({url})")
            else:
                st.markdown(f"**{row['title']}**")

            meta_parts = [f"#{hotspot_id}"]
            if row["published_at"]:
                meta_parts.append(f"发布时间：{row['published_at']}")
            meta_parts.append(f"录入于 {row['created_at']}")
            st.caption(" · ".join(meta_parts))

            if row["summary"]:
                st.write(row["summary"])

            with st.expander("编辑 / 删除"):
                with st.form(f"fmh_hotspot_edit_form_{hotspot_id}"):
                    edit_title = st.text_input("热点标题", value=row["title"], key=f"hs_title_{hotspot_id}")
                    edit_cols = st.columns(2)
                    edit_url = edit_cols[0].text_input(
                        "来源链接", value=row["source_url"], key=f"hs_url_{hotspot_id}"
                    )
                    edit_published = edit_cols[1].text_input(
                        "发布时间", value=row["published_at"], key=f"hs_published_{hotspot_id}"
                    )
                    edit_summary = st.text_area(
                        "摘要", value=row["summary"], height=100, key=f"hs_summary_{hotspot_id}"
                    )
                    saved = st.form_submit_button("保存修改", key=f"hs_save_{hotspot_id}")
                if saved:
                    if not _validate_url(edit_url.strip()):
                        st.error("来源链接需以 http:// 或 https:// 开头。")
                    else:
                        try:
                            hotspots.update_hotspot(
                                hotspot_id,
                                title=edit_title,
                                source_url=edit_url,
                                published_at=edit_published,
                                summary=edit_summary,
                            )
                            set_flash("success", f"热点 #{hotspot_id} 已更新。")
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))

                if confirm_id == hotspot_id:
                    st.warning("确认删除这条热点？该操作不可恢复。")
                    act1, act2 = st.columns(2)
                    if act1.button("确认删除", key=f"confirm_delete_hotspot_{hotspot_id}", type="primary"):
                        hotspots.delete_hotspot(hotspot_id)
                        st.session_state.pop("fmh_confirm_delete_hotspot", None)
                        set_flash("success", f"热点 #{hotspot_id} 已删除。")
                        st.rerun()
                    if act2.button("取消", key=f"cancel_delete_hotspot_{hotspot_id}"):
                        st.session_state.pop("fmh_confirm_delete_hotspot", None)
                        st.rerun()
                else:
                    if st.button("删除这条热点", key=f"delete_hotspot_{hotspot_id}"):
                        st.session_state["fmh_confirm_delete_hotspot"] = hotspot_id
                        st.rerun()
