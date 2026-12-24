"""第四阶段：确定性文本基础规则检查 + 9 维 100 分制动态综合评分与可信度引擎（模块一 & 二十一）。

核心原则：
1. 100 分制 9 维评价体系，按五种文章体裁自动或自定义动态调整权重。
2. 每个评分项目必须提供：得分（score）、满分（max_score）、评分依据（basis）、发现的问题（issues）、修改建议（suggestions）。
3. 严禁将评分包装成预计阅读量、爆款概率、平台推荐概率或账号收益预测。
4. 素材不足或无可靠事实来源时，强制降低评分可信度并对「事实准确性」封顶限分。
5. 无 API Key 时仍可完整执行确定性规则检查与离线基准评分。
"""

from __future__ import annotations

import re
from typing import Any

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import ai_json, prompts, quality_preference_service

SCORE_CREDIBILITY_DISCLAIMER = (
    "本综合评分仅为本地内部质量辅助评价，绝不代表今日头条推荐概率、预计阅读量、爆款概率或账号收益预测。"
)

SYSTEM_PROMPT = (
    "你是严谨客观的中文财经内容质量审校总编。严格按给定维度打分并逐项解释依据、问题与修改建议，"
    "绝不虚构平台流量或爆款概率，只输出合法 JSON。"
)

# 常见中文财经错别字确定性提示映射
COMMON_FINANCE_TYPOS: dict[str, str] = {
    "股分": "股份",
    "赢利模式": "盈利模式",
    "净资产收益律": "净资产收益率",
    "市盈绿": "市盈率",
    "毛利律": "毛利率",
    "融资融卷": "融资融券",
    "现金留": "现金流",
    "决对": "绝对",
    "既使": "即使",
    "再接再励": "再接再厉",
    "帐目": "账目",
    "帐户": "账户",
    "戴帽股分": "戴帽股份",
    "注消回购": "注销回购",
}

_ABNORMAL_SYMBOL_RE = re.compile(r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f]|[！!？?]{4,}|@{3,}|\#{4,}")


def split_paragraphs(content: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|\n", content or "") if p.strip()]


def format_numbered_paragraphs(content: str) -> str:
    paras = split_paragraphs(content)
    if not paras:
        return "（正文为空）"
    return "\n\n".join(f"[第{i}段] {p}" for i, p in enumerate(paras, 1))


def run_deterministic_text_checks(
    title: str,
    content: str,
    article_type: str = "viewpoint_micro",
    target_words: int | None = None,
) -> dict[str, Any]:
    """执行纯确定性基础文本规则检查（字数、重复文本、标点异常、标题长度、明显错别字、黑名单表达、结构完整性）。"""
    rules = quality_repo.get_effective_rules(article_type)
    type_std = rules["type_standards"]
    common = rules["common"]
    title_rules = common.get("title_rules") or {}
    logic_rules = common.get("logic_rules") or {}
    bl = common.get("ai_style_blacklist") or {}

    clean_title = (title or "").strip()
    clean_body = (content or "").strip()
    paras = split_paragraphs(clean_body)
    word_count = writing_studio_repo.count_words(clean_body)
    min_w = int(type_std.get("min_words", 180))
    max_w = int(type_std.get("max_words", 1200))
    if target_words and target_words > 0:
        min_w = max(80, int(target_words * 0.65))
        max_w = int(target_words * 1.45)

    # 1. 错别字检查
    typo_hits: list[dict[str, Any]] = []
    full_text = f"{clean_title}\n{clean_body}"
    for wrong, right in COMMON_FINANCE_TYPOS.items():
        if wrong in full_text:
            p_idx = next((i for i, p in enumerate(paras, 1) if wrong in p), 0)
            typo_hits.append({"wrong": wrong, "suggest": right, "paragraph_index": p_idx})

    # 2. 异常符号与标点检查
    symbol_hits = list(dict.fromkeys(_ABNORMAL_SYMBOL_RE.findall(full_text)))

    # 3. 重复句与重复段检查
    sentences = [s.strip() for s in re.split(r"[。！？!?；;\n]+", clean_body) if len(s.strip()) >= 10]
    seen_sents: dict[str, int] = {}
    duplicate_sentences: list[str] = []
    for s in sentences:
        seen_sents[s] = seen_sents.get(s, 0) + 1
        if seen_sents[s] == 2:
            duplicate_sentences.append(s)

    long_paragraphs = [
        {"paragraph_index": i, "length": len(p), "excerpt": p[:48]}
        for i, p in enumerate(paras, 1)
        if len(p) > int(logic_rules.get("max_paragraph_chars", 260))
    ]
    all_sents_raw = [s.strip() for s in re.split(r"[。！？!?\n]+", clean_body) if s.strip()]
    long_sentences = [
        s[:56] for s in all_sents_raw if len(s) > int(logic_rules.get("max_sentence_chars", 95))
    ]

    # 4. 标题长度与禁用词/空泛词检查
    t_len = len(clean_title)
    t_min = int(title_rules.get("min_length", 10))
    t_max = int(title_rules.get("max_length", 36))
    title_issues: list[str] = []
    if not clean_title:
        title_issues.append("标题为空")
    elif t_len < t_min:
        title_issues.append(f"标题偏短（{t_len}字，建议不少于{t_min}字以承载有效信息）")
    elif t_len > t_max:
        title_issues.append(f"标题偏长（{t_len}字，建议控制在{t_max}字以内）")
    for cb in title_rules.get("forbid_clickbait_words") or []:
        if cb and cb in clean_title:
            title_issues.append(f"标题含夸张标题党词「{cb}」")
    for bz in title_rules.get("vague_buzzwords") or []:
        if bz and bz in clean_title:
            title_issues.append(f"标题含空泛黑话「{bz}」")

    # 5. 黑名单表达与禁用投资承诺命中
    blacklist_hits: list[dict[str, Any]] = []
    reps = bl.get("replacements") or {}
    for cat_key, cat_label in (("words", "黑名单词语"), ("sentence_patterns", "套路句式")):
        for expr in bl.get(cat_key) or []:
            if expr and expr in clean_body:
                p_locs = [i for i, p in enumerate(paras, 1) if expr in p]
                count = clean_body.count(expr)
                blacklist_hits.append(
                    {
                        "category": cat_key,
                        "category_label": cat_label,
                        "expression": expr,
                        "count": count,
                        "paragraph_indices": p_locs,
                        "suggested_replacement": reps.get(expr, "建议结合具体事实改为平实陈述"),
                    }
                )

    forbidden_hits = [
        w for w in (common.get("forbidden_expressions") or []) if w and w in full_text
    ]

    # 6. 结构完整性
    structure_issues: list[str] = []
    if not clean_body:
        structure_issues.append("正文为空")
    elif len(paras) < 2 and word_count > 160:
        structure_issues.append("全文未分段，手机端阅读体验压抑，建议拆分为 3—4 个自然段")
    if article_type == "deep_article" and len(paras) < 5:
        structure_issues.append("财经深度文章段落与层次过少，缺乏完整章节展开")
    if word_count < min_w:
        structure_issues.append(f"字数偏少（当前 {word_count} 字，建议区间 {min_w}—{max_w} 字）")
    elif word_count > max_w:
        structure_issues.append(f"字数超出预期区间（当前 {word_count} 字，建议区间 {min_w}—{max_w} 字）")

    return {
        "title_present": bool(clean_title),
        "body_complete": bool(clean_body) and word_count >= max(60, min_w // 2),
        "word_count": word_count,
        "word_range": [min_w, max_w],
        "word_count_ok": min_w <= word_count <= max_w,
        "paragraph_count": len(paras),
        "title_length": t_len,
        "title_issues": title_issues,
        "typo_hits": typo_hits,
        "abnormal_symbols": symbol_hits,
        "duplicate_sentences": duplicate_sentences,
        "long_paragraphs": long_paragraphs,
        "long_sentences": long_sentences,
        "blacklist_hits": blacklist_hits,
        "forbidden_hits": forbidden_hits,
        "structure_issues": structure_issues,
    }


def compute_9dim_score_card(
    raw_dimensions: dict[str, Any],
    *,
    article_type: str,
    has_fact_sources: bool,
    fact_material_count: int = 0,
    fact_check_record: dict | None = None,
    det_checks: dict[str, Any] | None = None,
    ai_used: bool = True,
) -> dict[str, Any]:
    """根据体裁动态权重计算 9 维 100 分制得分、逐项依据/问题/建议与评分可信度。"""
    rules = quality_repo.get_effective_rules(article_type)
    weights = rules["weights"]
    fc_rules = rules["common"].get("fact_check_rules") or {}

    cap_no_src = float(fc_rules.get("cap_score_without_sources", 58.0))
    cap_missing = float(fc_rules.get("cap_score_with_missing_or_conflict", 52.0))
    cap_partial = float(fc_rules.get("cap_score_with_partial_or_confirm", 74.0))

    det = det_checks or {}
    bl_hits = det.get("blacklist_hits") or []
    title_issues = det.get("title_issues") or []
    fact_capped = False
    fact_cap_reason = ""

    details: list[dict[str, Any]] = []
    total_score = 0.0

    for dim_key, dim_label in quality_repo.SCORE_DIMENSIONS:
        max_pts = float(weights.get(dim_key, 10.0))
        entry = (raw_dimensions or {}).get(dim_key) or {}
        if isinstance(entry, dict):
            raw_100 = float(entry.get("raw_score_100", entry.get("score", 74.0)))
            basis = str(entry.get("basis") or entry.get("reason") or "").strip()
            issues = [str(x).strip() for x in (entry.get("issues") or []) if str(x).strip()]
            suggestions = [str(x).strip() for x in (entry.get("suggestions") or []) if str(x).strip()]
        else:
            raw_100 = float(entry) if isinstance(entry, (int, float)) else 74.0
            basis, issues, suggestions = "", [], []

        raw_100 = max(0.0, min(100.0, raw_100))
        status_tag = "正常"

        # 1. 事实准确性非主观硬封顶规则
        if dim_key == "fact_accuracy":
            if not has_fact_sources:
                if raw_100 > cap_no_src:
                    raw_100 = cap_no_src
                fact_capped = True
                status_tag = "待核实（缺少事实来源）"
                fact_cap_reason = f"当前未关联可靠事实素材，不允许仅凭表达流畅获得高分（上限 {cap_no_src:.0f}%）"
                basis = (basis + f"；【硬性限分】{fact_cap_reason}").strip("；")
                if "缺少已关联的可靠事实来源支撑" not in issues:
                    issues.insert(0, "缺少已关联的可靠事实来源支撑")
                if "补充权威公告、政策原文或财报出处后再重新核查" not in suggestions:
                    suggestions.insert(0, "补充权威公告、政策原文或财报出处后再重新核查")
            elif fact_check_record is not None:
                missing_or_unproven = int(fact_check_record.get("unproven_count", 0))
                conflicts = int(fact_check_record.get("conflict_count", 0))
                comp_w = fact_check_record.get("company_warnings") or []
                inv_w = fact_check_record.get("investment_warnings") or []
                partial_or_verify = (
                    int(fact_check_record.get("need_verify_count", 0))
                    + int(fact_check_record.get("partial_count", 0))
                    + int(fact_check_record.get("outdated_count", 0))
                )
                if missing_or_unproven > 0 or conflicts > 0 or comp_w or inv_w:
                    if raw_100 > cap_missing:
                        raw_100 = cap_missing
                    fact_capped = True
                    status_tag = "高风险限分（缺来源/冲突）"
                    fact_cap_reason = f"存在无可靠来源声明({missing_or_unproven})、来源冲突({conflicts})或合规警告，上限 {cap_missing:.0f}%"
                    basis = (basis + f"；【硬性限分】{fact_cap_reason}").strip("；")
                elif partial_or_verify > 0 and raw_100 > cap_partial:
                    raw_100 = cap_partial
                    fact_capped = True
                    status_tag = "待确认限分"
                    fact_cap_reason = f"仍有 {partial_or_verify} 项事实需进一步确认或可能过时，上限 {cap_partial:.0f}%"
                    basis = (basis + f"；【硬性限分】{fact_cap_reason}").strip("；")

        # 2. 表达自然度结合黑名单命中修正
        if dim_key == "natural_expression" and len(bl_hits) >= 2:
            penalty = min(28.0, 5.0 * len(bl_hits))
            raw_100 = max(42.0, raw_100 - penalty)
            status_tag = "含模板化表达"
            hit_names = "、".join(h["expression"] for h in bl_hits[:3])
            if not any("黑名单" in x or "套话" in x for x in issues):
                issues.append(f"命中 {len(bl_hits)} 处套路/黑名单表达（如：{hit_names}）")
            if not suggestions:
                suggestions.append("使用一键替换或自然口语删改固定连接词与反问收尾")

        # 3. 标题质量结合确定性标题检查修正
        if dim_key == "title_quality" and title_issues:
            raw_100 = min(raw_100, max(45.0, 82.0 - 12.0 * len(title_issues)))
            status_tag = "需优化标题"
            for ti in title_issues:
                if ti not in issues:
                    issues.append(ti)

        if not basis:
            basis = f"基于{writing_studio_repo.ARTICLE_TYPES.get(article_type, '财经内容')}标准的{dim_label}综合评估"
        if not suggestions and raw_100 < 82.0:
            suggestions.append(f"结合诊断明细针对性提升{dim_label}")

        earned = round(max_pts * (raw_100 / 100.0), 2)
        total_score += earned
        details.append(
            {
                "dimension_key": dim_key,
                "dimension_label": dim_label,
                "score": earned,
                "max_score": max_pts,
                "raw_score_100": round(raw_100, 1),
                "basis": basis,
                "issues": issues,
                "suggestions": suggestions,
                "status_tag": status_tag,
            }
        )

    # 3.2 评分可信度评估
    conf_reasons: list[str] = []
    conf = 0.88
    if not ai_used:
        conf -= 0.22
        conf_reasons.append("当前未调用 AI 语义模型，仅基于本地确定性文本与素材规则计算参考分")
    if not has_fact_sources:
        conf -= 0.28
        conf_reasons.append("文章未关联任何可靠事实素材，事实与产业维度的证据充分度较低")
    elif fact_material_count == 1:
        conf -= 0.08
        conf_reasons.append("仅关联单一事实来源，建议交叉核对原始公告或权威统计")
    if fact_check_record is None:
        conf -= 0.06
        conf_reasons.append("尚未单独关联深度事实声明核查记录")

    conf = round(max(0.25, min(0.95, conf)), 2)
    if conf >= 0.78:
        conf_level = "high"
    elif conf >= 0.56:
        conf_level = "medium"
    else:
        conf_level = "low"
    if not conf_reasons:
        conf_reasons.append("已关联事实素材并完成结构化语义与规则双重核验，内部参考可信度较高")

    return {
        "overall_score": round(total_score, 2),
        "weights": weights,
        "rule_config_version": rules["version_no"],
        "fact_accuracy_capped": fact_capped,
        "fact_cap_reason": fact_cap_reason,
        "confidence_score": conf,
        "confidence_level": conf_level,
        "confidence_reason": "；".join(conf_reasons) + f"。{SCORE_CREDIBILITY_DISCLAIMER}",
        "disclaimer": SCORE_CREDIBILITY_DISCLAIMER,
        "score_details": details,
    }


def build_offline_raw_dimensions(
    title: str,
    content: str,
    article_type: str,
    det_checks: dict[str, Any],
    has_fact_sources: bool,
) -> dict[str, dict[str, Any]]:
    """无 API Key 或 AI 调用异常时的确定性基准 9 维评估（绝不崩溃，如实给出问题与建议）。"""
    wc = det_checks["word_count"]
    paras = split_paragraphs(content)
    first_para = paras[0] if paras else ""
    bl_cnt = len(det_checks["blacklist_hits"])
    dup_cnt = len(det_checks["duplicate_sentences"])
    typo_cnt = len(det_checks["typo_hits"])

    # 检测是否含有观点标志词与产业链词汇
    view_markers = ("我认为", "判断", "本质上", "关键在于", "意味着", "核心逻辑", "被忽略", "分水岭", "试金石")
    chain_markers = ("上游", "中游", "下游", "毛利率", "产能", "良率", "供需", "瓶颈", "订单", "客户", "壁垒")
    empathy_markers = ("普通人", "投资者", "散户", "家庭", "日常", "生活", "焦虑", "心态", "消费", "现金流")
    view_hits = sum(1 for m in view_markers if m in content)
    chain_hits = sum(1 for m in chain_markers if m in content)
    emp_hits = sum(1 for m in empathy_markers if m in content)

    return {
        "fact_accuracy": {
            "raw_score_100": 76.0 if has_fact_sources else 52.0,
            "basis": "基于关联事实素材覆盖度与离线合规规则扫描评估",
            "issues": [] if has_fact_sources else ["当前缺少已关联的事实来源材料"],
            "suggestions": ["核对文中所有百分比、金额与公司业务披露出处"],
        },
        "independent_view": {
            "raw_score_100": min(85.0, 56.0 + 7.0 * view_hits),
            "basis": f"检测到 {view_hits} 处观点判断与机制拆解标志表达",
            "issues": ["观点表达信号偏弱，疑似偏向客观信息陈述"] if view_hits < 2 else [],
            "suggestions": ["在交代事件后明确亮出『这件事真正改变什么』的独立判断"] if view_hits < 2 else ["进一步夯实核心论据"],
        },
        "info_increment": {
            "raw_score_100": min(84.0, 55.0 + 5.0 * chain_hits + (8.0 if wc >= 280 else 0.0)),
            "basis": f"结合篇幅深度（{wc}字）与 {chain_hits} 处产业/商业要素分析词评估",
            "issues": ["缺乏产业链或财务账本拆解，信息增量有限"] if chain_hits < 2 else [],
            "suggestions": ["补充具体受益环节对比、商业模式差异或潜在风险边界"],
        },
        "logic_completeness": {
            "raw_score_100": max(48.0, 80.0 - 8.0 * dup_cnt - 5.0 * len(det_checks["structure_issues"])),
            "basis": f"共 {len(paras)} 个自然段，重复句 {dup_cnt} 处，结构提示 {len(det_checks['structure_issues'])} 项",
            "issues": [*det_checks["structure_issues"], *([f"存在 {dup_cnt} 处重复句"] if dup_cnt else [])],
            "suggestions": ["保持『事件切入—核心观点—原因与产业逻辑—风险收尾』清晰递进"],
        },
        "opening_attraction": {
            "raw_score_100": 78.0 if (15 <= len(first_para) <= 130) else 64.0,
            "basis": f"首段长度 {len(first_para)} 字",
            "issues": ["首段过长，进入核心议题偏慢"] if len(first_para) > 130 else ([] if first_para else ["缺少有效首段"]),
            "suggestions": ["首段前三句直接亮出反差事实或核心判断，砍掉背景寒暄"],
        },
        "title_quality": {
            "raw_score_100": 80.0 if not det_checks["title_issues"] else max(45.0, 78.0 - 12.0 * len(det_checks["title_issues"])),
            "basis": f"标题长度 {det_checks['title_length']} 字，规则问题 {len(det_checks['title_issues'])} 项",
            "issues": list(det_checks["title_issues"]),
            "suggestions": ["在 14—28 字内点明核心事件与独立判断，避免空泛词与夸张词"],
        },
        "natural_expression": {
            "raw_score_100": max(42.0, 84.0 - 7.0 * bl_cnt - 5.0 * typo_cnt),
            "basis": f"黑名单/套话命中 {bl_cnt} 处，疑似错别字 {typo_cnt} 处",
            "issues": [f"命中套路表达「{h['expression']}」" for h in det_checks["blacklist_hits"][:4]]
            + [f"疑似错别字「{t['wrong']}」（建议：{t['suggest']}）" for t in det_checks["typo_hits"]],
            "suggestions": ["删去生硬过渡词与固定反问结尾，改用平实自然的口吻"],
        },
        "industry_value": {
            "raw_score_100": min(85.0, 52.0 + 6.0 * chain_hits),
            "basis": f"包含 {chain_hits} 处上下游、产能、毛利或壁垒相关分析要素",
            "issues": ["产业链上下游传导与竞争格局着墨较少"] if chain_hits < 2 and article_type in ("chain_micro", "deep_article") else [],
            "suggestions": ["区分行业整体需求与单家公司实际竞争壁垒"],
        },
        "reader_resonance": {
            "raw_score_100": min(86.0, 62.0 + 6.0 * emp_hits),
            "basis": f"包含 {emp_hits} 处贴近普通读者/投资者视角表达",
            "issues": ["距离普通读者真实体感较远"] if emp_hits == 0 and article_type == "empathy_micro" else [],
            "suggestions": ["补充该财经变化对普通投资者决策或日常生活的具体启发"],
        },
    }


def evaluate_score_card(
    article: dict,
    *,
    fact_mats: list[dict],
    fact_check_record: dict | None = None,
    det_checks: dict[str, Any] | None = None,
    client=None,
    allow_ai: bool = True,
) -> dict[str, Any]:
    """执行 9 维综合评分（优先 AI 语义评分 + 规则硬约束；无 Key 或失败时自动降级离线规则评分）。"""
    atype = article.get("article_type") or "viewpoint_micro"
    det = det_checks or run_deterministic_text_checks(article["title"], article["content"], atype)
    rules = quality_repo.get_effective_rules(atype)
    weights_str = "，".join(f"{lbl}{rules['weights'][k]:.0f}分" for k, lbl in quality_repo.SCORE_DIMENSIONS)
    fact_summary = (
        f"已关联 {len(fact_mats)} 条事实素材：" + "；".join(m["title"] for m in fact_mats[:5])
        if fact_mats
        else "未关联任何外部事实素材（缺少可靠事实来源）"
    )
    pref_block = quality_preference_service.build_quality_preference_prompt_block()

    pname = "p4_quality_score"
    pver = prompts.prompt_version(pname)
    ai_used = False
    provider_name = "deterministic"
    model_name = "rule_engine_v4"
    ai_error = ""
    raw_dims: dict[str, Any] = {}
    summary = ""
    top_issues: list[str] = []
    strengths: list[str] = []
    must_fix: list[str] = []
    suggestions: list[str] = []

    if allow_ai:
        rendered = prompts.render_prompt(
            pname,
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(atype, atype),
                "weights_summary": weights_str,
                "industry": article.get("industry") or "综合财经",
                "fact_sources_summary": fact_summary,
                "quality_preference_block": pref_block,
                "deterministic_findings": (
                    f"字数={det['word_count']}，标题问题={len(det['title_issues'])}，"
                    f"套话命中={len(det['blacklist_hits'])}，错别字提示={len(det['typo_hits'])}，"
                    f"违规词={len(det['forbidden_hits'])}"
                ),
                "article_title": article["title"],
                "article_content": article["content"][:7500],
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="quality_score",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=3200,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            if isinstance(parsed.get("dimensions"), dict):
                raw_dims = parsed["dimensions"]
                ai_used = True
                provider_name = meta["provider"]
                model_name = meta["model"]
                summary = str(parsed.get("summary") or "").strip()
                top_issues = [str(x).strip() for x in (parsed.get("top_issues") or []) if str(x).strip()]
                strengths = [str(x).strip() for x in (parsed.get("strengths") or []) if str(x).strip()]
                must_fix = [str(x).strip() for x in (parsed.get("must_fix") or []) if str(x).strip()]
                suggestions = [str(x).strip() for x in (parsed.get("suggestions") or []) if str(x).strip()]
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    if not raw_dims:
        raw_dims = build_offline_raw_dimensions(
            article["title"], article["content"], atype, det, bool(fact_mats)
        )

    card = compute_9dim_score_card(
        raw_dims,
        article_type=atype,
        has_fact_sources=bool(fact_mats),
        fact_material_count=len(fact_mats),
        fact_check_record=fact_check_record,
        det_checks=det,
        ai_used=ai_used,
    )

    # 汇总确定性硬伤进入 must_fix / top_issues
    if det["forbidden_hits"]:
        msg = f"含违规收益承诺或荐股表达（{'、'.join(det['forbidden_hits'])}），发布前必须删除"
        if msg not in must_fix:
            must_fix.insert(0, msg)
    if det["typo_hits"]:
        t_msg = "存在疑似错别字：" + "、".join(f"「{t['wrong']}→{t['suggest']}」" for t in det["typo_hits"][:4])
        if t_msg not in must_fix:
            must_fix.append(t_msg)
    if card["fact_accuracy_capped"] and card["fact_cap_reason"] not in top_issues:
        top_issues.insert(0, card["fact_cap_reason"])
    if not top_issues:
        # 自动提取扣分最多的两个维度问题
        sorted_low = sorted(card["score_details"], key=lambda d: d["raw_score_100"])
        for d in sorted_low[:2]:
            if d["issues"]:
                top_issues.append(f"【{d['dimension_label']}】{d['issues'][0]}")

    if not summary:
        summary = (
            f"100分制内部辅助综合得分 {card['overall_score']:.1f} 分（可信度：{card['confidence_level']}）。"
            + (f"重点问题：{top_issues[0]}" if top_issues else "整体结构较完整，发布前请复核关键事实出处。")
        )

    return {
        **card,
        "summary": summary,
        "top_issues": top_issues,
        "strengths": strengths or [f"【{d['dimension_label']}】表现稳健（{d['score']}/{d['max_score']}分）" for d in card["score_details"] if d["raw_score_100"] >= 80][:3],
        "must_fix": must_fix,
        "suggestions": suggestions,
        "deterministic": det,
        "provider_name": provider_name,
        "model_name": model_name,
        "prompt_name": pname,
        "prompt_version": pver,
        "ai_used": ai_used,
        "error_message": ai_error,
    }
