"""阶段四模块三、四、五：观点独立性诊断、信息增量诊断与产业链分析专项诊断服务。

每一模块均采用「确定性规则分析 + AI 语义诊断（可用时）」双层架构：
- 单模块 AI 异常或无 API Key 时自动降级至确定性规则结果，绝不使诊断中心崩溃。
"""

from __future__ import annotations

import re
from typing import Any

from finance_workbench.models import companies, quality_repo, writing_studio_repo
from finance_workbench.services import ai_json, content_safety, prompts, quality_scoring_service

SYSTEM_PROMPT = (
    "你是严谨专业的中文财经内容质量审校专家。客观分析观点深度、信息增量与产业链逻辑，"
    "不故意制造对立争议，不编造公司业务关联，严格只输出合法 JSON。"
)

INSUFFICIENT_VIEWPOINT_NOTICE = "文章目前以新闻信息为主，独立观点不足。"

CHAIN_TEN_CHECKS: list[tuple[int, str]] = [
    (1, "是否正确识别产业链上下游"),
    (2, "是否解释关键技术环节"),
    (3, "是否区分设备、材料、零部件和终端应用"),
    (4, "是否说明价值传导路径"),
    (5, "是否识别真正的产业瓶颈"),
    (6, "是否分析行业竞争格局"),
    (7, "是否区分行业增长和企业业绩增长"),
    (8, "是否分析产能、成本和技术壁垒"),
    (9, "是否识别产业链中的风险"),
    (10, "是否有可靠信息支持企业业务关联"),
]

_NEWS_RETELL_MARKERS = (
    "据悉",
    "据报道",
    "消息称",
    "公告显示",
    "公告称",
    "记者获悉",
    "近日",
    "日前",
    "数据显示",
    "通知指出",
)

_VIEWPOINT_ANALYSIS_MARKERS = (
    "我认为",
    "笔者认为",
    "关键在于",
    "本质上",
    "核心矛盾",
    "意味着",
    "背后的逻辑",
    "真正决定",
    "之所以",
    "换句话说",
    "容易被忽略",
    "不等于",
    "试金石",
    "分水岭",
)

# 常见空泛财经口号/未展开术语（若后续未跟瓶颈/产能/良率/收入转化解释则判为浅层术语堆砌）
_SHALLOW_BUZZ_PHRASES: list[tuple[str, str]] = [
    ("AI算力需求持续增长", "需进一步拆解哪些细分环节（光芯片/电源/液冷/封装）存在供需瓶颈、订单能否转化为净利"),
    ("国产替代空间广阔", "需说明当前真实国产化率区间、客户认证周期及技术代差在哪一道工艺"),
    ("行业景气度持续提升", "需区分量增还是价增、上游涨价是否挤压下游毛利"),
    ("市场空间巨大", "需交代有效可触达市场规模（TAM vs SAM）与竞争格局集中度"),
    ("迎来历史性机遇", "需具体分析商业化落地时间表、成本盈亏平衡点与潜在风险"),
    ("赋能千行百业", "需用具体付费场景、客单价或降本增效账本替代空泛口号"),
    ("护城河极深", "需具体说明壁垒来自专利、良率规模效应、转换成本还是牌照"),
]

_DEEP_EXPLANATION_TOKENS = (
    "瓶颈",
    "产能",
    "良率",
    "毛利",
    "净利",
    "订单",
    "转化",
    "上游",
    "中游",
    "下游",
    "成本",
    "壁垒",
    "认证",
    "折旧",
    "现金流",
    "风险",
)


def _default_three_viewpoint_directions(title: str, industry: str) -> list[dict[str, str]]:
    ind = industry or "相关行业"
    return [
        {
            "title": f"从表层事件看{ind}利润分配格局的变化",
            "judgment": "行业总量利好并不代表所有参与者同等受益，具备供给瓶颈卡位能力的环节才拥有定价权",
            "logic": "对比上下游扩产周期、议价能力与毛利率传导顺序，避免泛泛谈论利好",
        },
        {
            "title": "区分短期情绪催化与中长期业绩兑现条件",
            "judgment": "消息面催化只能影响短期预期，最终能否走远取决于订单转化率与自由现金流验证",
            "logic": "列出未来一到两个季度可公开跟踪的财务指标（如合同负债、产能利用率、实际回购注销比例）",
        },
        {
            "title": "普通投资者与市场主流叙事容易忽略的边界风险",
            "judgment": "越是市场一致看好的热门方向，越要算清成本压力、竞争加剧或执行不及预期的安全边际",
            "logic": "从商业常识出发提示潜在不确定性，提供理性克制的决策参考视角",
        },
    ]


# ==================== 模块三：观点独立性诊断 ====================


def run_opinion_independence_check(
    article: dict,
    *,
    materials_summary: str = "",
    allow_ai: bool = True,
    client=None,
) -> dict[str, Any]:
    """诊断文章是否有真正个人观点，包含『删去新闻背景后还剩多少个人观点』压力测试与3个新方向建议。"""
    atype = article.get("article_type") or "viewpoint_micro"
    rules = quality_repo.get_effective_rules(atype)
    min_ratio = float(rules["type_standards"].get("min_non_news_viewpoint_ratio", 0.30))

    paras = quality_scoring_service.split_paragraphs(article["content"])
    retell_paras: list[dict[str, Any]] = []
    lacking_exp_paras: list[dict[str, Any]] = []
    view_char_count = 0
    total_chars = max(1, sum(len(p) for p in paras))

    for idx, p in enumerate(paras, 1):
        has_news = any(nm in p for nm in _NEWS_RETELL_MARKERS)
        has_view = any(vm in p for vm in _VIEWPOINT_ANALYSIS_MARKERS)
        if has_view:
            view_char_count += len(p)
        elif not has_news and idx > 1 and any(t in p for t in ("因为", "由于", "如果", "但", "然而", "相比之下")):
            view_char_count += int(len(p) * 0.6)
        else:
            retell_paras.append(
                {
                    "paragraph_index": idx,
                    "excerpt": p[:68],
                    "reason": "以交代公开事件、时间或报道信息为主，未见独立因果推演或个人判断",
                }
            )
        if len(p) >= 45 and not any(k in p for k in ("因为", "由于", "原因", "逻辑", "取决于", "在于", "意味着")):
            lacking_exp_paras.append(
                {
                    "paragraph_index": idx,
                    "excerpt": p[:68],
                    "missing_what": "陈述了现象或结论，但缺少『为什么会出现这种情况』的机制解释",
                }
            )

    det_ratio = round(min(1.0, view_char_count / total_chars), 2)

    pname = "p4_opinion_check"
    pver = prompts.prompt_version(pname)
    ai_error = ""
    parsed: dict[str, Any] = {}
    provider_name = "deterministic"
    model_name = "opinion_rule_v4"

    if allow_ai:
        rendered = prompts.render_prompt(
            pname,
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(atype, atype),
                "materials_summary": materials_summary or "未额外提供外部新闻背景摘要",
                "article_title": article["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(article["content"][:7000]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="opinion_check",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=2800,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            provider_name = meta["provider"]
            model_name = meta["model"]
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    ratio = float(parsed.get("non_news_viewpoint_ratio", det_ratio))
    ratio = round(max(0.0, min(1.0, ratio)), 2)
    is_indep = bool(parsed.get("is_independent", ratio >= min_ratio))
    insufficient = bool(parsed.get("insufficient_viewpoint_warning")) or (ratio < min_ratio) or (not is_indep)

    default_score = min(88.0, 42.0 + ratio * 58.0)
    score_100 = round(float(parsed.get("opinion_score_100", default_score)), 1)
    if insufficient and score_100 > 62.0:
        score_100 = 62.0

    new_dirs = parsed.get("suggested_new_directions") if isinstance(parsed.get("suggested_new_directions"), list) else []
    clean_dirs = [
        {
            "title": str(d.get("title") or "").strip(),
            "judgment": str(d.get("judgment") or "").strip(),
            "logic": str(d.get("logic") or "").strip(),
        }
        for d in new_dirs
        if isinstance(d, dict) and str(d.get("title") or "").strip()
    ]
    if len(clean_dirs) < 3:
        for fallback_d in _default_three_viewpoint_directions(article["title"], article.get("industry") or ""):
            if len(clean_dirs) >= 3:
                break
            clean_dirs.append(fallback_d)

    core_vp = str(parsed.get("core_viewpoint") or article.get("core_viewpoint") or "").strip()
    if not core_vp:
        core_vp = "未识别到清晰独立的个人核心观点（当前文本偏向客观事件复述）" if insufficient else "围绕事件影响提出初步判断，但可进一步提炼为一句话鲜明论点"

    warning_banner = INSUFFICIENT_VIEWPOINT_NOTICE if insufficient else ""
    return {
        "opinion_score_100": score_100,
        "core_viewpoint": core_vp,
        "is_clear": bool(parsed.get("is_clear", not insufficient)),
        "has_evidence": bool(parsed.get("has_evidence", ratio >= 0.25)),
        "is_independent": not insufficient,
        "explained_why": bool(parsed.get("explained_why", len(lacking_exp_paras) < len(paras))),
        "raised_valuable_questions": bool(parsed.get("raised_valuable_questions", "？" in article["content"] or "关键在于" in article["content"])),
        "has_own_logic": bool(parsed.get("has_own_logic", ratio >= min_ratio)),
        "beyond_news_value": str(
            parsed.get("beyond_news_value")
            or (INSUFFICIENT_VIEWPOINT_NOTICE if insufficient else "在公开事件之外提供了一定的原因与影响拆解")
        ).strip(),
        "non_news_viewpoint_ratio": ratio,
        "remaining_after_removing_news": str(
            parsed.get("remaining_after_removing_news")
            or ("删去客观新闻叙述后几乎不剩独立推演内容。" if insufficient else f"删去新闻背景后约保留 {int(ratio * 100)}% 的个人分析与判断。")
        ).strip(),
        "insufficient_viewpoint_warning": insufficient,
        "warning_banner": warning_banner,
        "news_retelling_paragraphs": parsed.get("news_retelling_paragraphs") if isinstance(parsed.get("news_retelling_paragraphs"), list) and parsed.get("news_retelling_paragraphs") else retell_paras,
        "lacking_explanation_paragraphs": parsed.get("lacking_explanation_paragraphs") if isinstance(parsed.get("lacking_explanation_paragraphs"), list) and parsed.get("lacking_explanation_paragraphs") else lacking_exp_paras[:4],
        "strengthen_suggestions": [
            str(x).strip()
            for x in (
                parsed.get("strengthen_suggestions")
                or [
                    "将第一段的新闻背景压缩至 2 句话以内，第二段首句直接亮明你的核心判断",
                    "补充『为什么大多数人只看到表象，而真正的约束条件在某处』的对比算账逻辑",
                ]
            )
            if str(x).strip()
        ],
        "suggested_new_directions": clean_dirs[:4],
        "provider_name": provider_name,
        "model_name": model_name,
        "prompt_name": pname,
        "prompt_version": pver,
        "error_message": ai_error,
    }


# ==================== 模块四：信息增量诊断 ====================


def run_information_gain_check(
    article: dict,
    *,
    materials_summary: str = "",
    allow_ai: bool = True,
    client=None,
) -> dict[str, Any]:
    """检查文章是否提供真正的新价值，重点识别『只堆砌财经术语却无实质解释』问题。"""
    content = article.get("content") or ""
    paras = quality_scoring_service.split_paragraphs(content)

    # 确定性检测空泛术语堆砌
    det_unexplained: list[dict[str, Any]] = []
    for p_idx, p in enumerate(paras, 1):
        has_deep_exp = sum(1 for tok in _DEEP_EXPLANATION_TOKENS if tok in p) >= 2
        for phrase, how_to in _SHALLOW_BUZZ_PHRASES:
            if phrase in p and not has_deep_exp:
                det_unexplained.append(
                    {
                        "term_or_phrase": phrase,
                        "paragraph_index": p_idx,
                        "how_to_explain": how_to,
                    }
                )

    det_checks = {
        "beyond_news_info": any(t in content for t in ("对比", "拆解", "账本", "深层", "以往", "背后")),
        "explains_chain_relation": any(t in content for t in ("上游", "中游", "下游", "供应链", "环节")),
        "analyzes_industry_logic": any(t in content for t in ("供需", "周期", "格局", "逻辑", "驱动")),
        "explains_business_model": any(t in content for t in ("毛利率", "现金流", "定价权", "商业模式", "复购", "壁垒")),
        "provides_key_data": bool(re.search(r"\d+(?:\.\d+)?(?:%|亿元|万元|亿美元|GW|倍)", content)),
        "analyzes_up_downstream_impact": any(t in content for t in ("传导", "受益", "挤压", "成本转移", "客户")),
        "long_term_trend_judgment": any(t in content for t in ("长期", "未来", "趋势", "分水岭", "演进")),
        "points_out_overlooked_issues": any(t in content for t in ("忽略", "误区", "不等于", "盲点", "但需要注意")),
        "analyzes_potential_risks": any(t in content for t in ("风险", "警惕", "不确定", "压力", "不及预期")),
    }

    pname = "p4_information_gain"
    pver = prompts.prompt_version(pname)
    ai_error = ""
    parsed: dict[str, Any] = {}
    provider_name = "deterministic"
    model_name = "infogain_rule_v4"

    if allow_ai:
        rendered = prompts.render_prompt(
            pname,
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(article.get("article_type", ""), "财经文章"),
                "industry": article.get("industry") or "综合财经",
                "materials_summary": materials_summary or "按文本自身信息密度评估",
                "article_title": article["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(content[:7000]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="information_gain_check",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=2600,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            provider_name = meta["provider"]
            model_name = meta["model"]
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    checks = det_checks.copy()
    if isinstance(parsed.get("checks"), dict):
        for k in checks:
            if k in parsed["checks"]:
                checks[k] = bool(parsed["checks"][k])

    passed_cnt = sum(1 for v in checks.values() if v)
    default_score = max(38.0, min(90.0, 38.0 + passed_cnt * 6.0 - len(det_unexplained) * 7.0))
    score_100 = round(float(parsed.get("info_gain_score_100", default_score)), 1)
    if det_unexplained and score_100 > 68.0 and passed_cnt <= 3:
        score_100 = 65.0

    ai_unexp = parsed.get("unexplained_jargon") if isinstance(parsed.get("unexplained_jargon"), list) else []
    merged_unexp = list(ai_unexp) if ai_unexp else []
    seen_terms = {str(x.get("term_or_phrase")) for x in merged_unexp if isinstance(x, dict)}
    for du in det_unexplained:
        if du["term_or_phrase"] not in seen_terms:
            merged_unexp.append(du)

    missing_labels = {
        "beyond_news_info": "新闻通稿之外的背景对比或机制拆解",
        "explains_chain_relation": "产业链上下游位置关系说明",
        "analyzes_industry_logic": "行业供需或商业演进底层逻辑",
        "explains_business_model": "企业盈利模式、毛利或现金流账本",
        "provides_key_data": "有可靠出处的定量数据支撑",
        "analyzes_up_downstream_impact": "上下游利润传导与真实受益区分",
        "long_term_trend_judgment": "短期催化与长期产业趋势的区分判断",
        "points_out_overlooked_issues": "市场常见认知误区或容易忽略的细节",
        "analyzes_potential_risks": "潜在竞争、产能或落地不及预期风险",
    }
    det_missing = [lbl for k, lbl in missing_labels.items() if not checks.get(k)]

    return {
        "info_gain_score_100": score_100,
        "checks": checks,
        "existing_increments": parsed.get("existing_increments")
        if isinstance(parsed.get("existing_increments"), list) and parsed.get("existing_increments")
        else [lbl for k, lbl in missing_labels.items() if checks.get(k)][:4],
        "unexplained_jargon": merged_unexp,
        "missing_information": parsed.get("missing_information")
        if isinstance(parsed.get("missing_information"), list) and parsed.get("missing_information")
        else det_missing[:5],
        "research_directions": parsed.get("research_directions")
        if isinstance(parsed.get("research_directions"), list) and parsed.get("research_directions")
        else [
            "拆解该事件中直接拿走高毛利的卡脖子环节与低毛利组装环节",
            "核查代表性企业相关业务真实营收占比与在手产能",
        ],
        "recommended_additions": parsed.get("recommended_additions")
        if isinstance(parsed.get("recommended_additions"), list) and parsed.get("recommended_additions")
        else [
            "把抽象的行业增长口号替换为『需求增长→哪个环节缺货→谁有现成产能→何时体现在利润表』的具体传导链",
            "在结尾前补充 1—2 条决定该逻辑能否兑现的风险观察指标",
        ],
        "provider_name": provider_name,
        "model_name": model_name,
        "prompt_name": pname,
        "prompt_version": pver,
        "error_message": ai_error,
    }


# ==================== 模块五：产业链分析专项诊断 ====================


def run_industry_chain_check(
    article: dict,
    *,
    fact_mats: list[dict] | None = None,
    allow_ai: bool = True,
    client=None,
) -> dict[str, Any]:
    """执行 10 项产业链深度检查 + 文中提及上市公司的业务相关性与概念炒作核验。"""
    content = article.get("content") or ""
    mats = fact_mats or []
    fact_blob = "\n".join(
        f"[{m['title']}] {(m.get('full_content') or m.get('summary') or '')[:1200]}" for m in mats
    )

    # 匹配文中提及的本地上市公司 + 正则识别的疑似上市公司简称
    local_comps = companies.list_companies()
    comp_checks_det: list[dict[str, Any]] = []
    comp_ref_lines: list[str] = []

    for comp in local_comps:
        cname = comp["name"]
        if cname in content or (comp.get("stock_code") and comp["stock_code"] in content):
            fins = companies.list_financials(comp["id"])[:5]
            main_biz = (comp.get("main_business") or "").strip()
            comp_ref_lines.append(
                f"- 本地公司档案：{cname}（{comp.get('stock_code') or '无代码'}），行业={comp.get('industry')}，主营={main_biz or '未录入'}，财务记录={len(fins)}条"
            )
            has_rev_evidence = bool(fins) or ("营收占比" in fact_blob and cname in fact_blob)
            theme_kw = (article.get("industry") or "").strip()
            biz_related = bool(main_biz) and (not theme_kw or theme_kw in main_biz or (comp.get("industry") or "") == theme_kw or any(tok in content for tok in main_biz[:8].split("、") if tok))
            concept_risk = (not main_biz) or (not has_rev_evidence)
            comp_checks_det.append(
                {
                    "company_name": cname,
                    "is_directly_related": biz_related,
                    "revenue_weight_supported": has_rev_evidence,
                    "concept_only_risk": concept_risk,
                    "public_evidence_status": "本地档案有主营与财务数据支撑" if (biz_related and has_rev_evidence) else "缺少相关业务收入占比公开依据（警惕纯概念关联）",
                    "issue_and_fix": (
                        "请补充该业务在公司总营收中的实际占比或验证阶段，避免将概念板块归属直接等同于业绩受益"
                        if concept_risk
                        else "主营业务与主题方向匹配，表述仍需区分行业景气与单公司份额"
                    ),
                }
            )

    # 确定性评估 10 项产业链指标
    det_ten_bools = {
        1: any(w in content for w in ("上游", "中游", "下游")),
        2: any(w in content for w in ("工艺", "技术", "方案", "原理", "良率", "功耗", "速率", "架构")),
        3: sum(1 for w in ("设备", "材料", "零部件", "芯片", "模组", "模块", "终端", "服务器", "应用") if w in content) >= 2,
        4: any(w in content for w in ("传导", "带动", "转化为", "分配", "毛利率", "议价")),
        5: any(w in content for w in ("瓶颈", "卡脖子", "紧缺", "扩产周期", "交期", "配额")),
        6: any(w in content for w in ("格局", "份额", "集中度", "龙头", "竞争", "价格战", "分化")),
        7: any(w in content for w in ("不等于", "并不意味", "分化", "未必", "雨露均沾", "真正受益")),
        8: any(w in content for w in ("产能", "成本", "壁垒", "认证", "折旧", "门槛")),
        9: any(w in content for w in ("风险", "警惕", "迭代", "过剩", "压价", "不及预期")),
        10: bool(mats) and not any(c["concept_only_risk"] for c in comp_checks_det),
    }

    pname = "p4_industry_chain_check"
    pver = prompts.prompt_version(pname)
    ai_error = ""
    parsed: dict[str, Any] = {}
    provider_name = "deterministic"
    model_name = "chain_rule_v4"

    if allow_ai:
        ref_combined = "\n".join([*comp_ref_lines, fact_blob[:4000]]).strip() or "（当前无本地公司档案或事实素材）"
        rendered = prompts.render_prompt(
            pname,
            {
                "company_and_fact_block": content_safety.wrap_untrusted(ref_combined),
                "article_title": article["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(content[:7000]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="industry_chain_check",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=2800,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            provider_name = meta["provider"]
            model_name = meta["model"]
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    raw_ten = parsed.get("ten_checks") if isinstance(parsed.get("ten_checks"), list) else []
    by_no = {int(e.get("check_no", idx)): e for idx, e in enumerate(raw_ten, 1) if isinstance(e, dict)}
    ten_checks: list[dict[str, Any]] = []
    for no, name in CHAIN_TEN_CHECKS:
        ent = by_no.get(no, {})
        passed = bool(ent["passed"]) if "passed" in ent else det_ten_bools[no]
        finding = str(ent.get("finding") or ("文中已有所体现" if passed else f"文中尚未充分展开「{name}」")).strip()
        ten_checks.append({"check_no": no, "check_name": name, "passed": passed, "finding": finding})

    ai_comp = parsed.get("company_relevance_checks") if isinstance(parsed.get("company_relevance_checks"), list) else []
    merged_comp = list(ai_comp) if ai_comp else []
    seen_cnames = {str(c.get("company_name")) for c in merged_comp if isinstance(c, dict)}
    for dc in comp_checks_det:
        if dc["company_name"] not in seen_cnames:
            merged_comp.append(dc)

    passed_count = sum(1 for c in ten_checks if c["passed"])
    default_score = round(max(35.0, min(92.0, 35.0 + passed_count * 5.7)), 1)
    score_100 = round(float(parsed.get("chain_score_100", default_score)), 1)

    return {
        "chain_score_100": score_100,
        "summary": str(
            parsed.get("summary")
            or f"10 项产业链深度检查通过 {passed_count}/10 项，核验提及公司 {len(merged_comp)} 家。"
        ).strip(),
        "ten_checks": ten_checks,
        "company_relevance_checks": merged_comp,
        "missing_links_or_risks": parsed.get("missing_links_or_risks")
        if isinstance(parsed.get("missing_links_or_risks"), list) and parsed.get("missing_links_or_risks")
        else [c["check_name"] for c in ten_checks if not c["passed"]][:5],
        "improvement_suggestions": parsed.get("improvement_suggestions")
        if isinstance(parsed.get("improvement_suggestions"), list) and parsed.get("improvement_suggestions")
        else [
            "明确区分上游紧缺瓶颈环节与中下游同质化竞争环节的毛利率差异",
            "提及具体公司时，务必核实相关业务实际收入占比，切勿把概念标签等同于实际订单",
        ],
        "provider_name": provider_name,
        "model_name": model_name,
        "prompt_name": pname,
        "prompt_version": pver,
        "error_message": ai_error,
    }
