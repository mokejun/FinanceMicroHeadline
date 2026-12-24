"""规划中模块的占位页面：只展示规划说明，不放任何可点击的功能按钮。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.ui.common import show_flash


def render_placeholder(title: str, intro: str, planned: list[str]) -> None:
    show_flash()
    st.title(title)
    st.markdown(":orange-badge[规划中] 本模块尚未开发，当前页面仅展示规划，没有可操作的功能。")
    st.info(intro)
    st.subheader("后续版本规划")
    for item in planned:
        st.markdown(f"- {item}")
