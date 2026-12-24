"""作品管理中心页面（模块十二）。

支持草稿箱、已完成作品、已发布作品、收藏作品分类浏览，按行业、创作类型、时间范围与关键词筛选，
查看全量元数据、历史版本、质量诊断、事实核查与用户反馈，支持复制全文、导出 TXT/DOCX，
以及明确展示影响范围的两步确认删除（绝不默认删除关联热点与外部研究文章）。
"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import (
    hot_topics_repo,
    industry_repo,
    materials_repo,
    writing_studio_repo,
)
from finance_workbench.services import works_export_service
from finance_workbench.ui.common import go_to, paginate, set_flash, show_flash
from finance_workbench.ui.pages import article_diagnosis, factcheck

_TAB_TO_FILTER = {
    "全部作品": ("", False),
    "草稿箱": ("draft", False),
    "待发布": ("pending_publish", False),
    "已完成作品": ("completed", False),
    "已发布作品": ("published", False),
    "暂缓/已放弃": ("on_hold", False),
    "收藏作品": ("", True),
}

_TIME_FILTERS = {
    "全部时间": None,
    "最近 7 天": 7,
    "最近 30 天": 30,
    "最近 90 天": 90,
}


def render() -> None:
    show_flash()
    st.title("作品管理中心")
    st.caption(
        "集中管理 AI 写作中心产出的微头条与财经深度文章 · 完整追溯关联热点、研究素材、核心观点、模型版本、质量诊断与核查记录。"
    )

    _, total_all = writing_studio_repo.list_generated_articles(limit=1)
    _, total_draft = writing_studio_repo.list_generated_articles(publish_status="draft", limit=1)
    _, total_done = writing_studio_repo.list_generated_articles(publish_status="completed", limit=1)
    _, total_pub = writing_studio_repo.list_generated_articles(publish_status="published", limit=1)
    _, total_fav = writing_studio_repo.list_generated_articles(favorite_only=True, limit=1)

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("作品总数", total_all)
    m2.metric("草稿箱", total_draft)
    m3.metric("已完成作品", total_done)
    m4.metric("已发布作品", total_pub)
    m5.metric("收藏作品", total_fav)

    bucket = st.segmented_control(
        "作品分组",
        options=list(_TAB_TO_FILTER.keys()),
        default="全部作品",
        key="wc_bucket_seg",
    ) or "全部作品"
    pub_status, fav_only = _TAB_TO_FILTER[bucket]

    f1, f2, f3, f4 = st.columns([1.4, 1.4, 1.2, 2.0])
    type_opts = [""] + list(writing_studio_repo.ARTICLE_TYPES.keys())
    sel_type = f1.selectbox(
        "按创作类型筛选",
        type_opts,
        format_func=lambda k: "全部创作类型" if not k else writing_studio_repo.ARTICLE_TYPES.get(k, k),
        key="wc_type_filter",
    )
    ind_opts = [""] + list(
        dict.fromkeys(
            [
                "A股", "半导体", "AI", "AI算力", "光通信", "存储芯片", "机器人", "商业航天",
                "新能源", "医药", "AI制药", "汽车产业链", "消费", "宏观经济",
                *industry_repo.category_names(enabled_only=False),
            ]
        )
    )
    sel_ind = f2.selectbox(
        "按行业筛选",
        ind_opts,
        format_func=lambda x: "全部行业" if not x else x,
        key="wc_ind_filter",
    )
    sel_time_label = f3.selectbox("按时间筛选", list(_TIME_FILTERS.keys()), key="wc_time_filter")
    kw = f4.text_input("关键词搜索", placeholder="搜索标题、正文、核心观点或备注...", key="wc_kw_filter")

    items, total = writing_studio_repo.list_generated_articles(
        publish_status=pub_status,
        favorite_only=fav_only,
        article_type=sel_type,
        industry=sel_ind,
        days=_TIME_FILTERS[sel_time_label],
        keyword=kw,
        limit=100,
    )

    if not total:
        st.info("当前筛选条件下暂无作品。您可以前往「AI 写作中心」新建创作。")
        if st.button("新建 AI 创作", type="primary", key="wc_empty_goto_writing"):
            go_to("ai_writing")
        return

    limit, offset = paginate(total, key="wc_list", page_size=12)
    page_items = items[offset : offset + limit]

    for art in page_items:
        _render_work_card(art)


def _render_work_card(art: dict) -> None:
    aid = int(art["id"])
    pub_badge = {
        "draft": ":gray-badge[草稿箱]",
        "pending_publish": ":blue-badge[待发布]",
        "completed": ":blue-badge[已完成]",
        "published": ":green-badge[已发布]",
        "on_hold": ":orange-badge[暂缓发布]",
        "abandoned": ":red-badge[已放弃]",
    }.get(art.get("publish_status", "draft"), ":gray-badge[草稿]")
    fav_icon = "⭐ " if art.get("is_favorite") else ""
    q_txt = f"诊断参考分 {art['quality_score']:.1f}" if art.get("quality_score") is not None else "未做质量诊断"
    fc_txt = {
        "pass": ":green-badge[事实核查:初筛通过]",
        "warning": ":orange-badge[事实核查:含待核实]",
        "high_risk": ":red-badge[事实核查:高风险]",
    }.get(art.get("fact_check_status") or "", ":gray-badge[未做事实核查]")

    with st.container(border=True):
        top_l, top_r = st.columns([4.2, 1.8], vertical_alignment="center")
        top_l.markdown(
            f"### {fav_icon}{art['title']} 　{pub_badge} `:violet-badge[{art['article_type_label']}]` "
            + (f"`:blue-badge[{art['industry']}]`" if art.get("industry") else "")
            + f" 　{fc_txt}"
        )
        top_l.caption(
            f"作品 #{aid} · 版本 v{art.get('version_no', 1)} · {art.get('word_count', 0)} 字 · {q_txt} · "
            f"模型：`{art.get('provider_name') or '-'}`/`{art.get('model_name') or '-'}` · "
            f"创作于 {art.get('created_at')} · 更新于 {art.get('updated_at')}"
        )
        if art.get("core_viewpoint"):
            top_l.markdown(f"**核心观点**：{art['core_viewpoint']}")

        # 快捷操作列
        with top_r:
            b1, b2 = st.columns(2)
            fav_lbl = "取消收藏" if art.get("is_favorite") else "收藏"
            if b1.button(fav_lbl, key=f"wc_fav_{aid}", width="stretch"):
                writing_studio_repo.set_article_favorite(aid, not bool(art.get("is_favorite")))
                st.rerun()
            if b2.button("工作台精修", key=f"wc_edit_{aid}", width="stretch"):
                go_to(
                    "ai_writing",
                    fcp_writing_project_id=art.get("project_id"),
                    fcp_writing_active_article_id=aid,
                )

        act1, act2, act3, act4, act5, act6 = st.columns([1.3, 1.1, 1.1, 1.2, 1.2, 1.0], vertical_alignment="bottom")
        status_keys = list(writing_studio_repo.PUBLISH_STATUSES.keys())
        cur_st = art.get("publish_status", "draft")
        new_st = act1.selectbox(
            "发布状态",
            status_keys,
            index=status_keys.index(cur_st) if cur_st in status_keys else 0,
            format_func=writing_studio_repo.PUBLISH_STATUSES.get,
            key=f"wc_pub_sel_{aid}",
        )
        if new_st != cur_st:
            writing_studio_repo.set_article_publish_status(aid, new_st)
            set_flash("success", f"已将《{art['title'][:20]}》状态更新为「{writing_studio_repo.PUBLISH_STATUSES[new_st]}」。")
            st.rerun()

        txt_data = works_export_service.export_article_txt(aid, include_audit_appendix=True)
        act2.download_button(
            "导出 TXT",
            data=txt_data.encode("utf-8"),
            file_name=works_export_service.safe_export_filename(art["title"], "txt"),
            mime="text/plain;charset=utf-8",
            key=f"wc_dl_txt_{aid}",
            width="stretch",
        )
        docx_data = works_export_service.export_article_docx_bytes(aid, include_audit_appendix=True)
        act3.download_button(
            "导出 DOCX",
            data=docx_data,
            file_name=works_export_service.safe_export_filename(art["title"], "docx"),
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            key=f"wc_dl_docx_{aid}",
            width="stretch",
        )
        if act4.button("质量诊断中心", key=f"wc_diag_go_{aid}", width="stretch"):
            go_to("article_diagnosis", fcp_diag_article_id=aid)

        if act5.button("发布前审核", key=f"wc_prepub_go_{aid}", width="stretch"):
            go_to("pre_publish_review", fcp_diag_article_id=aid)

        if act6.button("删除作品", key=f"wc_ask_del_{aid}", width="stretch"):
            st.session_state[f"wc_confirm_del_{aid}"] = True

        if st.session_state.get(f"wc_confirm_del_{aid}"):
            impact = writing_studio_repo.get_article_delete_impact(aid)
            st.warning(
                f"确认删除作品《{impact['title']}》吗？\n\n"
                f"- **将被一并清除的子记录**：历史版本 {impact['versions_count']} 条、备选标题/开头 {impact['titles_count']} 条、"
                f"质量诊断 {impact['diagnostics_count']} 条、事实核查 {impact['fact_checks_count']} 条、作品反馈 {impact['feedback_count']} 条。\n"
                f"- **明确保留不删除**：关联的财经热点（#{impact['preserves_hot_topic_id'] or '无'}）与研究资料库文章"
                f"（{len(impact['preserves_research_article_ids'])} 篇）将完整保留，不受任何影响。",
                title="删除影响范围确认",
            )
            dc1, dc2, _ = st.columns([1.2, 1.2, 3])
            if dc1.button("确认永久删除该作品", type="primary", key=f"wc_do_del_{aid}", width="stretch"):
                writing_studio_repo.delete_generated_article(aid)
                st.session_state.pop(f"wc_confirm_del_{aid}", None)
                set_flash("success", f"已删除作品 #{aid}（关联热点与研究资料库完好保留）。")
                st.rerun()
            if dc2.button("取消", key=f"wc_cancel_del_{aid}", width="stretch"):
                st.session_state.pop(f"wc_confirm_del_{aid}", None)
                st.rerun()

        with st.expander("展开阅读全文、一键复制、关联素材、历史版本与审校档案"):
            t_body, t_meta, t_vers, t_audit = st.tabs(["正文与一键复制", "关联热点与使用素材", "历史版本链", "诊断与反馈档案"])
            with t_body:
                st.markdown("##### 一键复制纯享版正文（点击右上角复制图标即可粘贴发布）")
                clean_copy = f"{art['title']}\n\n{art['content']}"
                st.code(clean_copy, language=None)
            with t_meta:
                if art.get("hot_topic_id"):
                    ht = hot_topics_repo.get_hot_topic(int(art["hot_topic_id"]))
                    st.markdown(f"- **关联热点**：#{art['hot_topic_id']} {ht['title'] if ht else '（记录已移除）'}")
                else:
                    st.markdown("- **关联热点**：未关联")
                rel_ids = art.get("related_article_ids") or []
                if rel_ids:
                    titles = []
                    for mid in rel_ids:
                        m = materials_repo.get_material(int(mid))
                        titles.append(f"#{mid}《{m['title']}》" if m else f"#{mid}")
                    st.markdown(f"- **关联研究文章**：{'、'.join(titles)}")
                snap = art.get("material_snapshot") or []
                if snap:
                    st.markdown("**生成时实际注入的素材快照**：")
                    st.dataframe(snap, hide_index=True, alt="生成作品时使用的素材快照表")
            with t_vers:
                versions = writing_studio_repo.list_article_versions(aid)
                for v in versions:
                    st.markdown(
                        f"**v{v['version_no']}** · `{v['change_type']}` · {v['word_count']}字 · {v['created_at']} · {v.get('change_note') or ''}"
                    )
                    st.text_area(
                        f"版本 v{v['version_no']} 内容",
                        value=v["content"],
                        height=130,
                        disabled=True,
                        key=f"wc_ver_txt_{aid}_{v['version_no']}",
                    )
            with t_audit:
                if art.get("latest_diagnosis_id"):
                    diag = writing_studio_repo.get_diagnostic_record(int(art["latest_diagnosis_id"]))
                    if diag:
                        article_diagnosis.render_diagnosis_report(diag)
                if art.get("latest_fact_check_id"):
                    fc = writing_studio_repo.get_fact_check_record(int(art["latest_fact_check_id"]))
                    if fc:
                        st.divider()
                        factcheck.render_fact_check_detail(fc)
                fbs = writing_studio_repo.list_writing_feedback(generated_article_id=aid, limit=10)
                if fbs:
                    st.markdown("#### 用户创作反馈记录")
                    for fb in fbs:
                        st.markdown(
                            f"- `{fb['created_at']}` · 标签：{'、'.join(fb['feedback_tags']) or '无'} · {fb.get('comment') or ''}"
                        )
