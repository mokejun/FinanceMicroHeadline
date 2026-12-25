"""AI 文章分阶段生成引擎与多版本对比合并服务（模块六 & 模块七）。

核心能力：
1. 四类微头条差异化生成（默认同时输出版本 A 观点鲜明型 / 版本 B 深度分析型 / 版本 C 共情表达型，支持单版本重生成、段落局部重生成与多版本择优合并）。
2. 财经深度文章生成（支持大纲确认后生成全文、长文分段上下文控制生成、根据已有文章续写、指定章节局部重写）。
3. 严格保护人工编辑内容：所有重新生成、局部重写、版本合并均创建新作品或新版本记录，绝不覆盖用户已手动修改的内容。
"""

from __future__ import annotations

import json
import time

from finance_workbench.models import preferences_repo, writing_studio_repo
from finance_workbench.services import (
    ai_json,
    content_safety,
    dedup,
    material_integrator,
    opinion_engine,
    outline_engine,
    prompts,
    writing_strategies,
)
from finance_workbench.services.ai_json import AIOutputError

MICRO_SYSTEM_PROMPT = (
    "你是懂行的中文财经微头条作者，写给普通投资者和职场人看，要求说人话、讲清具体利害关系。"
    "【单主线铁律】一篇微头条只讲透一件事、一个核心判断；若素材是早报/综述或含多条无关简讯，"
    "只取与核心观点直接相关的那一条事实展开，其余无关简讯一律丢弃，严禁把几件不相干的事硬扯在一起，"
    "也严禁在文末硬挂无关新闻的免责声明。"
    "【事实与合规】只引用素材中已有的事实，严禁编造数据与公司订单业绩，严禁输出股票买卖建议。"
    "【文风禁令】严禁写『我的判断很直接：A是X变量不是Y变量』『实际机制并不复杂』『提供了一个观察样本』"
    "『在预期结构上』这类端着的研报黑话、翻译腔和AI套话。只输出合法 JSON。"
)

DEEP_SYSTEM_PROMPT = (
    "你是资深中文财经与产业深度研究作者。强调事实出处、产业链上下游传导逻辑、核心企业真伪受益辨析与风险边界，"
    "不为凑篇幅车轱辘话重复，不输出股票买卖建议。只输出合法 JSON。"
)

COMPARISON_KEYS: list[tuple[str, str]] = [
    ("core_viewpoint", "核心观点"),
    ("opening_hook", "开头吸引力"),
    ("fact_support", "事实支撑"),
    ("info_increment", "信息增量"),
    ("logic_flow", "逻辑完整性"),
    ("reader_resonance", "读者共鸣"),
    ("naturalness", "表达自然度"),
]


class ArticleGenerationError(RuntimeError):
    """文章生成业务异常。"""


def _require_confirmed_opinion(proj: dict, *, allow_theme_fallback: bool = False) -> None:
    if proj.get("selected_opinion_id"):
        return
    if (proj.get("personal_viewpoint") or "").strip():
        return
    if allow_theme_fallback:
        return
    raise ArticleGenerationError(
        "尚未确认核心观点。请先在「观点提炼与评分」步骤选择一个观点方向（或自拟核心观点）并确认后再生成正文。"
    )


def _material_snapshot(project_id: int) -> list[dict]:
    mats = writing_studio_repo.list_materials(project_id, enabled_only=True)
    return [
        {
            "id": m["id"],
            "role": m["material_role"],
            "source_type": m["source_type"],
            "title": m["title"],
            "source_name": m["source_name"],
            "source_url": m["source_url"],
            "published_at": m["published_at"],
        }
        for m in mats
    ]


def _normalize_micro_variant(raw: dict, fallback_key: str = "A") -> dict:
    if not isinstance(raw, dict):
        raise AIOutputError("微头条版本条目必须是 JSON 对象")
    vkey = str(raw.get("variant_key") or fallback_key).strip().upper()
    if vkey not in writing_studio_repo.MICRO_VARIANTS:
        vkey = fallback_key
    content = str(raw.get("content") or "").strip()
    if not content:
        raise AIOutputError(f"版本 {vkey} 缺少正文 content")
    title = str(raw.get("title") or "").strip() or content.split("\n", 1)[0][:32]
    lead = str(raw.get("lead_paragraph") or "").strip() or content.split("\n\n", 1)[0][:180]
    raw_comp = raw.get("comparison") if isinstance(raw.get("comparison"), dict) else {}
    comp = {k: str(raw_comp.get(k) or "").strip() for k, _ in COMPARISON_KEYS}
    return {
        "variant_key": vkey,
        "variant_label": str(raw.get("variant_label") or writing_studio_repo.MICRO_VARIANTS[vkey]).strip(),
        "title": title,
        "lead_paragraph": lead,
        "content": content,
        "core_viewpoint": str(raw.get("core_viewpoint") or "").strip(),
        "facts_used": [str(x).strip() for x in (raw.get("facts_used") or []) if str(x).strip()]
        if isinstance(raw.get("facts_used"), list)
        else [],
        "uncertainties_noted": [str(x).strip() for x in (raw.get("uncertainties_noted") or []) if str(x).strip()]
        if isinstance(raw.get("uncertainties_noted"), list)
        else [],
        "comparison": comp,
    }


def generate_micro_headlines(
    project_id: int,
    *,
    target_length: int | None = None,
    single_variant: str = "",
    extra_instructions: str = "",
    allow_theme_fallback: bool = False,
    client=None,
) -> dict:
    """生成微头条：默认一次生成 A（观点鲜明型）/ B（深度分析型）/ C（共情表达型）三个真正差异化的版本。"""
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        raise ArticleGenerationError(f"创作项目不存在：#{project_id}")
    if proj["article_type"] == "deep_article":
        raise ArticleGenerationError("当前项目体裁为财经深度文章，请使用深度文章生成流程。")
    _require_confirmed_opinion(proj, allow_theme_fallback=allow_theme_fallback)

    writing_studio_repo.update_session(
        project_id, current_step="draft", step_status="running", cancel_requested=False, last_error=""
    )

    final_len = max(100, int(target_length or proj.get("target_length") or 420))
    mode_str = (
        f"single_variant（仅生成版本 {single_variant}：{writing_studio_repo.MICRO_VARIANTS.get(single_variant, single_variant)}）"
        if single_variant in writing_studio_repo.MICRO_VARIANTS
        else "three_variants（必须同时生成 A 观点鲜明型、B 深度分析型、C 共情表达型三个不同切入点与表达方式的版本）"
    )

    mat_block, _ = material_integrator.build_materials_prompt_block(project_id)
    op_block = opinion_engine.format_selected_opinion_block(project_id)
    out_block = outline_engine.format_outline_prompt_block(project_id)
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=proj["title"],
        article_type=proj["article_type"],
        industry=proj.get("industry") or "",
        style_notes=proj.get("style_notes") or "",
    )
    strategy_block = writing_strategies.format_strategy_prompt_block(proj["article_type"])
    active_pref = preferences_repo.get_active_preference()

    pname = "p3_micro_headline_write"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "article_type_label": proj["article_type_label"],
            "article_type": proj["article_type"],
            "industry": proj.get("industry") or "综合财经",
            "target_length": str(final_len),
            "generation_mode": mode_str,
            "theme_title": proj["title"],
            "extra_instructions": (extra_instructions or proj.get("notes") or "无").strip(),
            "type_strategy_block": strategy_block,
            "selected_opinion_block": op_block,
            "outline_block": out_block,
            "preference_block": pref_block,
            "materials_block": mat_block,
        },
    )

    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        step_name="micro_headline_generation",
        task_type="micro_headline_writing",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"生成{proj['article_type_label']}（{single_variant or 'A/B/C三版本'}，约{final_len}字）",
    )
    t0 = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="micro_headline_generation",
            prompt_name=pname,
            prompt=rendered,
            system=MICRO_SYSTEM_PROMPT,
            max_tokens=7500,
            expect=dict,
            client=client,
        )
        raw_variants = meta["parsed"].get("variants")
        if not isinstance(raw_variants, list) or not raw_variants:
            # 兼容模型只返回单个对象的情况
            if meta["parsed"].get("content") and single_variant:
                raw_variants = [{**meta["parsed"], "variant_key": single_variant}]
            else:
                raise AIOutputError("微头条生成结果缺少 variants 列表")

        expected_keys = [single_variant] if single_variant in writing_studio_repo.MICRO_VARIANTS else ["A", "B", "C"]
        normalized_list: list[dict] = []
        for idx, item in enumerate(raw_variants):
            fb_key = expected_keys[min(idx, len(expected_keys) - 1)]
            normalized_list.append(_normalize_micro_variant(item, fallback_key=fb_key))
        if not single_variant and len(normalized_list) < 3:
            raise AIOutputError(f"多版本生成要求返回 A/B/C 三个版本，实际仅返回 {len(normalized_list)} 个")
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - t0) * 1000)
        writing_studio_repo.finish_task_log(log_id, status="failed", latency_ms=latency, error_message=str(exc))
        writing_studio_repo.update_session(project_id, step_status="failed", last_error=str(exc))
        raise ArticleGenerationError(str(exc)) from exc

    latency = int((time.perf_counter() - t0) * 1000)
    snapshot = _material_snapshot(project_id)
    quality_notices: list[str] = []

    # 检查 A/B/C 三版本差异度与 AI 套话
    for i in range(len(normalized_list)):
        cliches = writing_strategies.detect_ai_cliches(
            normalized_list[i]["content"],
            active_pref.get("forbidden_phrases") if active_pref else None,
        )
        if cliches:
            quality_notices.append(
                f"版本 {normalized_list[i]['variant_key']} 检测到套话「{'、'.join(cliches)}」，可在优化器中一键执行「降低明显 AI 腔」。"
            )
        for j in range(i + 1, len(normalized_list)):
            sim = dedup.title_similarity(
                normalized_list[i]["content"][:220], normalized_list[j]["content"][:220]
            )
            if sim >= 0.72:
                quality_notices.append(
                    f"版本 {normalized_list[i]['variant_key']} 与版本 {normalized_list[j]['variant_key']} 开头切入较为接近，建议对比调整或重生成其中一个版本。"
                )

    created_articles: list[dict] = []
    for idx, v in enumerate(normalized_list):
        # 绝不覆盖已有人工编辑稿：每次生成新建独立作品记录，首个版本设为当前激活预览稿（若原激活稿已被人工修改，则不强行切换其指针）
        existing_active = (
            writing_studio_repo.get_generated_article(int(proj["active_article_id"]))
            if proj.get("active_article_id")
            else None
        )
        should_set_active = (idx == 0) and not (existing_active and existing_active.get("is_manual_edited"))
        art = writing_studio_repo.create_generated_article(
            project_id=project_id,
            preference_id=active_pref["id"] if active_pref else None,
            article_type=proj["article_type"],
            industry=proj.get("industry") or "",
            hot_topic_id=proj.get("hot_topic_id"),
            related_article_ids=proj.get("related_article_ids") or [],
            opinion_id=proj.get("selected_opinion_id"),
            outline_id=proj.get("selected_outline_id"),
            variant_key=v["variant_key"],
            variant_label=v["variant_label"],
            title=v["title"],
            lead_paragraph=v["lead_paragraph"],
            content=v["content"],
            core_viewpoint=v["core_viewpoint"] or proj.get("personal_viewpoint", ""),
            comparison=v["comparison"],
            data_sources=v["facts_used"],
            material_snapshot=snapshot,
            provider_name=meta["provider"],
            model_name=meta["model"],
            prompt_name=pname,
            prompt_version=pver,
            change_note=f"AI 生成 {v['variant_label']}",
            set_active_on_project=should_set_active,
        )
        created_articles.append(art)

    writing_studio_repo.finish_task_log(
        log_id,
        status="success",
        provider_name=meta["provider"],
        model_name=meta["model"],
        retry_count=max(0, int(meta["attempts"]) - 1),
        latency_ms=latency,
        output_chars=len(meta["raw"]),
        output_summary=f"成功生成 {len(created_articles)} 个微头条版本",
        generated_article_id=created_articles[0]["id"] if created_articles else None,
    )
    writing_studio_repo.mark_project_stage(
        project_id, "draft", "done", f"已生成 {len(created_articles)} 个版本"
    )
    writing_studio_repo.update_session(
        project_id,
        current_step="draft",
        step_status="done",
        intermediate_patch={"last_quality_notices": quality_notices},
        last_error="",
    )
    return {"articles": created_articles, "quality_notices": quality_notices, "model": meta["model"]}


def merge_article_variants(
    project_id: int,
    article_ids: list[int],
    *,
    merge_instructions: str = "",
    use_ai: bool = False,
    client=None,
) -> dict:
    """将多个满意版本的优势段落合并为一篇新作品（保留原各版本及人工修改，绝不覆盖）。"""
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        raise ArticleGenerationError(f"创作项目不存在：#{project_id}")
    sources = [writing_studio_repo.get_generated_article(int(aid)) for aid in article_ids]
    valid = [s for s in sources if s is not None]
    if len(valid) < 2:
        raise ArticleGenerationError("请至少选择 2 个版本进行合并")

    if not use_ai:
        # 确定性结构融合：采用第 1 个选定版本的标题、开头与核心观点，融合其余版本不重复的核心段落
        base = valid[0]
        seen_paras: list[str] = []
        for art in valid:
            for p in [seg.strip() for seg in art["content"].split("\n\n") if seg.strip()]:
                if not any(dedup.title_similarity(p[:100], existing[:100]) >= 0.75 for existing in seen_paras):
                    seen_paras.append(p)
        merged_body = "\n\n".join(seen_paras)
        labels = "+".join(a.get("variant_key") or f"#{a['id']}" for a in valid)
        return writing_studio_repo.create_generated_article(
            project_id=project_id,
            article_type=proj["article_type"],
            industry=proj.get("industry") or "",
            hot_topic_id=proj.get("hot_topic_id"),
            related_article_ids=proj.get("related_article_ids") or [],
            opinion_id=proj.get("selected_opinion_id"),
            outline_id=proj.get("selected_outline_id"),
            variant_key="merged",
            variant_label=f"合并版（{labels}）",
            title=base["title"],
            lead_paragraph=seen_paras[0] if seen_paras else base["lead_paragraph"],
            content=merged_body,
            core_viewpoint=base["core_viewpoint"],
            material_snapshot=base["material_snapshot"],
            provider_name="人工选择合并",
            model_name="manual_merge",
            change_type="merge_variants",
            change_note=f"合并版本 {labels}" + (f"（说明：{merge_instructions}）" if merge_instructions else ""),
        )

    # AI 辅助有机融合多个版本
    combined_input = "\n\n".join(
        f"【候选版本 {a.get('variant_key') or a['id']}（{a.get('variant_label', '')}）】\n标题：{a['title']}\n核心观点：{a['core_viewpoint']}\n正文：\n{a['content']}"
        for a in valid
    )
    mat_block, _ = material_integrator.build_materials_prompt_block(project_id, max_total_chars=5000)
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=proj["title"], article_type=proj["article_type"], industry=proj.get("industry") or ""
    )
    pname = "p3_article_optimizer"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "action_key": "merge_variants",
            "action_label": "多版本择优融合",
            "action_guide": "提取各候选版本最强的开头切入、事实支撑、产业链分析与自然表达，有机融合为一篇逻辑连贯的定稿，去除重复段与AI套话。",
            "target_length": str(proj.get("target_length") or 450),
            "custom_instructions": merge_instructions.strip() or "保留各版本最有信息增量的论据并理顺过渡",
            "preference_block": pref_block,
            "materials_block": mat_block,
            "original_title": valid[0]["title"],
            "core_viewpoint": valid[0]["core_viewpoint"],
            "original_content": combined_input,
        },
    )
    meta = ai_json.call_json_with_meta(
        purpose="article_optimization",
        prompt_name=pname,
        prompt=rendered,
        system=MICRO_SYSTEM_PROMPT,
        max_tokens=3200,
        expect=dict,
        client=client,
    )
    parsed = meta["parsed"]
    body = str(parsed.get("revised_content") or "").strip()
    if not body:
        raise ArticleGenerationError("AI 合并未返回有效正文")
    labels = "+".join(a.get("variant_key") or f"#{a['id']}" for a in valid)
    return writing_studio_repo.create_generated_article(
        project_id=project_id,
        article_type=proj["article_type"],
        industry=proj.get("industry") or "",
        hot_topic_id=proj.get("hot_topic_id"),
        related_article_ids=proj.get("related_article_ids") or [],
        opinion_id=proj.get("selected_opinion_id"),
        outline_id=proj.get("selected_outline_id"),
        variant_key="merged",
        variant_label=f"AI融合版（{labels}）",
        title=str(parsed.get("revised_title") or valid[0]["title"]).strip(),
        lead_paragraph=str(parsed.get("revised_lead") or "").strip(),
        content=body,
        core_viewpoint=str(parsed.get("core_viewpoint") or valid[0]["core_viewpoint"]).strip(),
        material_snapshot=valid[0]["material_snapshot"],
        provider_name=meta["provider"],
        model_name=meta["model"],
        prompt_name=pname,
        prompt_version=pver,
        change_type="merge_variants",
        change_note=str(parsed.get("change_summary") or f"融合版本 {labels}").strip(),
    )


def regenerate_paragraph(
    article_id: int,
    paragraph_index: int,
    *,
    instructions: str = "",
    client=None,
) -> dict:
    """重新生成文章中的指定自然段，生成新历史版本（绝不直接覆盖原版本）。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ArticleGenerationError(f"作品不存在：#{article_id}")
    paragraphs = [p.strip() for p in art["content"].split("\n\n") if p.strip()]
    if not paragraphs:
        raise ArticleGenerationError("文章正文为空，无法重生成段落")
    if paragraph_index < 0 or paragraph_index >= len(paragraphs):
        raise ArticleGenerationError(f"段落序号超出范围（共 {len(paragraphs)} 段）")

    target_para = paragraphs[paragraph_index]
    project_id = art.get("project_id")
    mat_block, _ = (
        material_integrator.build_materials_prompt_block(int(project_id), max_total_chars=4500)
        if project_id
        else ("（无关联项目素材）", [])
    )
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=art["title"], article_type=art["article_type"], industry=art.get("industry") or ""
    )
    pname = "p3_article_optimizer"
    pver = prompts.prompt_version(pname)
    guide = (
        f"仅重写全文的第 {paragraph_index + 1} 段（原段内容：「{target_para}」），"
        "其余段落保持原样不变，确保重写段与上下文衔接自然，并在 revised_content 中返回完整全文。"
    )
    rendered = prompts.render_prompt(
        pname,
        {
            "action_key": "paragraph_rewrite",
            "action_label": f"局部重写第 {paragraph_index + 1} 段",
            "action_guide": guide,
            "target_length": str(art["word_count"]),
            "custom_instructions": instructions.strip() or "重写该段使其论据更扎实、表达更自然",
            "preference_block": pref_block,
            "materials_block": mat_block,
            "original_title": art["title"],
            "core_viewpoint": art["core_viewpoint"],
            "original_content": art["content"],
        },
    )
    meta = ai_json.call_json_with_meta(
        purpose="article_optimization",
        prompt_name=pname,
        prompt=rendered,
        system=MICRO_SYSTEM_PROMPT,
        max_tokens=3200,
        expect=dict,
        client=client,
    )
    revised_body = str(meta["parsed"].get("revised_content") or "").strip()
    if not revised_body:
        raise ArticleGenerationError("局部重写未返回有效内容")
    return writing_studio_repo.append_article_version(
        article_id,
        title=str(meta["parsed"].get("revised_title") or art["title"]).strip(),
        content=revised_body,
        core_viewpoint=str(meta["parsed"].get("core_viewpoint") or art["core_viewpoint"]).strip(),
        change_type="paragraph_rewrite",
        optimization_action=f"paragraph_{paragraph_index + 1}",
        optimization_request=instructions.strip(),
        change_note=str(meta["parsed"].get("change_summary") or f"重写第 {paragraph_index + 1} 段").strip(),
        provider_name=meta["provider"],
        model_name=meta["model"],
        prompt_name=pname,
        prompt_version=pver,
    )


def _normalize_deep_result(parsed: dict, fallback_title: str) -> dict:
    if not isinstance(parsed, dict):
        raise AIOutputError("深度文章生成结果必须是 JSON 对象")
    raw_sections = parsed.get("sections")
    sections: list[dict] = []
    if isinstance(raw_sections, list):
        for s in raw_sections:
            if isinstance(s, dict):
                h = str(s.get("heading") or "").strip()
                b = str(s.get("body") or "").strip()
                if h or b:
                    sections.append({"heading": h, "body": b})
    lead = str(parsed.get("lead_paragraph") or "").strip()
    content = str(parsed.get("content") or "").strip()
    if not content and sections:
        parts: list[str] = []
        if lead:
            parts.append(lead)
        for sec in sections:
            if sec["heading"]:
                parts.append(f"## {sec['heading']}\n\n{sec['body']}")
            else:
                parts.append(sec["body"])
        content = "\n\n".join(parts).strip()
    if not content:
        raise AIOutputError("深度文章生成结果缺少正文 content")
    return {
        "title": str(parsed.get("title") or fallback_title).strip(),
        "lead_paragraph": lead,
        "sections": sections,
        "content": content,
        "core_viewpoint": str(parsed.get("core_viewpoint") or "").strip(),
        "facts_used": [str(x).strip() for x in (parsed.get("facts_used") or []) if str(x).strip()]
        if isinstance(parsed.get("facts_used"), list)
        else [],
        "risk_notes": [str(x).strip() for x in (parsed.get("risk_notes") or []) if str(x).strip()]
        if isinstance(parsed.get("risk_notes"), list)
        else [],
    }


def generate_deep_article(
    project_id: int,
    *,
    write_mode: str = "full",
    existing_article_id: int | None = None,
    target_length: int | None = None,
    extra_instructions: str = "",
    require_confirmed_outline: bool = False,
    allow_theme_fallback: bool = False,
    chunked: bool | None = None,
    client=None,
) -> dict:
    """财经深度文章生成引擎：支持大纲先行全文、超长文章分段控长生成、续写与局部重写。"""
    if write_mode not in ("full", "continue", "section_rewrite"):
        raise ArticleGenerationError(f"不支持的深度写作模式：{write_mode}")
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        raise ArticleGenerationError(f"创作项目不存在：#{project_id}")
    _require_confirmed_opinion(proj, allow_theme_fallback=allow_theme_fallback)

    oid = proj.get("selected_outline_id")
    outline = writing_studio_repo.get_outline(int(oid)) if oid else None
    if require_confirmed_outline and (outline is None or not outline.get("is_confirmed")):
        raise ArticleGenerationError("请先生成并确认文章大纲后，再开始撰写财经深度全文。")

    existing_art = (
        writing_studio_repo.get_generated_article(int(existing_article_id))
        if existing_article_id
        else None
    )
    if write_mode in ("continue", "section_rewrite") and existing_art is None:
        raise ArticleGenerationError("续写或局部重写需要指定一篇已有文章草稿。")

    writing_studio_repo.update_session(
        project_id, current_step="draft", step_status="running", cancel_requested=False, last_error=""
    )

    final_len = max(600, int(target_length or (outline["target_length"] if outline else None) or proj.get("target_length") or 2500))
    use_chunked = bool(
        chunked
        if chunked is not None
        else (write_mode == "full" and outline and len(outline.get("sections") or []) >= 4 and final_len >= 3400)
    )

    mat_block, _ = material_integrator.build_materials_prompt_block(project_id, max_total_chars=10000)
    op_block = opinion_engine.format_selected_opinion_block(project_id)
    out_block = outline_engine.format_outline_prompt_block(project_id)
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=proj["title"],
        article_type="deep_article",
        industry=proj.get("industry") or "",
        style_notes=proj.get("style_notes") or "",
    )
    active_pref = preferences_repo.get_active_preference()
    pname = "p3_deep_article_write"
    pver = prompts.prompt_version(pname)

    existing_draft_text = "（无已有草稿）"
    if existing_art is not None:
        fitted_draft, _ = content_safety.fit_long_text(existing_art["content"], 7000)
        existing_draft_text = f"标题：{existing_art['title']}\n已有正文：\n{fitted_draft}"

    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        generated_article_id=existing_art["id"] if existing_art else None,
        step_name=f"deep_article_{write_mode}",
        task_type="deep_article_writing",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(mat_block) + len(out_block),
        input_summary=f"深度文章写作（mode={write_mode}, target={final_len}字, chunked={use_chunked}）",
    )
    t0 = time.perf_counter()

    try:
        if not use_chunked:
            rendered = prompts.render_prompt(
                pname,
                {
                    "write_mode": write_mode,
                    "theme_title": proj["title"],
                    "industry": proj.get("industry") or "综合财经",
                    "target_length": str(final_len),
                    "extra_instructions": (extra_instructions or proj.get("notes") or "无").strip(),
                    "selected_opinion_block": op_block,
                    "outline_block": out_block,
                    "preference_block": pref_block,
                    "existing_draft_block": existing_draft_text,
                    "materials_block": mat_block,
                },
            )
            meta = ai_json.call_json_with_meta(
                purpose="deep_article_generation",
                prompt_name=pname,
                prompt=rendered,
                system=DEEP_SYSTEM_PROMPT,
                max_tokens=6000,
                expect=dict,
                client=client,
            )
            normalized = _normalize_deep_result(meta["parsed"], proj["title"])
            provider_name, model_name = meta["provider"], meta["model"]
            total_attempts = int(meta["attempts"])
        else:
            # 超长深度文章分段上下文控制生成：分为上半部分与下半部分两段衔接，避免单次输出截断与同义重复
            secs = outline["sections"] if outline else []
            mid = max(1, len(secs) // 2)
            part1_names = "、".join(s.get("heading", "") for s in secs[:mid])
            part2_names = "、".join(s.get("heading", "") for s in secs[mid:])

            p1 = prompts.render_prompt(
                pname,
                {
                    "write_mode": "full",
                    "theme_title": proj["title"],
                    "industry": proj.get("industry") or "综合财经",
                    "target_length": str(final_len // 2),
                    "extra_instructions": f"【分段生成第 1/2 批】请撰写导语及前半部分章节（{part1_names}），不要提前写结尾。{extra_instructions}",
                    "selected_opinion_block": op_block,
                    "outline_block": out_block,
                    "preference_block": pref_block,
                    "existing_draft_block": "（第 1 批起始生成）",
                    "materials_block": mat_block,
                },
            )
            m1 = ai_json.call_json_with_meta(
                purpose="deep_article_generation",
                prompt_name=pname,
                prompt=p1,
                system=DEEP_SYSTEM_PROMPT,
                max_tokens=4500,
                expect=dict,
                client=client,
            )
            n1 = _normalize_deep_result(m1["parsed"], proj["title"])

            if writing_studio_repo.is_cancel_requested(project_id):
                writing_studio_repo.update_session(
                    project_id,
                    step_status="cancelled",
                    draft_buffer=n1["content"],
                    last_error="用户已中断，已暂存前半部分草稿",
                )
                raise ArticleGenerationError("任务已中断，前半部分内容已保存在会话恢复区。")

            tail_context, _ = content_safety.fit_long_text(n1["content"], 4500)
            p2 = prompts.render_prompt(
                pname,
                {
                    "write_mode": "continue",
                    "theme_title": proj["title"],
                    "industry": proj.get("industry") or "综合财经",
                    "target_length": str(final_len - final_len // 2),
                    "extra_instructions": f"【分段生成第 2/2 批】请紧接上文撰写后半部分章节（{part2_names}）、风险提示与结尾，在 content 中只输出后半部分新增内容，严禁重复前半部分已讲过的论据。{extra_instructions}",
                    "selected_opinion_block": op_block,
                    "outline_block": out_block,
                    "preference_block": pref_block,
                    "existing_draft_block": tail_context,
                    "materials_block": mat_block,
                },
            )
            m2 = ai_json.call_json_with_meta(
                purpose="deep_article_generation",
                prompt_name=pname,
                prompt=p2,
                system=DEEP_SYSTEM_PROMPT,
                max_tokens=4500,
                expect=dict,
                client=client,
            )
            n2 = _normalize_deep_result(m2["parsed"], n1["title"])
            normalized = {
                "title": n1["title"],
                "lead_paragraph": n1["lead_paragraph"],
                "sections": [*n1["sections"], *n2["sections"]],
                "content": (n1["content"].rstrip() + "\n\n" + n2["content"].lstrip()).strip(),
                "core_viewpoint": n1["core_viewpoint"] or n2["core_viewpoint"],
                "facts_used": list(dict.fromkeys([*n1["facts_used"], *n2["facts_used"]])),
                "risk_notes": list(dict.fromkeys([*n1["risk_notes"], *n2["risk_notes"]])),
            }
            provider_name, model_name = m2["provider"], m2["model"]
            total_attempts = int(m1["attempts"]) + int(m2["attempts"])
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - t0) * 1000)
        writing_studio_repo.finish_task_log(log_id, status="failed", latency_ms=latency, error_message=str(exc))
        writing_studio_repo.update_session(project_id, step_status="failed", last_error=str(exc))
        raise ArticleGenerationError(str(exc)) from exc

    latency = int((time.perf_counter() - t0) * 1000)

    if existing_art is not None and write_mode in ("continue", "section_rewrite"):
        final_content = (
            (existing_art["content"].rstrip() + "\n\n" + normalized["content"].lstrip()).strip()
            if write_mode == "continue" and existing_art["content"][:80] not in normalized["content"]
            else normalized["content"]
        )
        saved_art = writing_studio_repo.append_article_version(
            existing_art["id"],
            title=normalized["title"] or existing_art["title"],
            lead_paragraph=normalized["lead_paragraph"] or existing_art["lead_paragraph"],
            content=final_content,
            core_viewpoint=normalized["core_viewpoint"] or existing_art["core_viewpoint"],
            sections=normalized["sections"] or existing_art["sections"],
            change_type=f"deep_{write_mode}",
            optimization_action=write_mode,
            optimization_request=extra_instructions.strip(),
            change_note="AI 续写深度文章" if write_mode == "continue" else f"AI 局部重写（{extra_instructions[:40]}）",
            provider_name=provider_name,
            model_name=model_name,
            prompt_name=pname,
            prompt_version=pver,
        )
    else:
        saved_art = writing_studio_repo.create_generated_article(
            project_id=project_id,
            preference_id=active_pref["id"] if active_pref else None,
            article_type="deep_article",
            industry=proj.get("industry") or "",
            hot_topic_id=proj.get("hot_topic_id"),
            related_article_ids=proj.get("related_article_ids") or [],
            opinion_id=proj.get("selected_opinion_id"),
            outline_id=proj.get("selected_outline_id"),
            variant_key="deep",
            variant_label="财经深度长文",
            title=normalized["title"],
            lead_paragraph=normalized["lead_paragraph"],
            content=normalized["content"],
            core_viewpoint=normalized["core_viewpoint"] or proj.get("personal_viewpoint", ""),
            sections=normalized["sections"],
            data_sources=normalized["facts_used"],
            material_snapshot=_material_snapshot(project_id),
            provider_name=provider_name,
            model_name=model_name,
            prompt_name=pname,
            prompt_version=pver,
            change_note="AI 生成财经深度文章" + ("（分段控长模式）" if use_chunked else ""),
        )

    writing_studio_repo.finish_task_log(
        log_id,
        status="success",
        provider_name=provider_name,
        model_name=model_name,
        retry_count=max(0, total_attempts - (2 if use_chunked else 1)),
        latency_ms=latency,
        output_chars=len(saved_art["content"]),
        output_summary=f"完成深度文章 v{saved_art['version_no']}（{saved_art['word_count']} 字）",
        generated_article_id=saved_art["id"],
    )
    writing_studio_repo.mark_project_stage(
        project_id, "draft", "done", f"已生成深度文章（{saved_art['word_count']} 字）"
    )
    writing_studio_repo.update_session(project_id, current_step="draft", step_status="done", last_error="")
    return {"article": saved_art, "chunked": use_chunked, "model": model_name}
