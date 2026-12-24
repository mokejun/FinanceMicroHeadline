"""个人写作风格学习服务（模块十）。

核心原则：
1. 每篇作品允许用户提交 10 类标准化反馈与具体修改意见，自动存入 `writing_feedback` 与 `revision_records`。
2. 后续同主题/同类型写作时，由 `writing_strategies.build_dynamic_style_context` 动态按相关性读取历史反馈与案例。
3. **严禁未经用户明确同意擅自修改全局 `writing_preferences`**：系统只生成可预览的风格调整建议，必须经用户显式确认（`user_confirmed=True`）后才更新全局写作偏好。
"""

from __future__ import annotations

from collections import Counter

from finance_workbench.models import preferences_repo, writing_studio_repo

TAG_TO_ACTIONABLE_ADVICE: dict[str, str] = {
    "观点太浅": "立论需穿透表象，明确写出反共识或深一层的因果判断，避免停留于常识总结。",
    "文章太像新闻": "压缩事件复述篇幅（不超过首段30%），把重心放在事件改变的竞争格局与利益重分配。",
    "缺少个人观点": "在前两段明确亮出作者独立判断与边界条件，不当两边讨好的传声筒。",
    "缺少产业链分析": "补齐上游材料设备、中游制造与下游应用场景的价格/毛利传导逻辑。",
    "信息增量不足": "补充历史对比、行业成本阈值、评标规则或供需瓶颈细节，提供快讯之外的增量认知。",
    "表达不够自然": "减少书面公文腔和排比句式，改用平实自然的口语化书面中文。",
    "共情不足": "结合普通投资者或普通从业者的真实处境切入，不空喊宏观口号。",
    "事实依据不足": "关键结论必须锚定关联素材中的具体数字、时间与公告来源。",
}


class StyleLearningError(RuntimeError):
    """个人风格学习业务异常。"""


def submit_article_feedback(
    *,
    generated_article_id: int | None = None,
    project_id: int | None = None,
    feedback_tags: list[str] | None = None,
    other_comment: str = "",
    liked_elements: str = "",
    disliked_expressions: str = "",
    save_as_positive_case: bool = False,
    positive_case_reason: str = "",
) -> dict:
    """保存用户对作品的创作反馈（绝不自动篡改全局 writing_preferences）。"""
    tags = [t for t in (feedback_tags or []) if t in writing_studio_repo.WRITING_FEEDBACK_TAGS]
    if not tags and not (other_comment or liked_elements or disliked_expressions).strip():
        raise StyleLearningError("请至少勾选一项反馈标签或填写具体修改意见。")

    art = writing_studio_repo.get_generated_article(generated_article_id) if generated_article_id else None
    art_type = art["article_type"] if art else ""
    industry = art.get("industry", "") if art else ""
    pid = project_id or (art.get("project_id") if art else None)

    learned_points: list[str] = []
    if liked_elements.strip():
        learned_points.append(f"喜欢要素：{liked_elements.strip()}")
    if disliked_expressions.strip():
        learned_points.append(f"禁用/反感表达：{disliked_expressions.strip()}")
    combined_comment = "；".join(
        p for p in [other_comment.strip(), *learned_points] if p
    )

    fb = writing_studio_repo.add_writing_feedback(
        project_id=pid,
        generated_article_id=generated_article_id,
        article_type=art_type,
        industry=industry,
        feedback_tags=tags,
        comment=combined_comment,
        learned_points=learned_points,
    )

    if art is not None:
        feedback_summary = "；".join(
            p for p in [
                f"标签：{'、'.join(tags)}" if tags else "",
                f"喜欢之处：{liked_elements.strip()}" if liked_elements.strip() else "",
                f"反感表达：{disliked_expressions.strip()}" if disliked_expressions.strip() else "",
                f"补充意见：{other_comment.strip()}" if other_comment.strip() else "",
            ] if p
        )
        # 若有多个版本，对比初稿与当前稿写入 revision_records
        versions = writing_studio_repo.list_article_versions(art["id"])
        first_content = versions[-1]["content"] if versions else art["content"]
        revised_content = art["content"] if art["content"] != first_content else ""
        preferences_repo.add_revision_record(
            generated_article_id=art["id"],
            title=art["title"],
            original_content=first_content,
            revised_content=revised_content,
            user_feedback=feedback_summary,
            overall_score=float(art.get("quality_score") or 0.0),
            model_name=art.get("model_name") or "",
        )

        if save_as_positive_case:
            active_pref = preferences_repo.get_active_preference()
            preferences_repo.add_writing_example(
                title=art["title"],
                content=art["content"],
                example_type="positive",
                article_type="deep_article" if art["article_type"] == "deep_article" else "micro_headline",
                preference_id=active_pref["id"] if active_pref else None,
                source_info=f"自创满意作品 #{art['id']}",
                excellent_reason=(positive_case_reason or liked_elements or "用户标记满意的自创代表作").strip(),
                structure_notes=f"类型：{art['article_type_label']}｜核心观点：{art.get('core_viewpoint', '')}",
                expression_notes=(liked_elements or other_comment or "").strip(),
                tags=[t for t in [art.get("industry", ""), art["article_type_label"]] if t],
                applicable_types=[art["article_type_label"]],
            )

    return fb


def summarize_style_learning(limit: int = 80) -> dict:
    """汇总用户历史反馈、正反案例与偏好特征，生成待用户确认的全局风格优化建议。"""
    feedbacks = writing_studio_repo.list_writing_feedback(limit=limit)
    tag_counter: Counter[str] = Counter()
    liked_snippets: list[str] = []
    disliked_phrases: list[str] = []
    recent_comments: list[str] = []
    satisfied_count = 0

    for fb in feedbacks:
        if fb.get("is_satisfied"):
            satisfied_count += 1
        for t in fb.get("feedback_tags") or []:
            tag_counter[t] += 1
        for lp in fb.get("learned_points") or []:
            lp_str = str(lp).strip()
            if lp_str.startswith("喜欢要素："):
                liked_snippets.append(lp_str.removeprefix("喜欢要素：").strip())
            elif lp_str.startswith("禁用/反感表达："):
                raw_bad = lp_str.removeprefix("禁用/反感表达：").strip()
                for token in raw_bad.replace("，", "、").replace(",", "、").split("、"):
                    tok = token.strip()
                    if tok and tok not in disliked_phrases:
                        disliked_phrases.append(tok)
        if (fb.get("comment") or "").strip():
            recent_comments.append(fb["comment"].strip())

    suggested_rules: list[str] = []
    for tag, cnt in tag_counter.most_common():
        if tag in TAG_TO_ACTIONABLE_ADVICE and cnt >= 1:
            suggested_rules.append(f"针对「{tag}」（反馈 {cnt} 次）：{TAG_TO_ACTIONABLE_ADVICE[tag]}")

    pos_cases = preferences_repo.list_writing_examples(example_type="positive")
    neg_cases = preferences_repo.list_writing_examples(example_type="negative")
    active_pref = preferences_repo.get_active_preference()
    existing_forbidden = set(active_pref.get("forbidden_phrases") or []) if active_pref else set()
    new_forbidden_candidates = [p for p in disliked_phrases if p not in existing_forbidden]

    return {
        "total_feedback_count": len(feedbacks),
        "satisfied_count": satisfied_count,
        "positive_case_count": len(pos_cases),
        "negative_case_count": len(neg_cases),
        "tag_counts": dict(tag_counter.most_common()),
        "liked_highlights": liked_snippets[:8],
        "new_forbidden_candidates": new_forbidden_candidates[:15],
        "suggested_custom_rules": suggested_rules[:6],
        "recent_comments": recent_comments[:6],
        "active_preference": active_pref,
    }


def apply_learned_suggestions_to_global_preference(
    preference_id: int | None = None,
    *,
    user_confirmed: bool,
    append_forbidden_phrases: list[str] | None = None,
    append_custom_instructions: str = "",
    opening_preference: str | None = None,
    liked_styles: str | None = None,
    disliked_styles: str | None = None,
) -> dict:
    """仅当 user_confirmed=True 时，将用户勾选的学习建议写入全局 writing_preferences。"""
    if not user_confirmed:
        raise StyleLearningError("未经用户明确确认，禁止修改全局写作偏好。")
    pref = preferences_repo.get_preference(preference_id) if preference_id else preferences_repo.get_active_preference()
    if pref is None and preference_id is not None:
        raise StyleLearningError(f"写作偏好方案不存在：#{preference_id}")
    if pref is None:
        new_id = preferences_repo.save_preference(
            profile_name="我的默认财经风格",
            account_positioning="深耕硬科技与产业逻辑的独立财经创作者",
            writing_style="通俗扎实、克制理性",
            forbidden_phrases=preferences_repo.DEFAULT_FORBIDDEN_PHRASES,
            is_active=True,
        )
        pref = preferences_repo.get_preference(new_id)
        preference_id = new_id
    else:
        preference_id = int(pref["id"])

    merged_forbidden = list(dict.fromkeys([*(pref.get("forbidden_phrases") or []), *(append_forbidden_phrases or [])]))
    cur_custom = (pref.get("custom_instructions") or "").strip()
    extra_custom = (append_custom_instructions or "").strip()
    merged_custom = f"{cur_custom}\n{extra_custom}".strip() if extra_custom and extra_custom not in cur_custom else cur_custom

    preferences_repo.save_preference(
        preference_id=preference_id,
        profile_name=pref["profile_name"],
        account_positioning=pref.get("account_positioning", ""),
        target_audience=pref.get("target_audience", ""),
        persona_tone=pref.get("persona_tone", ""),
        writing_style=pref.get("writing_style", ""),
        preferred_sectors=pref.get("preferred_sectors") or [],
        structure_template=pref.get("structure_template", ""),
        forbidden_phrases=merged_forbidden,
        data_citation_rule=pref.get("data_citation_rule", ""),
        ending_style=pref.get("ending_style", ""),
        custom_instructions=merged_custom,
        is_active=bool(pref.get("is_active")),
    )
    extra_updates = {}
    if opening_preference is not None:
        extra_updates["opening_preference"] = opening_preference
    if liked_styles is not None:
        extra_updates["liked_styles"] = liked_styles
    if disliked_styles is not None:
        extra_updates["disliked_styles"] = disliked_styles
    if extra_updates:
        preferences_repo.update_preference_extras(preference_id, **extra_updates)

    return preferences_repo.get_preference(preference_id) or pref
