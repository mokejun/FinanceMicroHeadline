"""阶段四模块十一：文章优化中心（15项定向优化操作 + 8种修复模式 + 段落定点重写 + 原稿保护与自动建新版本）。"""

from __future__ import annotations

import re
from typing import Any

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import (
    ai_json,
    fact_check_service,
    prompts,
    quality_diagnosis_engine,
    quality_preference_service,
    quality_scoring_service,
)

SYSTEM_PROMPT = (
    "你是严谨务实、文笔通透的资深中文财经主编。改稿首要原则是：全文必须紧扣同一件核心事件顺畅自然推进，像真人写给读者看的文章。"
    "若原稿混入了与核心主线无关的旁支简讯（如早报里的其他无关新闻），或结尾硬塞了无关事件的免责声明尾巴，直接删掉旁支，绝不要给无关内容打补丁；"
    "严禁捏造任何未在既有可靠事实素材中出现的数据、公告、客户或订单；去套话时必须结合上下文重写整句，严禁把过渡词生硬替换成『具体来看』导致前后断裂。"
    "观点文要保留并强化作者第一人称的判断（『我认为』『在我看来』等）和首段亮观点的结构，不要改回新闻通稿口吻。"
    "严格只输出合法 JSON。"
)

OPTIMIZATION_ACTIONS: dict[str, str] = {
    "strengthen_viewpoint": "1. 强化核心观点",
    "add_fact_support": "2. 增加事实支撑（仅限已有可靠素材）",
    "add_info_increment": "3. 增加信息增量",
    "add_industry_chain": "4. 增加产业链分析",
    "optimize_opening": "5. 优化文章开头",
    "optimize_title": "6. 优化标题",
    "improve_naturalness": "7. 提升表达自然度",
    "reduce_ai_tone": "8. 减少 AI 腔",
    "remove_duplicate_paragraphs": "9. 删除重复段落",
    "fix_logic_issues": "10. 修复逻辑问题",
    "add_reader_empathy": "11. 增加共情",
    "concise_article": "12. 精简文章",
    "expand_article": "13. 扩展文章",
    "rewrite_paragraph": "14. 重写指定段落",
    "full_article_optimize": "15. 整篇文章优化",
}

OPTIMIZATION_MODES: dict[str, str] = {
    "auto_fix_all": "自动修复所有诊断建议",
    "fact_only": "只修复事实与严谨性问题",
    "viewpoint_only": "只优化核心观点与分析深度",
    "opening_only": "只优化文章开头",
    "title_only": "只优化文章标题",
    "selected_issues": "手动勾选需要修复的问题",
    "paragraph_only": "定点重写指定段落",
    "custom": "按自定义要求专项优化",
}


def _deterministic_optimize(
    article: dict,
    *,
    actions: list[str],
    mode: str,
    target_paragraph_index: int | None,
    custom_instruction: str,
) -> tuple[str, str, list[str]]:
    """当未配置 AI API Key 或调用降级时，执行安全可靠的本地确定性规则优化。"""
    title = (article.get("title") or "").strip()
    content = (article.get("content") or "").strip()
    atype = article.get("article_type") or "viewpoint_micro"
    rules = quality_repo.get_effective_rules(atype)
    bl = rules["common"].get("ai_style_blacklist") or {}
    paras = quality_scoring_service.split_paragraphs(content)
    notes: list[str] = []

    if mode in ("auto_fix_all", "title_only") or "optimize_title" in actions or "full_article_optimize" in actions:
        for bad in ("震惊！", "刚刚！", "全网炸锅！", "史诗级", "重磅！"):
            if bad in title:
                title = title.replace(bad, "").strip()
                notes.append(f"标题移除了夸张词「{bad}」")
        for vague in ("赋能", "闭环", "抓手"):
            if vague in title:
                title = title.replace(vague, "落地")
                notes.append(f"标题将空泛词「{vague}」替换为平实表达")
        if len(title) < 10 and paras:
            core_hint = re.split(r"[，。！？；]", paras[0])[0][:18]
            title = f"{title}：{core_hint}背后的关键变量"[:28]
            notes.append("补充了具体切入点使标题更明确")

    if mode == "title_only":
        return title, content, notes or ["已完成标题平实化合规润色"]

    if (mode == "paragraph_only" or "rewrite_paragraph" in actions) and target_paragraph_index is not None:
        idx0 = target_paragraph_index - 1
        if 0 <= idx0 < len(paras):
            p = paras[idx0]
            for w in bl.get("words") or []:
                p = p.replace(w, "")
            for pat in bl.get("sentence_patterns") or []:
                p = p.replace(pat, "")
            p = re.sub(r"^[，、\s]+", "", p)
            if custom_instruction.strip():
                p = f"{p.rstrip('。')}（补充说明：{custom_instruction.strip()[:45]}）。"
            elif "必然" in p or "绝对" in p:
                p = p.replace("必然", "在供需条件配合下有望").replace("绝对", "大概率")
            else:
                p = f"从实际商业落地的角度看，{p}"
            paras[idx0] = p
            notes.append(f"已针对第 {target_paragraph_index} 段完成定点重写与去套路处理")
            return title, "\n\n".join(paras), notes

    if (
        mode in ("auto_fix_all", "opening_only")
        or "optimize_opening" in actions
        or "reduce_ai_tone" in actions
        or "full_article_optimize" in actions
    ) and paras:
        p0 = paras[0]
        cleaned_p0 = re.sub(
            r"^(?:在当今[^，。]*[，,]\s*)?(?:随着[^，。]*的(?:飞速发展|不断深入|持续推进)[，,]\s*)?(?:近年来[，,]\s*)?",
            "",
            p0,
        ).strip()
        if cleaned_p0 and cleaned_p0 != p0:
            paras[0] = cleaned_p0
            notes.append("删除了首段慢热时代背景铺垫，直接切入主题")
        if mode == "opening_only":
            if cleaned_p0 == p0:
                paras[0] = f"先把核心判断放在前面：{p0}"
                notes.append("调整首段为观点先行切入结构")
            return title, "\n\n".join(paras), notes

    if mode == "auto_fix_all" or "remove_duplicate_paragraphs" in actions or "concise_article" in actions or "full_article_optimize" in actions:
        dedup_paras: list[str] = []
        seen_norm: set[str] = set()
        for p in paras:
            norm = re.sub(r"\W+", "", p)
            if norm and norm in seen_norm:
                notes.append(f"删除了重复段落：「{p[:24]}…」")
                continue
            seen_norm.add(norm)
            dedup_paras.append(p)
        paras = dedup_paras

    if mode in ("auto_fix_all", "selected_issues") or any(
        a in actions for a in ("reduce_ai_tone", "improve_naturalness", "full_article_optimize")
    ):
        joined = "\n\n".join(paras)
        for wrong, right in quality_scoring_service.COMMON_FINANCE_TYPOS.items():
            if wrong in joined:
                joined = joined.replace(wrong, right)
                notes.append(f"修正错别字「{wrong}→{right}」")
        for pat in bl.get("sentence_patterns") or []:
            if pat in joined:
                joined = joined.replace(pat, "")
                notes.append(f"移除模板句式「{pat}」")
        for struct in bl.get("paragraph_structures") or []:
            if struct in joined:
                joined = joined.replace(struct, "")
                notes.append(f"移除套路段落过渡「{struct}」")
        paras = [re.sub(r"^[，、。\s]+", "", p).strip() for p in quality_scoring_service.split_paragraphs(joined) if p.strip()]

    if mode in ("auto_fix_all", "fact_only") or any(
        a in actions for a in ("add_fact_support", "fix_logic_issues", "full_article_optimize")
    ):
        joined = "\n\n".join(paras)
        replacements = [
            ("必将暴涨", "后续表现仍需视业绩兑现情况而定"),
            ("稳赚不赔", "需充分评估潜在波动风险"),
            ("确定翻倍", "能否持续增长取决于产能与订单落地"),
            ("商业化已无悬念", "距离大规模商业化仍需跨过良率与成本验证门槛"),
            ("毫无疑问将", "在乐观情形下可能"),
        ]
        for old_s, new_s in replacements:
            if old_s in joined:
                joined = joined.replace(old_s, new_s)
                notes.append(f"将绝对化/违规表述「{old_s}」修正为审慎推演")
        paras = quality_scoring_service.split_paragraphs(joined)

    if mode == "viewpoint_only" or "strengthen_viewpoint" in actions:
        paras.append("综合来看，真正决定这一变化长期价值的并非短期消息热度，而是关键环节的供需壁垒与实际利润兑现能力。")
        notes.append("补充了独立分析收束判断段")
    if "add_industry_chain" in actions or "add_info_increment" in actions:
        paras.append("从产业链传导看，上游核心材料与设备往往率先受益于扩产资本开支，而中下游盈利改善则需要跟踪产能利用率与客户导入节奏。")
        notes.append("补充了产业链上下游价值传导与验证指标分析")
    if "add_reader_empathy" in actions:
        paras.append("对普通投资者而言，与其被短期情绪牵着走，不如看清企业真实的现金流与竞争壁垒，守住自己的能力圈。")
        notes.append("补充了贴近普通投资者的理性视角段落")
    if "expand_article" in actions and custom_instruction.strip():
        paras.append(f"进一步来看，围绕「{custom_instruction.strip()[:40]}」，还需要持续跟踪后续行业景气度与公开财报数据的交叉验证。")
        notes.append("结合自定义要求补充了延伸分析段")

    if not notes:
        notes.append("已完成文本规范化与审慎表达润色")
    return title, "\n\n".join(paras), notes


def run_targeted_optimization(
    article_id: int,
    *,
    actions: list[str] | None = None,
    mode: str = "auto_fix_all",
    selected_issues: list[dict[str, Any]] | None = None,
    target_paragraph_index: int | None = None,
    custom_instruction: str = "",
    report_id: int | None = None,
    allow_ai: bool = True,
    client=None,
) -> dict[str, Any]:
    """执行定向优化：强制保护原稿，每次修改创建新版本（article_versions）并记录 article_optimization_records。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ValueError(f"作品不存在：#{article_id}")

    from_ver_row = quality_repo.get_current_version_row(article_id)
    from_ver_id = int(from_ver_row["id"]) if from_ver_row else None
    from_version_no = int(art.get("version_no") or 1)

    effective_actions = list(actions or [])
    if not effective_actions:
        mode_map = {
            "auto_fix_all": ["full_article_optimize", "reduce_ai_tone", "fix_logic_issues"],
            "fact_only": ["add_fact_support", "fix_logic_issues"],
            "viewpoint_only": ["strengthen_viewpoint", "add_info_increment"],
            "opening_only": ["optimize_opening"],
            "title_only": ["optimize_title"],
            "selected_issues": ["fix_logic_issues", "reduce_ai_tone"],
            "paragraph_only": ["rewrite_paragraph"],
            "custom": ["full_article_optimize"],
        }
        effective_actions = mode_map.get(mode, ["full_article_optimize"])

    issues_list = selected_issues or []
    if not issues_list and report_id:
        rep = quality_repo.get_quality_report(report_id)
        if rep:
            issues_list = (rep.get("sub_reports") or {}).get("actionable_suggestions") or []

    effective_ai = bool(allow_ai and quality_diagnosis_engine.has_usable_ai_provider(client))
    pname = "p4_article_optimization"
    pver = prompts.prompt_version(pname)
    provider_name = "deterministic"
    model_name = "deterministic_optimizer_v4"
    new_title = art["title"]
    new_content = art["content"]
    change_notes: list[str] = []
    manual_confirm: list[str] = []
    err_msg = ""

    if effective_ai:
        _, fact_text = fact_check_service.build_reference_materials_for_fact_check(
            art.get("project_id"),
            art["content"],
            hot_topic_id=art.get("hot_topic_id"),
            query_title=art["title"],
        )
        action_labels = [OPTIMIZATION_ACTIONS.get(a, a) for a in effective_actions]
        issue_lines = [
            f"- [第{it.get('paragraph_index', 1)}段｜{it.get('category_label', '')}] 问题：{it.get('issue', '')} → 建议：{it.get('action', '')}"
            if isinstance(it, dict)
            else f"- {it}"
            for it in issues_list[:12]
        ] or ["- 请根据优化模式与动作提升文章质量"]

        rendered = prompts.render_prompt(
            pname,
            {
                "article_type_label": writing_studio_repo.ARTICLE_TYPES.get(art.get("article_type", ""), "财经文章"),
                "optimization_mode_label": OPTIMIZATION_MODES.get(mode, mode),
                "selected_actions_block": "、".join(action_labels),
                "target_paragraph_instruction": f"仅重写第 {target_paragraph_index} 段，其余段落保持不变" if target_paragraph_index else "全文协调优化（若仅改标题则正文保持不变）",
                "selected_issues_block": "\n".join(issue_lines),
                "custom_requirement": custom_instruction.strip() or "无额外要求",
                "target_length": f"与原稿字数相近（约 {writing_studio_repo.count_words(art['content'])} 字），不要明显扩写",
                "preference_block": quality_preference_service.build_quality_preference_prompt_block(),
                "fact_materials_block": fact_text[:3500] or "（未关联额外外部素材，严禁新增任何虚构数字与未披露事实）",
                "original_title": art["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(art["content"][:7000]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="expression_optimize",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=8000,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            provider_name = meta["provider"]
            model_name = meta["model"]
            cand_title = str(parsed.get("revised_title") or parsed.get("optimized_title") or "").strip() or art["title"]
            cand_body = str(parsed.get("revised_content") or parsed.get("optimized_content") or "").strip()
            manual_confirm = [str(x) for x in parsed.get("unresolved_manual_confirm") or [] if str(x).strip()]
            if mode == "title_only":
                new_title = cand_title
                new_content = art["content"]
            elif target_paragraph_index and parsed.get("rewritten_paragraph_only"):
                paras = quality_scoring_service.split_paragraphs(art["content"])
                if 1 <= target_paragraph_index <= len(paras):
                    paras[target_paragraph_index - 1] = str(parsed["rewritten_paragraph_only"]).strip()
                    new_content = "\n\n".join(paras)
                    new_title = art["title"]
            elif cand_body:
                new_title = cand_title
                new_content = cand_body
            else:
                new_title, new_content, change_notes = _deterministic_optimize(
                    art,
                    actions=effective_actions,
                    mode=mode,
                    target_paragraph_index=target_paragraph_index,
                    custom_instruction=custom_instruction,
                )
            summary = parsed.get("change_summary")
            if isinstance(summary, list) and summary:
                change_notes = [str(x) for x in summary]
            elif isinstance(summary, str) and summary.strip():
                change_notes = [summary.strip()]
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            new_title, new_content, change_notes = _deterministic_optimize(
                art,
                actions=effective_actions,
                mode=mode,
                target_paragraph_index=target_paragraph_index,
                custom_instruction=custom_instruction,
            )
    else:
        new_title, new_content, change_notes = _deterministic_optimize(
            art,
            actions=effective_actions,
            mode=mode,
            target_paragraph_index=target_paragraph_index,
            custom_instruction=custom_instruction,
        )

    note_str = f"质量优化中心（{OPTIMIZATION_MODES.get(mode, mode)}）：{'；'.join(change_notes[:3])}"[:140]
    updated_art = writing_studio_repo.append_article_version(
        article_id,
        title=new_title,
        content=new_content,
        change_type="quality_optimize",
        optimization_action=",".join(effective_actions[:4]),
        optimization_request=custom_instruction,
        change_note=note_str,
        provider_name=provider_name,
        model_name=model_name,
        prompt_name=pname,
        prompt_version=pver,
    )
    to_ver_row = quality_repo.get_current_version_row(article_id)
    to_ver_id = int(to_ver_row["id"]) if to_ver_row else None
    to_version_no = int(updated_art.get("version_no") or (from_version_no + 1))

    issue_strs = [
        f"{it.get('category_label', '')}:{it.get('issue', '')}" if isinstance(it, dict) else str(it)
        for it in issues_list[:15]
    ]
    opt_rec = quality_repo.save_optimization_record(
        generated_article_id=article_id,
        from_version_id=from_ver_id,
        to_version_id=to_ver_id,
        from_version_no=from_version_no,
        to_version_no=to_version_no,
        optimization_mode=mode,
        selected_actions=effective_actions,
        selected_issues=issue_strs,
        target_paragraph_index=target_paragraph_index,
        custom_requirement=custom_instruction,
        before_title=art["title"],
        after_title=new_title,
        before_content=art["content"],
        after_content=new_content,
        change_summary="；".join(change_notes),
        diff_summary={
            "old_title": art["title"],
            "new_title": new_title,
            "change_notes": change_notes,
        },
        provider_name=provider_name,
        model_name=model_name,
        prompt_name=pname,
        prompt_version=pver,
        error_message=err_msg,
    )
    return {
        "article": updated_art,
        "optimization_record": opt_rec,
        "from_version_no": from_version_no,
        "to_version_no": to_version_no,
        "change_notes": change_notes,
        "manual_confirm": manual_confirm,
        "ai_applied": provider_name != "deterministic",
        "error_message": err_msg,
    }
