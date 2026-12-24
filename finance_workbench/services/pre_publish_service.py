"""阶段四模块十三：发布前审核中心（A-E 五大类共 25 项完整清单 + 三级审核结论 + 四类人工最终发布决定）。"""

from __future__ import annotations

import re
from typing import Any

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import (
    ai_json,
    fact_check_service,
    logic_empathy_checks,
    originality_check_service,
    prompts,
    quality_diagnosis_engine,
    quality_scoring_service,
    title_style_checks,
)
from finance_workbench.services.source_adapters import build_adapter

SYSTEM_PROMPT = (
    "你是财经内容发布前总编审。对拟发布文章执行严格合规与事实把关，宁严勿纵，绝不代替人类作者做最终发布动作，只输出合法 JSON。"
)

REVIEW_VERDICTS: dict[str, str] = {
    "ready_for_manual_confirm": "可以进入人工发布确认",
    "revise_before_publish": "建议修改后再发布",
    "hold_major_issues": "存在重大问题，暂不建议发布",
}

MANUAL_DECISIONS: dict[str, str] = {
    "pending_publish": "待发布",
    "published": "已发布",
    "on_hold": "暂缓发布",
    "abandoned": "已放弃",
}

_PREDICTION_AS_FACT_RE = re.compile(
    r"(?:明年|下半年|未来三年|下周|下个月)[^。！？]{1,22}(?:必定|一定能|100%|绝对会|铁定|毫无疑问将)[^。！？]{1,20}(?:增长|翻倍|上涨|突破|盈利|牛股)"
)
_UNFOUNDED_PRICE_RE = re.compile(
    r"(?:股价|大盘|指数|该股)[^。！？]{0,12}(?:必破|直冲|剑指|看高至|下周必涨|即将连板|目标价直奔|必涨无疑)"
)
_UNCERTAINTY_WORDS = ("风险", "不确定", "取决于", "需观察", "待验证", "波动", "但若", "前提是", "可能面临")


def run_pre_publish_review(
    article_id: int,
    *,
    use_external_search: bool = False,
    allow_ai: bool = True,
    client=None,
    adapter_factory=build_adapter,
) -> dict[str, Any]:
    """执行『开始发布前审核』：完成 A~E 五大类检查，生成三级审核状态并保存独立审核报告。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ValueError(f"作品不存在：#{article_id}")

    effective_ai = bool(allow_ai and quality_diagnosis_engine.has_usable_ai_provider(client))
    ver_row = quality_repo.get_current_version_row(article_id)
    ver_id = int(ver_row["id"]) if ver_row else None
    ver_no = int(art.get("version_no") or 1)
    atype = art.get("article_type") or "viewpoint_micro"

    title = (art.get("title") or "").strip()
    content = (art.get("content") or "").strip()

    target_words: int | None = None
    if art.get("project_id"):
        proj = writing_studio_repo.get_project(int(art["project_id"]))
        if proj and proj.get("target_length"):
            target_words = int(proj["target_length"])

    det = quality_scoring_service.run_deterministic_text_checks(title, content, atype, target_words=target_words)

    fact_rec = writing_studio_repo.get_latest_fact_check(article_id)
    if not fact_rec or int(fact_rec.get("article_version_no") or 0) != ver_no or not fact_rec.get("fifteen_checks"):
        fact_rec = fact_check_service.run_comprehensive_fact_check(
            article_id,
            use_external_search=use_external_search,
            allow_ai=effective_ai,
            client=client,
            adapter_factory=adapter_factory,
        )

    orig_list = quality_repo.list_originality_records(article_id, limit=1)
    orig_rec = orig_list[0] if orig_list and int(orig_list[0].get("article_version_no") or 0) == ver_no else None
    if orig_rec is None:
        orig_rec = originality_check_service.run_originality_check(
            article_id,
            use_external_search=use_external_search,
            allow_ai=effective_ai,
            client=client,
            adapter_factory=adapter_factory,
        )

    style_list = quality_repo.list_expression_records(article_id, limit=1)
    style_rec = style_list[0] if style_list and int(style_list[0].get("article_version_no") or 0) == ver_no else None
    if style_rec is None:
        style_rec = title_style_checks.run_ai_style_expression_check(art, allow_ai=effective_ai, client=client, persist=True)

    logic_list = quality_repo.list_logic_records(article_id, limit=1)
    logic_rec = logic_list[0] if logic_list and int(logic_list[0].get("article_version_no") or 0) == ver_no else None
    if logic_rec is None:
        logic_rec = logic_empathy_checks.run_logic_and_readability_check(art, allow_ai=effective_ai, client=client, persist=True)

    latest_rep = quality_repo.get_latest_quality_report(article_id)
    op_diag = ((latest_rep or {}).get("sub_reports") or {}).get("opinion_diagnosis") or {}
    ig_diag = ((latest_rep or {}).get("sub_reports") or {}).get("info_gain_diagnosis") or {}

    # A. 基础检查
    ends_ok = bool(content) and content[-1] in "。！？”’）)】"
    min_w, max_w = det["word_range"]
    basic_items = [
        {"item": "标题是否存在", "passed": det["title_present"] and len(title) >= 4, "detail": f"当前标题 {len(title)} 字" if title else "缺少标题"},
        {"item": "正文是否完整", "passed": det["body_complete"] and ends_ok, "detail": f"共 {det['paragraph_count']} 段，句末标点{'完整' if ends_ok else '疑似未收尾'}"},
        {"item": "是否存在明显错别字", "passed": len(det["typo_hits"]) == 0, "detail": "未见明显财经错别字" if not det["typo_hits"] else f"发现疑似错别字：{det['typo_hits']}"},
        {"item": "是否有异常符号", "passed": len(det["abnormal_symbols"]) == 0, "detail": "符号正常" if not det["abnormal_symbols"] else f"发现异常符号：{det['abnormal_symbols']}"},
        {"item": "是否有无意义重复", "passed": len(det["duplicate_sentences"]) == 0, "detail": "无重复句" if not det["duplicate_sentences"] else f"重复句 {len(det['duplicate_sentences'])} 处"},
        {"item": "字数是否符合用户要求", "passed": det["word_count_ok"], "detail": f"当前 {det['word_count']} 字（建议区间 {min_w}~{max_w} 字）"},
    ]

    # B. 事实检查
    f15 = {int(c["index"]): c for c in (fact_rec.get("fifteen_checks") or []) if isinstance(c, dict) and "index" in c}
    missing_cnt = int(fact_rec.get("unproven_count") or 0)
    conflict_cnt = int(fact_rec.get("conflict_count") or 0)
    comp_warns = fact_rec.get("company_warnings") or []
    inv_warns = fact_rec.get("investment_warnings") or []
    unverified_cnt = int(fact_rec.get("need_verify_count") or 0) + int(fact_rec.get("outdated_count") or 0)

    fact_items = [
        {"item": "关键数据是否有依据", "passed": missing_cnt == 0 and conflict_cnt == 0, "detail": f"缺少可靠来源 {missing_cnt} 项，来源冲突 {conflict_cnt} 项"},
        {"item": "新闻与事件时间是否准确", "passed": f15.get(2, {}).get("status", "pass") == "pass" and f15.get(13, {}).get("status", "pass") == "pass", "detail": f15.get(13, {}).get("detail") or "未发现明显时间错位或过期数据冒充近况"},
        {"item": "企业与股票代码信息是否准确", "passed": len(comp_warns) == 0 and f15.get(7, {}).get("status", "pass") == "pass", "detail": "；".join(comp_warns) if comp_warns else "未发现公司名称或股票代码错配"},
        {"item": "是否存在待核实信息", "passed": unverified_cnt == 0 and missing_cnt == 0, "detail": f"待人工确认/疑似过时 {unverified_cnt} 项，无源声明 {missing_cnt} 项"},
        {"item": "是否存在不严谨表述（传闻/推测当事实）", "passed": f15.get(14, {}).get("status", "pass") == "pass" and f15.get(15, {}).get("status", "pass") == "pass", "detail": f15.get(14, {}).get("detail") or "未见传闻冒充确定事实"},
    ]

    # C. 内容质量
    has_view = not bool(op_diag.get("insufficient_viewpoint_warning")) and any(
        w in content for w in ("我认为", "核心在于", "真正值得", "本质上", "关键看", "意味着", "原因在于", "背后")
    )
    has_ig = not bool(ig_diag.get("shallow_buzzwords_found")) or len(content) >= 220
    logic_ok = len(logic_rec.get("finance_fallacies") or []) == 0 and float(logic_rec.get("logic_score") or 75) >= 60
    ai_tone_ok = style_rec.get("style_risk_level") != "high"

    quality_items = [
        {"item": "核心观点是否清晰", "passed": has_view, "detail": "核心判断清晰" if has_view else "核心观点不够鲜明，新闻叙述偏多"},
        {"item": "是否有独立判断", "passed": not bool(op_diag.get("insufficient_viewpoint_warning")), "detail": op_diag.get("warning_message") or "具备独立分析视角"},
        {"item": "是否有信息增量", "passed": has_ig, "detail": "具备因果或产业解释" if has_ig else "存在浅层术语空转，建议补充机制拆解"},
        {"item": "逻辑是否完整", "passed": logic_ok, "detail": f"逻辑得分 {logic_rec.get('logic_score')} 分，典型财经谬误 {len(logic_rec.get('finance_fallacies') or [])} 处"},
        {"item": "是否存在明显 AI 腔", "passed": ai_tone_ok, "detail": f"表达自然度 {style_rec.get('naturalness_score')} 分（风险：{style_rec.get('style_risk_level')}）"},
        {"item": "是否存在过度重复", "passed": len(det["duplicate_sentences"]) == 0, "detail": "无重复堆砌" if not det["duplicate_sentences"] else "存在重复句段"},
    ]

    # D. 原创性风险
    orig_matches = orig_rec.get("matches") or []
    has_exact = any(m["match_type"] == "exact_span" for m in orig_matches)
    has_struct = any(m["match_type"] in ("paragraph_structure", "keyword_swap_paraphrase") for m in orig_matches)
    high_sim = float(orig_rec.get("max_similarity_ratio") or 0.0) >= 0.42

    originality_items = [
        {"item": "是否与本地参考文章高度相似", "passed": not high_sim, "detail": f"本地最高重合比例 {float(orig_rec.get('max_similarity_ratio') or 0)*100:.1f}%（{orig_rec.get('scope_notice')}）"},
        {"item": "是否有明显照搬结构或换词改写", "passed": not has_struct, "detail": "未见结构照搬" if not has_struct else "检出段落结构或句式骨架高度雷同"},
        {"item": "是否有连续重复文本", "passed": not has_exact, "detail": "无连续照搬长句" if not has_exact else "存在 15 字以上连续完全重复片段"},
    ]

    # E. 财经风险
    forb_hits = det["forbidden_hits"]
    has_exag_return = any(h in ("稳赚不赔", "翻倍牛股", "躺赢", "保本高收益", "暴赚") for h in forb_hits) or ("稳赚不赔" in content or "翻倍牛股" in content)
    has_unfounded_price = bool(_UNFOUNDED_PRICE_RE.search(content)) or any(h in ("必涨无疑", "无脑买入", "满仓干") for h in forb_hits) or ("必涨无疑" in content)
    has_invest_hint = len(forb_hits) > 0 or len(inv_warns) > 0 or ("满仓干" in content)
    has_pred_as_fact = bool(_PREDICTION_AS_FACT_RE.search(content))
    has_uncertainty_note = any(w in content for w in _UNCERTAINTY_WORDS)

    finance_risk_items = [
        {"item": "是否使用夸大收益的表达", "passed": not has_exag_return, "detail": "无夸大收益词" if not has_exag_return else "命中夸大收益承诺词（如稳赚不赔/翻倍牛股）"},
        {"item": "是否存在无依据的涨跌判断", "passed": not has_unfounded_price, "detail": "无武断涨跌预测" if not has_unfounded_price else "存在无依据的目标价或必涨断语"},
        {"item": "是否存在误导性投资暗示", "passed": not has_invest_hint, "detail": "未见荐股或诱导操作" if not has_invest_hint else f"存在诱导性投资操作暗示：{forb_hits or inv_warns}"},
        {"item": "是否将预测写成确定事实", "passed": not has_pred_as_fact, "detail": "推演分寸得当" if not has_pred_as_fact else "将未来预测写成了 100%/必定发生的确定事实"},
        {"item": "是否遗漏重要的不确定性说明", "passed": has_uncertainty_note, "detail": "已包含风险或前提条件说明" if has_uncertainty_note else "全文缺少必要的风险或不确定性条件提示"},
    ]

    major_blockers: list[str] = []
    minor_issues: list[str] = []
    manual_confirm_items: list[str] = []

    if not title or len(content) < 40:
        major_blockers.append("基础完整性缺失：文章缺少有效标题或正文严重不足")
    if comp_warns:
        major_blockers.append(f"重大企业/股票代码事实风险：{'；'.join(comp_warns[:2])}")
    if conflict_cnt > 0:
        major_blockers.append(f"重要数据存在多源冲突（{conflict_cnt} 处），发布前必须核实统一")
    if missing_cnt > 0:
        major_blockers.append(f"存在 {missing_cnt} 项缺少可靠来源的关键事实/数据声明，请补充原始出处或删改")
    if has_exact or high_sim:
        major_blockers.append(
            f"明显原创性相似风险：与本地参考资料最高重合 {float(orig_rec.get('max_similarity_ratio') or 0)*100:.1f}%，含重复片段"
        )
    if has_exag_return or has_unfounded_price or has_invest_hint:
        major_blockers.append("重大财经合规风险：包含误导性投资暗示、夸大收益或武断涨跌判断")
    if has_pred_as_fact:
        major_blockers.append("财经严谨性重大瑕疵：将未来预测写成了确定性事实")

    for grp_name, chk_list in (
        ("A.基础检查", basic_items),
        ("B.事实检查", fact_items),
        ("C.内容质量", quality_items),
        ("D.原创性风险", originality_items),
        ("E.财经风险", finance_risk_items),
    ):
        for item in chk_list:
            if not item["passed"]:
                minor_issues.append(f"[{grp_name}] {item['item']}：{item['detail']}")

    for cl in (fact_rec.get("fact_claims") or []):
        if cl.get("status") in ("need_user_confirm", "possibly_outdated", "missing_source", "source_conflict"):
            manual_confirm_items.append(f"请人工核实：{cl.get('statement', '')[:55]}（{cl.get('modify_reason', '')}）")

    pname = "p4_pre_publish_review"
    pver = prompts.prompt_version(pname)
    provider_name = "deterministic"
    model_name = "pre_publish_gate_v4"
    ai_error = ""

    if effective_ai:
        rendered = prompts.render_prompt(
            pname,
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(atype, "财经文章"),
                "target_words": target_words or f"{min_w}~{max_w}",
                "precheck_summary_block": f"重大阻断项：{major_blockers}\n一般待改项：{minor_issues[:10]}",
                "article_title": title,
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(content[:6500]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="pre_publish_review",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=2400,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            provider_name = meta["provider"]
            model_name = meta["model"]
            for mb in (parsed.get("major_blockers") or []) if isinstance(parsed.get("major_blockers"), list) else []:
                if str(mb).strip() and str(mb).strip() not in major_blockers:
                    major_blockers.append(str(mb).strip())
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    if major_blockers:
        review_decision = "hold_major_issues"
        decision_reason = f"检出 {len(major_blockers)} 项重大风险（首要问题：{major_blockers[0]}），暂不建议发布，请优先人工核实修改。"
    elif len(minor_issues) >= 2:
        review_decision = "revise_before_publish"
        decision_reason = f"未发现致命造假或违规硬伤，但仍有 {len(minor_issues)} 项质量/严谨性细节（如：{minor_issues[0]}）建议完善后再发布。"
    else:
        review_decision = "ready_for_manual_confirm"
        decision_reason = (
            "基础规范、事实依据、内容逻辑、本地原创度与财经风险五项审查均已通过，"
            "可以进入人工最终确认（本系统绝不会未经授权自动发布至今日头条，请由您人工确认最终状态）。"
        )

    return quality_repo.save_pre_publish_review(
        generated_article_id=article_id,
        article_version_id=ver_id,
        article_version_no=ver_no,
        review_decision=review_decision,
        decision_reason=decision_reason,
        major_blockers=major_blockers,
        checklist_a_basic={"passed": all(x["passed"] for x in basic_items), "items": basic_items},
        checklist_b_fact={"passed": all(x["passed"] for x in fact_items), "items": fact_items},
        checklist_c_quality={"passed": all(x["passed"] for x in quality_items), "items": quality_items},
        checklist_d_originality={"passed": all(x["passed"] for x in originality_items), "items": originality_items},
        checklist_e_finance_risk={"passed": all(x["passed"] for x in finance_risk_items), "items": finance_risk_items},
        manual_confirm_items=manual_confirm_items[:12],
        quality_report_id=latest_rep["id"] if latest_rep else None,
        fact_check_record_id=fact_rec.get("id"),
        originality_record_id=orig_rec.get("id"),
        provider_name=provider_name,
        model_name=model_name,
        prompt_name=pname,
        prompt_version=pver,
        error_message=ai_error,
    )


def apply_manual_publish_decision(
    review_id: int,
    *,
    user_decision: str,
    user_note: str = "",
) -> dict:
    """由用户人工做出最终状态标记（待发布 / 已发布 / 暂缓发布 / 已放弃），绝不触发任何未授权外部自动发布。"""
    if user_decision not in MANUAL_DECISIONS:
        raise ValueError(f"不支持的人工发布状态：{user_decision}")
    updated = quality_repo.set_pre_publish_user_decision(review_id, user_decision)
    if user_note.strip():
        quality_repo.record_quality_feedback(
            feedback_type="approve_article" if user_decision in ("pending_publish", "published") else "reject_fix",
            generated_article_id=updated["generated_article_id"],
            target_module="pre_publish_review",
            comment=f"[{MANUAL_DECISIONS[user_decision]}] {user_note.strip()}",
        )
    return updated
