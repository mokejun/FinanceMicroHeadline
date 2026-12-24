"""界面公共工具。"""

from __future__ import annotations

import math
from datetime import datetime

import streamlit as st

_FLASH_KEY = "_fmh_flash"


def set_flash(level: str, message: str) -> None:
    st.session_state[_FLASH_KEY] = (level, message)


def show_flash() -> None:
    item = st.session_state.pop(_FLASH_KEY, None)
    if not item:
        return
    level, message = item
    renderer = {
        "success": st.success,
        "error": st.error,
        "warning": st.warning,
        "info": st.info,
    }.get(level, st.info)
    renderer(message)


def paginate(total: int, *, key: str, page_size: int = 20) -> tuple[int, int]:
    """渲染分页控件，返回 (limit, offset)。"""
    pages = max(math.ceil(total / page_size), 1)
    state_key = f"{key}_page"
    if st.session_state.get(state_key, 1) > pages:
        st.session_state[state_key] = pages
    if pages > 1:
        col_info, col_input = st.columns([3, 1], vertical_alignment="center")
        with col_input:
            page = st.number_input("页码", min_value=1, max_value=pages, step=1, key=state_key, label_visibility="collapsed")
        with col_info:
            st.caption(f"共 {total} 条 · 第 {page}/{pages} 页 · 每页 {page_size} 条")
    else:
        page = 1
        st.caption(f"共 {total} 条")
    return page_size, (int(page) - 1) * page_size


def go_to(page_key: str, **state) -> None:
    """跳转到指定页面并携带会话状态；在单页测试环境中退化为提示。"""
    for k, v in state.items():
        st.session_state[k] = v
    from finance_workbench.ui import nav

    try:
        page = nav.get_page(page_key)
    except KeyError:
        set_flash("info", "已选中，请在左侧导航打开对应页面查看")
        st.rerun()
        return
    st.switch_page(page)


def publish_time_badge(published_at: str, *, now: datetime | None = None) -> str:
    """醒目显示发布时间：今日红色、三天内橙色、七天内蓝色、更早灰色并标注旧闻；未知时明确标注。"""
    if not published_at:
        return ":gray-badge[发布时间未知]"
    try:
        dt = datetime.strptime(published_at[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return f":gray-badge[发布 {published_at}]"
    now = now or datetime.now()
    days = (now.date() - dt.date()).days
    text = dt.strftime("%Y-%m-%d %H:%M")
    if days <= 0:
        return f":red-badge[发布 {text} · 今日]"
    if days < 3:
        return f":orange-badge[发布 {text} · {days} 天前]"
    if days < 7:
        return f":blue-badge[发布 {text} · {days} 天前]"
    return f":gray-badge[发布 {text} · 旧闻 {days} 天前]"


def bullet_list(items, *, empty: str = "（无）") -> None:
    items = [str(i) for i in (items or []) if str(i).strip()]
    if not items:
        st.caption(empty)
        return
    st.markdown("\n".join(f"- {i}" for i in items))


def status_badge(status: str) -> str:
    return {
        "success": ":green-badge[成功]",
        "partial": ":orange-badge[部分完成]",
        "failed": ":red-badge[失败]",
        "pending": ":gray-badge[进行中]",
    }.get(status, f":gray-badge[{status}]")
