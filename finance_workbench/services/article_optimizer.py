"""AI 文章单项优化器（模块九：14 种单项优化 + 自定义要求，保留修改前后对照与完整版本链）。"""

from __future__ import annotations

import time

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import ai_json, material_integrator, prompts, writing_strategies
from finance_workbench.services.ai_json import AIOutputError

SYSTEM_PROMPT = (
    "你是资深中文财经改稿主编。严格执行指定单项优化目标，绝不编造原稿与事实素材之外的数字与公司信息，"
    "绝不输出股票买卖建议。只输出合法 JSON。"
)

OPTIMIZATION_ACTIONS: dict[str, tuple[str, str]] = {
    "strengthen_viewpoint": (
        "观点强化",
        "让核心判断更鲜明具体、立场边界更清楚，避免模棱两可或复述新闻。",
    ),
    "add_info_increment": (
        "增加信息增量",
        "从已关联素材中补充行业背景、对比维度或深层机制，给读者提供超出快讯的新认知。",
    ),
    "add_industry_chain": (
        "增加产业链分析",
        "用通俗语言补足上下游传导关系，区分各环节壁垒、议价权与真实受益程度。",
    ),
    "add_fact_support": (
        "增加事实支撑",
        "将已关联事实素材中的具体细节与出处自然嵌入论证；素材未覆盖处标明需人工补数，严禁编造。",
    ),
    "improve_naturalness": (
        "提高表达自然度",
        "把书面腔、翻译腔改为自然流畅的成熟财经作者口吻，长短句错落有致。",
    ),
    "optimize_opening": (
        "优化文章开头",
        "砍掉慢热铺垫，前三句话直接切入核心冲突、反差事实或鲜明判断。",
    ),
    "optimize_title": (
        "优化标题",
        "优化标题使其更抓眼且严守事实分寸，与正文核心观点高度一致。",
    ),
    "optimize_ending": (
        "优化结尾",
        "去掉生硬提问（如“你怎么看”）和空洞口号，改为有余味、有边界感的理性收束。",
    ),
    "remove_repetition": (
        "删除重复内容",
        "合并或删去意思重复的句子与车轱辘话，让每一段都往前推进一层意思。",
    ),
    "compress_redundancy": (
        "压缩冗余文字",
        "精简修饰词与水词，在不损失核心事实和观点的前提下提高信息密度。",
    ),
    "improve_coherence": (
        "提高逻辑连贯性",
        "理顺段落之间的因果与递进衔接，补齐论证跳步。",
    ),
    "add_reader_empathy": (
        "增加普通读者共情",
        "贴近普通投资者或普通人的真实处境与体感，不虚构个人经历、不刻意制造焦虑。",
    ),
    "reduce_ai_tone": (
        "降低明显 AI 腔",
        "彻底清除连续排比句、“真正值得关注的是”“这才是最值得思考的地方”“总而言之”“毫无疑问”等 AI 痕迹。",
    ),
    "adjust_length": (
        "调整文章长度",
        "按目标字数合理扩充有效论据或精简篇幅，不注水重复。",
    ),
    "custom": (
        "自定义优化要求",
        "严格按照用户输入的自定义修改要求进行定向改稿。",
    ),
}


class ArticleOptimizerError(RuntimeError):
    """文章优化器异常。"""


def optimize_article(
    article_id: int,
    action_key: str,
    *,
    custom_instructions: str = "",
    target_length: int | None = None,
    client=None,
) -> dict:
    """对文章执行单项优化并写入 article_versions 新版本，完整保留修改前原稿与修改后新稿。"""
    if action_key not in OPTIMIZATION_ACTIONS:
        raise ArticleOptimizerError(f"不支持的优化类型：{action_key}")
    if action_key == "custom" and not (custom_instructions or "").strip():
        raise ArticleOptimizerError("选择「自定义优化要求」时请填写具体修改说明。")

    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ArticleOptimizerError(f"作品不存在：#{article_id}")
    if not (art.get("content") or "").strip():
        raise ArticleOptimizerError("文章正文为空，无法执行优化。")

    action_label, action_guide = OPTIMIZATION_ACTIONS[action_key]
    project_id = art.get("project_id")
    mat_block, _ = (
        material_integrator.build_materials_prompt_block(int(project_id), max_total_chars=6000, include_style_cases=False)
        if project_id
        else ("（未关联项目素材，请仅在原稿已有事实范围内优化表达）", [])
    )
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=art["title"], article_type=art["article_type"], industry=art.get("industry") or ""
    )
    desired_len = int(target_length or art.get("word_count") or 420)

    pname = "p3_article_optimizer"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "action_key": action_key,
            "action_label": action_label,
            "action_guide": action_guide,
            "target_length": f"约 {desired_len} 字",
            "custom_instructions": (custom_instructions or "无额外要求").strip(),
            "preference_block": pref_block,
            "materials_block": mat_block,
            "original_title": art["title"],
            "core_viewpoint": art.get("core_viewpoint") or "",
            "original_content": art["content"],
        },
    )
    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        generated_article_id=article_id,
        step_name=f"optimize_{action_key}",
        task_type="micro_headline_writing",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"执行单项优化：{action_label}",
    )
    t0 = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="article_optimization",
            prompt_name=pname,
            prompt=rendered,
            system=SYSTEM_PROMPT,
            max_tokens=5000,
            expect=dict,
            client=client,
        )
        parsed = meta["parsed"]
        revised_content = str(parsed.get("revised_content") or "").strip()
        if not revised_content:
            raise AIOutputError("优化结果缺少 revised_content")
    except Exception as exc:  # noqa: BLE001
        writing_studio_repo.finish_task_log(
            log_id, status="failed", latency_ms=int((time.perf_counter() - t0) * 1000), error_message=str(exc)
        )
        raise ArticleOptimizerError(str(exc)) from exc

    before_snapshot = art["content"]
    change_summary = str(parsed.get("change_summary") or f"执行「{action_label}」").strip()
    updated_art = writing_studio_repo.append_article_version(
        article_id,
        title=str(parsed.get("revised_title") or art["title"]).strip(),
        lead_paragraph=str(parsed.get("revised_lead") or art.get("lead_paragraph", "")).strip(),
        content=revised_content,
        core_viewpoint=str(parsed.get("core_viewpoint") or art.get("core_viewpoint", "")).strip(),
        change_type="ai_optimize",
        optimization_action=action_key,
        optimization_request=(custom_instructions or action_label).strip(),
        change_note=f"【{action_label}】{change_summary}",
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
        latency_ms=int((time.perf_counter() - t0) * 1000),
        output_chars=len(revised_content),
        output_summary=f"生成优化版本 v{updated_art['version_no']}（{action_label}）",
    )
    return {
        "article": updated_art,
        "action_key": action_key,
        "action_label": action_label,
        "before_content": before_snapshot,
        "after_content": revised_content,
        "change_summary": change_summary,
        "remaining_to_verify": [
            str(x).strip()
            for x in (parsed.get("remaining_to_verify") or [])
            if str(x).strip()
        ]
        if isinstance(parsed.get("remaining_to_verify"), list)
        else [],
        "model": meta["model"],
    }
