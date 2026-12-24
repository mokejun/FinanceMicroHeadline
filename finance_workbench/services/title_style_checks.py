"""阶段四模块六 & 模块七：标题与开头质量诊断 + AI腔与模板化表达诊断及一键替换服务。

重要准则：
1. 标题优化严守事实，禁止标题党、虚假数字与文不对题；每次提供 5 个优化标题及理由、3 个替代开头。
2. AI腔检查属于写作风格诊断，绝不因为某个词偶然出现一次就武断判定整篇有问题，绝不虚构任何『AI生成概率』。
3. 一键替换生成新版本（article_versions），保留修改前原稿。
"""

from __future__ import annotations

import re
from typing import Any

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import ai_json, prompts, quality_scoring_service, title_opening_optimizer

SYSTEM_PROMPT = (
    "你是资深中文财经编辑与母语表达审校专家。尊重原文事实边界，拒绝标题党和生硬模板套话，严格只输出合法 JSON。"
)

AI_STYLE_DISCLAIMER = (
    "本检查属于写作风格与表达自然度诊断，不是能够证明文章是否由 AI 生成的技术检测，系统绝不虚构『AI生成概率』。"
)

_BUILTIN_STYLE_PHRASES: dict[str, str] = {
    "真正值得思考的是": "更关键的问题是",
    "值得关注的是": "具体来看",
    "不容忽视的是": "同时需要留意",
}

_FORMULAIC_OPENINGS = (
    "在当今",
    "随着经济的发展",
    "随着科技的飞速发展",
    "众所周知",
    "近段时间以来，市场上",
    "在这个充满变数的时代",
)

_COOKIE_CUTTER_ENDINGS = (
    "你怎么看",
    "欢迎在评论区留言",
    "让我们拭目以待",
    "时间会给出答案",
    "大家觉得呢",
    "对此你有什么看法",
)

_TRANSITION_WORDS = ("然而", "不过", "此外", "与此同时", "反观", "换言之", "由此可见", "正因如此")


def _fallback_five_titles(title: str, content: str, core_view: str, industry: str) -> list[dict[str, str]]:
    paras = quality_scoring_service.split_paragraphs(content)
    seed = (core_view or (paras[0][:28] if paras else title) or "核心产业变化").rstrip("。！？")
    ind_prefix = f"{industry}观察：" if industry and industry not in seed else ""
    base_clean = re.sub(r"[！!？?]+", "", title).strip() or seed[:20]
    return [
        {
            "style": "观点型",
            "title": f"{ind_prefix}{seed[:24]}，关键看真实利润兑现",
            "reason": "直接点明核心判断，避免空泛词汇，信息指向明确",
        },
        {
            "style": "信息差型",
            "title": f"读懂「{base_clean[:16]}」背后的账本：多数人忽略了两个约束条件",
            "reason": "突出公开消息背后的成本与兑现边界，提供有效预期差",
        },
        {
            "style": "产业分析型",
            "title": f"从上下游传导看{base_clean[:16]}：谁有定价权，谁在赚辛苦钱",
            "reason": "聚焦产业链利润分配，吸引关注基本面的读者",
        },
        {
            "style": "适度悬念型",
            "title": f"热闹的{base_clean[:15]}背后，为什么真正受益的环节其实很集中？",
            "reason": "用理性业务问题引发阅读兴趣，不夸大事实、不标题党",
        },
        {
            "style": "共鸣切入型",
            "title": f"面对{base_clean[:15]}的消息刷屏，普通投资者先算清这笔明白账",
            "reason": "贴近普通读者决策视角，克制平实，不制造虚假紧迫感",
        },
    ]


def _fallback_three_openings(title: str, content: str, core_view: str) -> list[dict[str, str]]:
    paras = quality_scoring_service.split_paragraphs(content)
    first = paras[0] if paras else title
    vp = (core_view or "行业需求增长并不等于所有相关公司都能兑现利润").rstrip("。")
    return [
        {
            "style": "event",
            "style_label": "事件切入型",
            "text": f"{first[:65].rstrip('。')}。拨开表层消息的热度，真正决定后续走向的其实是底层的商业账本。",
            "reason": "首句直接交代真实事件核心，省去寒暄铺垫并迅速引出分析主线",
        },
        {
            "style": "viewpoint",
            "style_label": "观点切入型",
            "text": f"先说一个明确判断：{vp}。把这次事件的细节拆开看，背后的分化逻辑非常清晰。",
            "reason": "开门见山亮出独立观点，建立鲜明的阅读预期",
        },
        {
            "style": "contrast_empathy",
            "style_label": "反差或共情型",
            "text": f"每次市场出现新催化，盘面最热闹的往往是概念标签，但最终留在财报里的利润却只流向少数卡位环节。",
            "reason": "从普遍认知反差切入，自然引发投资者共鸣且不编造任何人物故事",
        },
    ]


# ==================== 模块六：标题与开头诊断 ====================


def run_title_and_opening_diagnosis(
    article: dict,
    *,
    fact_text: str = "",
    allow_ai: bool = True,
    client=None,
) -> dict[str, Any]:
    """同时执行 10 项标题检查（+5个优化标题）与 6 项开头检查（+3个替代开头）。"""
    atype = article.get("article_type") or "viewpoint_micro"
    rules = quality_repo.get_effective_rules(atype)
    title_rules = rules["common"].get("title_rules") or {}

    cur_title = (article.get("title") or "").strip()
    content = (article.get("content") or "").strip()
    paras = quality_scoring_service.split_paragraphs(content)
    first_para = paras[0] if paras else ""

    t_warns = title_opening_optimizer.check_title_compliance(cur_title, content, fact_text)
    has_clickbait = any(cb in cur_title for cb in (title_rules.get("forbid_clickbait_words") or [])) or bool(t_warns)
    has_buzz = any(bz in cur_title for bz in (title_rules.get("vague_buzzwords") or []))
    too_plain = len(cur_title) < int(title_rules.get("min_length", 10)) or cur_title in ("外部初稿诊断", "未命名草稿")

    det_title_checks = {
        "is_clear": len(cur_title) >= 8 and not has_buzz,
        "has_info_value": len(cur_title) >= 12 and not too_plain,
        "expresses_core_view": any(w in cur_title for w in ("：", "背后", "关键", "转向", "分化", "不等于", "为什么", "逻辑")),
        "is_attractive": 12 <= len(cur_title) <= 34 and not too_plain,
        "has_curiosity_gap": "？" in cur_title or "背后" in cur_title or "不等于" in cur_title,
        "matches_content": any(tok in content for tok in re.findall(r"[\u4e00-\u9fff]{2,5}", cur_title)[:4]) if cur_title else False,
        "is_exaggerated": has_clickbait,
        "is_clickbait": has_clickbait,
        "is_too_plain": too_plain,
        "uses_vague_buzzwords": has_buzz,
    }

    slow_preamble = any(first_para.startswith(fp) for fp in _FORMULAIC_OPENINGS) or len(first_para) > 150
    det_opening_checks = {
        "fast_to_topic": bool(first_para) and not slow_preamble,
        "has_useless_preamble": slow_preamble,
        "real_event_entry": bool(re.search(r"\d+|公告|披露|政策|市场|行业|公司", first_para)),
        "valuable_judgment": any(w in first_para for w in ("但", "然而", "不等于", "关键", "并非", "真正")),
        "reason_to_read_on": len(first_para) >= 18 and not slow_preamble,
        "smooth_transition": len(paras) >= 2,
    }

    parsed_title: dict[str, Any] = {}
    parsed_open: dict[str, Any] = {}
    provider_name = "deterministic"
    model_name = "title_opening_rule_v4"
    ai_errors: list[str] = []

    if allow_ai:
        rendered_t = prompts.render_prompt(
            "p4_title_review",
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(atype, atype),
                "title_rules_block": f"建议字数 {title_rules.get('min_length', 10)}—{title_rules.get('max_length', 36)} 字；禁用夸张词与虚假数字",
                "article_title": cur_title,
                "article_content": content[:5500],
            },
        )
        try:
            meta_t = ai_json.call_json_with_meta(
                purpose="title_review",
                prompt_name="p4_title_review",
                prompt=rendered_t,
                system=SYSTEM_PROMPT,
                max_tokens=2200,
                expect=dict,
                client=client,
            )
            parsed_title = meta_t["parsed"]
            provider_name = meta_t["provider"]
            model_name = meta_t["model"]
        except Exception as exc:  # noqa: BLE001
            ai_errors.append(f"title_review: {exc}")

        rendered_o = prompts.render_prompt(
            "p4_opening_review",
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(atype, atype),
                "article_title": cur_title,
                "first_paragraph": first_para or "（无首段）",
                "article_content": content[:5000],
            },
        )
        try:
            meta_o = ai_json.call_json_with_meta(
                purpose="opening_review",
                prompt_name="p4_opening_review",
                prompt=rendered_o,
                system=SYSTEM_PROMPT,
                max_tokens=2200,
                expect=dict,
                client=client,
            )
            parsed_open = meta_o["parsed"]
            provider_name = meta_o["provider"]
            model_name = meta_o["model"]
        except Exception as exc:  # noqa: BLE001
            ai_errors.append(f"opening_review: {exc}")

    # 合并标题检查
    t_checks = det_title_checks.copy()
    if isinstance(parsed_title.get("checks"), dict):
        for k in t_checks:
            if k in parsed_title["checks"]:
                t_checks[k] = bool(parsed_title["checks"][k])
    if has_clickbait:
        t_checks["is_clickbait"] = True
        t_checks["is_exaggerated"] = True

    pos_t = sum(1 for k in ("is_clear", "has_info_value", "expresses_core_view", "is_attractive", "matches_content") if t_checks[k])
    neg_t = sum(1 for k in ("is_exaggerated", "is_clickbait", "is_too_plain", "uses_vague_buzzwords") if t_checks[k])
    default_t_score = max(35.0, min(92.0, 52.0 + pos_t * 8.0 - neg_t * 12.0))
    t_score = round(float(parsed_title.get("title_score_100", default_t_score)), 1)
    if has_clickbait and t_score > 58.0:
        t_score = 58.0

    raw_opt_titles = parsed_title.get("optimized_titles") if isinstance(parsed_title.get("optimized_titles"), list) else []
    opt_titles: list[dict[str, Any]] = []
    for item in raw_opt_titles:
        if isinstance(item, dict) and str(item.get("title") or "").strip():
            cand_t = str(item["title"]).strip()
            warns = title_opening_optimizer.check_title_compliance(cand_t, content, fact_text)
            opt_titles.append(
                {
                    "style": str(item.get("style") or "观点型").strip(),
                    "title": cand_t,
                    "reason": str(item.get("reason") or "紧扣正文核心观点与事实增量").strip(),
                    "compliance_warnings": warns,
                }
            )
    if len(opt_titles) < 5:
        for fb in _fallback_five_titles(cur_title, content, article.get("core_viewpoint") or "", article.get("industry") or ""):
            if len(opt_titles) >= 5:
                break
            opt_titles.append({**fb, "compliance_warnings": []})

    # 持久化候选标题到 article_titles 方便一键选用
    saved_titles = writing_studio_repo.save_title_items(
        project_id=article.get("project_id"),
        generated_article_id=article["id"],
        item_kind="title",
        items=[
            {
                "style_type": t["style"],
                "content": t["title"],
                "attraction_point": t["reason"],
                "applicable_style": atype,
                "potential_issue": "；".join(t["compliance_warnings"]),
                "compliance_warnings": t["compliance_warnings"],
            }
            for t in opt_titles[:6]
        ],
        provider_name=provider_name,
        model_name=model_name,
        prompt_name="p4_title_review",
        prompt_version=prompts.prompt_version("p4_title_review"),
    )

    # 合并开头检查
    o_checks = det_opening_checks.copy()
    if isinstance(parsed_open.get("checks"), dict):
        for k in o_checks:
            if k in parsed_open["checks"]:
                o_checks[k] = bool(parsed_open["checks"][k])
    pos_o = sum(1 for k in ("fast_to_topic", "real_event_entry", "valuable_judgment", "reason_to_read_on", "smooth_transition") if o_checks[k])
    default_o_score = max(40.0, min(92.0, 48.0 + pos_o * 8.5 - (14.0 if o_checks["has_useless_preamble"] else 0.0)))
    o_score = round(float(parsed_open.get("opening_score_100", default_o_score)), 1)

    raw_openings = parsed_open.get("alternative_openings") if isinstance(parsed_open.get("alternative_openings"), list) else []
    alt_openings: list[dict[str, Any]] = []
    for item in raw_openings:
        if isinstance(item, dict) and str(item.get("text") or "").strip():
            txt = str(item["text"]).strip()
            warns = title_opening_optimizer.check_opening_compliance(txt)
            alt_openings.append(
                {
                    "style": str(item.get("style") or "event"),
                    "style_label": str(item.get("style_label") or "切入优化"),
                    "text": txt,
                    "reason": str(item.get("reason") or "直奔主题，砍掉无效铺垫"),
                    "compliance_warnings": warns,
                }
            )
    if len(alt_openings) < 3:
        for fb in _fallback_three_openings(cur_title, content, article.get("core_viewpoint") or ""):
            if len(alt_openings) >= 3:
                break
            alt_openings.append({**fb, "compliance_warnings": []})

    saved_openings = writing_studio_repo.save_title_items(
        project_id=article.get("project_id"),
        generated_article_id=article["id"],
        item_kind="opening",
        items=[
            {
                "style_type": o["style_label"],
                "content": o["text"],
                "attraction_point": o["reason"],
                "applicable_style": atype,
                "potential_issue": "；".join(o["compliance_warnings"]),
                "compliance_warnings": o["compliance_warnings"],
            }
            for o in alt_openings[:4]
        ],
        provider_name=provider_name,
        model_name=model_name,
        prompt_name="p4_opening_review",
        prompt_version=prompts.prompt_version("p4_opening_review"),
    )

    t_issues = list(parsed_title.get("issues") or []) if isinstance(parsed_title.get("issues"), list) else []
    for w in t_warns:
        if w not in t_issues:
            t_issues.insert(0, w)
    if too_plain and not t_issues:
        t_issues.append("当前标题偏平淡，缺少明确观点或核心冲突信息")

    o_issues = list(parsed_open.get("issues") or []) if isinstance(parsed_open.get("issues"), list) else []
    if o_checks["has_useless_preamble"] and not o_issues:
        o_issues.append("第一段存在时代背景寒暄或过长铺垫，未能快速切入核心事件")

    return {
        "title_review": {
            "title_score_100": t_score,
            "current_title": cur_title,
            "checks": t_checks,
            "strengths": parsed_title.get("strengths") or (["标题与正文主题一致"] if t_checks["matches_content"] else []),
            "issues": t_issues,
            "optimized_titles": opt_titles[:5],
            "saved_title_ids": [x["id"] for x in saved_titles],
        },
        "opening_review": {
            "opening_score_100": o_score,
            "first_paragraph": first_para,
            "checks": o_checks,
            "strengths": parsed_open.get("strengths") or (["首段直接进入正题"] if o_checks["fast_to_topic"] else []),
            "issues": o_issues,
            "alternative_openings": alt_openings[:3],
            "saved_opening_ids": [x["id"] for x in saved_openings],
        },
        "provider_name": provider_name,
        "model_name": model_name,
        "error_message": "；".join(ai_errors),
    }


# ==================== 模块七：AI腔与模板化表达诊断 + 一键替换 ====================


def run_ai_style_expression_check(
    article: dict,
    *,
    allow_ai: bool = True,
    client=None,
    persist: bool = True,
) -> dict[str, Any]:
    """执行 10 项 AI 腔与模板化表达检查，结合个人黑名单定位具体段落并生成自然替代表达。"""
    content = (article.get("content") or "").strip()
    paras = quality_scoring_service.split_paragraphs(content)
    first_para = paras[0] if paras else ""
    last_para = paras[-1] if paras else ""

    rules = quality_repo.get_effective_rules(article.get("article_type") or "viewpoint_micro")
    bl = dict(rules["common"].get("ai_style_blacklist") or {})
    reps_map: dict[str, str] = dict(bl.get("replacements") or {})
    # 内置补充：需求点名的高频套话。已迁移过的旧库配置里可能没有，这里并入检查（单次出现仍按克制原则判低风险）。
    bl["sentence_patterns"] = list(bl.get("sentence_patterns") or [])
    for expr, rep in _BUILTIN_STYLE_PHRASES.items():
        if expr not in bl["sentence_patterns"] and expr not in (bl.get("words") or []):
            bl["sentence_patterns"].append(expr)
        reps_map.setdefault(expr, rep)

    blacklist_hits: list[dict[str, Any]] = []
    det_issues: list[dict[str, Any]] = []
    total_hit_instances = 0

    for cat_key, cat_label in (("words", "空泛/套话词"), ("sentence_patterns", "固定模板句式")):
        for expr in bl.get(cat_key) or []:
            if not expr or expr not in content:
                continue
            cnt = content.count(expr)
            total_hit_instances += cnt
            p_indices = [i for i, p in enumerate(paras, 1) if expr in p]
            rep_val = reps_map.get(expr, "（建议结合具体语境删去该套话，直陈事实或判断）")
            blacklist_hits.append(
                {
                    "category": cat_key,
                    "category_label": cat_label,
                    "expression": expr,
                    "count": cnt,
                    "paragraph_indices": p_indices,
                    "natural_replacement": rep_val,
                }
            )
            for p_i in p_indices:
                det_issues.append(
                    {
                        "paragraph_index": p_i,
                        "issue_type": cat_label,
                        "original_span": expr,
                        "reason": f"命中个人/系统模板表达黑名单（全文出现 {cnt} 次）",
                        "natural_replacement": rep_val if not rep_val.startswith("（") else "",
                    }
                )

    # 检测排比句滥用（例如连续出现 3 个以上『无论是……还是……』『越是……越是……』『既要……又要……还要……』）
    parallel_patterns = [
        r"不仅[^。！？]{2,30}而且[^。！？]{2,30}更[^。！？]{2,35}",
        r"既要[^。！？]{2,25}又要[^。！？]{2,25}还要[^。！？]{2,30}",
    ]
    over_parallel = False
    for p_idx, p in enumerate(paras, 1):
        for pat in parallel_patterns:
            m = re.search(pat, p)
            if m:
                over_parallel = True
                total_hit_instances += 2
                det_issues.append(
                    {
                        "paragraph_index": p_idx,
                        "issue_type": "排比句式生硬",
                        "original_span": m.group(0),
                        "reason": "三连排比工整度过高，容易显得像公文或机器排比腔",
                        "natural_replacement": "拆成两句平实短句，只保留最核心的一层递进",
                    }
                )

    formulaic_open = any(first_para.startswith(fp) for fp in _FORMULAIC_OPENINGS)
    if formulaic_open:
        total_hit_instances += 2
        det_issues.append(
            {
                "paragraph_index": 1,
                "issue_type": "套路化开头",
                "original_span": first_para[:36],
                "reason": "使用宏大时代背景套话开篇，缺乏具体事件切入",
                "natural_replacement": "",
            }
        )

    cookie_end = any(ce in last_para for ce in _COOKIE_CUTTER_ENDINGS)
    if cookie_end:
        total_hit_instances += 2
        matched_ce = next(ce for ce in _COOKIE_CUTTER_ENDINGS if ce in last_para)
        det_issues.append(
            {
                "paragraph_index": len(paras),
                "issue_type": "千篇一律反问/展望结尾",
                "original_span": matched_ce,
                "reason": "使用套路化互动索评或空洞展望收尾",
                "natural_replacement": reps_map.get(matched_ce, ""),
            }
        )

    transition_cnt = sum(content.count(tw) for tw in _TRANSITION_WORDS)
    excessive_trans = transition_cnt >= max(5, len(paras) * 2)
    meaningless_sub = bool(re.findall(r"(?:^|\n)#+\s*(?:引言|背景|分析|总结|结语)\s*(?:\n|$)", content))

    det_ten = {
        "formulaic_opening": formulaic_open,
        "hollow_summaries": any(w in content for w in ("总而言之", "综上所述", "归根结底")),
        "repetitive_sentence_patterns": any(h["count"] >= 2 for h in blacklist_hits),
        "overused_parallelism": over_parallel,
        "excessive_transitions": excessive_trans,
        "vague_cliches": any(w in content for w in ("值得关注", "不容忽视", "毋庸置疑")),
        "fixed_think_phrases": any(w in content for w in ("真正值得关注的是", "真正值得思考的是", "这才是最值得思考的地方")),
        "meaningless_subheadings": meaningless_sub,
        "cookie_cutter_ending": cookie_end,
        "correct_but_empty_sentences": any(w in content for w in ("机遇与挑战并存", "是一把双刃剑", "在波澜壮阔的")),
    }

    pname = "p4_ai_style_check"
    pver = prompts.prompt_version(pname)
    provider_name = "deterministic"
    model_name = "style_rule_v4"
    ai_error = ""
    parsed: dict[str, Any] = {}

    if allow_ai:
        bl_summary = (
            "命中黑名单/套话："
            + "；".join(f"「{h['expression']}」(x{h['count']}, 段落{h['paragraph_indices']})" for h in blacklist_hits)
            if blacklist_hits
            else "未集中命中预设黑名单短语"
        )
        rendered = prompts.render_prompt(
            pname,
            {
                "blacklist_and_rule_hits": bl_summary,
                "article_title": article["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(content[:7000]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="ai_style_check",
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

    ten_checks = det_ten.copy()
    if isinstance(parsed.get("ten_checks"), dict):
        for k in ten_checks:
            if k in parsed["ten_checks"]:
                ten_checks[k] = bool(parsed["ten_checks"][k]) or det_ten[k]

    ai_issues = parsed.get("issues") if isinstance(parsed.get("issues"), list) else []
    merged_issues: list[dict[str, Any]] = []
    seen_spans: set[str] = set()
    for it in [*det_issues, *ai_issues]:
        if not isinstance(it, dict):
            continue
        span = str(it.get("original_span") or "").strip()
        if not span or span in seen_spans:
            continue
        seen_spans.add(span)
        merged_issues.append(
            {
                "paragraph_index": int(it.get("paragraph_index") or 1),
                "issue_type": str(it.get("issue_type") or "模板化表达"),
                "original_span": span,
                "reason": str(it.get("reason") or "存在套路化表达痕迹"),
                "natural_replacement": str(it.get("natural_replacement") or ""),
            }
        )

    # 关键克制原则：某个词偶然出现 1 次且无其他结构性套路，不得判定为高风险 AI 腔！
    ten_hit_cnt = sum(1 for v in ten_checks.values() if v)
    if total_hit_instances <= 1 and ten_hit_cnt <= 1:
        risk_level = "low"
        default_nat_score = 86.0 if total_hit_instances == 1 else 90.0
    elif total_hit_instances >= 4 or ten_hit_cnt >= 4:
        risk_level = "high"
        default_nat_score = max(42.0, 82.0 - total_hit_instances * 5.5)
    else:
        risk_level = "medium"
        default_nat_score = max(62.0, 84.0 - total_hit_instances * 4.5)

    nat_score = round(float(parsed.get("naturalness_score_100", default_nat_score)), 1)
    if risk_level == "high" and nat_score > 65.0:
        nat_score = 62.0
    elif risk_level == "low" and total_hit_instances <= 1 and nat_score < 78.0:
        nat_score = 82.0

    # 构建可直接一键替换的精确映射列表（仅收集在原文中真实存在的 span）
    actionable_replacements = [
        {
            "paragraph_index": it["paragraph_index"],
            "original_span": it["original_span"],
            "natural_replacement": it["natural_replacement"],
            "reason": it["reason"],
        }
        for it in merged_issues
        if it["original_span"] in content and (it["natural_replacement"] != it["original_span"])
    ]

    summary = str(parsed.get("summary") or "").strip()
    if not summary:
        if risk_level == "low":
            summary = "整体行文较自然平实（偶发单个过渡词不构成模板化问题）。"
        else:
            summary = f"检测到 {len(merged_issues)} 处固定句式、空洞过渡或模板收尾，建议用下方替代表达润色去套路。"

    ver_row = quality_repo.get_current_version_row(article["id"])
    ver_id = int(ver_row["id"]) if ver_row else None
    if persist:
        return quality_repo.save_expression_record(
            generated_article_id=article["id"],
            article_version_id=ver_id,
            article_version_no=int(article.get("version_no") or 1),
            naturalness_score=nat_score,
            style_risk_level=risk_level,
            disclaimer=AI_STYLE_DISCLAIMER,
            summary=summary,
            ten_checks=ten_checks,
            issues=merged_issues,
            blacklist_hits=blacklist_hits,
            replacements=actionable_replacements,
            provider_name=provider_name,
            model_name=model_name,
            prompt_name=pname,
            prompt_version=pver,
            error_message=ai_error,
        )
    return {
        "naturalness_score": nat_score,
        "style_risk_level": risk_level,
        "disclaimer": AI_STYLE_DISCLAIMER,
        "summary": summary,
        "ten_checks": ten_checks,
        "issues": merged_issues,
        "blacklist_hits": blacklist_hits,
        "replacements": actionable_replacements,
    }


def apply_expression_replacements(
    article_id: int,
    replacements: list[dict[str, str]],
) -> dict[str, Any]:
    """对文章一键应用选中的去 AI 腔/黑名单替换，生成新版本并保留修改前原稿。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ValueError(f"作品不存在：#{article_id}")
    new_body = art["content"]
    applied_cnt = 0
    for item in replacements:
        orig = str(item.get("original_span") or "")
        rep = str(item.get("natural_replacement") or "")
        if orig and orig in new_body and orig != rep:
            new_body = new_body.replace(orig, rep)
            applied_cnt += 1
    # 清理多余空标点或空行
    new_body = re.sub(r"\n{3,}", "\n\n", new_body).strip()
    if applied_cnt == 0 or new_body == art["content"]:
        return {"applied_count": 0, "article": art}

    from_ver = quality_repo.get_current_version_row(article_id)
    before_text = art["content"]
    updated = writing_studio_repo.append_article_version(
        article_id,
        content=new_body,
        change_type="ai_style_replace",
        optimization_action="reduce_ai_tone",
        change_note=f"一键替换 {applied_cnt} 处模板化/黑名单表达",
        mark_manual=True,
    )
    to_ver = quality_repo.get_current_version_row(article_id)
    quality_repo.save_optimization_record(
        generated_article_id=article_id,
        from_version_id=int(from_ver["id"]) if from_ver else None,
        to_version_id=int(to_ver["id"]) if to_ver else None,
        from_version_no=int(art.get("version_no") or 1),
        to_version_no=int(updated["version_no"]),
        optimization_mode="blacklist_one_click_replace",
        selected_actions=["reduce_ai_tone"],
        selected_issues=[f"替换 {r.get('original_span')} -> {r.get('natural_replacement')}" for r in replacements[:8]],
        target_paragraph_index=None,
        custom_requirement="一键替换模板化表达",
        before_title=art["title"],
        after_title=updated["title"],
        before_content=before_text,
        after_content=new_body,
        change_summary=f"完成 {applied_cnt} 处模板化表达替换，原稿已保存在历史版本链中",
        diff_summary={"replaced_items": applied_cnt},
        provider_name="deterministic",
        model_name="blacklist_replacer",
    )
    return {"applied_count": applied_cnt, "article": updated}
