"""Finance Creator Pro（财经微头条工作台升级版）- Streamlit 入口。"""

import streamlit as st

from finance_workbench import db
from finance_workbench.ui.nav import build_navigation

st.set_page_config(page_title="Finance Creator Pro · 财经微头条工作台", layout="wide")

db.init_db()

st.sidebar.markdown("### Finance Creator Pro")
st.sidebar.caption("今日头条财经智能研究与创作系统 · v3.0 Phase 3")

navigation = build_navigation()
st.navigation(navigation).run()
