"""阶段四模块十四 & 模块十五：诊断规则管理中心与个人质量偏好学习页面。

包含：
1. 诊断规则管理页面：五类体裁独立 9 维评分权重与字数标准、事实核查限分规则、标题评价规则、个人 AI 腔黑名单、禁用表达、逻辑与原创性阈值，支持启用/停用、恢复默认设置（绝不破坏系统默认基准）、导出 JSON、导入 JSON 与查看规则修改历史。
2. 个人质量偏好页面：查看/开关个人质量偏好学习、统计已采纳/拒绝修改与最重视维度、录入偏好反馈、经用户显式确认后将偏好权重应用至规则。
"""

from __future__ import annotations

import copy

import streamlit as st

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import quality_preference_service
from finance_workbench.ui.common import bullet_list, set_flash, show_flash


def _render_genre_weights_section() -> None:
    st.subheader("1. 五类财经创作体裁独立评分权重与篇幅标准（保留系统默认基准）")
    genre_keys = list(writing_studio_repo.ARTICLE_TYPES.keys())
    picked_genre = st.selectbox(
        "选择要配置的文章体裁",
        genre_keys,
        format_func=writing_studio_repo.ARTICLE_TYPES.get,
        key="qr_pick_genre",
    )
    rule_key = f"type_{picked_genre}"
    rule_row = quality_repo.get_rule_config(rule_key)
    if rule_row is None:
        return

    cfg = copy.deepcopy(rule_row["config"])
    weights = cfg.get("weights") or quality_repo.DEFAULT_WEIGHTS_BY_TYPE[picked_genre]

    c_en, c_ver, c_rst = st.columns([1.6, 2.0, 1.4], vertical_alignment="center")
    enabled_now = bool(rule_row["is_enabled"])
    new_en = c_en.toggle("启用该体裁自定义规则（停用时自动回退系统默认）", value=enabled_now, key=f"qr_en_{rule_key}")
    if new_en != enabled_now:
        quality_repo.set_rule_enabled(rule_key, new_en)
        set_flash("success", "已更新规则启用状态。")
        st.rerun()
    c_ver.caption(f"当前规则版本：`v{rule_row['version_no']}` · 最近更新：{rule_row['updated_at']}")
    if c_rst.button("恢复该体裁系统默认", key=f"qr_reset_{rule_key}", width="stretch"):
        quality_repo.reset_rule_to_default(rule_key)
        set_flash("success", f"已将「{writing_studio_repo.ARTICLE_TYPES[picked_genre]}」恢复为系统出厂默认权重。")
        st.rerun()

    with st.form(f"qr_genre_form_{rule_key}"):
        st.caption("提示：9 个评价维度权重之和建议为 100 分（保存时若不为 100 系统将按比例精确归一化至 100 分）。")
        cols = st.columns(3)
        edited_weights: dict[str, float] = {}
        for i, (dim_key, dim_lbl) in enumerate(quality_repo.SCORE_DIMENSIONS):
            edited_weights[dim_key] = float(
                cols[i % 3].number_input(
                    f"{dim_lbl}（默认 {quality_repo.DEFAULT_WEIGHTS_BY_TYPE[picked_genre][dim_key]:.0f} 分）",
                    min_value=0.0,
                    max_value=60.0,
                    value=float(weights.get(dim_key, 10.0)),
                    step=1.0,
                    key=f"qr_w_{rule_key}_{dim_key}",
                )
            )
        w1, w2 = st.columns(2)
        min_w = w1.number_input("建议最少字数", min_value=50, max_value=5000, value=int(cfg.get("min_words", 220)), step=20)
        max_w = w2.number_input("建议最多字数", min_value=150, max_value=20000, value=int(cfg.get("max_words", 900)), step=50)
        note = st.text_input("修改说明", value="手动调整体裁权重与字数区间")
        if st.form_submit_button("保存该体裁评分标准", type="primary"):
            total_w = sum(edited_weights.values())
            if total_w <= 0:
                st.error("总权重必须大于 0。")
            else:
                norm_w = {k: round(v * 100.0 / total_w, 2) for k, v in edited_weights.items()}
                cfg["weights"] = norm_w
                cfg["min_words"] = int(min_w)
                cfg["max_words"] = int(max_w)
                quality_repo.update_rule_config(rule_key, cfg, change_note=note)
                set_flash("success", f"已保存「{writing_studio_repo.ARTICLE_TYPES[picked_genre]}」规则配置（新版本 v{rule_row['version_no']+1}）。")
                st.rerun()


def _render_common_rules_and_blacklist() -> None:
    st.subheader("2. 通用事实核查、标题、逻辑、原创性规则与个人 AI 黑名单")
    common_row = quality_repo.get_rule_config("global_common")
    if common_row is None:
        return
    cfg = copy.deepcopy(common_row["config"])
    fc_cfg = cfg.get("fact_check_rules") or {}
    ti_cfg = cfg.get("title_rules") or {}
    lg_cfg = cfg.get("logic_rules") or {}
    or_cfg = cfg.get("originality_rules") or {}
    bl_cfg = cfg.get("ai_style_blacklist") or {}

    with st.form("qr_common_rules_form"):
        c1, c2, c3 = st.columns(3)
        cap_no_src = c1.number_input("无事实来源时『事实准确性』封顶分(百分制)", min_value=20.0, max_value=80.0, value=float(fc_cfg.get("cap_score_without_sources", 58.0)))
        cap_conflict = c2.number_input("存在缺来源/冲突时封顶分(百分制)", min_value=20.0, max_value=75.0, value=float(fc_cfg.get("cap_score_with_missing_or_conflict", 52.0)))
        exact_chars = c3.number_input("本地连续重复文本报警字数阈值", min_value=8, max_value=50, value=int(or_cfg.get("exact_span_min_chars", 15)))

        c4, c5, c6 = st.columns(3)
        t_min = c4.number_input("标题最短建议字数", min_value=4, max_value=25, value=int(ti_cfg.get("min_length", 10)))
        t_max = c5.number_input("标题最长建议字数", min_value=15, max_value=60, value=int(ti_cfg.get("max_length", 36)))
        max_para = c6.number_input("单段最长建议字数（可读性）", min_value=100, max_value=800, value=int(lg_cfg.get("max_paragraph_chars", 260)))

        clickbait_txt = st.text_input("标题禁用夸张词（逗号分隔）", value="，".join(ti_cfg.get("forbid_clickbait_words") or []))
        forbid_txt = st.text_area("财经合规禁用表达（逗号分隔）", value="，".join(cfg.get("forbidden_expressions") or []), height=70)

        if st.form_submit_button("保存通用审核阈值与禁用词规则", type="primary"):
            fc_cfg["cap_score_without_sources"] = float(cap_no_src)
            fc_cfg["cap_score_with_missing_or_conflict"] = float(cap_conflict)
            or_cfg["exact_span_min_chars"] = int(exact_chars)
            ti_cfg["min_length"] = int(t_min)
            ti_cfg["max_length"] = int(t_max)
            ti_cfg["forbid_clickbait_words"] = [x.strip() for x in clickbait_txt.replace(",", "，").split("，") if x.strip()]
            lg_cfg["max_paragraph_chars"] = int(max_para)
            cfg["fact_check_rules"] = fc_cfg
            cfg["originality_rules"] = or_cfg
            cfg["title_rules"] = ti_cfg
            cfg["logic_rules"] = lg_cfg
            cfg["forbidden_expressions"] = [x.strip() for x in forbid_txt.replace(",", "，").split("，") if x.strip()]
            quality_repo.update_rule_config("global_common", cfg, change_note="更新通用事实/标题/逻辑/原创与禁用词规则")
            set_flash("success", "已保存通用质量审核规则。")
            st.rerun()

    st.markdown("#### 个人 AI 表达黑名单维护（词语 / 句式 / 段落结构 + 默认替代表达）")
    with st.container(border=True):
        b1, b2, b3 = st.columns(3)
        b1.markdown("**黑名单词语**\n\n" + ("、".join(bl_cfg.get("words") or []) or "无"))
        b2.markdown("**黑名单固定句式**\n\n" + ("、".join(bl_cfg.get("sentence_patterns") or []) or "无"))
        b3.markdown("**黑名单段落结构**\n\n" + ("、".join(bl_cfg.get("paragraph_structures") or []) or "无"))

        ac1, ac2 = st.columns(2)
        with ac1:
            with st.form("qr_bl_add_form", clear_on_submit=True):
                cat = st.selectbox(
                    "新增类别",
                    ["words", "sentence_patterns", "paragraph_structures"],
                    format_func={"words": "不喜欢的词语", "sentence_patterns": "不喜欢的句式", "paragraph_structures": "不喜欢的段落结构"}.get,
                )
                expr = st.text_input("表达式")
                rep = st.text_input("推荐自然替换词（可选）")
                if st.form_submit_button("添加至黑名单"):
                    try:
                        quality_preference_service.add_ai_blacklist_entry(cat, expr, rep)
                    except Exception as exc:  # noqa: BLE001
                        st.error(str(exc))
                    else:
                        set_flash("success", f"已添加黑名单项「{expr}」。")
                        st.rerun()
        with ac2:
            all_bl_pairs = [
                (cat, x)
                for cat in ("words", "sentence_patterns", "paragraph_structures")
                for x in (bl_cfg.get(cat) or [])
            ]
            if all_bl_pairs:
                rem_idx = st.selectbox(
                    "选择要移除的黑名单项",
                    list(range(len(all_bl_pairs))),
                    format_func=lambda i: f"[{all_bl_pairs[i][0]}] {all_bl_pairs[i][1]}",
                    key="qr_bl_rem_sel",
                )
                if st.button("从黑名单移除", key="qr_bl_rem_btn"):
                    cat_k, expr_v = all_bl_pairs[rem_idx]
                    quality_preference_service.remove_ai_blacklist_entry(cat_k, expr_v)
                    set_flash("success", f"已移除「{expr_v}」。")
                    st.rerun()

    st.divider()
    st.subheader("3. 规则备份导出、导入与修改历史")
    io1, io2, io3 = st.columns(3)
    exported_json = quality_repo.export_all_rules_json()
    io1.download_button(
        "导出全部规则配置 JSON",
        data=exported_json.encode("utf-8"),
        file_name="fcp_quality_rules_backup.json",
        mime="application/json",
        key="qr_export_btn",
        width="stretch",
    )
    if io2.button("全部恢复系统出厂默认规则", key="qr_reset_all_btn", width="stretch"):
        for rk in [r["rule_key"] for r in quality_repo.list_rule_configs()]:
            quality_repo.reset_rule_to_default(rk)
        set_flash("success", "已将全部体裁与通用规则恢复为系统默认设置。")
        st.rerun()

    with st.expander("导入规则配置 JSON"):
        paste_json = st.text_area("粘贴之前导出的 JSON 内容", height=120, key="qr_import_text")
        if st.button("验证并导入规则配置", key="qr_import_submit"):
            try:
                cnt = quality_repo.import_rules_json(paste_json)
            except Exception as exc:  # noqa: BLE001
                st.error(f"导入失败：{exc}")
            else:
                set_flash("success", f"成功导入更新了 {cnt} 组规则配置（系统默认基准仍安全保留）。")
                st.rerun()

    hist = quality_repo.list_rule_history(limit=25)
    if hist:
        with st.expander(f"查看规则修改审计历史（最近 {len(hist)} 条）", expanded=False):
            h_rows = [
                {
                    "记录ID": h["id"],
                    "规则键": h["rule_key"],
                    "动作": h["action_type"],
                    "说明": h.get("change_note") or "",
                    "修改时间": h["created_at"],
                }
                for h in hist
            ]
            st.dataframe(h_rows, hide_index=True, alt="诊断规则修改历史记录表")


def _render_preference_learning_tab() -> None:
    st.subheader("个人质量偏好持续学习中心")
    st.caption("系统自动记录您接受/拒绝的修改、手改句子、认可文章与标记误判的诊断。未经您的明确点击确认，绝不自动修改全局规则。")

    enabled = quality_repo.is_quality_learning_enabled()
    new_enabled = st.toggle("启用个人质量偏好学习（在后续诊断与优化时优先参考您已认可的审校尺度）", value=enabled, key="qp_learn_toggle")
    if new_enabled != enabled:
        quality_repo.set_quality_learning_enabled(new_enabled)
        set_flash("success", f"个人质量偏好学习已{'开启' if new_enabled else '关闭'}。")
        st.rerun()

    summary = quality_preference_service.summarize_quality_preferences(limit=100)
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("已采纳修改建议", summary["accepted_count"])
    m2.metric("已拒绝/打回修改", summary["rejected_count"])
    m3.metric("手改句子示范", summary["manual_edit_count"])
    m4.metric("认可标杆文章", summary["approved_article_count"])
    m5.metric("标记不准确诊断", summary["inaccurate_diagnosis_count"])

    with st.container(border=True):
        st.markdown("##### 当前注入 AI 诊断与优化器的个人质量偏好摘要预览")
        st.code(quality_preference_service.build_quality_preference_prompt_block(), language=None)

    if summary["top_valued_dimensions"]:
        with st.container(border=True):
            st.markdown("##### 您最重视的质量维度统计（需您显式确认后方可微调体裁权重）")
            bullet_list([f"{d['label']}（累计关注 {d['count']} 次）" for d in summary["top_valued_dimensions"]])
            c1, c2 = st.columns([2.2, 1.8], vertical_alignment="bottom")
            target_t = c1.selectbox(
                "选择要应用偏好微调的目标体裁",
                list(writing_studio_repo.ARTICLE_TYPES.keys()),
                format_func=writing_studio_repo.ARTICLE_TYPES.get,
                key="qp_apply_type",
            )
            if c2.button("经我确认：将重视维度微调 (+3分) 应用至该体裁权重", key="qp_confirm_apply_btn", width="stretch"):
                cur_w = copy.deepcopy(quality_repo.get_effective_rules(target_t)["weights"])
                top_key = summary["top_valued_dimensions"][0]["key"]
                cur_w[top_key] = cur_w.get(top_key, 15.0) + 3.0
                s_tot = sum(cur_w.values())
                norm_w = {k: round(v * 100.0 / s_tot, 2) for k, v in cur_w.items()}
                quality_preference_service.apply_learned_weights_to_rule(target_t, norm_w, user_confirmed=True)
                set_flash("success", f"已根据您的明确确认，微调更新「{writing_studio_repo.ARTICLE_TYPES[target_t]}」权重配置。")
                st.rerun()

    with st.expander("手动录入一条个人审校偏好或改句示范", expanded=False):
        with st.form("qp_manual_add_fb", clear_on_submit=True):
            fb_type = st.selectbox(
                "反馈类别",
                list(quality_repo.QUALITY_FEEDBACK_TYPES.keys()),
                format_func=quality_repo.QUALITY_FEEDBACK_TYPES.get,
            )
            val_dims = st.multiselect(
                "关联最重视的评价维度",
                [k for k, _ in quality_repo.SCORE_DIMENSIONS],
                format_func=dict(quality_repo.SCORE_DIMENSIONS).get,
            )
            orig_s = st.text_input("原句或原诊断表述（可选）")
            rev_s = st.text_input("您认可的改写句子（可选）")
            cmt = st.text_input("偏好说明备注", placeholder="如：产业链微头条必须写明毛利率对比，不要用反问句结尾")
            if st.form_submit_button("保存个人偏好记录"):
                quality_repo.record_quality_feedback(
                    feedback_type=fb_type,
                    original_text=orig_s,
                    revised_text=rev_s,
                    valued_dimensions=val_dims,
                    inaccurate_reason=cmt if fb_type == "inaccurate_diagnosis" else "",
                    comment=cmt,
                )
                set_flash("success", "已记录个人质量偏好。")
                st.rerun()

    all_fb = quality_repo.list_quality_feedback(limit=40)
    if all_fb:
        st.markdown(f"#### 历史质量反馈明细（共 {len(all_fb)} 条，可逐条查看或删除）")
        for r in all_fb[:15]:
            with st.container(border=True):
                l_c, r_c = st.columns([4.5, 1.0], vertical_alignment="center")
                lbl = quality_repo.QUALITY_FEEDBACK_TYPES.get(r["feedback_type"], r["feedback_type"])
                l_c.markdown(f"**#{r['id']} [{lbl}]** · `{r['created_at']}` · {r.get('comment') or r.get('inaccurate_reason') or ''}")
                if r.get("original_text") or r.get("revised_text"):
                    l_c.caption(f"原句：{r.get('original_text', '-')[:60]} ➔ 改句：{r.get('revised_text', '-')[:60]}")
                if r_c.button("删除", key=f"qp_del_fb_{r['id']}", width="stretch"):
                    quality_repo.delete_quality_feedback(int(r["id"]))
                    st.rerun()


def render() -> None:
    show_flash()
    st.title("诊断规则与个人质量偏好中心")
    st.caption("灵活管理五类财经文章评分标准、黑名单规则与个人审校偏好记忆，系统默认配置永久安全可恢复。")

    tab_mode = st.segmented_control(
        "选择管理页面",
        options=["1. 诊断规则管理页面", "2. 个人质量偏好学习页面"],
        default="1. 诊断规则管理页面",
        key="qr_top_mode",
    ) or "1. 诊断规则管理页面"

    st.divider()
    if tab_mode.startswith("1."):
        _render_genre_weights_section()
        st.divider()
        _render_common_rules_and_blacklist()
    else:
        _render_preference_learning_tab()
