"""阶段四模块九 & 模块十：逻辑与可读性诊断（含6类常见财经谬误）+ 共情与读者价值诊断服务。"""

from __future__ import annotations

import re
from typing import Any

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import ai_json, prompts, quality_preference_service, quality_scoring_service

SYSTEM_PROMPT = (
    "你是资深财经逻辑审校与大众专栏主编。严查财经因果谬误与阅读障碍，客观克制评估读者感受（不把推测包装成事实），只输出合法 JSON。"
)

# 6类典型财经逻辑谬误确定性规则探测器
_FINANCE_FALLACY_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "将相关性当成因果关系",
        re.compile(r"(?:因为|由于|受)[^。！？]{2,25}(?:股价大涨|涨停|连板)[^。！？]{0,20}(?:说明|证明|因此基本面)"),
        "二级市场单日涨跌受资金情绪影响极大，不能倒果为因当作基本面改善的证据；建议改为分别陈述事件进展与市场反应。",
    ),
    (
        "将行业增长等同于公司业绩增长",
        re.compile(r"(?:行业|市场规模|需求)[^。！？]{1,22}(?:高增|爆发|翻倍|大涨)[^。！？]{0,18}(?:所有|相关|概念股|必将带动全行业公司)[^。！？]{0,18}(?:大赚|业绩爆发|利润高增|受益)"),
        "行业蛋糕变大不等于每家企业都能分到利润，需补充竞争格局、产能良率与议价权分化分析。",
    ),
    (
        "将市场传闻当成确定事实",
        re.compile(r"(?:据传|传闻|网传|小作文称)[^。！？]{2,35}(?:因此确定|毫无疑问将|必将贡献|已经锁定)"),
        "未经公告证实的市场传闻严禁作为确定性业绩推演前提，应明确标注『传闻尚未获公司公告证实』。",
    ),
    (
        "将短期价格变化当成长期产业趋势",
        re.compile(r"(?:本周|近几日|连续三天|短期报价)[^。！？]{1,20}(?:反弹|跳涨|大涨)[^。！？]{0,15}(?:彻底反转|开启十年长牛|长期趋势确立)"),
        "短期现货或股价波动可能源于渠道补库或事件扰动，不宜直接外推为长期产业周期反转。",
    ),
    (
        "将技术突破直接等同于商业化成功",
        re.compile(r"(?:实验室|样品|原型机|技术突破|跑通Demo)[^。！？]{1,25}(?:马上贡献巨额利润|立即大规模替代|商业化已无悬念)"),
        "从实验室技术突破到良率过关、成本下降与客户批量采购通常有漫长周期，需补充量产验证节奏与成本门槛。",
    ),
    (
        "将概念关联等同于实际订单",
        re.compile(r"(?:属于|身为|作为)[^。！？]{1,18}概念股[^。！？]{0,18}(?:必然拿到订单|直接斩获大单|订单无忧)"),
        "概念板块分类不代表真实供应链身份与在手订单，必须核查实际主营占比与客户认证情况。",
    ),
]

_ANXIETY_PHRASES = (
    "不买就会被时代抛弃",
    "普通人彻底没机会了",
    "再不上车就阶层滑落",
    "注定沦为韭菜",
    "不看懂就等着返贫",
)

_CHICKEN_SOUP_PHRASES = (
    "只要坚持就一定能财富自由",
    "做时间的朋友终会暴富",
    "心若向阳无畏涨跌",
    "熬过黑夜就是万丈光芒",
)


# ==================== 模块九：逻辑与可读性诊断 ====================


def run_logic_and_readability_check(
    article: dict,
    *,
    allow_ai: bool = True,
    client=None,
    persist: bool = True,
) -> dict[str, Any]:
    """执行逻辑严密性、可读性指标与 6 类财经逻辑谬误检查，输出问题段落与推荐重写版本。"""
    content = (article.get("content") or "").strip()
    atype = article.get("article_type") or "viewpoint_micro"
    det = quality_scoring_service.run_deterministic_text_checks(article["title"], content, atype)
    paras = quality_scoring_service.split_paragraphs(content)

    det_issues: list[dict[str, Any]] = []
    det_fallacies: list[dict[str, Any]] = []

    for p_idx, p in enumerate(paras, 1):
        for f_type, pat, exp in _FINANCE_FALLACY_PATTERNS:
            m = pat.search(p)
            if m:
                det_fallacies.append(
                    {
                        "fallacy_type": f_type,
                        "paragraph_index": p_idx,
                        "excerpt": m.group(0),
                        "explanation": exp,
                    }
                )
                det_issues.append(
                    {
                        "paragraph_index": p_idx,
                        "issue_category": f"财经逻辑漏洞：{f_type}",
                        "excerpt": p[:95],
                        "reason": exp,
                        "suggestion": "拆开客观现象与推演条件，补齐中间约束条件",
                        "recommended_rewrite": f"（建议改写思路）在阐述「{m.group(0)[:18]}…」时，补充：这一变化能否真正落地，还取决于企业实际产能良率、订单兑现比例与后续财报验证。",
                    }
                )

    for lp in det["long_paragraphs"]:
        p_i = lp["paragraph_index"]
        raw_p = paras[p_i - 1]
        mid = len(raw_p) // 2
        split_pos = raw_p.find("。", mid - 30)
        rewrite_demo = (
            raw_p[: split_pos + 1] + "\n\n" + raw_p[split_pos + 1 :].lstrip()
            if split_pos != -1
            else raw_p
        )
        det_issues.append(
            {
                "paragraph_index": p_i,
                "issue_category": "段落冗长影响可读性",
                "excerpt": lp["excerpt"] + "…",
                "reason": f"单段长达 {lp['length']} 字，信息密集缺乏呼吸感",
                "suggestion": "按『事实层』与『分析层』拆分为两个短自然段",
                "recommended_rewrite": rewrite_demo,
            }
        )

    for dup in det["duplicate_sentences"]:
        p_i = next((i for i, p in enumerate(paras, 1) if dup in p), 1)
        det_issues.append(
            {
                "paragraph_index": p_i,
                "issue_category": "重复表达",
                "excerpt": dup[:80],
                "reason": "同一句话在文中重复出现，拖慢论证节奏",
                "suggestion": "删去重复句，合并同类论点",
                "recommended_rewrite": "（直接删去第二次重复出现的该句即可）",
            }
        )

    # 检测结论先行但缺乏因果支撑（含强烈断语但全文无『因为/由于/数据/对比』）
    if any(w in content for w in ("必然", "毫无疑问", "绝对会", "注定")) and not any(
        w in content for w in ("因为", "由于", "原因在于", "数据显示", "对比")
    ):
        det_issues.append(
            {
                "paragraph_index": 1,
                "issue_category": "结论先行但缺乏论证",
                "excerpt": paras[0][:90] if paras else content[:90],
                "reason": "使用了绝对化判断词，但后文缺少支撑该结论的事实依据或因果链条",
                "suggestion": "将绝对化断语改为有前提条件的推演，并补充至少两条事实/数据论据",
                "recommended_rewrite": "将『必然/绝对会……』改为『若后续供需缺口与订单转化如期兑现，相关环节有望……』",
            }
        )

    readability_metrics = {
        "paragraph_count": len(paras),
        "avg_paragraph_chars": round(sum(len(p) for p in paras) / max(1, len(paras)), 1),
        "long_paragraph_count": len(det["long_paragraphs"]),
        "long_sentence_count": len(det["long_sentences"]),
        "duplicate_sentence_count": len(det["duplicate_sentences"]),
    }

    pname = "p4_logic_check"
    pver = prompts.prompt_version(pname)
    provider_name = "deterministic"
    model_name = "logic_rule_v4"
    ai_error = ""
    parsed: dict[str, Any] = {}

    if allow_ai:
        rendered = prompts.render_prompt(
            pname,
            {
                "article_title": article["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(content[:7000]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="logic_check",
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

    ai_issues = parsed.get("logic_issues") if isinstance(parsed.get("logic_issues"), list) else []
    ai_fallacies = parsed.get("finance_fallacies") if isinstance(parsed.get("finance_fallacies"), list) else []
    merged_issues = [*det_issues, *[x for x in ai_issues if isinstance(x, dict)]]
    merged_fallacies = [*det_fallacies, *[x for x in ai_fallacies if isinstance(x, dict)]]

    default_logic = max(42.0, 86.0 - len(merged_fallacies) * 14.0 - len(det_issues) * 6.0)
    default_read = max(48.0, 88.0 - len(det["long_paragraphs"]) * 7.0 - len(det["long_sentences"]) * 4.0)
    logic_score = round(float(parsed.get("logic_score_100", default_logic)), 1)
    if merged_fallacies and logic_score > 65.0:
        logic_score = 62.0
    read_score = round(float(parsed.get("readability_score_100", default_read)), 1)

    summary = str(parsed.get("summary") or "").strip()
    if not summary:
        summary = f"逻辑得分 {logic_score} 分，可读性得分 {read_score} 分；发现逻辑/可读性问题 {len(merged_issues)} 处（其中典型财经逻辑谬误 {len(merged_fallacies)} 处）。"

    ver_row = quality_repo.get_current_version_row(article["id"])
    ver_id = int(ver_row["id"]) if ver_row else None
    if persist:
        return quality_repo.save_logic_record(
            generated_article_id=article["id"],
            article_version_id=ver_id,
            article_version_no=int(article.get("version_no") or 1),
            logic_score=logic_score,
            readability_score=read_score,
            summary=summary,
            issues=merged_issues[:15],
            finance_fallacies=merged_fallacies[:10],
            readability_metrics=readability_metrics,
            provider_name=provider_name,
            model_name=model_name,
            prompt_name=pname,
            prompt_version=pver,
            error_message=ai_error,
        )
    return {
        "logic_score": logic_score,
        "readability_score": read_score,
        "summary": summary,
        "issues": merged_issues[:15],
        "finance_fallacies": merged_fallacies[:10],
        "readability_metrics": readability_metrics,
    }


# ==================== 模块十：共情与读者价值诊断 ====================


def run_empathy_and_reader_value_check(
    article: dict,
    *,
    allow_ai: bool = True,
    client=None,
) -> dict[str, Any]:
    """针对观点型与共情型微头条评估普通读者代入感、反煽情鸡汤与反焦虑表达。"""
    content = (article.get("content") or "").strip()
    paras = quality_scoring_service.split_paragraphs(content)

    has_anxiety = any(ap in content for ap in _ANXIETY_PHRASES)
    has_soup = any(sp in content for sp in _CHICKEN_SOUP_PHRASES)
    has_fake_story = any(fp in content for fp in ("我有个朋友", "我认识一位老股民", "我表哥去年", "我邻居阿姨"))
    life_tokens = ("普通人", "投资者", "家庭", "生活", "日常", "工资", "消费", "账户", "存款", "心态", "工作", "成本")
    resonant_paras: list[dict[str, Any]] = []
    weak_paras: list[dict[str, Any]] = []

    for idx, p in enumerate(paras, 1):
        if any(t in p for t in life_tokens) and not any(ap in p for ap in _ANXIETY_PHRASES):
            resonant_paras.append({"paragraph_index": idx, "excerpt": p[:72], "why": "结合了普通投资者或日常生活的真实决策场景"})
        elif any(ap in p for ap in (*_ANXIETY_PHRASES, *_CHICKEN_SOUP_PHRASES)) or has_fake_story:
            weak_paras.append({"paragraph_index": idx, "excerpt": p[:72], "issue": "存在贩卖焦虑、空洞鸡汤或疑似编造身边人物故事的问题"})

    det_checks = {
        "understandable_entry": len(paras[0]) <= 120 if paras else False,
        "connected_to_real_life": len(resonant_paras) >= 1,
        "genuine_emotion": not has_soup and not has_fake_story,
        "forced_sensationalism": has_fake_story,
        "empty_chicken_soup": has_soup,
        "provokes_thought": any(w in content for w in ("边界", "平衡", "算清", "逻辑", "选择", "长期")),
        "respects_diverse_views": not has_anxiety,
        "manufactures_anxiety": has_anxiety,
    }

    pname = "p4_empathy_check"
    pver = prompts.prompt_version(pname)
    provider_name = "deterministic"
    model_name = "empathy_rule_v4"
    ai_error = ""
    parsed: dict[str, Any] = {}

    if allow_ai:
        rendered = prompts.render_prompt(
            pname,
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(article.get("article_type", ""), "财经文章"),
                "preference_block": quality_preference_service.build_quality_preference_prompt_block(),
                "article_title": article["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(content[:6500]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="empathy_check",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=2200,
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
    if has_anxiety:
        checks["manufactures_anxiety"] = True
    if has_soup:
        checks["empty_chicken_soup"] = True

    default_emp = 78.0 + (6.0 if resonant_paras else -8.0) - (18.0 if has_anxiety else 0.0) - (14.0 if has_soup or has_fake_story else 0.0)
    emp_score = round(max(35.0, min(92.0, float(parsed.get("empathy_score_100", default_emp)))), 1)

    return {
        "empathy_score_100": emp_score,
        "disclaimer": "读者情绪与共鸣评估仅为编辑视角辅助参考，不代表确定性的受众心理事实。",
        "checks": checks,
        "likely_reader_feelings": parsed.get("likely_reader_feelings")
        if isinstance(parsed.get("likely_reader_feelings"), list) and parsed.get("likely_reader_feelings")
        else (
            ["可能对制造焦虑或极端措辞产生抵触感（仅供参考）"]
            if has_anxiety
            else ["对贴近真实账户与家庭资产管理的内容较易产生理性共鸣（仅供参考）"]
        ),
        "resonant_paragraphs": parsed.get("resonant_paragraphs") if isinstance(parsed.get("resonant_paragraphs"), list) and parsed.get("resonant_paragraphs") else resonant_paras[:4],
        "weak_empathy_paragraphs": parsed.get("weak_empathy_paragraphs") if isinstance(parsed.get("weak_empathy_paragraphs"), list) and parsed.get("weak_empathy_paragraphs") else weak_paras[:4],
        "improvement_points": parsed.get("improvement_points")
        if isinstance(parsed.get("improvement_points"), list) and parsed.get("improvement_points")
        else [
            "从普通投资者真实的仓位管理、家庭现金流或消费体感切入，避免居高临下说教",
            "删去制造恐慌或空洞励志鸡汤的句子，用真实生活账本替代",
        ],
        "recommended_expressions": parsed.get("recommended_expressions")
        if isinstance(parsed.get("recommended_expressions"), list) and parsed.get("recommended_expressions")
        else ["把『不看懂就会被时代抛弃』改为『看懂这一轮产业变化的成本与周期，能帮我们在决策时少走弯路』"],
        "provider_name": provider_name,
        "model_name": model_name,
        "error_message": ai_error,
    }
