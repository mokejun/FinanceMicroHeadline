"""个人写作偏好与风格知识库服务层。

负责：
1. 保存、读取、切换用户的个人写作偏好配置。
2. 管理正反面写作样本与用户历史修改意见。
3. 构建可直接注入 AI 写作/改写提示词的结构化个人风格指令块。
"""

from __future__ import annotations

from finance_workbench.models import preferences_repo


def build_preference_prompt_block(
    preference: dict | None = None,
    *,
    include_examples: bool = True,
    include_feedback: bool = True,
) -> str:
    """读取当前激活（或指定）的个人写作偏好，组装为供大模型遵循的中文指令片段。"""
    pref = preference if preference is not None else preferences_repo.get_active_preference()
    if not pref:
        return ""

    lines = [f"【个人写作风格偏好（方案：{pref['profile_name']}）】"]
    if pref.get("account_positioning"):
        lines.append(f"- 账号定位：{pref['account_positioning']}")
    if pref.get("target_audience"):
        lines.append(f"- 目标读者：{pref['target_audience']}")
    if pref.get("persona_tone"):
        lines.append(f"- 人设与语气：{pref['persona_tone']}")
    if pref.get("writing_style"):
        lines.append(f"- 行文风格：{pref['writing_style']}")
    if pref.get("preferred_sectors"):
        lines.append(f"- 重点深耕赛道：{'、'.join(pref['preferred_sectors'])}")
    if pref.get("structure_template"):
        lines.append(f"- 结构偏好：{pref['structure_template']}")
    if pref.get("data_citation_rule"):
        lines.append(f"- 数据引用原则：{pref['data_citation_rule']}")
    if pref.get("ending_style"):
        lines.append(f"- 结尾互动风格：{pref['ending_style']}")
    if pref.get("forbidden_phrases"):
        lines.append(f"- 严禁出现的 AI 腔/套话：{'、'.join(pref['forbidden_phrases'])}")
    if pref.get("custom_instructions"):
        lines.append(f"- 额外创作要求：{pref['custom_instructions']}")
    if pref.get("account_goals"):
        lines.append(f"- 账号目标：{'、'.join(pref['account_goals'])}")
    for label, key in (
        ("喜欢的写作风格", "liked_styles"),
        ("不喜欢的写作风格", "disliked_styles"),
        ("常用文章结构", "common_structures"),
        ("标题偏好", "title_preference"),
        ("开头偏好", "opening_preference"),
    ):
        if (pref.get(key) or "").strip():
            lines.append(f"- {label}：{pref[key].strip()[:200]}")

    if include_examples:
        positives = preferences_repo.list_writing_examples(example_type="positive")[:2]
        negatives = preferences_repo.list_writing_examples(example_type="negative")[:2]
        for idx, ex in enumerate(positives, 1):
            note = ex.get("excellent_reason") or ex.get("highlights_or_issues") or ex["content"][:160]
            lines.append(f"- 正面参考范例 {idx}《{ex['title']}》可借鉴点：{note[:200]}")
        for idx, ex in enumerate(negatives, 1):
            note = ex.get("highlights_or_issues") or ex["content"][:160]
            lines.append(f"- 反面避坑案例 {idx}《{ex['title']}》需避免问题：{note[:200]}")

    if include_feedback:
        feedbacks = [
            r["user_feedback"]
            for r in preferences_repo.list_revision_records(limit=5)
            if (r.get("user_feedback") or "").strip()
        ]
        if feedbacks:
            lines.append("- 历史人工修改意见沉淀：" + "；".join(f[:100] for f in feedbacks[:3]))
        from finance_workbench.models import feedback_repo

        summary = feedback_repo.feedback_summary(limit=100)
        frequent = [k for k, v in sorted(summary.items(), key=lambda kv: -kv[1]) if k not in ("准确", "观点有价值")][:3]
        if frequent:
            lines.append("- 我对以往 AI 分析的主要意见：" + "、".join(frequent) + "，请针对性改进")
        comments = [f["comment"] for f in feedback_repo.list_feedback(limit=5) if f["comment"]]
        if comments:
            lines.append("- 最近的具体反馈：" + "；".join(c[:80] for c in comments[:3]))

    return "\n".join(lines) if len(lines) > 1 else ""


class PreferenceService:
    """个人写作偏好统一服务接口。"""

    def save_preference(self, **kwargs) -> int:
        return preferences_repo.save_preference(**kwargs)

    def get_preference(self, preference_id: int) -> dict | None:
        return preferences_repo.get_preference(preference_id)

    def get_active_preference(self) -> dict | None:
        return preferences_repo.get_active_preference()

    def list_preferences(self) -> list[dict]:
        return preferences_repo.list_preferences()

    def activate_preference(self, preference_id: int) -> bool:
        return preferences_repo.set_active_preference(preference_id)

    def delete_preference(self, preference_id: int) -> bool:
        return preferences_repo.delete_preference(preference_id)

    def add_example(self, **kwargs) -> int:
        return preferences_repo.add_writing_example(**kwargs)

    def list_examples(self, **kwargs) -> list[dict]:
        return preferences_repo.list_writing_examples(**kwargs)

    def delete_example(self, example_id: int) -> bool:
        return preferences_repo.delete_writing_example(example_id)

    def record_user_feedback(self, **kwargs) -> int:
        return preferences_repo.add_revision_record(**kwargs)

    def list_feedback_records(self, limit: int = 30) -> list[dict]:
        return preferences_repo.list_revision_records(limit=limit)

    def get_prompt_injection(self) -> str:
        return build_preference_prompt_block()
