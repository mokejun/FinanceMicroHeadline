"""阶段四基础架构、规则配置、个人质量偏好门禁与 9 维动态评分单元测试。"""

from __future__ import annotations

import pytest

from finance_workbench.models import ai_provider_repo, prompts_repo, quality_repo, writing_studio_repo
from finance_workbench.services import quality_preference_service, quality_scoring_service


def test_phase4_migration_prompts_and_task_routes(fcp_workspace):
    # 1. 验证 13 套阶段四独立 Prompt 均已注册并可通过常量映射访问
    p4_list = prompts_repo.list_templates(phase4_only=True)
    assert len(p4_list) == 13
    for const_name, pkey in prompts_repo.PROMPT_CONSTANTS.items():
        tpl = prompts_repo.get_template(pkey)
        assert tpl is not None, f"Missing {const_name} -> {pkey}"
        assert tpl["is_enabled"] is True

    # 2. 验证新增的逻辑分析、原创性风险分析、表达优化模型路由
    for task_key in ("logic_analysis", "originality_risk_analysis", "expression_optimization"):
        assert task_key in ai_provider_repo.TASK_TYPES
        assert ai_provider_repo.resolve_task_type(task_key) == task_key


def test_dynamic_weights_and_rule_export_import_reset(fcp_workspace):
    # 不同体裁权重必须不同，且满分均为 100 分
    vp_rules = quality_repo.get_effective_rules("viewpoint_micro")
    emp_rules = quality_repo.get_effective_rules("empathy_micro")
    chain_rules = quality_repo.get_effective_rules("chain_micro")
    deep_rules = quality_repo.get_effective_rules("deep_article")

    assert sum(vp_rules["weights"].values()) == pytest.approx(100.0)
    assert emp_rules["weights"]["reader_resonance"] > vp_rules["weights"]["reader_resonance"]
    assert chain_rules["weights"]["industry_value"] > vp_rules["weights"]["industry_value"]
    assert deep_rules["weights"]["fact_accuracy"] > vp_rules["weights"]["fact_accuracy"]

    # 修改规则记录历史，支持导出、重置默认与重新导入
    new_cfg = dict(vp_rules["type_standards"])
    new_w = dict(vp_rules["weights"])
    new_w["fact_accuracy"] = 30.0
    new_w["title_quality"] = 0.0
    new_cfg["weights"] = new_w
    updated = quality_repo.update_rule_config("type_viewpoint_micro", new_cfg, change_note="提高事实权重")
    assert updated["version_no"] == 2
    assert updated["default_config"]["weights"]["fact_accuracy"] == 20.0  # 默认配置不被破坏

    exported = quality_repo.export_all_rules_json()
    reset_res = quality_repo.reset_rule_to_default("type_viewpoint_micro")
    assert reset_res["config"]["weights"]["fact_accuracy"] == 20.0

    imported_cnt = quality_repo.import_rules_json(exported)
    assert imported_cnt >= 6
    assert quality_repo.get_effective_rules("viewpoint_micro")["weights"]["fact_accuracy"] == 30.0
    hist = quality_repo.list_rule_history("type_viewpoint_micro")
    assert len(hist) >= 4


def test_fact_source_cap_credibility_and_preference_gate(fcp_workspace):
    # 无事实来源时，即使 AI 给事实准确性打 95 分，也必须硬封顶且降低可信度，且绝不包含爆款/阅读量预测
    card = quality_scoring_service.compute_9dim_score_card(
        {k: {"raw_score_100": 92, "basis": "文笔流畅"} for k, _ in quality_repo.SCORE_DIMENSIONS},
        article_type="viewpoint_micro",
        has_fact_sources=False,
        fact_material_count=0,
        ai_used=True,
    )
    fact_detail = next(d for d in card["score_details"] if d["dimension_key"] == "fact_accuracy")
    assert card["fact_accuracy_capped"] is True
    assert fact_detail["raw_score_100"] <= 58.0
    assert fact_detail["score"] <= 20.0 * 0.58 + 0.01
    assert card["confidence_level"] in ("low", "medium")
    assert "不代表今日头条推荐概率" in card["confidence_reason"]

    # 个人质量偏好学习：未经 user_confirmed=True 严禁修改全局规则；支持关闭学习开关
    quality_repo.record_quality_feedback(
        feedback_type="priority_dimensions",
        valued_dimensions=["fact_accuracy", "industry_value"],
        comment="最看重事实与产业链",
    )
    assert "事实准确性" in quality_preference_service.build_quality_preference_prompt_block()

    with pytest.raises(quality_preference_service.QualityPreferenceError):
        quality_preference_service.apply_learned_weights_to_rule(
            "viewpoint_micro", quality_repo.DEFAULT_WEIGHTS_BY_TYPE["viewpoint_micro"], user_confirmed=False
        )

    quality_repo.set_quality_learning_enabled(False)
    assert "已关闭" in quality_preference_service.build_quality_preference_prompt_block()


def test_deterministic_checks_work_without_api_key(fcp_workspace):
    proj = writing_studio_repo.create_project(title="离线测试", article_type="viewpoint_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        title="震惊！某龙头股分必涨",
        content="真正值得关注的是，这家公司现金留非常充沛，买它稳赚不赔！！！！\n\n你怎么看？欢迎在评论区留言。",
    )
    res = quality_scoring_service.evaluate_score_card(art, fact_mats=[], allow_ai=False)
    assert res["ai_used"] is False
    assert any(t["wrong"] == "股分" for t in res["deterministic"]["typo_hits"])
    assert any(t["wrong"] == "现金留" for t in res["deterministic"]["typo_hits"])
    assert "稳赚" in res["deterministic"]["forbidden_hits"]
    assert any(h["expression"] == "真正值得关注的是" for h in res["deterministic"]["blacklist_hits"])
    assert len(res["score_details"]) == 9
