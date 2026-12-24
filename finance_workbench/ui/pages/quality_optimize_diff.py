"""阶段四模块十一 & 模块十二：文章优化中心与修改前后版本对比页面。

包含两大工作区：
1. 文章优化中心（15项定向优化操作 + 8种修复模式 + 勾选诊断问题修复 + 指定段落重写 + 自动保留原稿建新版本 + 一键复检）。
2. 修改前后版本对比（自动定位原始文章 v1 / 第一次诊断版本 / 优化后版本 / 最新版本，逐段标记 新增/删除/修改/保持不变，支持恢复旧版本与跨版本段落合并）。
"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import (
    article_optimizer_service,
    quality_diagnosis_engine,
    quality_scoring_service,
    version_diff_service,
)
from finance_workbench.ui import quality_article_picker
from finance_workbench.ui.ai_status import show_task_model
from finance_workbench.ui.common import go_to, set_flash, show_flash


def _render_optimizer_section(art: dict) -> None:
    aid = int(art["id"])
    st.subheader(f"定向文章优化器（当前版本：v{art['version_no']} · 原稿与历史版本全程保留）")
    ai_ok = show_task_model("expression_optimize")
    if not ai_ok:
        st.caption("提示：当前未配置可用 AI 模型，执行优化时将运行确定性安全清洗与结构润色规则，同样自动保存新版本。")

    latest_rep = quality_repo.get_latest_quality_report(aid)
    suggestions = ((latest_rep or {}).get("sub_reports") or {}).get("actionable_suggestions") or []
    prefill = st.session_state.pop("fcp_opt_prefill_issue", None)
    default_mode = st.session_state.pop("fcp_opt_default_mode", "auto_fix_all")

    mode_keys = list(article_optimizer_service.OPTIMIZATION_MODES.keys())
    if prefill:
        default_mode = "selected_issues"
    m_idx = mode_keys.index(default_mode) if default_mode in mode_keys else 0

    c1, c2 = st.columns([1.8, 2.6])
    sel_mode = c1.selectbox(
        "选择优化模式",
        mode_keys,
        index=m_idx,
        format_func=article_optimizer_service.OPTIMIZATION_MODES.get,
        key=f"opt_mode_{aid}",
    )
    act_keys = list(article_optimizer_service.OPTIMIZATION_ACTIONS.keys())
    sel_actions = c2.multiselect(
        "叠加指定优化动作（共 15 项可选，不选则按上方模式自动匹配）",
        act_keys,
        format_func=article_optimizer_service.OPTIMIZATION_ACTIONS.get,
        key=f"opt_actions_{aid}",
    )

    paras = quality_scoring_service.split_paragraphs(art["content"])
    target_para_idx: int | None = None
    if sel_mode == "paragraph_only" or "rewrite_paragraph" in sel_actions:
        if paras:
            target_para_idx = st.selectbox(
                "选择需要定点重写的段落（其余段落保持原封不动）",
                list(range(1, len(paras) + 1)),
                format_func=lambda idx: f"第 {idx} 段：{paras[idx - 1][:52]}...",
                key=f"opt_para_sel_{aid}",
            )

    chosen_issues: list[dict] = []
    if prefill and prefill not in suggestions:
        suggestions = [prefill, *suggestions]
    if suggestions and sel_mode in ("selected_issues", "auto_fix_all"):
        with st.expander("勾选本次需要修复的诊断问题（支持部分采纳）", expanded=(sel_mode == "selected_issues")):
            for idx, s in enumerate(suggestions[:15], 1):
                default_chk = True if (sel_mode == "auto_fix_all" or s == prefill) else (idx <= 3)
                lbl = f"[{s.get('category_label', '建议')} · 第{s.get('paragraph_index', 1)}段] {s.get('issue', '')} → {s.get('action', '')}"
                if st.checkbox(lbl, value=default_chk, key=f"opt_chk_sug_{aid}_{idx}"):
                    chosen_issues.append(s)

    custom_req = st.text_area(
        "输入您的自定义优化要求（可选；可同时记录您认可的手改句式）",
        height=90,
        placeholder="例如：保留第一段的事件数字，把第二段改成对比上游光芯片与下游模块毛利率差异，语气克制平实...",
        key=f"opt_custom_req_{aid}",
    )

    b1, b2, b3 = st.columns([2.0, 1.8, 1.6])
    if b1.button("执行优化并生成新版本（绝不覆盖原稿）", type="primary", key=f"opt_run_btn_{aid}", width="stretch"):
        with st.spinner("正在备份当前版本并生成优化后新版本..."):
            try:
                res = article_optimizer_service.run_targeted_optimization(
                    aid,
                    actions=sel_actions or None,
                    mode=sel_mode,
                    selected_issues=chosen_issues,
                    target_paragraph_index=target_para_idx,
                    custom_instruction=custom_req,
                    report_id=latest_rep["id"] if latest_rep else None,
                    allow_ai=ai_ok,
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"优化失败：{exc}")
            else:
                set_flash(
                    "success",
                    f"已从 v{res['from_version_no']} 生成新版本 v{res['to_version_no']}！修改摘要：{'；'.join(res['change_notes'][:3])}",
                )
                st.rerun()

    if b2.button("对当前最新版本重新质量诊断", key=f"opt_rediag_btn_{aid}", width="stretch"):
        with st.spinner("正在对修改后的最新版本重新执行完整质量诊断..."):
            rep = quality_diagnosis_engine.run_quality_diagnosis(aid, scope="full", allow_ai=ai_ok)
            set_flash("success", f"已完成复检（报告 #{rep['id']} · 最新得分 {rep['overall_score']:.1f} 分）。")
            go_to("article_diagnosis", fcp_diag_article_id=aid)

    if b3.button("直接手工微调保存新版本", key=f"opt_toggle_manual_{aid}", width="stretch"):
        st.session_state[f"opt_show_manual_{aid}"] = not st.session_state.get(f"opt_show_manual_{aid}", False)

    if st.session_state.get(f"opt_show_manual_{aid}"):
        with st.form(f"opt_manual_form_{aid}"):
            st.markdown("##### 手动精修编辑（保存时自动新增版本号并记入个人偏好改句示范）")
            m_title = st.text_input("标题", value=art["title"])
            m_body = st.text_area("正文", value=art["content"], height=240)
            m_note = st.text_input("修改说明", value="作者手动精修定稿")
            if st.form_submit_button("保存为新版本"):
                old_body = art["content"]
                updated = writing_studio_repo.append_article_version(
                    aid,
                    title=m_title,
                    content=m_body,
                    change_type="user_edit",
                    change_note=m_note,
                    mark_manual=True,
                )
                quality_repo.record_quality_feedback(
                    feedback_type="manual_sentence_edit",
                    generated_article_id=aid,
                    original_text=old_body[:180],
                    revised_text=m_body[:180],
                    comment=m_note,
                )
                st.session_state[f"opt_show_manual_{aid}"] = False
                set_flash("success", f"已保存手动修改为新版本 v{updated['version_no']}。")
                st.rerun()

    opt_hist = quality_repo.list_optimization_records(aid, limit=10)
    if opt_hist:
        with st.expander(f"查看定向优化历史记录（共 {len(opt_hist)} 次）", expanded=False):
            rows = [
                {
                    "记录ID": r["id"],
                    "版本演进": f"v{r['from_version_no']} → v{r['to_version_no']}",
                    "优化模式": article_optimizer_service.OPTIMIZATION_MODES.get(r["optimization_mode"], r["optimization_mode"]),
                    "修改摘要": r.get("change_summary") or "",
                    "执行时间": r.get("created_at") or "",
                }
                for r in opt_hist
            ]
            st.dataframe(rows, hide_index=True, alt="文章定向优化历史记录表")


def _render_version_diff_section(art: dict) -> None:
    aid = int(art["id"])
    ms = version_diff_service.get_milestone_versions(aid)
    all_vers = ms["all_versions"]
    ver_nos = [int(v["version_no"]) for v in all_vers]
    ver_map = {int(v["version_no"]): v for v in all_vers}

    st.subheader("四大关键里程碑版本概览")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("原始文章", f"v{ms['original_version']['version_no']}", help=ms["original_version"].get("created_at", ""))
    m2.metric("第一次诊断版本", f"v{ms['first_diagnosed_version']['version_no']}", help=ms["first_diagnosed_version"].get("created_at", ""))
    m3.metric("最近优化后版本", f"v{ms['optimized_version']['version_no']}", help=ms["optimized_version"].get("change_note", ""))
    m4.metric("当前最新版本", f"v{ms['latest_version']['version_no']}", help=f"{ms['latest_version']['word_count']}字")

    if len(ver_nos) < 2:
        st.info("当前作品仅有初始原稿 `v1` 一个版本。在上方「文章优化中心」执行一次优化或手动修改后，即可在此逐段对比前后差异。")
        with st.container(border=True):
            st.markdown(f"#### v1 原始文章：《{all_vers[0]['title']}》")
            st.markdown(all_vers[0]["content"])
        return

    c_left, c_right = st.columns(2)
    left_no = c_left.selectbox(
        "左侧基准版本（修改前）",
        ver_nos,
        index=0,
        format_func=lambda n: f"v{n} · 《{ver_map[n]['title'][:24]}》 · {ver_map[n]['word_count']}字 · {ver_map[n].get('change_note') or '原稿'}",
        key=f"diff_left_{aid}",
    )
    right_no = c_right.selectbox(
        "右侧对照版本（修改后）",
        ver_nos,
        index=len(ver_nos) - 1,
        format_func=lambda n: f"v{n} · 《{ver_map[n]['title'][:24]}》 · {ver_map[n]['word_count']}字 · {ver_map[n].get('change_note') or '当前'}",
        key=f"diff_right_{aid}",
    )

    diff = version_diff_service.compare_article_versions(aid, int(left_no), int(right_no))
    cnt = diff["counts"]
    s1, s2, s3, s4, s5 = st.columns(5)
    s1.metric("新增段落", cnt["added"])
    s2.metric("删除段落", cnt["deleted"])
    s3.metric("修改段落", cnt["modified"])
    s4.metric("保持不变", cnt["unchanged"])
    s5.metric("字数净变化", f"{diff['word_delta']:+d} 字")

    if diff["title_changed"]:
        with st.container(border=True):
            st.markdown("##### 标题对比（`:orange-badge[已修改标题]`）")
            tc1, tc2 = st.columns(2)
            tc1.markdown(f"**v{left_no} 原标题**：{diff['left_title']}")
            tc2.markdown(f"**v{right_no} 新标题**：:green[{diff['right_title']}]")

    st.markdown("#### 逐段差异明细（新增 / 删除 / 修改 / 保持不变）")
    status_badge_map = {
        "added": ":green-badge[新增内容]",
        "deleted": ":red-badge[删除内容]",
        "modified": ":orange-badge[修改内容]",
        "unchanged": ":gray-badge[保持不变]",
    }
    for b_idx, blk in enumerate(diff["paragraph_blocks"], 1):
        st_b = status_badge_map.get(blk["status"], blk["status_label"])
        with st.container(border=True):
            st.markdown(
                f"**块 #{b_idx}** {st_b} "
                f"（左侧段落：`{blk['left_para_no'] or '-'}` ➔ 右侧段落：`{blk['right_para_no'] or '-'}`）"
            )
            if blk["status"] == "unchanged":
                st.caption(blk["right_text"])
            elif blk["status"] == "added":
                st.markdown(f":green[+ {blk['right_text']}]")
            elif blk["status"] == "deleted":
                st.markdown(f":red[- {blk['left_text']}]")
            else:
                col_l, col_r = st.columns(2)
                col_l.markdown(f"**修改前（v{left_no}）**：\n\n{blk['left_text']}")
                col_r.markdown(f"**修改后（v{right_no}）**：\n\n:green[{blk['right_text']}]")

    st.divider()
    op_col1, op_col2 = st.columns(2)
    with op_col1:
        with st.container(border=True):
            st.markdown("##### 恢复历史旧版本为当前版本")
            restore_target = st.selectbox(
                "选择要恢复为当前最新版本的历史快照",
                ver_nos,
                format_func=lambda n: f"v{n} · {ver_map[n]['created_at']} · {ver_map[n].get('change_note') or '初始原稿'}",
                key=f"restore_sel_{aid}",
            )
            restore_reason = st.text_input("恢复原因备注", value=f"人工确认回退采用 v{restore_target} 版本", key=f"restore_note_{aid}")
            if st.button("将该版本设为当前最新版本（保留全部历史）", key=f"restore_btn_{aid}", width="stretch"):
                restored = version_diff_service.restore_to_version(aid, int(restore_target), reason=restore_reason)
                set_flash("success", f"已将 v{restore_target} 恢复为最新当前版本 v{restored['version_no']}。")
                st.rerun()

    with op_col2:
        with st.container(border=True):
            st.markdown(f"##### 跨版本段落合并器（组合 v{left_no} 与 v{right_no} 的优点）")
            l_paras = quality_scoring_service.split_paragraphs(ver_map[int(left_no)]["content"])
            r_paras = quality_scoring_service.split_paragraphs(ver_map[int(right_no)]["content"])
            max_p = max(len(l_paras), len(r_paras))
            choices: list[tuple[str, int]] = []
            for p_i in range(1, max_p + 1):
                has_l = p_i <= len(l_paras)
                has_r = p_i <= len(r_paras)
                if has_l and has_r:
                    pick = st.radio(
                        f"第 {p_i} 段选用",
                        ["donor", "base", "skip"],
                        format_func=lambda k, i=p_i: (
                            f"选用 v{right_no}（{r_paras[i-1][:22]}…）"
                            if k == "donor"
                            else (f"选用 v{left_no}（{l_paras[i-1][:22]}…）" if k == "base" else "跳过该段")
                        ),
                        horizontal=True,
                        key=f"merge_p_{aid}_{left_no}_{right_no}_{p_i}",
                    )
                    if pick in ("base", "donor"):
                        choices.append((pick, p_i))
                elif has_r:
                    if st.checkbox(f"保留 v{right_no} 新增第 {p_i} 段（{r_paras[p_i-1][:24]}…）", value=True, key=f"merge_er_{aid}_{p_i}"):
                        choices.append(("donor", p_i))
                elif has_l:
                    if st.checkbox(f"保留 v{left_no} 原第 {p_i} 段（{l_paras[p_i-1][:24]}…）", value=False, key=f"merge_el_{aid}_{p_i}"):
                        choices.append(("base", p_i))
            use_r_title = st.checkbox(f"采用右侧 v{right_no} 的标题", value=True, key=f"merge_ut_{aid}")
            if st.button("合并所选段落保存为新版本", key=f"merge_submit_{aid}", width="stretch"):
                try:
                    merged_art = version_diff_service.merge_paragraphs_across_versions(
                        aid,
                        base_version_no=int(left_no),
                        donor_version_no=int(right_no),
                        paragraph_choices=choices,
                        use_donor_title=bool(use_r_title),
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(str(exc))
                else:
                    set_flash("success", f"已合并生成新版本 v{merged_art['version_no']}！")
                    st.rerun()

    with st.expander(f"查看完整版本时间轴与修改原因（共 {len(all_vers)} 个版本）", expanded=False):
        t_rows = [
            {
                "版本号": f"v{v['version_no']}",
                "标题": v["title"],
                "字数": v["word_count"],
                "变更类型": v.get("change_type") or "create",
                "修改原因说明": v.get("change_note") or "",
                "保存时间": v.get("created_at") or "",
            }
            for v in reversed(all_vers)
        ]
        st.dataframe(t_rows, hide_index=True, alt="文章全部历史版本记录表")


def render() -> None:
    show_flash()
    st.title("文章优化与版本对比中心")
    st.caption("针对诊断发现的短板一键或勾选修复，全程留存原始初稿、支持逐段对比增删改内容、随时回退旧版本或跨版本合并。")

    art = quality_article_picker.select_target_article("optdiff")
    if art is None:
        return

    workspace = st.segmented_control(
        "选择操作视图",
        options=["1. 文章定向优化中心（15项动作）", "2. 修改前后逐段对比与版本合并"],
        default="1. 文章定向优化中心（15项动作）",
        key=f"optdiff_ws_{art['id']}",
    ) or "1. 文章定向优化中心（15项动作）"

    st.divider()
    if workspace.startswith("1."):
        _render_optimizer_section(art)
    else:
        _render_version_diff_section(art)
