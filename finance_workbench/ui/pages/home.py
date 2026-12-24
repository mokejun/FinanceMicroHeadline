"""工作台首页。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import (
    ai_provider_repo,
    articles,
    companies,
    hot_topics_repo,
    hotspots,
    materials_repo,
    news,
    preferences_repo,
    research,
    topics,
    writing,
    writing_studio_repo,
)
from finance_workbench.services import claude_client
from finance_workbench.ui.common import go_to, publish_time_badge, show_flash


def render() -> None:
    show_flash()
    st.title("工作台首页")
    st.caption("Finance Creator Pro v3.0 · 财经热点雷达 → 爆款文章研究 → 观点引擎 → AI智能写作工作台 → 事实核查与质量诊断")
    _render_radar_summary()
    _render_writing_studio_summary()

    stat_cols = st.columns(5)
    stat_cols[0].metric("今日发现热点", news.count_new_today())
    stat_cols[1].metric("待分析热点", news.count_pending_analysis())
    stat_cols[2].metric("今日新增选题", topics.count_topics_today())
    stat_cols[3].metric("优先推荐选题", topics.count_priority_today())
    stat_cols[4].metric("已收藏选题", topics.count_favorited())

    research_cols = st.columns(4)
    research_cols[0].metric("资料研究任务", research.count_tasks())
    research_cols[1].metric("公司研究卡片", companies.count_companies())
    research_cols[2].metric("微头条草稿", writing.count_drafts())
    research_cols[3].metric("公告与重大事项", sum(len(companies.list_announcements(c["id"])) for c in companies.list_companies()))

    eff = claude_client.get_effective_config()
    default_managed = ai_provider_repo.get_default_model()
    avail_models = ai_provider_repo.list_models(available_only=True)
    active_pref = preferences_repo.get_active_preference()

    col1, col2, col3 = st.columns(3)
    col1.metric("文章总数", articles.count_articles())
    col2.metric("热点素材", hotspots.count_hotspots())
    api_ready = bool(default_managed or eff.key_info.is_configured)
    col3.metric("API 状态", "已配置" if api_ready else "未配置")

    fcp_cols = st.columns(3)
    fcp_cols[0].metric("已验证可用 AI 模型", len(avail_models))
    fcp_cols[1].metric("本地存储文章素材", materials_repo.count_materials())
    fcp_cols[2].metric("当前个人写作偏好", active_pref["profile_name"] if active_pref else "未配置")

    st.subheader("当前 API 配置")
    if default_managed is not None:
        prov = ai_provider_repo.get_provider(int(default_managed["provider_id"]))
        masked = prov["masked_api_key"] if prov else "****"
        backend = prov["key_backend"] if prov else "安全存储"
        st.markdown(
            f"- 当前调度引擎：**多模型 AI Provider Manager**（服务商：`{default_managed['provider_name']}` · 协议：`{default_managed['protocol_label']}`）\n"
            f"- 默认主模型：`{default_managed['model_name']}`（已通过连接测试）\n"
            f"- API Key：已配置（{masked} · 来源：{backend}）"
        )
    else:
        if eff.key_info.is_configured:
            key_text = f"已配置（来源：{eff.key_info.source}）"
        else:
            key_text = "未配置，请到「AI 模型管理」或「系统设置」配置"
        st.markdown(
            f"- API Base URL：`{eff.base_url}`（{eff.base_url_source}）\n"
            f"- 模型：`{eff.model}`（{eff.model_source}）\n"
            f"- API Key：{key_text}"
        )
        if not eff.key_info.is_configured:
            st.warning("尚未配置 API Key，API 相关功能暂不可用。")

    left, right = st.columns(2)
    with left:
        st.subheader("最近文章")
        recent_articles = articles.list_articles()[:5]
        if recent_articles:
            st.dataframe(
                [
                    {
                        "ID": row["id"],
                        "标题": row["title"],
                        "状态": articles.STATUS_LABELS.get(row["status"], row["status"]),
                        "更新时间": row["updated_at"],
                    }
                    for row in recent_articles
                ],
                hide_index=True,
                alt="最近创作文章列表",
            )
        else:
            st.info("暂无文章，前往「AI 写作工作台」或「微头条创作」开始写作。")

    with right:
        st.subheader("最近热点")
        recent_hotspots = hotspots.list_hotspots()[:5]
        if recent_hotspots:
            st.dataframe(
                [
                    {
                        "ID": row["id"],
                        "标题": row["title"],
                        "发布时间": row["published_at"] or "-",
                    }
                    for row in recent_hotspots
                ],
                hide_index=True,
                alt="最近录入热点列表",
            )
        else:
            st.info("暂无热点素材，前往「新闻采集」或「财经热点雷达」录入。")


def _render_writing_studio_summary() -> None:
    projects = writing_studio_repo.list_projects(limit=5)
    _, total_works = writing_studio_repo.list_generated_articles(limit=1)
    _, done_works = writing_studio_repo.list_generated_articles(publish_status="completed", limit=1)
    with st.container(border=True):
        head, b1, b2, b3 = st.columns([3.4, 1.1, 1.1, 1.1])
        head.markdown(
            f"#### AI 智能写作中心（Phase 3）\n"
            f"创作项目 **{len(writing_studio_repo.list_projects(limit=500))}** 个 · "
            f"累计生成作品 **{total_works}** 篇 · 已完成定稿 **{done_works}** 篇"
        )
        if b1.button("进入 AI 写作", type="primary", key="home_go_ai_writing", width="stretch"):
            go_to("ai_writing")
        if b2.button("作品管理中心", key="home_go_works", width="stretch"):
            go_to("works_center")
        if b3.button("Prompt 管理", key="home_go_prompts", width="stretch"):
            go_to("prompt_manager")
        for p in projects[:3]:
            st.markdown(
                f"- `:violet-badge[{p['article_type_label']}]` **{p['title']}**（行业：{p.get('industry') or '综合'} · 更新于 {p['updated_at'][:16]}）"
            )


def _render_radar_summary() -> None:
    stats = hot_topics_repo.radar_stats()
    with st.container(border=True):
        head, b1, b2 = st.columns([4, 1, 1])
        head.markdown(
            f"#### 财经热点雷达\n今日 **{stats['today']}** 条 · 未读 **{stats['unread']}** · "
            f"已分析 **{stats['analyzed']}** · 收藏 **{stats['favorites']}** · 共 {stats['total']} 条"
        )
        if b1.button("打开热点雷达", type="primary", key="home_go_radar"):
            go_to("radar")
        if b2.button("爆款文章研究", key="home_go_articles"):
            go_to("article_center")
        rows, _ = hot_topics_repo.list_hot_topics(limit=5, time_range="latest")
        if not rows:
            st.caption("还没有热点。打开热点雷达后可以刷新信息源、搜索或手动添加。")
        for r in rows:
            st.markdown(f"- {publish_time_badge(r['published_at'])} {r['title']}（{r['source_name'] or '未注明来源'}）")
