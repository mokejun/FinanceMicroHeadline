"""Finance Creator Pro（财经微头条工作台升级版）- Streamlit 入口。"""

import streamlit as st

from finance_workbench import db
from finance_workbench.services import toutiao_hot_service, toutiao_viral_service
from finance_workbench.ui.nav import build_navigation

st.set_page_config(page_title="Finance Creator Pro · 财经微头条工作台", layout="wide")

db.init_db()
toutiao_hot_service.start_background_capture()
toutiao_viral_service.start_background_viral_capture()

st.sidebar.markdown("### Finance Creator Pro")
st.sidebar.caption("每天三步：选题 → 出稿 → 定稿发布｜爆款进化")

navigation = build_navigation()
st.navigation(navigation, expanded=7).run()
