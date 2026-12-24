"""阶段四模块十三：发布前审核中心页面（A~E 五大类共 25 项完整审核清单 + 三级结论 + 四类人工最终确认）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import pre_publish_service, quality_scoring_service
from finance_workbench.ui import quality_article_picker
from finance_workbench.ui.ai_status import show_task_model
from finance_workbench.ui.common import bullet_list, go_to, set_flash, show_flash

_DECISION_STYLE = {
    "ready_for_manual_confirm": ("success", "可以进入人工发布确认"),
    "revise_before_publish": ("warning", "建议修改后再发布"),
    "hold_major_issues": ("error", "存在重大问题，暂不建议发布"),
}


def _render_checklist_card(title: str, group: dict, alt_text: str) -> None:
    passed_all = bool(group.get("passed"))
    badge = ":green-badge[全部通过]" if passed_all else ":orange-badge[存在待完善项]"
    with st.container(border=True):
        st.markdown(f"#### {title} 　{badge}")
        items = group.get("items") or []
        rows = [
            {
                "检查项": it.get("item", ""),
                "结论": "通过" if it.get("passed") else "未通过 / 待核实",
                "检查说明": it.get("detail", ""),
            }
            for it in items
        ]
        if rows:
            st.dataframe(rows, hide_index=True, alt=alt_text)


def render() -> None:
    show_flash()
    st.title("发布前审核中心")
    st.caption(
        "正式发布前最后一道全面把关：逐项审查 A.基础规范、B.事实依据、C.内容质量、D.原创性风险、E.财经合规风险。"
        "本系统坚持人工最终决定权，绝不开发或执行未经授权的外部平台自动发布。"
    )

    art = quality_article_picker.select_target_article("prepub")
    if art is None:
        return
    aid = int(art["id"])

    with st.expander(f"查看待审定稿正文（《{art['title']}》 · v{art['version_no']} · 当前状态：{writing_studio_repo.PUBLISH_STATUSES.get(art.get('publish_status', 'draft'), '草稿')}）", expanded=False):
        st.markdown(f"### {art['title']}")
        st.markdown(quality_scoring_service.format_numbered_paragraphs(art["content"]))

    ai_ok = show_task_model("pre_publish_review")
    c1, c2, c3 = st.columns([2.2, 1.6, 1.6], vertical_alignment="bottom")
    use_ext = c3.checkbox("联动已启用公开搜索源复核", value=False, key=f"prepub_ext_{aid}")

    if c1.button("开始发布前审核", type="primary", key=f"prepub_start_btn_{aid}", width="stretch"):
        with st.spinner("正在执行 A~E 五大类共 25 项发布前严格审查..."):
            try:
                pre_publish_service.run_pre_publish_review(
                    aid, use_external_search=bool(use_ext), allow_ai=ai_ok
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"发布前审核执行异常：{exc}")
            else:
                set_flash("success", "已完成发布前完整审核，请查阅审核结论并做出人工最终决定。")
                st.rerun()

    if c2.button("返回优化与版本对比中心改稿", key=f"prepub_to_opt_{aid}", width="stretch"):
        go_to("quality_optimize_diff", fcp_diag_article_id=aid)

    reviews = quality_repo.list_pre_publish_reviews(aid, limit=20)
    if not reviews:
        st.info("尚未对该作品执行发布前审核。准备发布时请点击上方「开始发布前审核」。")
        return

    st.divider()
    if len(reviews) > 1:
        sel_idx = st.selectbox(
            f"切换查看历史审核报告（共 {len(reviews)} 次）",
            list(range(len(reviews))),
            format_func=lambda i: (
                f"审核报告 #{reviews[i]['id']} · v{reviews[i]['article_version_no']} · "
                f"{reviews[i]['decision_label']} · {reviews[i]['created_at']}"
            ),
            key=f"prepub_hist_{aid}",
        )
        rev = reviews[sel_idx]
    else:
        rev = reviews[0]

    alert_kind, verdict_title = _DECISION_STYLE.get(
        rev["review_decision"], ("warning", rev.get("decision_label", "建议修改后再发布"))
    )
    reason_body = f"{rev.get('decision_reason', '')}\n\n审核版本：`v{rev['article_version_no']}` · 审核时间：{rev['created_at']}"
    if alert_kind == "success":
        st.success(reason_body, title=f"审核结论：{verdict_title}")
    elif alert_kind == "error":
        st.error(reason_body, title=f"审核结论：{verdict_title}")
    else:
        st.warning(reason_body, title=f"审核结论：{verdict_title}")

    if rev.get("major_blockers"):
        with st.container(border=True):
            st.markdown("### :red[优先提示：重大风险与发布阻断项]")
            bullet_list(rev["major_blockers"])

    if rev.get("manual_confirm_items"):
        with st.container(border=True):
            st.markdown("#### :orange[需作者人工逐条核对确认的事项]")
            bullet_list(rev["manual_confirm_items"])

    col_a, col_b = st.columns(2)
    with col_a:
        _render_checklist_card("A. 基础规范检查（6项）", rev.get("checklist_a_basic") or {}, "发布前A类基础检查表")
        _render_checklist_card("C. 内容质量检查（6项）", rev.get("checklist_c_quality") or {}, "发布前C类内容质量检查表")
        _render_checklist_card("D. 原创性风险检查（3项）", rev.get("checklist_d_originality") or {}, "发布前D类原创性风险检查表")
    with col_b:
        _render_checklist_card("B. 财经事实检查（5项）", rev.get("checklist_b_fact") or {}, "发布前B类事实检查表")
        _render_checklist_card("E. 财经合规与误导风险检查（5项）", rev.get("checklist_e_finance_risk") or {}, "发布前E类财经风险检查表")

    st.divider()
    with st.container(border=True):
        st.subheader("人工最终发布决定（由您掌握最终决定权，不会自动外发）")
        cur_final = rev.get("user_final_status") or art.get("publish_status") or "draft"
        st.caption(
            f"当前作品状态：**{writing_studio_repo.PUBLISH_STATUSES.get(cur_final, cur_final)}** 　｜　"
            "人工确认通过后，可复制下方纯净定稿手动前往今日头条后台发布。"
        )
        note_in = st.text_input("人工签批备注（可选）", placeholder="如：已对照巨潮资讯网年报第32页核实全部财务数字，准予发布", key=f"prepub_note_{rev['id']}")
        d1, d2, d3, d4 = st.columns(4)
        for col, st_key, lbl, btn_type in (
            (d1, "pending_publish", "标记为：待发布", "primary"),
            (d2, "published", "标记为：已发布", "secondary"),
            (d3, "on_hold", "标记为：暂缓发布", "secondary"),
            (d4, "abandoned", "标记为：已放弃", "secondary"),
        ):
            if col.button(lbl, type=btn_type, key=f"prepub_dec_{rev['id']}_{st_key}", width="stretch"):
                pre_publish_service.apply_manual_publish_decision(
                    rev["id"], user_decision=st_key, user_note=note_in
                )
                set_flash("success", f"已完成人工确认，文章状态已更新为「{writing_studio_repo.PUBLISH_STATUSES[st_key]}」。")
                st.rerun()

        with st.expander("展开复制正式定稿全文（供手动发布使用）", expanded=(cur_final == "pending_publish")):
            st.code(f"{art['title']}\n\n{art['content']}", language=None)
