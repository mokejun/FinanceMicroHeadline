"""个人质量偏好学习与黑名单维护服务（模块十五 & 模块七黑名单）。

严格原则：
1. 记录用户接受/拒绝的修改、手动改写句子、认可文章、认为不准确的诊断与最重视的质量维度。
2. 用户可随时查看、修改、删除反馈或一键关闭个人质量偏好学习。
3. 未经用户显式确认（user_confirmed=True），绝不自动修改全局规则配置。
"""

from __future__ import annotations

import copy
from collections import Counter
from typing import Any

from finance_workbench.models import preferences_repo, quality_repo


class QualityPreferenceError(ValueError):
    """个人质量偏好异常。"""


def summarize_quality_preferences(limit: int = 80) -> dict[str, Any]:
    enabled = quality_repo.is_quality_learning_enabled()
    records = quality_repo.list_quality_feedback(limit=limit)
    accepted: list[dict] = []
    rejected: list[dict] = []
    manual_edits: list[dict] = []
    approved_articles: list[dict] = []
    inaccurate_diags: list[dict] = []
    dim_counter: Counter[str] = Counter()

    for r in records:
        ft = r["feedback_type"]
        if ft == "accept_fix":
            accepted.append(r)
        elif ft == "reject_fix":
            rejected.append(r)
        elif ft == "manual_sentence_edit":
            manual_edits.append(r)
        elif ft == "approve_article":
            approved_articles.append(r)
        elif ft == "inaccurate_diagnosis":
            inaccurate_diags.append(r)
        for dim in r.get("valued_dimensions") or []:
            dim_counter[str(dim)] += 1

    dim_labels = dict(quality_repo.SCORE_DIMENSIONS)
    top_dims = [
        {"key": k, "label": dim_labels.get(k, k), "count": cnt}
        for k, cnt in dim_counter.most_common(5)
    ]
    return {
        "learning_enabled": enabled,
        "total_records": len(records),
        "accepted_count": len(accepted),
        "rejected_count": len(rejected),
        "manual_edit_count": len(manual_edits),
        "approved_article_count": len(approved_articles),
        "inaccurate_diagnosis_count": len(inaccurate_diags),
        "top_valued_dimensions": top_dims,
        "recent_accepted": accepted[:5],
        "recent_rejected": rejected[:5],
        "recent_manual_edits": manual_edits[:5],
        "recent_inaccurate": inaccurate_diags[:5],
    }


def build_quality_preference_prompt_block() -> str:
    """组装注入诊断与优化 Prompt 的个人质量偏好提示块（关闭学习时返回关闭说明）。"""
    if not quality_repo.is_quality_learning_enabled():
        return "（用户已关闭个人质量偏好动态学习，仅按当前生效的标准规则评估）"

    summary = summarize_quality_preferences(limit=50)
    lines: list[str] = []
    active_pref = preferences_repo.get_active_preference()
    if active_pref:
        if active_pref.get("language_style"):
            lines.append(f"- 用户长期认可的语言风格：{active_pref['language_style']}")
        if active_pref.get("disliked_styles"):
            lines.append(f"- 用户明确反感的表达风格：{active_pref['disliked_styles']}")

    if summary["top_valued_dimensions"]:
        dims_str = "、".join(f"{d['label']}({d['count']}次)" for d in summary["top_valued_dimensions"])
        lines.append(f"- 用户最重视的质量维度：{dims_str}（请重点严把这些维度）")
    if summary["recent_inaccurate"]:
        false_alarms = [
            f"[{r.get('target_module') or '通用'}] {r.get('inaccurate_reason') or r.get('comment')}"
            for r in summary["recent_inaccurate"][:3]
            if (r.get("inaccurate_reason") or r.get("comment"))
        ]
        if false_alarms:
            lines.append("- 用户曾标记为误判/过度的诊断倾向（请避免机械误报）：" + "；".join(false_alarms))
    if summary["recent_rejected"]:
        rej_notes = [
            r.get("comment") or r.get("original_text", "")[:40]
            for r in summary["recent_rejected"][:3]
            if (r.get("comment") or r.get("original_text"))
        ]
        if rej_notes:
            lines.append("- 用户拒绝过的改稿方式（请勿重复此类改法）：" + "；".join(rej_notes))
    if summary["recent_manual_edits"]:
        m = summary["recent_manual_edits"][0]
        if m.get("original_text") and m.get("revised_text"):
            lines.append(
                f"- 用户手改句子示范：将「{m['original_text'][:45]}」改为「{m['revised_text'][:45]}」"
            )

    return "\n".join(lines) if lines else "（尚无历史质量反馈记录，按标准专业财经审校尺度执行）"


def apply_learned_weights_to_rule(
    article_type: str,
    suggested_weights: dict[str, float],
    *,
    user_confirmed: bool = False,
) -> dict:
    """将根据用户偏好调整的权重写入体裁规则配置；未经 user_confirmed=True 严禁修改全局配置。"""
    if not user_confirmed:
        raise QualityPreferenceError("未经用户明确确认（user_confirmed=True），系统禁止自动修改全局质量规则配置。")
    rule_key = f"type_{article_type}"
    existing = quality_repo.get_rule_config(rule_key)
    if existing is None:
        raise QualityPreferenceError(f"未找到文章类型规则：{article_type}")
    cfg = copy.deepcopy(existing["config"])
    cfg["weights"] = suggested_weights
    return quality_repo.update_rule_config(
        rule_key,
        cfg,
        change_note="经用户明确确认后，应用个人质量偏好权重调整",
    )


def add_ai_blacklist_entry(
    category: str,
    expression: str,
    replacement: str = "",
) -> dict:
    """向个人 AI 表达黑名单添加不喜欢的词语、句式或段落结构。"""
    if category not in ("words", "sentence_patterns", "paragraph_structures"):
        raise QualityPreferenceError(f"无效的黑名单类别：{category}")
    clean_expr = (expression or "").strip()
    if not clean_expr:
        raise QualityPreferenceError("黑名单内容不能为空")
    rule = quality_repo.get_rule_config("global_common")
    cfg = copy.deepcopy(rule["config"] if rule else quality_repo.DEFAULT_GLOBAL_COMMON_RULES)
    bl = cfg.setdefault("ai_style_blacklist", {"words": [], "sentence_patterns": [], "paragraph_structures": [], "replacements": {}})
    items: list[str] = list(bl.get(category) or [])
    if clean_expr not in items:
        items.append(clean_expr)
    bl[category] = items
    if replacement is not None and category in ("words", "sentence_patterns") and replacement.strip() != "":
        reps = dict(bl.get("replacements") or {})
        reps[clean_expr] = replacement.strip()
        bl["replacements"] = reps
    return quality_repo.update_rule_config(
        "global_common",
        cfg,
        change_note=f"添加个人AI表达黑名单（{category}）：{clean_expr[:24]}",
    )


def remove_ai_blacklist_entry(category: str, expression: str) -> dict:
    if category not in ("words", "sentence_patterns", "paragraph_structures"):
        raise QualityPreferenceError(f"无效的黑名单类别：{category}")
    rule = quality_repo.get_rule_config("global_common")
    cfg = copy.deepcopy(rule["config"] if rule else quality_repo.DEFAULT_GLOBAL_COMMON_RULES)
    bl = cfg.setdefault("ai_style_blacklist", {})
    bl[category] = [x for x in (bl.get(category) or []) if x != expression]
    reps = dict(bl.get("replacements") or {})
    reps.pop(expression, None)
    bl["replacements"] = reps
    return quality_repo.update_rule_config(
        "global_common",
        cfg,
        change_note=f"移除个人AI表达黑名单（{category}）：{expression[:24]}",
    )
