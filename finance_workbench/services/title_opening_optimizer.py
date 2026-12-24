"""标题与开头专项优化服务（模块八）。

实现：
1. 至少 5 个备选标题生成（覆盖观点型、悬念型、信息差型、产业分析型、情绪共鸣型），附吸引点、适用风格、潜在问题，并执行反标题党与虚假数字合规检查。
2. 至少 3 个开头生成（覆盖事件切入、观点切入、反差或共情切入），检查是否拖沓铺垫。
"""

from __future__ import annotations

import re
import time

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import ai_json, prompts, writing_strategies
from finance_workbench.services.ai_json import AIOutputError

SYSTEM_PROMPT = (
    "你是资深中文财经主编。拟定标题与开头必须严守事实分寸，禁止夸大震惊体、禁止无依据数字与内幕暗示、"
    "禁止慢热空泛铺垫。只输出合法 JSON。"
)

REQUIRED_TITLE_TYPES: tuple[str, ...] = (
    "观点型",
    "悬念型",
    "信息差型",
    "产业分析型",
    "情绪共鸣型",
)

REQUIRED_OPENING_TYPES: tuple[str, ...] = (
    "事件切入",
    "观点切入",
    "反差或共情切入",
)

_EXAGGERATED_PATTERNS: tuple[str, ...] = (
    "刚刚！",
    "震惊",
    "全网炸锅",
    "彻底爆了",
    "今夜无眠",
    "史诗级",
    "内部流出",
    "内幕曝光",
    "主力曝光",
    "必涨",
    "躺赢",
    "暴赚",
)

_SLOW_PREAMBLE_PREFIXES: tuple[str, ...] = (
    "近年来，随着",
    "随着科技的飞速发展",
    "众所周知",
    "在当今这个",
    "自古以来",
)

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?(?:%|倍|亿元|万元|亿美元|万亿)")


class TitleOpeningError(RuntimeError):
    """标题与开头生成异常。"""


def check_title_compliance(title: str, body_text: str, extra_source_text: str = "") -> list[str]:
    """检查标题是否存在夸大紧迫感、内幕暗示或正文未出现的数字。"""
    warnings: list[str] = []
    clean = (title or "").strip()
    for bad in _EXAGGERATED_PATTERNS:
        if bad in clean:
            warnings.append(f"含夸张/虚假紧迫感或内幕暗示词「{bad}」，建议改用平实准确表述")
    ref_blob = f"{body_text or ''}\n{extra_source_text or ''}"
    for num in _NUMBER_RE.findall(clean):
        if num not in ref_blob:
            warnings.append(f"标题出现数字「{num}」，但正文中未见一致数据，请核实防失实")
    return warnings


def check_opening_compliance(opening: str) -> list[str]:
    warnings: list[str] = []
    clean = (opening or "").strip()
    for slow in _SLOW_PREAMBLE_PREFIXES:
        if clean.startswith(slow) or slow in clean[:30]:
            warnings.append(f"开头存在慢热背景铺垫「{slow}」，建议直接落到具体事件或核心判断")
    if any(p in clean for p in ("我有个朋友", "我认识一位老股民", "我表哥去年")):
        warnings.append("疑似使用虚构身边人物故事切入，请确保非编造个人经历")
    return warnings


def generate_titles_for_article(article_id: int, *, client=None) -> list[dict]:
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise TitleOpeningError(f"作品不存在：#{article_id}")
    project_id = art.get("project_id")
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=art["title"], article_type=art["article_type"], industry=art.get("industry") or ""
    )
    pname = "p3_title_generation"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "article_type_label": art["article_type_label"],
            "core_viewpoint": art.get("core_viewpoint") or "见正文",
            "current_title": art["title"],
            "preference_block": pref_block,
            "article_content": art["content"][:5000],
        },
    )
    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        generated_article_id=article_id,
        step_name="title_generation",
        task_type="title_optimization",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"为《{art['title'][:26]}》生成 5+ 备选标题",
    )
    t0 = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="title_generation",
            prompt_name=pname,
            prompt=rendered,
            system=SYSTEM_PROMPT,
            max_tokens=2200,
            expect=dict,
            client=client,
        )
        raw_titles = meta["parsed"].get("titles")
        if not isinstance(raw_titles, list) or len(raw_titles) < 5:
            raise AIOutputError(
                f"标题生成数量不足：要求至少 5 个备选标题，实际返回 {len(raw_titles) if isinstance(raw_titles, list) else 0} 个"
            )
    except Exception as exc:  # noqa: BLE001
        writing_studio_repo.finish_task_log(
            log_id, status="failed", latency_ms=int((time.perf_counter() - t0) * 1000), error_message=str(exc)
        )
        raise TitleOpeningError(str(exc)) from exc

    mats_text = ""
    if project_id:
        mats = writing_studio_repo.list_materials(int(project_id), material_role="fact", enabled_only=True)
        mats_text = "\n".join(m.get("full_content", "") for m in mats)

    items: list[dict] = []
    for idx, entry in enumerate(raw_titles):
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("content") or entry.get("title") or "").strip()
        if not text:
            continue
        stype = str(entry.get("style_type") or REQUIRED_TITLE_TYPES[idx % len(REQUIRED_TITLE_TYPES)]).strip()
        warns = check_title_compliance(text, art["content"], mats_text)
        issue = str(entry.get("potential_issue") or "").strip()
        if warns and not issue:
            issue = "；".join(warns)
        items.append(
            {
                "style_type": stype,
                "content": text,
                "attraction_point": str(entry.get("attraction_point") or "").strip(),
                "applicable_style": str(entry.get("applicable_style") or "").strip(),
                "potential_issue": issue,
                "compliance_warnings": warns,
            }
        )
    if len(items) < 5:
        raise TitleOpeningError("解析出的有效标题不足 5 条，请重试。")

    saved = writing_studio_repo.save_title_items(
        project_id=project_id,
        generated_article_id=article_id,
        item_kind="title",
        items=items,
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
        output_chars=len(meta["raw"]),
        output_summary=f"生成 {len(saved)} 个备选标题",
    )
    return saved


def generate_openings_for_article(article_id: int, *, client=None) -> list[dict]:
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise TitleOpeningError(f"作品不存在：#{article_id}")
    project_id = art.get("project_id")
    pref_block = writing_strategies.build_dynamic_style_context(
        theme_title=art["title"], article_type=art["article_type"], industry=art.get("industry") or ""
    )
    pname = "p3_opening_generation"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "article_type_label": art["article_type_label"],
            "current_title": art["title"],
            "core_viewpoint": art.get("core_viewpoint") or "见正文",
            "preference_block": pref_block,
            "article_content": art["content"][:5000],
        },
    )
    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        generated_article_id=article_id,
        step_name="opening_optimization",
        task_type="title_optimization",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"为《{art['title'][:26]}》生成 3+ 切入开头",
    )
    t0 = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="opening_optimization",
            prompt_name=pname,
            prompt=rendered,
            system=SYSTEM_PROMPT,
            max_tokens=2200,
            expect=dict,
            client=client,
        )
        raw_openings = meta["parsed"].get("openings")
        if not isinstance(raw_openings, list) or len(raw_openings) < 3:
            raise AIOutputError(
                f"开头备选数量不足：要求至少 3 个开头，实际返回 {len(raw_openings) if isinstance(raw_openings, list) else 0} 个"
            )
    except Exception as exc:  # noqa: BLE001
        writing_studio_repo.finish_task_log(
            log_id, status="failed", latency_ms=int((time.perf_counter() - t0) * 1000), error_message=str(exc)
        )
        raise TitleOpeningError(str(exc)) from exc

    items: list[dict] = []
    for idx, entry in enumerate(raw_openings):
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("content") or "").strip()
        if not text:
            continue
        stype = str(entry.get("style_type") or REQUIRED_OPENING_TYPES[idx % len(REQUIRED_OPENING_TYPES)]).strip()
        warns = check_opening_compliance(text)
        items.append(
            {
                "style_type": stype,
                "content": text,
                "attraction_point": str(entry.get("attraction_point") or "").strip(),
                "applicable_style": str(entry.get("applicable_style") or "").strip(),
                "potential_issue": str(entry.get("potential_issue") or ("；".join(warns) if warns else "")).strip(),
                "compliance_warnings": warns,
            }
        )
    if len(items) < 3:
        raise TitleOpeningError("解析出的有效开头不足 3 条，请重试。")

    saved = writing_studio_repo.save_title_items(
        project_id=project_id,
        generated_article_id=article_id,
        item_kind="opening",
        items=items,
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
        output_chars=len(meta["raw"]),
        output_summary=f"生成 {len(saved)} 个候选开头",
    )
    return saved
