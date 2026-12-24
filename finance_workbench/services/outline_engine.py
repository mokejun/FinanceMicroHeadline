"""文章结构与大纲生成服务（模块六第四步 & 4.5 大纲确认机制）。"""

from __future__ import annotations

import time

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import (
    ai_json,
    material_integrator,
    opinion_engine,
    prompts,
    writing_strategies,
)
from finance_workbench.services.ai_json import AIOutputError

SYSTEM_PROMPT = (
    "你是资深中文财经写作架构师。请根据已确认的核心观点、创作体裁与真实素材设计逻辑严密、"
    "不套路化的结构大纲，绝不编造未核实数据，只输出合法 JSON。"
)


class OutlineEngineError(RuntimeError):
    """文章大纲生成异常。"""


def _str_list(val) -> list[str]:
    if isinstance(val, str):
        return [val.strip()] if val.strip() else []
    if not isinstance(val, list):
        return []
    return [str(x).strip() for x in val if str(x).strip()]


def normalize_outline(data: dict) -> dict:
    if not isinstance(data, dict):
        raise AIOutputError("文章大纲结果必须是 JSON 对象")
    raw_sections = data.get("sections")
    if not isinstance(raw_sections, list) or not raw_sections:
        raise AIOutputError("文章大纲缺少 sections 章节列表")
    sections: list[dict] = []
    for idx, item in enumerate(raw_sections, 1):
        if isinstance(item, str) and item.strip():
            sections.append(
                {"heading": f"第 {idx} 部分", "core_point": item.strip(), "fact_support": "", "target_words": 150}
            )
        elif isinstance(item, dict):
            heading = str(item.get("heading") or f"第 {idx} 部分").strip()
            core_point = str(item.get("core_point") or "").strip()
            if heading or core_point:
                try:
                    twords = max(40, int(item.get("target_words") or 150))
                except (TypeError, ValueError):
                    twords = 150
                sections.append(
                    {
                        "heading": heading,
                        "core_point": core_point,
                        "fact_support": str(item.get("fact_support") or "").strip(),
                        "target_words": twords,
                    }
                )
    if not sections:
        raise AIOutputError("文章大纲未能解析出有效段落结构")
    return {
        "title_suggestion": str(data.get("title_suggestion") or "").strip(),
        "lead_idea": str(data.get("lead_idea") or "").strip(),
        "sections": sections,
        "chain_points": _str_list(data.get("chain_points")),
        "key_data_needed": _str_list(data.get("key_data_needed")),
        "risk_points": _str_list(data.get("risk_points")),
        "closing_idea": str(data.get("closing_idea") or "").strip(),
    }


def generate_outline_for_project(
    project_id: int,
    *,
    target_length: int | None = None,
    user_notes: str = "",
    auto_confirm: bool = False,
    client=None,
) -> dict:
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        raise OutlineEngineError(f"创作项目不存在：#{project_id}")

    writing_studio_repo.update_session(
        project_id, current_step="outline", step_status="running", cancel_requested=False, last_error=""
    )
    final_len = max(80, int(target_length or proj.get("target_length") or 420))
    mat_block, _ = material_integrator.build_materials_prompt_block(project_id)
    op_block = opinion_engine.format_selected_opinion_block(project_id)
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=proj["title"],
        article_type=proj["article_type"],
        industry=proj.get("industry") or "",
        style_notes=proj.get("style_notes") or "",
    )
    strategy_block = writing_strategies.format_strategy_prompt_block(proj["article_type"])

    pname = "p3_article_outline"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "article_type_label": proj["article_type_label"],
            "article_type": proj["article_type"],
            "industry": proj.get("industry") or "综合财经",
            "target_length": str(final_len),
            "theme_title": proj["title"],
            "user_notes": (user_notes or proj.get("notes") or "无").strip(),
            "type_strategy_block": strategy_block,
            "selected_opinion_block": op_block,
            "preference_block": pref_block,
            "materials_block": mat_block,
        },
    )
    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        step_name="outline_generation",
        task_type="deep_article_writing",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"生成《{proj['title'][:28]}》文章大纲（目标 {final_len} 字）",
    )
    t0 = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="outline_generation",
            prompt_name=pname,
            prompt=rendered,
            system=SYSTEM_PROMPT,
            max_tokens=2600,
            expect=dict,
            client=client,
        )
        normalized = normalize_outline(meta["parsed"])
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - t0) * 1000)
        writing_studio_repo.finish_task_log(log_id, status="failed", latency_ms=latency, error_message=str(exc))
        writing_studio_repo.update_session(project_id, step_status="failed", last_error=str(exc))
        raise OutlineEngineError(str(exc)) from exc

    latency = int((time.perf_counter() - t0) * 1000)
    saved = writing_studio_repo.save_outline(
        project_id,
        opinion_id=proj.get("selected_opinion_id"),
        title_suggestion=normalized["title_suggestion"] or proj["title"],
        lead_idea=normalized["lead_idea"],
        target_length=final_len,
        sections=normalized["sections"],
        key_data_needed=normalized["key_data_needed"],
        chain_points=normalized["chain_points"],
        risk_points=normalized["risk_points"],
        closing_idea=normalized["closing_idea"],
        is_confirmed=auto_confirm,
        provider_name=meta["provider"],
        model_name=meta["model"],
        prompt_name=pname,
        prompt_version=pver,
    )
    writing_studio_repo.finish_task_log(
        log_id,
        status="success",
        provider_name=meta["provider"],
        model_name=meta["model"],
        retry_count=max(0, int(meta["attempts"]) - 1),
        latency_ms=latency,
        output_chars=len(meta["raw"]),
        output_summary=f"生成大纲 v{saved['version_no']}（共 {len(saved['sections'])} 节）",
    )
    writing_studio_repo.mark_project_stage(
        project_id, "outline", "done", f"已生成大纲 v{saved['version_no']}"
    )
    writing_studio_repo.update_session(project_id, current_step="outline", step_status="done", last_error="")
    return saved


def format_outline_prompt_block(project_id: int) -> str:
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        return "（无大纲）"
    oid = proj.get("selected_outline_id")
    outline = writing_studio_repo.get_outline(int(oid)) if oid else None
    if outline is None:
        outlines = writing_studio_repo.list_outlines(project_id)
        outline = outlines[0] if outlines else None
    if outline is None:
        return "（尚未单独生成大纲，请按体裁推荐结构与主题自然推进）"

    lines = [
        f"建议标题：{outline.get('title_suggestion') or proj['title']}",
        f"开头切入设计：{outline.get('lead_idea') or '直接从核心事实或判断切入'}",
        "章节/段落推进：",
    ]
    for idx, sec in enumerate(outline.get("sections") or [], 1):
        line = f"  {idx}. 【{sec.get('heading', '')}】{sec.get('core_point', '')}"
        if sec.get("fact_support"):
            line += f"（论据：{sec['fact_support']}）"
        if sec.get("target_words"):
            line += f" [约{sec['target_words']}字]"
        lines.append(line)
    if outline.get("chain_points"):
        lines.append("产业链要点：" + "；".join(outline["chain_points"]))
    if outline.get("risk_points"):
        lines.append("风险提示要点：" + "；".join(outline["risk_points"]))
    if outline.get("closing_idea"):
        lines.append(f"结尾收束：{outline['closing_idea']}")
    return "\n".join(lines)
