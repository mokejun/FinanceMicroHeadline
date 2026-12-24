"""热点雷达（第二阶段）：新闻热点、热点来源管理与第一阶段简易热点。"""

from __future__ import annotations

import re
from datetime import date, timedelta

import streamlit as st

from finance_workbench.models import analyses, categories, news, news_sources
from finance_workbench.services import hotspot_analysis, news_collector
from finance_workbench.services.ai_json import AIOutputError, AIServiceError
from finance_workbench.ui.common import set_flash, show_flash
from finance_workbench.ui.pages import hotspots_legacy

_LIST_SPLIT_RE = re.compile(r"[,，、;；\s]+")
_TIME_RANGES = {"全部时间": None, "今天": 0, "近3天": 2, "近7天": 6}


def _safe_url(url: str) -> str:
    cleaned = (url or "").strip()
    return cleaned if cleaned.startswith(("http://", "https://")) else ""


def _split_list(text: str) -> list[str]:
    return [part.strip() for part in _LIST_SPLIT_RE.split(text or "") if part.strip()]


def _render_analysis(analysis: dict) -> None:
    st.markdown(f"**这条新闻讲了什么**：{analysis['summary']}")
    st.markdown("**最重要的事实**")
    for fact in analysis["key_facts"] or ["（无）"]:
        st.markdown(f"- {fact}")
    if analysis["why_attention"]:
        st.markdown(f"**为什么值得关注**：{analysis['why_attention']}")
    if analysis["industries"]:
        st.markdown(f"**涉及行业**：{'、'.join(str(x) for x in analysis['industries'])}")
    st.markdown("**涉及上市公司**")
    companies = analysis["listed_companies"] or []
    if companies:
        for company in companies:
            if isinstance(company, dict):
                code = f"（{company['code']}）" if company.get("code") else ""
                st.markdown(f"- {company.get('name', '')}{code}：{company.get('angle', '')}")
            else:
                st.markdown(f"- {company}")
    else:
        st.markdown("- 资料中未明确涉及上市公司")
    if analysis["chain_impact"]:
        st.markdown(f"**对相关产业链的影响**：{analysis['chain_impact']}")
    col1, col2 = st.columns(2)
    col1.markdown(f"**短期热点传播价值**：{analysis['short_term_value'] or '未评估'}")
    col2.markdown(f"**中长期研究价值**：{analysis['long_term_value'] or '未评估'}")
    if analysis["writing_angles"]:
        st.markdown("**适合写成微头条的角度**")
        for angle in analysis["writing_angles"]:
            st.markdown(f"- {angle}")

    st.divider()
    st.markdown("**事实与推测区分**")
    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("已确认事实")
        for text in analysis["confirmed_facts"] or ["（无）"]:
            st.markdown(f"- {text}")
        st.markdown("合理推测")
        for text in analysis["reasonable_inferences"] or ["（无）"]:
            st.markdown(f"- {text}")
    with col_b:
        st.markdown("新闻媒体报道")
        for text in analysis["media_reports"] or ["（无）"]:
            st.markdown(f"- {text}")
        st.markdown("AI 分析观点")
        for text in analysis["ai_opinions"] or ["（无）"]:
            st.markdown(f"- {text}")

    gap = analysis["evidence_gap"] or ""
    if "资料不足" in gap:
        st.warning(f"资料不足提示：{gap}")
    elif analysis["uncertainties"]:
        st.info("需要留意的信息不完整之处：" + "；".join(str(x) for x in analysis["uncertainties"]))
    st.caption(f"分析时间：{analysis['created_at']} · 模型：{analysis['model'] or '未知'} · 提示词：{analysis['prompt_name']}")


def _analyze_single(news_id: int) -> None:
    with st.spinner("正在调用 AI 分析热点..."):
        try:
            hotspot_analysis.analyze_news(news_id)
        except (AIServiceError, AIOutputError, ValueError) as exc:
            st.error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            st.error(f"分析失败：{exc.__class__.__name__}: {str(exc)[:150]}")
            return
    set_flash("success", f"新闻 #{news_id} 已完成 AI 热点分析。")
    st.rerun()


def _render_news_tab() -> None:
    sources_all = news_sources.list_sources()
    source_names = sorted(
        {s["name"] for s in sources_all}
        | {item["source_name"] for item in news.list_news(status="all", limit=300) if item["source_name"]}
    )
    category_names = categories.category_names()

    action_cols = st.columns([1.2, 1.4, 3])
    if action_cols[0].button("立即采集", type="primary", key="news_collect_now", use_container_width=True):
        with st.spinner("正在采集已启用的公开来源..."):
            results = news_collector.collect_all_enabled()
        st.session_state["fmh_collect_results"] = results
        ok_count = sum(1 for result in results if result["ok"])
        created = sum(result["created"] for result in results if result["ok"])
        merged = sum(result["merged"] for result in results if result["ok"])
        level = "success" if ok_count else ("error" if results else "warning")
        message = (
            f"采集完成：{ok_count}/{len(results)} 个来源成功，新增 {created} 条，合并重复 {merged} 条。"
            if results
            else "没有启用的新闻来源，请先到「热点来源」添加并启用。"
        )
        set_flash(level, message)
        st.rerun()

    pending_count = news.count_pending_analysis()
    batch_disabled = pending_count == 0
    if action_cols[1].button(
        f"批量分析待分析新闻（{pending_count} 条）",
        disabled=batch_disabled,
        key="news_analyze_batch",
        use_container_width=True,
    ):
        progress = st.progress(0.0)
        status = st.empty()

        def _callback(done: int, total: int, news_id: int, error: str = "") -> None:
            if total:
                progress.progress(min(done / total, 1.0))
            detail = f"正在分析 #{news_id}..." if not error else f"#{news_id} 失败：{error[:80]}"
            status.caption(f"进度 {done}/{total} · {detail}")

        summary = hotspot_analysis.analyze_pending(progress_callback=_callback)
        st.session_state["fmh_analyze_result"] = summary
        set_flash(
            "success" if summary["failed"] == 0 else "warning",
            f"批量分析完成：成功 {summary['ok']} 条，失败 {summary['failed']} 条（共 {summary['total']} 条）。",
        )
        st.rerun()

    action_cols[2].caption(
        f"已分析 {news.count_news(status='active', analyzed=1)} 条 · 待分析 {pending_count} 条 · 重复条目 {news.count_news(status='duplicate')} 条"
    )

    collect_results = st.session_state.get("fmh_collect_results")
    if collect_results:
        with st.expander("最近一次采集结果", expanded=True):
            for result in collect_results:
                icon = "成功" if result["ok"] else "失败"
                st.markdown(f"- **{result['source_name']}**（{icon}）：{result['message']}")
    analyze_result = st.session_state.get("fmh_analyze_result")
    if analyze_result and analyze_result.get("errors"):
        with st.expander("最近一次批量分析失败明细", expanded=True):
            for error in analyze_result["errors"]:
                st.markdown(f"- 新闻 #{error['news_id']}：{error['error']}")

    with st.expander("手动添加新闻", expanded=news.count_news_items() == 0):
        with st.form("fmh_news_manual_form", clear_on_submit=True):
            title = st.text_input("新闻标题", max_chars=200, placeholder="必填", key="fmh_news_title")
            col1, col2 = st.columns(2)
            source_url = col1.text_input("原文链接（可选）", placeholder="https://", key="fmh_news_url")
            source_name = col2.text_input("来源名称", value="手动录入", key="fmh_news_source_name")
            col3, col4 = st.columns(2)
            published_at = col3.text_input("发布时间", placeholder="如 2026-12-22 09:30（可留空）", key="fmh_news_published_at")
            category_label = col4.selectbox(
                "新闻分类", ["自动识别"] + category_names, key="fmh_news_category"
            )
            summary = st.text_area("新闻摘要", height=80, placeholder="用几句话概括新闻要点（可留空）", key="fmh_news_summary")
            content = st.text_area("补充内容（可选）", height=100, placeholder="可粘贴新闻正文或补充信息", key="fmh_news_content")
            col5, col6, col7 = st.columns(3)
            companies_text = col5.text_input("相关公司（逗号分隔，可选）", key="fmh_news_companies")
            industries_text = col6.text_input("相关行业（逗号分隔，可选）", key="fmh_news_industries")
            keywords_text = col7.text_input("关键词（逗号分隔，可选）", key="fmh_news_keywords")
            submitted = st.form_submit_button("保存新闻", type="primary", key="fmh_news_submit")
        if submitted:
            try:
                outcome = news_collector.add_manual_news(
                    title=title,
                    summary=summary,
                    content=content,
                    source_name=source_name.strip() or "手动录入",
                    source_url=source_url,
                    published_at=published_at,
                    category="" if category_label == "自动识别" else category_label,
                    companies=_split_list(companies_text),
                    industries=_split_list(industries_text),
                    keywords=_split_list(keywords_text),
                )
                if outcome["action"] == "merged":
                    set_flash(
                        "info",
                        f"与已有新闻重复，已合并来源链接到主条目 #{outcome['primary_id']}（重复条目保留为 #{outcome['news_id']}）。",
                    )
                else:
                    set_flash("success", f"新闻已保存（#{outcome['news_id']}）。")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    st.divider()
    filter_cols = st.columns([2.2, 1.2, 1.2, 1.2, 1.1])
    keyword = filter_cols[0].text_input("搜索标题和内容 / 关键词 / 公司", key="fmh_news_keyword")
    category_filter = filter_cols[1].selectbox(
        "分类筛选", ["全部"] + category_names, key="fmh_news_filter_category"
    )
    source_filter = filter_cols[2].selectbox("来源筛选", ["全部"] + source_names, key="fmh_news_filter_source")
    analyzed_label = filter_cols[3].selectbox("分析状态", ["全部", "待分析", "已分析"], key="fmh_news_filter_analyzed")
    time_label = filter_cols[4].selectbox("时间", list(_TIME_RANGES), key="fmh_news_filter_time")
    show_dups = st.checkbox("显示已合并的重复条目", key="fmh_news_show_dups")

    days = _TIME_RANGES[time_label]
    date_from = (date.today() - timedelta(days=days)).strftime("%Y-%m-%d") if days is not None else ""
    analyzed_filter = {"全部": None, "待分析": 0, "已分析": 1}[analyzed_label]
    status_filter = "all" if show_dups else "active"
    rows = news.list_news(
        keyword=keyword,
        category="" if category_filter == "全部" else category_filter,
        source_name="" if source_filter == "全部" else source_filter,
        analyzed=analyzed_filter,
        status=status_filter,
        date_from=date_from,
        limit=60,
    )
    total_count = news.count_news(
        keyword=keyword,
        category="" if category_filter == "全部" else category_filter,
        source_name="" if source_filter == "全部" else source_filter,
        analyzed=analyzed_filter,
        status=status_filter,
        date_from=date_from,
    )
    caption = f"共 {total_count} 条新闻"
    if total_count > len(rows):
        caption += f"，当前显示最新 {len(rows)} 条"
    st.caption(caption)
    if not rows:
        st.info("暂无符合条件的新闻。可以点击「立即采集」或手动添加新闻。")
        return

    confirm_id = st.session_state.get("fmh_confirm_delete_news")
    for item in rows:
        news_id = item["id"]
        with st.container(border=True):
            head = st.columns([6, 1])
            title_md = f"**{item['title']}**"
            if item["status"] == "duplicate":
                title_md += f" 　`重复条目 · 已合并至 #{item['duplicate_of'] or '-'}`"
            title_md += " 　`已分析`" if item["is_analyzed"] else " 　`待分析`"
            head[0].markdown(title_md)
            analyze_label = "重新分析" if item["is_analyzed"] else "AI 分析"
            if head[1].button(analyze_label, key=f"news_analyze_{news_id}", use_container_width=True):
                _analyze_single(news_id)

            meta = [f"#{news_id}", f"来源：{item['source_name'] or '未知'}", f"分类：{item['category']}"]
            if item["published_at"]:
                meta.append(f"发布：{item['published_at']}")
            meta.append(f"采集：{item['fetched_at']}")
            st.caption(" · ".join(meta))
            if item["risk_flag"]:
                st.warning(f"风险提示：{item['risk_flag']}")
            if item["summary"]:
                st.write(item["summary"])
            if item["content"]:
                content = item["content"]
                st.caption(content[:300] + ("…" if len(content) > 300 else ""))

            if item["companies"] or item["industries"] or item["keywords"]:
                info = []
                if item["companies"]:
                    info.append("相关公司：" + "、".join(str(x) for x in item["companies"]))
                if item["industries"]:
                    info.append("相关行业：" + "、".join(str(x) for x in item["industries"]))
                if item["keywords"]:
                    info.append("关键词：" + "、".join(str(x) for x in item["keywords"]))
                st.caption(" · ".join(info))

            links = []
            primary_url = _safe_url(item["source_url"])
            if primary_url:
                links.append(f"[原文链接]({primary_url})")
            for link in item["related_links"]:
                link_url = _safe_url(link.get("url", ""))
                if link_url:
                    label = str(link.get("source") or link.get("title") or link_url).replace("[", "(").replace("]", ")")
                    links.append(f"[{label}]({link_url})")
            if links:
                st.markdown("原文与合并来源：" + " ｜ ".join(links))

            if item["is_analyzed"]:
                analysis = analyses.get_latest_analysis(news_id)
                if analysis:
                    with st.expander(f"AI 分析详情 #{news_id}"):
                        _render_analysis(analysis)

            footer_cols = st.columns([5, 1])
            if confirm_id == news_id:
                footer_cols[0].warning("确认删除这条新闻及其分析记录？该操作不可恢复。")
                if footer_cols[1].button("确认删除", key=f"confirm_delete_news_{news_id}", type="primary"):
                    news.delete_news_item(news_id)
                    st.session_state.pop("fmh_confirm_delete_news", None)
                    set_flash("success", f"新闻 #{news_id} 已删除。")
                    st.rerun()
                if footer_cols[1].button("取消", key=f"cancel_delete_news_{news_id}"):
                    st.session_state.pop("fmh_confirm_delete_news", None)
                    st.rerun()
            else:
                if footer_cols[1].button("删除", key=f"delete_news_{news_id}"):
                    st.session_state["fmh_confirm_delete_news"] = news_id
                    st.rerun()


def _render_sources_tab() -> None:
    st.caption("管理财经热点来源。支持公开 RSS/Atom 订阅与公开网页链接列表；采集遵守公开访问规则，不绕过登录、验证码或访问限制。")

    with st.expander("添加新闻来源", expanded=news_sources.count_sources() == 0):
        with st.form("fmh_source_add_form", clear_on_submit=True):
            col1, col2 = st.columns(2)
            name = col1.text_input("来源名称", max_chars=50, placeholder="如 华尔街见闻", key="src_name")
            url = col2.text_input("来源地址", placeholder="RSS 地址或公开网页地址", key="src_url")
            col3, col4, col5 = st.columns(3)
            source_type = col3.selectbox(
                "采集方式",
                list(news_sources.SOURCE_TYPES),
                format_func=lambda key: news_sources.SOURCE_TYPES[key],
                key="src_type",
            )
            site_category = col4.selectbox("来源分类", news_sources.SITE_CATEGORIES, key="src_category")
            enabled = col5.checkbox("立即启用", value=True, key="src_enabled")
            submitted = st.form_submit_button("保存来源", type="primary", key="src_submit")
        if submitted:
            try:
                source_id = news_sources.create_source(
                    name=name, url=url, source_type=source_type, site_category=site_category, enabled=enabled
                )
                set_flash("success", f"来源已添加（#{source_id}）。")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    missing_presets = [
        preset for preset in news_sources.RECOMMENDED_SOURCES if not news_sources.find_source_by_url(preset["url"])
    ]
    if missing_presets:
        with st.expander("从推荐来源快速添加", expanded=False):
            labels = [
                f"{p['name']}（{p['site_category']} · {news_sources.SOURCE_TYPES[p['source_type']]}）"
                for p in missing_presets
            ]
            choice = st.selectbox("推荐来源", labels, key="src_preset_choice")
            if st.button("添加所选推荐来源", key="src_add_preset"):
                preset = missing_presets[labels.index(choice)]
                try:
                    source_id = news_sources.create_source(
                        name=preset["name"],
                        url=preset["url"],
                        source_type=preset["source_type"],
                        site_category=preset["site_category"],
                    )
                    set_flash("success", f"已添加推荐来源「{preset['name']}」（#{source_id}）。")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

    sources = news_sources.list_sources()
    if not sources:
        st.info("暂无新闻来源，请先添加。")
        return

    confirm_id = st.session_state.get("fmh_confirm_delete_source")
    for source in sources:
        source_id = source["id"]
        with st.container(border=True):
            head = st.columns([5, 1, 1])
            status_text = "已启用" if source["enabled"] else "已停用"
            head[0].markdown(f"**{source['name']}** 　`{status_text}`")
            if head[1].button("停用" if source["enabled"] else "启用", key=f"src_toggle_{source_id}"):
                news_sources.set_enabled(source_id, not source["enabled"])
                set_flash("success", f"来源「{source['name']}」已{'停用' if source['enabled'] else '启用'}。")
                st.rerun()
            if head[2].button("删除", key=f"src_delete_{source_id}"):
                st.session_state["fmh_confirm_delete_source"] = source_id
                st.rerun()

            type_label = news_sources.SOURCE_TYPES.get(source["source_type"], source["source_type"])
            st.caption(f"#{source_id} · 来源类型：{source['site_category']} · 采集方式：{type_label}")
            st.caption(f"地址：{source['url']}")
            last_fetched = source["last_fetched_at"] or "尚未采集"
            last_status = source["last_status"] or "无"
            st.caption(f"最近采集：{last_fetched} · 结果：{last_status}")

            with st.expander(f"编辑来源 #{source_id}"):
                with st.form(f"fmh_source_edit_form_{source_id}"):
                    edit_name = st.text_input("来源名称", value=source["name"], key=f"src_edit_name_{source_id}")
                    edit_url = st.text_input("来源地址", value=source["url"], key=f"src_edit_url_{source_id}")
                    edit_cols = st.columns(3)
                    type_options = list(news_sources.SOURCE_TYPES)
                    edit_type = edit_cols[0].selectbox(
                        "采集方式",
                        type_options,
                        index=type_options.index(source["source_type"]),
                        format_func=lambda key: news_sources.SOURCE_TYPES[key],
                        key=f"src_edit_type_{source_id}",
                    )
                    edit_category = edit_cols[1].selectbox(
                        "来源分类",
                        news_sources.SITE_CATEGORIES,
                        index=news_sources.SITE_CATEGORIES.index(source["site_category"]),
                        key=f"src_edit_category_{source_id}",
                    )
                    edit_enabled = edit_cols[2].checkbox(
                        "启用", value=bool(source["enabled"]), key=f"src_edit_enabled_{source_id}"
                    )
                    saved = st.form_submit_button("保存修改", key=f"src_edit_save_{source_id}")
                if saved:
                    try:
                        news_sources.update_source(
                            source_id,
                            name=edit_name,
                            url=edit_url,
                            source_type=edit_type,
                            site_category=edit_category,
                            enabled=edit_enabled,
                        )
                        set_flash("success", f"来源 #{source_id} 已更新。")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

            if confirm_id == source_id:
                st.warning("确认删除这个来源？已采集的新闻不会被删除。")
                act1, act2 = st.columns(2)
                if act1.button("确认删除", key=f"confirm_delete_source_{source_id}", type="primary"):
                    news_sources.delete_source(source_id)
                    st.session_state.pop("fmh_confirm_delete_source", None)
                    set_flash("success", f"来源 #{source_id} 已删除。")
                    st.rerun()
                if act2.button("取消", key=f"cancel_delete_source_{source_id}"):
                    st.session_state.pop("fmh_confirm_delete_source", None)
                    st.rerun()


def render() -> None:
    show_flash()
    st.title("新闻采集（原热点雷达）")
    st.caption("第二阶段：热点来源管理、公开新闻采集、去重合并、AI 热点分析与手动录入。")
    tab_news, tab_sources, tab_legacy = st.tabs(["新闻热点", "热点来源", "简易热点（第一阶段）"])
    with tab_news:
        _render_news_tab()
    with tab_sources:
        _render_sources_tab()
    with tab_legacy:
        hotspots_legacy.render_legacy()
