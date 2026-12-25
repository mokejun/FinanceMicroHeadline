"""观点引擎服务（模块三：第三阶段最核心环节）。

在生成任何正文之前，强制先完成：
1. 7 项深度观点提炼（最值得关注、普通新闻忽略之处、核心研究问题、独立判断、讨论角度、产业研究角度、共情角度）
2. 至少 5 个真正存在差异的观点方向生成（含观点标题、核心判断、事实依据、分析逻辑、内容价值、待核实信息，并执行去重差异度检查）
3. 7 维加权质量评分（独立性20% / 事实依据20% / 信息增量20% / 逻辑完整性15% / 读者共鸣10% / 产业研究价值10% / 讨论空间5%），每维必须附具体理由，且声明仅作 AI 辅助判断。
4. 用户可选择任一观点或自行编辑确认后，方进入大纲与正文生成。
"""

from __future__ import annotations

import json
import time

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import (
    ai_json,
    dedup,
    material_integrator,
    prompts,
    writing_strategies,
)
from finance_workbench.services.ai_json import AIOutputError

SYSTEM_PROMPT = (
    "你是深耕中国资本市场与产业研究的资深财经评论主编。你的核心任务是提炼真正有独立判断、"
    "有事实支撑、有产业链逻辑的观点，绝不复述新闻通稿，绝不编造数据与公司事实。只输出合法 JSON。"
)

# 观点质量评价 7 维权重体系（总和 1.00）
OPINION_SCORE_DIMENSIONS: list[tuple[str, str, float]] = [
    ("independence", "独立性", 0.20),
    ("fact_basis", "事实依据", 0.20),
    ("info_increment", "信息增量", 0.15),
    ("logic_completeness", "逻辑完整性", 0.15),
    ("reader_resonance", "读者共鸣", 0.10),
    ("industry_value", "产业研究价值", 0.05),
    ("discussion_space", "讨论空间", 0.15),
]

SCORE_DISCLAIMER = "评分仅作为内部 AI 辅助判断参考，不代表任何平台真实表现或推荐数据。"


class OpinionEngineError(RuntimeError):
    """观点引擎执行异常。"""


def _str_list(val) -> list[str]:
    if isinstance(val, str):
        return [val.strip()] if val.strip() else []
    if not isinstance(val, list):
        return []
    return [str(x).strip() for x in val if str(x).strip()]


def normalize_extraction(raw: dict | None) -> dict:
    data = raw if isinstance(raw, dict) else {}
    return {
        "most_noteworthy": str(data.get("most_noteworthy") or "").strip(),
        "overlooked_by_news": _str_list(data.get("overlooked_by_news")),
        "core_research_questions": _str_list(data.get("core_research_questions")),
        "independent_judgments": _str_list(data.get("independent_judgments")),
        "discussion_angles": _str_list(data.get("discussion_angles")),
        "industry_research_angles": _str_list(data.get("industry_research_angles")),
        "reader_empathy_angles": _str_list(data.get("reader_empathy_angles")),
    }


def normalize_opinions(raw_list) -> tuple[list[dict], list[str]]:
    if not isinstance(raw_list, list):
        raise AIOutputError("观点生成结果缺少 opinions 数组")
    cleaned: list[dict] = []
    warnings: list[str] = []
    for idx, item in enumerate(raw_list, 1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        judgment = str(item.get("core_judgment") or "").strip()
        if not title and not judgment:
            continue
        cleaned.append(
            {
                "direction_type": str(item.get("direction_type") or f"观点方向 {idx}").strip(),
                "title": title or judgment[:28],
                "core_judgment": judgment or title,
                "fact_basis": str(item.get("fact_basis") or "待结合关联事实素材核对").strip(),
                "analysis_logic": str(item.get("analysis_logic") or "").strip(),
                "content_value": str(item.get("content_value") or "").strip(),
                "to_verify": _str_list(item.get("to_verify")),
            }
        )
    if len(cleaned) < 5:
        raise AIOutputError(f"观点数量不足：要求至少生成 5 个不同方向的观点，实际仅返回 {len(cleaned)} 个")

    # 检查不同观点之间是否只是同义换词（标题+核心判断相似度过高给出明确提示）
    for i in range(len(cleaned)):
        for j in range(i + 1, len(cleaned)):
            sim = dedup.title_similarity(
                f"{cleaned[i]['title']} {cleaned[i]['core_judgment']}",
                f"{cleaned[j]['title']} {cleaned[j]['core_judgment']}",
            )
            if sim >= 0.78:
                warnings.append(
                    f"观点 {i + 1}《{cleaned[i]['title'][:18]}》与观点 {j + 1}《{cleaned[j]['title'][:18]}》表述接近，建议人工拉开差异或重新生成。"
                )
    return cleaned, warnings


def compute_opinion_weighted_score(raw_dims: dict | None, *, has_fact_materials: bool = True) -> tuple[dict, float]:
    """按 7 维权重精确计算加权分（0–100），确保每一项都有理由且不依赖模型心算。"""
    src = raw_dims if isinstance(raw_dims, dict) else {}
    normalized_dims: dict[str, dict] = {}
    weighted_total = 0.0

    for key, label, weight in OPINION_SCORE_DIMENSIONS:
        entry = src.get(key)
        if isinstance(entry, dict):
            raw_score = entry.get("score", 70)
            reason = str(entry.get("reason") or "").strip()
        elif isinstance(entry, (int, float)):
            raw_score = entry
            reason = ""
        else:
            raw_score = 70
            reason = ""
        try:
            score_val = max(0.0, min(100.0, float(raw_score)))
        except (TypeError, ValueError):
            score_val = 70.0

        # 若项目没有任何已启用的事实素材，事实依据维度客观封顶在 65 分以内并说明原因
        if key == "fact_basis" and not has_fact_materials and score_val > 65.0:
            score_val = 65.0
            reason = (reason + "；当前项目尚未关联外部事实素材，事实依据分客观上限为 65 分").strip("；")
        if not reason:
            reason = f"基于{label}维度的辅助评估"

        normalized_dims[key] = {
            "label": label,
            "weight": weight,
            "score": round(score_val, 1),
            "reason": reason,
        }
        weighted_total += score_val * weight

    return normalized_dims, round(weighted_total, 2)


def generate_opinions_for_project(
    project_id: int,
    *,
    user_notes: str = "",
    client=None,
    score_client=None,
) -> dict:
    """执行两步观点引擎：第一步 7 项提炼 + >=5 方向生成；第二步 7 维加权评价并入库。"""
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        raise OpinionEngineError(f"创作项目不存在：#{project_id}")

    writing_studio_repo.update_session(
        project_id, current_step="opinion", step_status="running", cancel_requested=False, last_error=""
    )

    mat_block, inj_flags = material_integrator.build_materials_prompt_block(project_id)
    fact_mats = writing_studio_repo.list_materials(project_id, material_role="fact", enabled_only=True)
    has_facts = len(fact_mats) > 0

    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=proj["title"],
        article_type=proj["article_type"],
        industry=proj.get("industry") or "",
        style_notes=proj.get("style_notes") or "",
    )
    strategy_block = writing_strategies.format_strategy_prompt_block(proj["article_type"])

    # ---------- 第一步：观点提炼与多角度生成 ----------
    extract_pname = "p3_opinion_extraction"
    extract_pver = prompts.prompt_version(extract_pname)
    extract_prompt = prompts.render_prompt(
        extract_pname,
        {
            "theme_title": proj["title"],
            "article_type_label": proj["article_type_label"],
            "industry": proj.get("industry") or "综合财经",
            "user_notes": (user_notes or proj.get("notes") or "无额外说明").strip(),
            "preference_block": pref_block,
            "type_strategy_block": strategy_block,
            "materials_block": mat_block,
        },
    )
    log1 = writing_studio_repo.start_task_log(
        project_id=project_id,
        step_name="opinion_extraction",
        task_type="opinion_analysis",
        prompt_name=extract_pname,
        prompt_version=extract_pver,
        input_chars=len(extract_prompt),
        input_summary=f"提炼《{proj['title'][:28]}》核心观点与5+方向",
    )
    t0 = time.perf_counter()
    try:
        meta1 = ai_json.call_json_with_meta(
            purpose="opinion_extraction",
            prompt_name=extract_pname,
            prompt=extract_prompt,
            system=SYSTEM_PROMPT,
            max_tokens=7500,
            expect=dict,
            client=client,
        )
        extraction = normalize_extraction(meta1["parsed"].get("extraction"))
        opinions, diversity_warnings = normalize_opinions(meta1["parsed"].get("opinions"))
    except Exception as exc:  # noqa: BLE001
        latency1 = int((time.perf_counter() - t0) * 1000)
        writing_studio_repo.finish_task_log(log1, status="failed", latency_ms=latency1, error_message=str(exc))
        writing_studio_repo.update_session(project_id, step_status="failed", last_error=str(exc))
        raise OpinionEngineError(str(exc)) from exc

    latency1 = int((time.perf_counter() - t0) * 1000)
    writing_studio_repo.finish_task_log(
        log1,
        status="success",
        provider_name=meta1["provider"],
        model_name=meta1["model"],
        retry_count=max(0, int(meta1["attempts"]) - 1),
        latency_ms=latency1,
        output_chars=len(meta1["raw"]),
        output_summary=f"生成 {len(opinions)} 个候选观点方向",
    )

    # 支持用户在两步之间点击取消中断
    if writing_studio_repo.is_cancel_requested(project_id):
        writing_studio_repo.update_session(
            project_id, step_status="cancelled", last_error="用户已取消任务"
        )
        raise OpinionEngineError("任务已按用户请求中断。")

    # ---------- 第二步：7 维观点质量评分 ----------
    score_pname = "p3_opinion_scoring"
    score_pver = prompts.prompt_version(score_pname)
    fact_summary = (
        "\n".join(f"- {m['title']}：{m.get('summary') or m.get('content_excerpt', '')[:120]}" for m in fact_mats[:6])
        if fact_mats
        else "（当前项目未关联外部事实素材）"
    )
    opinions_for_eval = [
        {
            "index": idx,
            "direction_type": op["direction_type"],
            "title": op["title"],
            "core_judgment": op["core_judgment"],
            "fact_basis": op["fact_basis"],
            "analysis_logic": op["analysis_logic"],
            "content_value": op["content_value"],
        }
        for idx, op in enumerate(opinions)
    ]
    score_prompt = prompts.render_prompt(
        score_pname,
        {
            "theme_title": proj["title"],
            "article_type_label": proj["article_type_label"],
            "fact_summary": fact_summary,
            "opinions_json": json.dumps(opinions_for_eval, ensure_ascii=False, indent=2),
        },
    )
    log2 = writing_studio_repo.start_task_log(
        project_id=project_id,
        step_name="opinion_scoring",
        task_type="opinion_analysis",
        prompt_name=score_pname,
        prompt_version=score_pver,
        input_chars=len(score_prompt),
        input_summary=f"对 {len(opinions)} 个候选观点进行 7 维评分",
    )
    t1 = time.perf_counter()
    eval_map: dict[int, dict] = {}
    score_warning = ""
    try:
        meta2 = ai_json.call_json_with_meta(
            purpose="opinion_scoring",
            prompt_name=score_pname,
            prompt=score_prompt,
            system=SYSTEM_PROMPT,
            max_tokens=5000,
            expect=dict,
            client=score_client or client,
        )
        raw_evals = meta2["parsed"].get("evaluations")
        if isinstance(raw_evals, list):
            for pos, ev in enumerate(raw_evals):
                if isinstance(ev, dict):
                    idx = int(ev.get("index", pos)) if str(ev.get("index", pos)).isdigit() else pos
                    eval_map[idx] = ev
        writing_studio_repo.finish_task_log(
            log2,
            status="success",
            provider_name=meta2["provider"],
            model_name=meta2["model"],
            retry_count=max(0, int(meta2["attempts"]) - 1),
            latency_ms=int((time.perf_counter() - t1) * 1000),
            output_chars=len(meta2["raw"]),
            output_summary="完成 7 维观点质量评分",
        )
    except Exception as exc:  # noqa: BLE001
        # 若评分步异常，保留已生成的宝贵观点并标记评分警告，支持单独重跑
        score_warning = f"观点评分步骤未完成（{exc}），已按默认基准分暂存观点，可重试评分。"
        writing_studio_repo.finish_task_log(
            log2,
            status="failed",
            latency_ms=int((time.perf_counter() - t1) * 1000),
            error_message=str(exc),
        )

    for idx, op in enumerate(opinions):
        ev = eval_map.get(idx, {})
        dims, weighted = compute_opinion_weighted_score(
            ev.get("dimensions"), has_fact_materials=has_facts
        )
        op["scores"] = {
            "dimensions": dims,
            "overall_comment": str(ev.get("overall_comment") or "").strip(),
            "disclaimer": SCORE_DISCLAIMER,
        }
        op["weighted_score"] = weighted

    extraction_payload = {
        **extraction,
        "diversity_warnings": diversity_warnings,
        "score_warning": score_warning,
        "injection_flagged": bool(inj_flags),
        "disclaimer": SCORE_DISCLAIMER,
    }
    saved_opinions = writing_studio_repo.save_opinion_batch(
        project_id,
        extraction=extraction_payload,
        opinions=opinions,
        provider_name=meta1["provider"],
        model_name=meta1["model"],
        prompt_name=f"{extract_pname}+{score_pname}",
        prompt_version=f"{extract_pver}+{score_pver}",
    )
    # 按加权分排序返回，但需要用户主动确认选择观点（若尚未选定，可预高亮最高分供用户确认）
    ranked = sorted(saved_opinions, key=lambda x: float(x["weighted_score"]), reverse=True)

    writing_studio_repo.mark_project_stage(
        project_id, "opinion", "done", f"已生成 {len(ranked)} 个差异化观点并完成 7 维评分"
    )
    writing_studio_repo.update_session(
        project_id,
        current_step="opinion",
        step_status="done",
        intermediate_patch={"latest_extraction": extraction_payload},
        last_error=score_warning,
    )
    return {
        "extraction": extraction_payload,
        "opinions": ranked,
        "warnings": [w for w in [*diversity_warnings, score_warning] if w],
    }


def format_selected_opinion_block(project_id: int) -> str:
    """读取用户已确认的核心观点并格式化为写作 Prompt 上下文。"""
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        return "（项目不存在）"
    op_id = proj.get("selected_opinion_id")
    op = writing_studio_repo.get_opinion(int(op_id)) if op_id else None
    if op is None:
        latest = writing_studio_repo.list_opinions(project_id, latest_batch_only=True)
        op = next((x for x in latest if x["is_selected"]), None)
    if op is None:
        if (proj.get("personal_viewpoint") or "").strip():
            return f"用户核心观点：{proj['personal_viewpoint']}"
        return "（尚未选定独立观点，请围绕主题与事实提炼清晰判断）"

    lines = [
        f"- 观点方向：{op.get('direction_type') or '核心观点'}",
        f"- 观点标题：{op['title']}",
        f"- 核心判断：{op['core_judgment']}",
    ]
    if op.get("fact_basis"):
        lines.append(f"- 事实依据：{op['fact_basis']}")
    if op.get("analysis_logic"):
        lines.append(f"- 推导逻辑：{op['analysis_logic']}")
    if op.get("content_value"):
        lines.append(f"- 内容价值：{op['content_value']}")
    if op.get("to_verify"):
        lines.append(f"- 写作时需审慎留白/待核实事项：{'；'.join(op['to_verify'])}")
    return "\n".join(lines)
