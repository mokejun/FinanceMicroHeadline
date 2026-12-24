"""阶段四模块一：统一文章质量诊断引擎（支持 5 类文章入口、一键完整诊断、单项检查、故障隔离与无 Key 降级）。"""

from __future__ import annotations

import logging
from typing import Any

from finance_workbench.models import ai_provider_repo, quality_repo, writing_studio_repo
from finance_workbench.services import (
    deep_content_checks,
    fact_check_service,
    logic_empathy_checks,
    originality_check_service,
    prompts,
    quality_scoring_service,
    title_style_checks,
)
from finance_workbench.services.source_adapters import build_adapter

logger = logging.getLogger(__name__)

SINGLE_MODULE_LABELS: dict[str, str] = {
    "full": "一键完整质量诊断",
    "score_only": "9维综合评分重算",
    "fact_check": "财经事实核查（15项）",
    "opinion": "观点独立性诊断",
    "info_gain": "信息增量诊断",
    "industry_chain": "产业链分析深度诊断",
    "title_opening": "标题与开头专项诊断",
    "ai_style": "AI腔与模板化表达检查",
    "originality": "原创性与本地相似风险检查",
    "logic": "逻辑与可读性诊断",
    "empathy": "共情与读者价值诊断",
}


def has_usable_ai_provider(client=None) -> bool:
    """检查当前是否有已启用且可用的 AI Provider（或兼容设置通道 / 测试注入的 Mock Client）。"""
    if client is not None:
        return True
    from finance_workbench.services import ai_json

    try:
        ai_json.resolve_client("article_quality_check")
        return True
    except Exception:  # noqa: BLE001
        return False


def create_standalone_article_for_diagnosis(
    *,
    title: str,
    content: str,
    article_type: str = "viewpoint_micro",
    industry: str = "",
    publish_status: str = "draft",
) -> dict:
    """将用户临时粘贴或外部手动导入的文稿建档为可诊断、可优化、可版本对比的标准作品。"""
    clean_title = (title or "").strip() or "未命名待检文稿"
    clean_body = (content or "").strip()
    if not clean_body:
        raise ValueError("待诊断正文不能为空。")
    atype = article_type if article_type in writing_studio_repo.ARTICLE_TYPES else "viewpoint_micro"
    proj = writing_studio_repo.create_project(
        title=f"诊断建档：{clean_title[:36]}",
        article_type=atype,
        industry=industry,
        theme_input=clean_title,
        target_length=max(300, len(clean_body)),
    )
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type=atype,
        title=clean_title,
        content=clean_body,
        industry=industry,
        change_type="user_edit",
    )
    if publish_status and publish_status != "draft":
        writing_studio_repo.set_article_publish_status(int(art["id"]), publish_status)
    return writing_studio_repo.get_generated_article(art["id"]) or art


def _collect_top_issues_and_actionable_suggestions(
    *,
    score_res: dict[str, Any] | None,
    fact_rec: dict[str, Any] | None,
    opinion_res: dict[str, Any] | None,
    infogain_res: dict[str, Any] | None,
    chain_res: dict[str, Any] | None,
    title_open_res: dict[str, Any] | None,
    style_rec: dict[str, Any] | None,
    orig_rec: dict[str, Any] | None,
    logic_rec: dict[str, Any] | None,
    empathy_res: dict[str, Any] | None,
) -> tuple[list[str], list[dict[str, Any]]]:
    """汇总文章最突出的核心问题与可勾选执行的定位修改建议。"""
    top_issues: list[str] = []
    suggestions: list[dict[str, Any]] = []

    if fact_rec:
        mc = int(fact_rec.get("unproven_count") or 0)
        cc = int(fact_rec.get("conflict_count") or 0)
        wc = len(fact_rec.get("company_warnings") or []) + len(fact_rec.get("investment_warnings") or [])
        if cc > 0 or mc > 0 or wc > 0:
            top_issues.append(f"事实核查：发现缺少可靠来源声明 {mc} 项、多源冲突 {cc} 项、合规/公司风险警示 {wc} 项")
        claims_rows = fact_rec.get("fact_claims") or fact_rec.get("claims") or []
        for idx, cl in enumerate(claims_rows[:8], 1):
            st = cl.get("status") or cl.get("status_v4") or ""
            if st in ("missing_source", "source_conflict", "possibly_outdated", "need_user_confirm", "unproven", "need_verify"):
                suggestions.append(
                    {
                        "suggestion_id": f"fact_{idx}",
                        "category": "fact",
                        "category_label": "事实核查",
                        "paragraph_index": cl.get("paragraph_index") or 1,
                        "excerpt": (cl.get("statement") or cl.get("claim_text") or "")[:80],
                        "issue": cl.get("modify_reason") or cl.get("supporting_material") or "事实缺少可靠出处",
                        "action": cl.get("recommended_fix") or cl.get("fix_suggestion") or "补充权威来源或改为审慎表述",
                    }
                )

    if opinion_res and opinion_res.get("insufficient_viewpoint_warning"):
        top_issues.append(opinion_res.get("warning_banner") or opinion_res.get("warning_message") or "文章目前以新闻信息为主，独立观点不足。")
        for idx, p_i in enumerate((opinion_res.get("news_retelling_paragraphs") or [1])[:3], 1):
            p_num = int(p_i.get("paragraph_index", 1)) if isinstance(p_i, dict) else (int(p_i) if isinstance(p_i, int) else 1)
            suggestions.append(
                {
                    "suggestion_id": f"opinion_{idx}",
                    "category": "opinion",
                    "category_label": "独立观点",
                    "paragraph_index": p_num,
                    "excerpt": f"第{p_num}段新闻复述占比过高",
                    "issue": "仅停留在事件经过复述，缺少背后的利益机制与个人独立判断",
                    "action": (opinion_res.get("suggested_new_directions") or ["补充独立因果推演与判断边界"])[0],
                }
            )

    jargons = (infogain_res or {}).get("unexplained_jargon") or (infogain_res or {}).get("shallow_buzzwords_found") or []
    if jargons:
        bw_list = [
            (b.get("term_or_phrase") or b.get("term") or b.get("phrase") or str(b))[:16]
            for b in jargons[:3]
        ]
        top_issues.append(f"信息增量：存在浅层术语空转（{'、'.join(bw_list)}），未拆解受益瓶颈与利润传导")
        for idx, bw in enumerate(jargons[:4], 1):
            if isinstance(bw, dict):
                suggestions.append(
                    {
                        "suggestion_id": f"infogain_{idx}",
                        "category": "info_gain",
                        "category_label": "信息增量",
                        "paragraph_index": bw.get("paragraph_index") or 1,
                        "excerpt": bw.get("term_or_phrase") or bw.get("excerpt") or bw.get("term") or "",
                        "issue": bw.get("reason") or "使用宏大术语但缺少具体产业链量化解释",
                        "action": bw.get("how_to_explain") or bw.get("how_to_deepen") or "补充供需缺口、产能壁垒与业绩兑现条件",
                    }
                )

    chain_gaps = (chain_res or {}).get("missing_links_or_risks") or (chain_res or {}).get("missing_chain_links") or []
    if chain_gaps:
        top_issues.append(f"产业链深度：{chain_gaps[0]}")
        for idx, gap in enumerate(chain_gaps[:3], 1):
            suggestions.append(
                {
                    "suggestion_id": f"chain_{idx}",
                    "category": "industry_chain",
                    "category_label": "产业链分析",
                    "paragraph_index": 1,
                    "excerpt": "全文产业链拆解",
                    "issue": str(gap),
                    "action": "区分设备/材料/零部件与终端应用，补齐价值传导与技术壁垒分析",
                }
            )

    if title_open_res:
        tr = title_open_res.get("title_review") or {}
        if tr.get("issues"):
            top_issues.append(f"标题问题：{tr['issues'][0]}")
            opt_titles = tr.get("optimized_titles") or []
            suggestions.append(
                {
                    "suggestion_id": "title_1",
                    "category": "title",
                    "category_label": "标题诊断",
                    "paragraph_index": 0,
                    "excerpt": tr.get("current_title", ""),
                    "issue": "；".join(str(x) for x in tr["issues"][:2]),
                    "action": f"建议替换为备选标题：{opt_titles[0]['title']}" if opt_titles else "改为具体事实+明确观点句式",
                }
            )
        op = title_open_res.get("opening_review") or {}
        if op.get("issues"):
            top_issues.append(f"开头问题：{op['issues'][0]}")
            suggestions.append(
                {
                    "suggestion_id": "opening_1",
                    "category": "opening",
                    "category_label": "开头诊断",
                    "paragraph_index": 1,
                    "excerpt": op.get("first_paragraph", "")[:70],
                    "issue": "；".join(str(x) for x in op["issues"][:2]),
                    "action": "删去慢热背景铺垫，首段直接切入核心事件反差或明确判断",
                }
            )

    if style_rec and style_rec.get("style_risk_level") in ("high", "medium"):
        hit_total = len(style_rec.get("issues") or []) + len(style_rec.get("blacklist_hits") or [])
        top_issues.append(f"表达风格：检出模板化/黑名单表达 {hit_total} 处")
        for idx, hit in enumerate((style_rec.get("replacements") or [])[:4], 1):
            if isinstance(hit, dict):
                suggestions.append(
                    {
                        "suggestion_id": f"style_{idx}",
                        "category": "ai_style",
                        "category_label": "去AI腔",
                        "paragraph_index": hit.get("paragraph_index") or 1,
                        "excerpt": hit.get("original") or "",
                        "issue": hit.get("reason") or "套路化表达",
                        "action": f"替换为：「{hit.get('replacement') or '（直接删去空话）'}」",
                    }
                )

    if orig_rec and orig_rec.get("overall_risk_level") in ("high", "medium"):
        top_issues.append(f"原创性风险：与本地资料库最高重合 {orig_rec.get('max_similarity_ratio', 0)*100:.1f}%（命中 {len(orig_rec.get('matches') or [])} 处）")
        for idx, m in enumerate((orig_rec.get("matches") or [])[:3], 1):
            suggestions.append(
                {
                    "suggestion_id": f"orig_{idx}",
                    "category": "originality",
                    "category_label": "原创性风险",
                    "paragraph_index": m.get("paragraph_index") or 1,
                    "excerpt": m.get("article_excerpt", "")[:75],
                    "issue": m.get("risk_reason", ""),
                    "action": m.get("fix_suggestion", "打散原有句式并融入独立分析"),
                }
            )

    if logic_rec and (logic_rec.get("finance_fallacies") or logic_rec.get("issues")):
        if logic_rec.get("finance_fallacies"):
            top_issues.append(f"逻辑漏洞：存在「{logic_rec['finance_fallacies'][0]['fallacy_type']}」等财经推演问题")
        for idx, li in enumerate((logic_rec.get("issues") or [])[:4], 1):
            suggestions.append(
                {
                    "suggestion_id": f"logic_{idx}",
                    "category": "logic",
                    "category_label": "逻辑与可读性",
                    "paragraph_index": li.get("paragraph_index") or 1,
                    "excerpt": li.get("excerpt", "")[:75],
                    "issue": li.get("reason", ""),
                    "action": li.get("suggestion", "补齐论证条件"),
                }
            )

    if empathy_res and empathy_res.get("weak_empathy_paragraphs"):
        top_issues.append("读者共鸣：部分段落存在说教、空洞鸡汤或贩卖焦虑倾向")
        for idx, wp in enumerate(empathy_res["weak_empathy_paragraphs"][:2], 1):
            if isinstance(wp, dict):
                suggestions.append(
                    {
                        "suggestion_id": f"empathy_{idx}",
                        "category": "empathy",
                        "category_label": "读者共鸣",
                        "paragraph_index": wp.get("paragraph_index") or 1,
                        "excerpt": wp.get("excerpt", "")[:75],
                        "issue": wp.get("issue", "缺乏平实代入感"),
                        "action": "改从普通投资者的真实决策处境与生活账本切入",
                    }
                )

    if not top_issues and score_res:
        lowest = sorted(score_res.get("score_details") or [], key=lambda d: d["score"] / max(1.0, d["max_score"]))[:2]
        for d in lowest:
            if d["issues"]:
                top_issues.append(f"{d['dimension_label']}：{d['issues'][0]}")

    return top_issues[:8], suggestions[:24]


def run_quality_diagnosis(
    article_id: int,
    *,
    scope: str = "full",
    use_external_search: bool = False,
    allow_ai: bool = True,
    client=None,
    adapter_factory=build_adapter,
) -> dict[str, Any]:
    """统一执行完整质量诊断或单项检查，每次生成独立历史记录，子模块异常自动隔离。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ValueError(f"作品不存在：#{article_id}")

    effective_ai = bool(allow_ai and has_usable_ai_provider(client))
    ver_row = quality_repo.get_current_version_row(article_id)
    ver_id = int(ver_row["id"]) if ver_row else None
    ver_no = int(art.get("version_no") or 1)
    atype = art.get("article_type") or "viewpoint_micro"

    det = quality_scoring_service.run_deterministic_text_checks(art["title"], art["content"], atype)
    ref_sources, _, _ = fact_check_service.collect_structured_reference_sources(
        art.get("project_id"),
        art["content"],
        hot_topic_id=art.get("hot_topic_id"),
        query_title=art["title"],
        use_external_search=False,
        adapter_factory=adapter_factory,
    )
    _, fact_text = fact_check_service.build_reference_materials_for_fact_check(
        art.get("project_id"),
        art["content"],
        hot_topic_id=art.get("hot_topic_id"),
        query_title=art["title"],
        use_external_search=False,
        adapter_factory=adapter_factory,
    )

    errors: list[str] = []
    fact_rec: dict[str, Any] | None = None
    opinion_res: dict[str, Any] | None = None
    infogain_res: dict[str, Any] | None = None
    chain_res: dict[str, Any] | None = None
    title_open_res: dict[str, Any] | None = None
    style_rec: dict[str, Any] | None = None
    orig_rec: dict[str, Any] | None = None
    logic_rec: dict[str, Any] | None = None
    empathy_res: dict[str, Any] | None = None
    score_res: dict[str, Any] | None = None

    run_all = scope == "full"

    if run_all or scope == "fact_check":
        try:
            fact_rec = fact_check_service.run_comprehensive_fact_check(
                article_id,
                use_external_search=use_external_search,
                allow_ai=effective_ai,
                client=client,
                adapter_factory=adapter_factory,
            )
            if fact_rec.get("error_message"):
                errors.append(f"事实核查提示：{fact_rec['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("fact_check module failed: %s", exc)
            errors.append(f"事实核查异常：{exc}")
    else:
        fact_rec = writing_studio_repo.get_latest_fact_check(article_id)

    if run_all or scope == "opinion":
        try:
            opinion_res = deep_content_checks.run_opinion_independence_check(
                art, materials_summary=fact_text, allow_ai=effective_ai, client=client
            )
            if opinion_res.get("error_message"):
                errors.append(f"观点诊断提示：{opinion_res['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("opinion module failed: %s", exc)
            errors.append(f"观点诊断异常：{exc}")

    if run_all or scope == "info_gain":
        try:
            infogain_res = deep_content_checks.run_information_gain_check(
                art, materials_summary=fact_text, allow_ai=effective_ai, client=client
            )
            if infogain_res.get("error_message"):
                errors.append(f"信息增量提示：{infogain_res['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("info_gain module failed: %s", exc)
            errors.append(f"信息增量异常：{exc}")

    if run_all or scope == "industry_chain":
        try:
            chain_res = deep_content_checks.run_industry_chain_check(
                art, fact_mats=ref_sources, allow_ai=effective_ai, client=client
            )
            if chain_res.get("error_message"):
                errors.append(f"产业链诊断提示：{chain_res['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("industry_chain module failed: %s", exc)
            errors.append(f"产业链诊断异常：{exc}")

    if run_all or scope == "title_opening":
        try:
            title_open_res = title_style_checks.run_title_and_opening_diagnosis(
                art, fact_text=fact_text, allow_ai=effective_ai, client=client
            )
            if title_open_res.get("error_message"):
                errors.append(f"标题开头诊断提示：{title_open_res['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("title_opening module failed: %s", exc)
            errors.append(f"标题开头诊断异常：{exc}")

    if run_all or scope == "ai_style":
        try:
            style_rec = title_style_checks.run_ai_style_expression_check(
                art, allow_ai=effective_ai, client=client, persist=True
            )
            if style_rec.get("error_message"):
                errors.append(f"AI腔检查提示：{style_rec['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("ai_style module failed: %s", exc)
            errors.append(f"AI腔检查异常：{exc}")

    if run_all or scope == "originality":
        try:
            orig_rec = originality_check_service.run_originality_check(
                article_id,
                use_external_search=use_external_search,
                allow_ai=effective_ai,
                client=client,
                adapter_factory=adapter_factory,
            )
            if orig_rec.get("error_message"):
                errors.append(f"原创性检查提示：{orig_rec['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("originality module failed: %s", exc)
            errors.append(f"原创性检查异常：{exc}")

    if run_all or scope == "logic":
        try:
            logic_rec = logic_empathy_checks.run_logic_and_readability_check(
                art, allow_ai=effective_ai, client=client, persist=True
            )
            if logic_rec.get("error_message"):
                errors.append(f"逻辑检查提示：{logic_rec['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("logic module failed: %s", exc)
            errors.append(f"逻辑检查异常：{exc}")

    if run_all or scope == "empathy":
        try:
            empathy_res = logic_empathy_checks.run_empathy_and_reader_value_check(
                art, allow_ai=effective_ai, client=client
            )
            if empathy_res.get("error_message"):
                errors.append(f"共情检查提示：{empathy_res['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("empathy module failed: %s", exc)
            errors.append(f"共情检查异常：{exc}")

    if run_all or scope == "score_only":
        try:
            score_res = quality_scoring_service.evaluate_score_card(
                art,
                fact_mats=ref_sources,
                fact_check_record=fact_rec,
                det_checks=det,
                allow_ai=effective_ai,
                client=client,
            )
            if score_res.get("error_message"):
                errors.append(f"综合评分提示：{score_res['error_message']}")
        except Exception as exc:  # noqa: BLE001
            logger.warning("score_card module failed: %s", exc)
            errors.append(f"综合评分降级至确定性规则：{exc}")
            raw_dims = quality_scoring_service.build_offline_raw_dimensions(
                art["title"], art["content"], atype, det, bool(ref_sources)
            )
            score_res = quality_scoring_service.compute_9dim_score_card(
                raw_dims,
                article_type=atype,
                has_fact_sources=bool(ref_sources),
                fact_material_count=len(ref_sources),
                fact_check_record=fact_rec,
                det_checks=det,
                ai_used=False,
            )
    else:
        raw_dims = quality_scoring_service.build_offline_raw_dimensions(
            art["title"], art["content"], atype, det, bool(ref_sources)
        )
        score_res = quality_scoring_service.compute_9dim_score_card(
            raw_dims,
            article_type=atype,
            has_fact_sources=bool(ref_sources),
            fact_material_count=len(ref_sources),
            fact_check_record=fact_rec,
            det_checks=det,
            ai_used=effective_ai,
        )

    top_issues, suggestions = _collect_top_issues_and_actionable_suggestions(
        score_res=score_res,
        fact_rec=fact_rec,
        opinion_res=opinion_res,
        infogain_res=infogain_res,
        chain_res=chain_res,
        title_open_res=title_open_res,
        style_rec=style_rec,
        orig_rec=orig_rec,
        logic_rec=logic_rec,
        empathy_res=empathy_res,
    )

    sub_reports = {
        "scope": scope,
        "scope_label": SINGLE_MODULE_LABELS.get(scope, scope),
        "used_ai": effective_ai,
        "credibility_disclaimer": quality_scoring_service.SCORE_CREDIBILITY_DISCLAIMER,
        "deterministic_checks": det,
        "opinion_diagnosis": opinion_res or {},
        "info_gain_diagnosis": infogain_res or {},
        "industry_chain_diagnosis": chain_res or {},
        "title_opening_diagnosis": title_open_res or {},
        "empathy_diagnosis": empathy_res or {},
        "actionable_suggestions": suggestions,
    }

    provider_name = (score_res or {}).get("provider_name") or ("deterministic" if not effective_ai else "multi_route")
    model_name = (score_res or {}).get("model_name") or ("rule_engine_v4" if not effective_ai else "routed")
    overall_summary = (score_res or {}).get("summary") or f"已完成「{SINGLE_MODULE_LABELS.get(scope, scope)}」检查。"
    if not effective_ai and "本地确定性" not in overall_summary:
        overall_summary += "（当前未配置可用 AI API Key，本次由确定性规则与本地资料库完成基础诊断。）"

    return quality_repo.save_quality_report(
        generated_article_id=article_id,
        article_version_id=ver_id,
        article_version_no=ver_no,
        project_id=art.get("project_id"),
        article_type=atype,
        report_scope=scope,
        title_snapshot=art["title"],
        content_snapshot=art["content"],
        overall_score=float((score_res or {}).get("overall_score", 0.0)),
        confidence_score=float((score_res or {}).get("confidence_score", 0.5)),
        confidence_level=str((score_res or {}).get("confidence_level", "medium")),
        confidence_reason=str((score_res or {}).get("confidence_reason", "")),
        weights=(score_res or {}).get("weights") or quality_repo.get_effective_rules(atype)["weights"],
        summary=overall_summary,
        top_issues=top_issues,
        strengths=(score_res or {}).get("strengths") or [],
        must_fix=(score_res or {}).get("must_fix") or top_issues[:3],
        suggestions=[s["action"] for s in suggestions[:10]],
        sub_reports=sub_reports,
        score_details=(score_res or {}).get("score_details", []),
        fact_check_record_id=fact_rec["id"] if fact_rec and fact_rec.get("id") else None,
        originality_record_id=orig_rec["id"] if orig_rec and orig_rec.get("id") else None,
        logic_record_id=logic_rec["id"] if logic_rec and logic_rec.get("id") else None,
        expression_record_id=style_rec["id"] if style_rec and style_rec.get("id") else None,
        rule_config_version=int((score_res or {}).get("rule_config_version") or 1),
        provider_name=provider_name,
        model_name=model_name,
        prompt_name="p4_quality_score",
        prompt_version=prompts.prompt_version("p4_quality_score"),
        status="completed",
        error_message="；".join(errors)[:600],
    )
