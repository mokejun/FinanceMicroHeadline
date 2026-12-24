"""信息源配置：公开订阅源、搜索 API Key、行业分类、抓取日志。"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from finance_workbench.models import industry_repo, sources_repo
from finance_workbench.services import secret_store
from finance_workbench.services.source_adapters import SourceAdapterError, build_adapter
from finance_workbench.ui.common import set_flash, show_flash


def _render_search_source(src: dict) -> None:
    status = secret_store.get_secret_status(src["secret_ref"])
    with st.container(border=True):
        badge = ":green-badge[已启用]" if src["enabled"] else ":gray-badge[未启用]"
        key_badge = f":green-badge[Key 已配置 {status.masked_value}]" if status.is_configured else ":orange-badge[未配置 Key]"
        st.markdown(f"**{src['name']}** {badge} {key_badge}")
        st.caption(f"{src['notes']}　·　接口：{src['url']}　·　最近状态：{src['last_status'] or '—'}")
        c1, c2, c3 = st.columns([2.2, 1, 1])
        with c1.popover("填写 / 更换 API Key"):
            key = st.text_input("API Key", type="password", key=f"sc_key_{src['id']}")
            st.caption("Key 只保存在本机 macOS 钥匙串（或 0600 本地文件），不写入数据库和日志。")
            if st.button("保存 Key", key=f"sc_key_save_{src['id']}"):
                if not key.strip():
                    st.error("请输入 API Key")
                else:
                    backend = secret_store.save_provider_secret(src["secret_ref"], key)
                    sources_repo.record_status(src["id"], "已配置 API Key，尚未测试")
                    set_flash("success", f"已保存到 {backend}")
                    st.rerun()
            if status.is_configured and st.button("清除 Key", key=f"sc_key_clear_{src['id']}"):
                secret_store.delete_provider_secret(src["secret_ref"])
                sources_repo.update_source(src["id"], enabled=False)
                sources_repo.record_status(src["id"], "未配置 API Key")
                set_flash("success", "已清除 Key 并停用该搜索源")
                st.rerun()
        if src["enabled"]:
            if c2.button("停用", key=f"sc_disable_{src['id']}"):
                sources_repo.update_source(src["id"], enabled=False)
                st.rerun()
        elif c2.button("启用", key=f"sc_enable_{src['id']}", disabled=not status.is_configured,
                       help=None if status.is_configured else "请先填写 API Key"):
            sources_repo.update_source(src["id"], enabled=True)
            set_flash("success", f"已启用 {src['name']}")
            st.rerun()
        if c3.button("测试搜索", key=f"sc_test_{src['id']}", disabled=not status.is_configured,
                     help="会发起一次真实 API 请求，可能消耗额度"):
            with st.spinner("测试中……"):
                try:
                    items = build_adapter(src).search("A股 今日", days=1, limit=3)
                except SourceAdapterError as exc:
                    sources_repo.record_status(src["id"], f"测试失败：{exc.message}")
                    sources_repo.log_fetch(source_id=src["id"], source_name=src["name"], action="test", status="failed", error_message=exc.message)
                    st.error(exc.message)
                else:
                    sources_repo.record_status(src["id"], f"测试成功：返回 {len(items)} 条", fetched=True)
                    sources_repo.log_fetch(source_id=src["id"], source_name=src["name"], action="test", status="ok", items_found=len(items))
                    st.success(f"测试成功，返回 {len(items)} 条：" + "；".join(i.title[:30] for i in items))


def _render_feed_source(src: dict) -> None:
    with st.container(border=True):
        badge = ":green-badge[已启用]" if src["enabled"] else ":gray-badge[已停用]"
        st.markdown(
            f"**{src['name']}** {badge} :blue-badge[{sources_repo.ADAPTER_LABELS.get(src['adapter_type'], src['adapter_type'])}]"
            f" :gray-badge[{src['source_category'] or '未分类'}]"
        )
        st.caption(f"{src['url']}　·　最近抓取：{src['last_fetched_at'] or '—'}　·　状态：{src['last_status'] or '—'}")
        c1, c2, c3, _ = st.columns([1, 1, 1, 2])
        if c1.button("停用" if src["enabled"] else "启用", key=f"sc_toggle_{src['id']}"):
            sources_repo.update_source(src["id"], enabled=not src["enabled"])
            st.rerun()
        if c2.button("测试抓取", key=f"sc_ftest_{src['id']}"):
            with st.spinner("正在读取……"):
                try:
                    items = build_adapter(src).fetch_latest(limit=5)
                except SourceAdapterError as exc:
                    sources_repo.log_fetch(source_id=src["id"], source_name=src["name"], action="test", status="failed", error_message=exc.message)
                    st.error(exc.message)
                else:
                    sources_repo.log_fetch(source_id=src["id"], source_name=src["name"], action="test", status="ok", items_found=len(items))
                    st.success(f"读取到 {len(items)} 条：" + "；".join(i.title[:30] for i in items[:3]))
        deletable = not src.get("legacy_source_id")
        if deletable and c3.button("删除", key=f"sc_del_{src['id']}"):
            st.session_state["sc_pending_delete"] = src["id"]
        if st.session_state.get("sc_pending_delete") == src["id"]:
            st.warning("确认删除该订阅源？已采集的热点不会被删除。")
            d1, d2, _ = st.columns([1, 1, 4])
            if d1.button("确认删除", key=f"sc_del_ok_{src['id']}", type="primary"):
                try:
                    sources_repo.delete_source(src["id"])
                except sources_repo.SourceError as exc:
                    st.error(str(exc))
                else:
                    st.session_state.pop("sc_pending_delete", None)
                    set_flash("success", "已删除")
                    st.rerun()
            if d2.button("取消", key=f"sc_del_cancel_{src['id']}"):
                st.session_state.pop("sc_pending_delete", None)
                st.rerun()


def _render_sources_tab() -> None:
    st.subheader("搜索 API（联网搜索，需要自行申请 Key）")
    st.caption("未配置 Key 时，系统不会进行联网搜索，也不会生成任何模拟结果。")
    for src in sources_repo.list_sources(adapter_types=sources_repo.SEARCH_ADAPTERS):
        _render_search_source(src)

    st.subheader("公开订阅源（RSS / 网页热榜）")
    feeds = sources_repo.list_sources(adapter_types=sources_repo.FEED_ADAPTERS)
    if not feeds:
        st.info("还没有公开订阅源。")
    for src in feeds:
        _render_feed_source(src)

    st.subheader("添加公开订阅源")
    with st.form("sc_add_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        name = c1.text_input("名称 *")
        url = c2.text_input("地址 *", placeholder="https://")
        c3, c4, c5 = st.columns(3)
        adapter = c3.selectbox("类型", list(sources_repo.FEED_ADAPTERS), format_func=sources_repo.ADAPTER_LABELS.get)
        category = c4.selectbox("信息源类别", sources_repo.SOURCE_CATEGORIES)
        industry = c5.selectbox("默认行业（无法自动归类时使用）", ["", *industry_repo.category_names()])
        notes = st.text_input("备注")
        st.caption("请只添加允许公开访问的地址。遇到登录、验证码或 401/403 限制时系统会停止，不会绕过。")
        if st.form_submit_button("添加", type="primary"):
            try:
                sources_repo.add_feed_source(name=name, url=url, adapter_type=adapter, source_category=category, default_industry=industry, notes=notes)
            except sources_repo.SourceError as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"已添加订阅源：{name}")
                st.rerun()


def _render_industries_tab() -> None:
    st.caption("热点按这些分类的关键词自动归类（纯本地规则，不调用 AI）。内置分类可停用，自建分类可删除。")
    for cat in industry_repo.list_categories():
        with st.container(border=True):
            c1, c2, c3 = st.columns([1.4, 4, 1.2], vertical_alignment="bottom")
            c1.markdown(f"**{cat['name']}**" + (" :gray-badge[内置]" if cat["is_builtin"] else ""))
            kw = c2.text_input("关键词", value="，".join(cat["keywords"]), key=f"ic_kw_{cat['id']}", label_visibility="collapsed")
            enabled = c3.toggle("启用", value=bool(cat["enabled"]), key=f"ic_en_{cat['id']}")
            b1, b2, _ = st.columns([1, 1, 5])
            if b1.button("保存", key=f"ic_save_{cat['id']}"):
                industry_repo.update_category(cat["id"], keywords=kw, enabled=enabled)
                set_flash("success", f"已保存「{cat['name']}」")
                st.rerun()
            if not cat["is_builtin"] and b2.button("删除", key=f"ic_del_{cat['id']}"):
                industry_repo.delete_category(cat["id"])
                set_flash("success", f"已删除「{cat['name']}」")
                st.rerun()
    with st.form("ic_add", clear_on_submit=True):
        c1, c2 = st.columns([1, 3])
        name = c1.text_input("新分类名称")
        kws = c2.text_input("关键词（逗号分隔）")
        if st.form_submit_button("新增分类"):
            try:
                industry_repo.add_category(name, kws)
            except industry_repo.IndustryError as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"已新增分类「{name}」")
                st.rerun()


def _render_logs_tab() -> None:
    logs = sources_repo.list_fetch_logs(limit=100)
    if not logs:
        st.info("还没有抓取或搜索记录。")
        return
    df = pd.DataFrame(logs)[["created_at", "source_name", "action", "status", "query", "items_found", "items_new", "error_message"]]
    df.columns = ["时间", "来源", "动作", "状态", "关键词/链接", "获取", "新增", "错误"]
    st.dataframe(df, hide_index=True, width="stretch")


def render() -> None:
    show_flash()
    st.title("信息源配置")
    t1, t2, t3 = st.tabs(["信息源", "行业分类", "抓取日志"])
    with t1:
        _render_sources_tab()
    with t2:
        _render_industries_tab()
    with t3:
        _render_logs_tab()
