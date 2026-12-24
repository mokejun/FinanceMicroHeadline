"""阶段四模块二：财经事实核查中心页面（15 项检查范围 + 独立事实声明提取 + 7 类核查状态 + 多源冲突提示）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import fact_check_service, quality_scoring_service
from finance_workbench.ui import quality_article_picker
from finance_workbench.ui.ai_status import show_task_model
from finance_workbench.ui.common import bullet_list, go_to, set_flash, show_flash

_V4_STATUS_BADGE: dict[str, str] = {
    "reliable_supported": ":green-badge[已有可靠来源支持]",
    "partial_supported": ":blue-badge[存在部分来源支持]",
    "missing_source": ":red-badge[缺少可靠来源]",
    "source_conflict": ":red-badge[存在来源冲突]",
    "possibly_outdated": ":orange-badge[数据可能过时]",
    "need_user_confirm": ":orange-badge[需要用户进一步确认]",
    "author_opinion": ":violet-badge[属于作者分析判断]",
    # 兼容阶段三旧状态
    "sourced": ":green-badge[已有可靠来源支持]",
    "need_verify": ":orange-badge[需要用户进一步确认]",
    "unproven": ":red-badge[缺少可靠来源]",
    "opinion": ":violet-badge[属于作者分析判断]",
}

_OVERALL_BADGE = {
    "pass": ":green-badge[初筛未见硬伤（发布前仍请人工复核原始公告）]",
    "warning": ":orange-badge[存在待核实或可能过时表述]",
    "high_risk": ":red-badge[存在无依据关键数据、来源冲突或合规风险]",
}


def render_fact_check_detail(record: dict) -> None:
    """复用组件：完整渲染 15 项事实核查清单与逐条事实声明卡片（兼容阶段三与阶段四记录）。"""
    st.warning(
        record.get("realtime_notice") or fact_check_service.REALTIME_FACT_CHECK_NOTICE,
        title="外部事实核查能力边界声明",
    )

    badge = _OVERALL_BADGE.get(record.get("overall_status", "warning"), ":orange-badge[待人工复核]")
    st.markdown(
        f"**综合核查结论**：{badge} 　·　作品版本：`v{record.get('article_version_no', 1)}` "
        f"　·　证据充分度：`{float(record.get('confidence_score') or 0.7)*100:.0f}%` "
        f"　·　执行引擎：`{record.get('provider_name') or '规则引擎'}` / `{record.get('model_name') or '-'}` "
        f"　·　核查时间：{record.get('created_at') or '-'}"
    )

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("可靠支持", record.get("sourced_count", 0))
    m2.metric("部分支持", record.get("partial_count", 0))
    m3.metric("缺少来源", record.get("unproven_count", 0))
    m4.metric("来源冲突", record.get("conflict_count", 0))
    m5.metric("可能过时", record.get("outdated_count", 0))
    m6.metric("待确认/观点", int(record.get("need_verify_count", 0)) + int(record.get("opinion_count", 0)))

    if record.get("summary"):
        st.info(record["summary"], title="核查摘要")

    if record.get("investment_warnings"):
        with st.container(border=True):
            st.markdown("#### :red[财经合规与收益承诺红线警告（必须修改）]")
            bullet_list(record["investment_warnings"])

    if record.get("company_warnings"):
        with st.container(border=True):
            st.markdown("#### :orange[上市公司名称、股票代码、订单与客户依据风险提示]")
            bullet_list(record["company_warnings"])

    st.markdown("#### 提取的重要事实声明与逐条核查结果")
    claim_rows = record.get("fact_claims") or record.get("claims") or []
    if not claim_rows:
        st.caption("本文未提取到包含具体数字、公司、订单或行业规模的客观事实声明。")
    else:
        for idx, c in enumerate(claim_rows, 1):
            st_key = c.get("status") or c.get("status_v4") or "need_user_confirm"
            st_badge = _V4_STATUS_BADGE.get(st_key, f":orange-badge[{st_key}]")
            stmt = c.get("statement") or c.get("claim_text") or ""
            p_idx = c.get("paragraph_index") or 1
            cat = c.get("category") or "事实声明"
            with st.container(border=True):
                st.markdown(f"**声明 {idx}（第 {p_idx} 段）**：{stmt} 　{st_badge} `:gray-badge[{cat}]`")
                sup = c.get("supporting_material") or c.get("evidence_or_issue") or ""
                if sup:
                    st.caption(f"**支持材料 / 核对说明**：{sup}")
                url = c.get("source_url") or ""
                pub_t = c.get("source_published_at") or ""
                if url or pub_t:
                    src_line = f"**原始来源链接**：{url or '本地研究资料（无外部URL）'}"
                    if pub_t:
                        src_line += f" 　｜　**来源发布时间**：{pub_t}"
                    st.caption(src_line)
                if c.get("conflict_detail"):
                    st.error(f"多源信息冲突：{c['conflict_detail']}（系统严禁自行择一作为确定事实，请核对原始公告）")
                reason = c.get("modify_reason") or ""
                fix = c.get("recommended_fix") or c.get("fix_suggestion") or ""
                if reason:
                    st.markdown(f"- **需要修改的原因**：{reason}")
                if fix:
                    st.markdown(f"- **推荐修改方式**：:green[{fix}]")

    fifteen = record.get("fifteen_checks") or []
    twelve = record.get("twelve_checks") or []
    check_items = fifteen if fifteen else twelve
    if check_items:
        with st.expander(f"展开查看 {len(check_items)} 项财经事实核查逐项清单", expanded=True):
            table_rows = []
            for item in check_items:
                no = item.get("index") or item.get("check_no")
                name = item.get("item") or item.get("check_name")
                st_raw = item.get("status", "")
                st_Map = {"pass": "通过", "warning": "存疑待核", "fail": "存在风险"}
                table_rows.append(
                    {
                        "序号": no,
                        "检查维度": name,
                        "核查状态": st_Map.get(st_raw, quality_repo.FACT_CLAIM_STATUSES_V4.get(st_raw, st_raw)),
                        "核查依据与说明": item.get("detail") or item.get("finding") or "",
                    }
                )
            st.dataframe(table_rows, hide_index=True, alt="财经事实核查15项标准清单表")


def _render_adhoc_check() -> None:
    st.subheader("粘贴待审财经文稿快速核查")
    ai_ok = show_task_model("fact_check_assist")
    title = st.text_input("文稿标题", placeholder="输入待核查文章标题", key="fc_adhoc_title")
    content = st.text_area("待核查正文", height=220, placeholder="粘贴需要检查事实依据与合规表述的财经文稿...", key="fc_adhoc_body")
    ref_text = st.text_area(
        "参考事实来源原文（可选，粘贴新闻通稿/公告摘录作为核对基准）",
        height=120,
        key="fc_adhoc_ref",
    )
    c1, c2 = st.columns(2)
    if c1.button("离线规则扫描（无需 API Key）", key="fc_adhoc_local_btn", width="stretch"):
        if not content.strip():
            st.error("请先粘贴待核查正文。")
        else:
            guards = fact_check_service.scan_deterministic_guards(f"{title}\n{content}", ref_text)
            st.markdown("#### 离线规则扫描结果")
            st.markdown(f"- **未在参考基准中出现的数字**：{', '.join(guards['unverified_numbers']) or '无'}")
            if guards["investment_warnings"]:
                st.error("\n".join(f"- {w}" for w in guards["investment_warnings"]), title="投资合规红线")
            if guards["company_warnings"]:
                st.warning("\n".join(f"- {w}" for w in guards["company_warnings"]), title="公司与代码核对提示")
            if not any(guards.values()):
                st.success("离线规则未检出违规收益承诺或无依据订单句式。")

    if c2.button("保存为草稿并执行完整 15 项事实核查", type="primary", key="fc_adhoc_ai_btn", width="stretch"):
        if not content.strip():
            st.error("请先粘贴待核查正文。")
        else:
            proj = writing_studio_repo.create_project(
                title=title.strip() or "外部粘贴核查草稿",
                article_type="viewpoint_micro",
                theme_input=title.strip() or content[:60],
            )
            if ref_text.strip():
                writing_studio_repo.add_material(
                    project_id=proj["id"],
                    source_type="manual",
                    material_role="fact",
                    title="用户粘贴核对基准资料",
                    full_content=ref_text.strip(),
                    source_name="人工提供",
                )
            art = writing_studio_repo.create_generated_article(
                project_id=proj["id"],
                article_type="viewpoint_micro",
                title=title.strip() or "外部粘贴核查草稿",
                content=content.strip(),
                change_type="user_edit",
            )
            fact_check_service.run_comprehensive_fact_check(art["id"], allow_ai=ai_ok)
            st.session_state["fcp_diag_article_id"] = art["id"]
            st.session_state["fc_page_mode"] = "核查已保存/导入作品"
            set_flash("success", f"已保存草稿 #{art['id']} 并完成 15 项财经事实核查。")
            st.rerun()


def render() -> None:
    show_flash()
    st.title("财经事实核查中心")
    st.caption(
        "逐项检查新闻真伪、发布与发生时间、数据可靠来源、数字准确性、公司与股票代码、财务数据、订单合同、合作关系、"
        "行业规模、上下游合理性、过期数据、未经证实传闻与推测当事实等 15 项核心指标。"
    )

    fc_mode = st.segmented_control(
        "选择核查模式",
        options=["核查已保存/导入作品", "粘贴任意文稿快速核查"],
        default="核查已保存/导入作品",
        key="fc_page_mode",
    ) or "核查已保存/导入作品"
    if fc_mode == "粘贴任意文稿快速核查":
        _render_adhoc_check()
        return

    art = quality_article_picker.select_target_article("fc")
    if art is None:
        return
    aid = int(art["id"])

    with st.expander(f"查看待核查原文（《{art['title']}》 · v{art['version_no']} · {art['word_count']} 字）", expanded=False):
        st.markdown(quality_scoring_service.format_numbered_paragraphs(art["content"]))

    ai_ok = show_task_model("fact_check_assist")
    use_ext = st.checkbox(
        "同时调用「信息源配置」中已启用的合法公开搜索源辅助交叉核对（若未启用则仅基于本地关联素材与上市公司卡片）",
        value=False,
        key=f"fc_use_ext_{aid}",
    )

    b1, b2, b3, b4 = st.columns(4)
    if b1.button(
        "执行 15 项完整事实核查",
        type="primary",
        key=f"fc_run_v4_{aid}",
        width="stretch",
    ):
        with st.spinner("正在提取全文事实声明并对照可靠素材、上市公司公告卡片执行 15 项核查..."):
            try:
                fact_check_service.run_comprehensive_fact_check(
                    aid, use_external_search=bool(use_ext), allow_ai=ai_ok
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"事实核查失败：{exc}")
            else:
                set_flash("success", "已完成 15 项财经事实核查并生成独立核查档案（旧记录完好保留）。")
                st.rerun()

    if b2.button("纯离线确定性核查（免API Key）", key=f"fc_run_offline_{aid}", width="stretch"):
        with st.spinner("正在执行确定性数字比对、股票代码核验与合规扫描..."):
            fact_check_service.run_comprehensive_fact_check(aid, use_external_search=False, allow_ai=False)
            set_flash("success", "已完成纯离线确定性事实核查。")
            st.rerun()

    if b3.button("去文章优化中心修复事实问题", key=f"fc_to_opt_{aid}", width="stretch"):
        go_to("quality_optimize_diff", fcp_diag_article_id=aid, fcp_opt_default_mode="fact_only")

    if b4.button("进入发布前审核中心", key=f"fc_to_prepub_{aid}", width="stretch"):
        go_to("pre_publish_review", fcp_diag_article_id=aid)

    records = writing_studio_repo.list_fact_check_records(generated_article_id=aid, limit=15)
    if not records:
        st.info("当前作品尚无事实核查记录，请点击上方「执行 15 项完整事实核查」或「纯离线确定性核查」。")
        return

    st.divider()
    if len(records) > 1:
        sel_rec_idx = st.selectbox(
            f"切换查看历史核查记录（共 {len(records)} 条独立档案，绝不相互覆盖）",
            list(range(len(records))),
            format_func=lambda i: (
                f"记录 #{records[i]['id']} · 版本 v{records[i]['article_version_no']} · "
                f"状态:{records[i]['overall_status']} · {records[i]['created_at']}"
            ),
            key=f"fc_hist_sel_{aid}",
        )
        active_rec = records[sel_rec_idx]
    else:
        active_rec = records[0]

    render_fact_check_detail(active_rec)
