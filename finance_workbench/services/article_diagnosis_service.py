"""文章质量诊断服务（模块十一）。

实现：
1. 8 维加权评价体系（事实准确性20% / 独立观点20% / 信息增量15% / 逻辑完整性15% / 开头吸引力10% /
   表达自然度10% / 产业分析价值5% / 读者共鸣5%），逐项提供具体原因。
2. 非主观事实准确性硬约束：无可靠来源或存在未核实/违规风险时，禁止给事实准确性打高分，自动封顶并标记“待核实”。
3. 结合反 AI 腔短语检测与外部研究文章 15 字连续片段原创性比对。
4. 明确声明评分仅作内部辅助指标，不代表平台推荐概率，不承诺爆款。
"""

from __future__ import annotations

import json
import time

from finance_workbench.models import (
    materials_repo,
    preferences_repo,
    writing_studio_repo,
)
from finance_workbench.services import (
    ai_json,
    article_ai_analysis,
    fact_check_service,
    prompts,
    writing_strategies,
)

SYSTEM_PROMPT = (
    "你是严谨客观的中文财经内容主编。诊断文章必须直指问题，禁止讨好式虚高打分；"
    "缺乏可靠事实来源时事实准确性绝不能打高分。只输出合法 JSON。"
)

DIAGNOSIS_DIMENSIONS: list[tuple[str, str, float]] = [
    ("fact_accuracy", "事实准确性", 0.20),
    ("independent_view", "独立观点", 0.20),
    ("info_increment", "信息增量", 0.15),
    ("logic_completeness", "逻辑完整性", 0.15),
    ("opening_attraction", "开头吸引力", 0.10),
    ("natural_expression", "表达自然度", 0.10),
    ("industry_value", "产业分析价值", 0.05),
    ("reader_resonance", "读者共鸣", 0.05),
]

DIAGNOSIS_DISCLAIMER = (
    "文章质量评分仅为系统内部写作辅助指标，不代表今日头条等平台的实际推荐概率，也不承诺爆款。"
)


class ArticleDiagnosisError(RuntimeError):
    """文章质量诊断异常。"""


def _str_list(val) -> list[str]:
    if isinstance(val, str):
        return [val.strip()] if val.strip() else []
    if not isinstance(val, list):
        return []
    return [str(x).strip() for x in val if str(x).strip()]


def _check_originality_against_sources(art: dict) -> list[str]:
    warnings: list[str] = []
    body = art.get("content") or ""
    if not body:
        return warnings

    for aid in art.get("related_article_ids") or []:
        ref = materials_repo.get_material(int(aid))
        if ref and ref.get("content"):
            copied = article_ai_analysis.find_copied_fragments(ref["content"], body, window=15, limit=3)
            for frag in copied:
                warnings.append(f"与关联研究文章《{ref['title'][:22]}》存在连续相同片段「{frag}」，请用自己的语言重写。")

    for ex in preferences_repo.list_writing_examples(example_type="positive")[:10]:
        if ex.get("content"):
            copied = article_ai_analysis.find_copied_fragments(ex["content"], body, window=15, limit=2)
            for frag in copied:
                warnings.append(f"与知识库案例《{ex['title'][:22]}》存在连续相同片段「{frag}」，案例仅供学习结构不能照搬。")
    return warnings


def compute_diagnosis_scores(
    raw_dims: dict | None,
    *,
    has_fact_sources: bool,
    latest_fact_check: dict | None,
    ai_cliches: list[str],
) -> tuple[dict, float, bool]:
    """计算 8 维加权综合分，并对事实准确性与表达自然度施加客观规则约束。"""
    src = raw_dims if isinstance(raw_dims, dict) else {}
    dims: dict[str, dict] = {}
    fact_capped = False

    for key, label, weight in DIAGNOSIS_DIMENSIONS:
        entry = src.get(key)
        if isinstance(entry, dict):
            raw_score = entry.get("score", 72)
            reason = str(entry.get("reason") or "").strip()
        elif isinstance(entry, (int, float)):
            raw_score = entry
            reason = ""
        else:
            raw_score = 72
            reason = ""
        try:
            score_val = max(0.0, min(100.0, float(raw_score)))
        except (TypeError, ValueError):
            score_val = 72.0

        status_tag = "正常"
        if key == "fact_accuracy":
            if not has_fact_sources:
                if score_val > 58.0:
                    score_val = 58.0
                fact_capped = True
                status_tag = "待核实（无可靠来源）"
                reason = (reason + "；【待核实】当前未关联可靠事实素材，事实准确性不予高分，最高封顶 58 分").strip("；")
            elif latest_fact_check is not None:
                if (
                    latest_fact_check.get("unproven_count", 0) > 0
                    or latest_fact_check.get("investment_warnings")
                    or latest_fact_check.get("company_warnings")
                ):
                    if score_val > 55.0:
                        score_val = 55.0
                    fact_capped = True
                    status_tag = "待核实（含无依据/高风险项）"
                    reason = (reason + "；【待核实】事实核查发现当前素材无法证明的表述或公司/合规风险，封顶 55 分").strip("；")
                elif latest_fact_check.get("need_verify_count", 0) > 0 and score_val > 72.0:
                    score_val = 72.0
                    fact_capped = True
                    status_tag = "待核实（含待补证数据）"
                    reason = (reason + f"；【待核实】仍有 {latest_fact_check['need_verify_count']} 处数据待核对权威出处，封顶 72 分").strip("；")

        if key == "natural_expression" and ai_cliches and score_val > 70.0:
            score_val = max(55.0, score_val - 8.0 * len(ai_cliches))
            reason = (reason + f"；检测到典型 AI 套话（{'、'.join(ai_cliches[:3])}），扣减自然度得分").strip("；")

        if not reason:
            reason = f"{label}维度综合评估"

        dims[key] = {
            "label": label,
            "weight": weight,
            "score": round(score_val, 1),
            "status_tag": status_tag,
            "reason": reason,
        }

    total = sum(dims[k]["score"] * w for k, _, w in DIAGNOSIS_DIMENSIONS)
    return dims, round(total, 2), fact_capped


def diagnose_article(
    article_id: int,
    *,
    run_fact_check_if_missing: bool = False,
    client=None,
) -> dict:
    """对作品执行 8 维质量诊断并写入 article_diagnostics 及兼容表 revision_records。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ArticleDiagnosisError(f"作品不存在：#{article_id}")
    project_id = art.get("project_id")

    fact_mats = (
        writing_studio_repo.list_materials(int(project_id), material_role="fact", enabled_only=True)
        if project_id
        else []
    )
    _, raw_ref = fact_check_service.build_reference_materials_for_fact_check(project_id, art["content"])
    has_fact_sources = bool(fact_mats)

    latest_fc = (
        writing_studio_repo.get_fact_check_record(int(art["latest_fact_check_id"]))
        if art.get("latest_fact_check_id")
        else None
    )
    if latest_fc is None and run_fact_check_if_missing:
        latest_fc = fact_check_service.run_fact_check(article_id, client=client)

    fc_summary = "尚未单独执行事实核查。"
    if latest_fc is not None:
        fc_summary = (
            f"状态={latest_fc['overall_status']}｜已有来源支持 {latest_fc['sourced_count']} 条｜"
            f"需核实 {latest_fc['need_verify_count']} 条｜无法证明 {latest_fc['unproven_count']} 条；"
            f"{latest_fc.get('summary') or ''}"
        )
    else:
        guards = fact_check_service.scan_deterministic_guards(f"{art['title']}\n{art['content']}", raw_ref)
        if guards["unverified_numbers"] or guards["company_warnings"] or guards["investment_warnings"]:
            fc_summary = (
                f"规则预检发现：未印证数字 {len(guards['unverified_numbers'])} 处、"
                f"公司表述风险 {len(guards['company_warnings'])} 处、投资合规警告 {len(guards['investment_warnings'])} 处。"
            )

    mats_summary = (
        f"已关联可靠事实素材 {len(fact_mats)} 条：" + "；".join(m["title"] for m in fact_mats[:5])
        if fact_mats
        else "未关联任何外部事实素材（请对文中所有具体事实与数据保持待核实态度）"
    )

    active_pref = preferences_repo.get_active_preference()
    ai_cliches = writing_strategies.detect_ai_cliches(
        art["content"], active_pref.get("forbidden_phrases") if active_pref else None
    )
    orig_warnings = _check_originality_against_sources(art)

    pname = "p3_article_diagnosis"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "article_type_label": art["article_type_label"],
            "industry": art.get("industry") or "综合财经",
            "core_viewpoint": art.get("core_viewpoint") or "（未填写）",
            "fact_check_summary": fc_summary,
            "materials_summary": mats_summary,
            "article_title": art["title"],
            "article_content": art["content"][:7000],
        },
    )
    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        generated_article_id=article_id,
        step_name="article_diagnosis",
        task_type="article_quality_check",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"8维文章质量诊断：《{art['title'][:26]}》",
    )
    t0 = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="article_diagnosis",
            prompt_name=pname,
            prompt=rendered,
            system=SYSTEM_PROMPT,
            max_tokens=3200,
            expect=dict,
            client=client,
        )
        parsed = meta["parsed"]
    except Exception as exc:  # noqa: BLE001
        writing_studio_repo.finish_task_log(
            log_id, status="failed", latency_ms=int((time.perf_counter() - t0) * 1000), error_message=str(exc)
        )
        raise ArticleDiagnosisError(str(exc)) from exc

    dims, overall_score, fact_capped = compute_diagnosis_scores(
        parsed.get("dimensions"),
        has_fact_sources=has_fact_sources,
        latest_fact_check=latest_fc,
        ai_cliches=ai_cliches,
    )
    must_fix = _str_list(parsed.get("must_fix"))
    if fact_capped and not any("待核实" in m or "来源" in m for m in must_fix):
        must_fix.insert(0, "【待核实】补充可靠事实与数据来源，或删改无依据的数字与公司判断")
    for cliche in ai_cliches:
        msg = f"清理明显 AI 套话：「{cliche}」"
        if msg not in must_fix:
            must_fix.append(msg)
    for ow in orig_warnings:
        if ow not in must_fix:
            must_fix.insert(0, ow)

    summary_text = str(parsed.get("summary") or "").strip()
    record = writing_studio_repo.save_diagnostic_record(
        generated_article_id=article_id,
        project_id=project_id,
        article_version_no=int(art.get("version_no") or 1),
        title_snapshot=art["title"],
        content_snapshot=art["content"],
        overall_score=overall_score,
        dimensions={**dims, "_disclaimer": DIAGNOSIS_DISCLAIMER},
        fact_accuracy_capped=fact_capped,
        strengths=_str_list(parsed.get("strengths")),
        issues=_str_list(parsed.get("issues")),
        must_fix=must_fix,
        suggestions=_str_list(parsed.get("suggestions")),
        optional_directions=_str_list(parsed.get("optional_directions")),
        ai_tone_hits=ai_cliches,
        originality_warnings=orig_warnings,
        summary=summary_text,
        provider_name=meta["provider"],
        model_name=meta["model"],
        prompt_name=pname,
        prompt_version=pver,
    )

    # 同步写入第一阶段 revision_records 兼容表，方便个人知识库统一检索诊断轨迹
    preferences_repo.add_revision_record(
        generated_article_id=article_id,
        title=art["title"],
        original_content=art["content"],
        revised_content="",
        diagnosis_report={
            "overall_score": overall_score,
            "dimensions": dims,
            "must_fix": must_fix,
            "authenticity_check": dims["fact_accuracy"]["status_tag"],
            "originality_risk": "；".join(orig_warnings) if orig_warnings else "未发现与关联样本连续雷同片段",
            "disclaimer": DIAGNOSIS_DISCLAIMER,
        },
        overall_score=overall_score,
        model_name=meta["model"],
    )

    writing_studio_repo.finish_task_log(
        log_id,
        status="success",
        provider_name=meta["provider"],
        model_name=meta["model"],
        retry_count=max(0, int(meta["attempts"]) - 1),
        latency_ms=int((time.perf_counter() - t0) * 1000),
        output_chars=len(meta["raw"]),
        output_summary=f"质量诊断完成：综合分 {overall_score}（事实封顶={fact_capped}）",
    )
    if project_id:
        writing_studio_repo.mark_project_stage(int(project_id), "diagnosis", "done", f"综合评分 {overall_score}")
    return record
