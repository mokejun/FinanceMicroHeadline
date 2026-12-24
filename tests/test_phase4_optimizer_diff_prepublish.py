"""阶段四模块十一、十二、十三、十四、十五（优化器、版本Diff恢复合并、发布前审核与个人偏好学习）单元测试。"""

from __future__ import annotations

import pytest

from finance_workbench.models import companies as companies_repo, quality_repo, writing_studio_repo
from finance_workbench.services import (
    article_optimizer_service,
    pre_publish_service,
    quality_diagnosis_engine,
    quality_preference_service,
    version_diff_service,
)


def test_optimizer_preserves_original_creates_versions_and_diff_restore_merge(fcp_workspace):
    proj = writing_studio_repo.create_project(title="优化与对比测试", article_type="viewpoint_micro", industry="半导体")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        industry="半导体",
        title="震惊！半导体存储赋能闭环",
        content=(
            "在当今快速发展的时代背景下，随着科技的飞速发展，存储芯片报价企稳，对投资者有很大启示。\n\n"
            "存储芯片报价企稳，对投资者有很大启示。\n\n"
            "如果能跨过良率门槛，部分厂商必将暴涨。"
        ),
    )
    orig_title = art["title"]
    orig_content = art["content"]

    # 先执行一次完整诊断（记录第一次诊断版本 v1）
    rep1 = quality_diagnosis_engine.run_quality_diagnosis(art["id"], scope="full", allow_ai=False)
    assert rep1["article_version_no"] == 1
    assert len(rep1["score_details"]) == 9

    # 执行自动修复，必须保留 v1 原稿并创建 v2
    opt_res = article_optimizer_service.run_targeted_optimization(
        art["id"],
        mode="auto_fix_all",
        report_id=rep1["id"],
        allow_ai=False,
    )
    assert opt_res["from_version_no"] == 1
    assert opt_res["to_version_no"] == 2
    assert "震惊！" not in opt_res["article"]["title"]
    assert "必将暴涨" not in opt_res["article"]["content"]

    # 定点重写第 1 段，生成 v3
    opt_p1 = article_optimizer_service.run_targeted_optimization(
        art["id"],
        mode="paragraph_only",
        target_paragraph_index=1,
        custom_instruction="强调原厂减产对供需关系的影响",
        allow_ai=False,
    )
    assert opt_p1["to_version_no"] == 3

    # 检查四大里程碑版本与逐段对比
    milestones = version_diff_service.get_milestone_versions(art["id"])
    assert milestones["original_version"]["version_no"] == 1
    assert milestones["original_version"]["title"] == orig_title
    assert milestones["original_version"]["content"] == orig_content
    assert milestones["latest_version"]["version_no"] == 3

    diff_1_3 = version_diff_service.compare_article_versions(art["id"], 1, 3)
    assert diff_1_3["title_changed"] is True
    statuses = {b["status"] for b in diff_1_3["paragraph_blocks"]}
    assert statuses & {"modified", "deleted", "added"}

    # 跨版本合并段落生成 v4
    merged = version_diff_service.merge_paragraphs_across_versions(
        art["id"],
        base_version_no=3,
        donor_version_no=1,
        paragraph_choices=[("base", 1), ("donor", 1)],
        merge_reason="合并v3首段与v1原句对照",
    )
    assert merged["version_no"] == 4

    # 恢复到原始版本 v1（生成 v5 且内容完全还原为原稿，中间历史版本全保留）
    restored = version_diff_service.restore_to_version(art["id"], 1, reason="测试回退原稿")
    assert restored["version_no"] == 5
    assert restored["title"] == orig_title
    assert restored["content"] == orig_content
    assert len(writing_studio_repo.list_article_versions(art["id"])) == 5


def test_pre_publish_review_flags_major_risks_and_enforces_manual_decision(fcp_workspace):
    companies_repo.create_company(name="北方华创", stock_code="002371.SZ", industry="半导体设备")
    proj = writing_studio_repo.create_project(title="发布前审核测试", article_type="news_micro")
    risky_art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="news_micro",
        title="北方华创斩获千亿大单下周必涨",
        content=(
            "市场传闻北方华创（600519.SH）昨晚签下950亿元海外订单，确定翻倍，下周股价必涨无疑，大家满仓干稳赚不赔！\n\n"
            "明年利润100%翻倍，绝对会成为翻倍牛股。"
        ),
    )

    rev = pre_publish_service.run_pre_publish_review(risky_art["id"], allow_ai=False)
    assert rev["review_decision"] == "hold_major_issues"
    assert len(rev["major_blockers"]) >= 2
    assert rev["user_final_status"] == ""

    # 审核绝不自动修改文章发布状态为 published
    art_after = writing_studio_repo.get_generated_article(risky_art["id"])
    assert art_after["publish_status"] == "draft"

    # 用户人工审核后标记为『暂缓发布』
    decided = pre_publish_service.apply_manual_publish_decision(
        rev["id"], user_decision="on_hold", user_note="股票代码错配且含传闻与违规词，打回重写"
    )
    assert decided["user_final_status"] == "on_hold"
    art_hold = writing_studio_repo.get_generated_article(risky_art["id"])
    assert art_hold["publish_status"] == "on_hold"


def test_personal_preference_learning_toggle_and_confirmation_gate(fcp_workspace):
    quality_repo.record_quality_feedback(
        feedback_type="accept_fix",
        valued_dimensions=["fact_accuracy"],
        comment="补充财报原始来源",
    )
    quality_repo.record_quality_feedback(
        feedback_type="inaccurate_diagnosis",
        target_module="ai_style",
        inaccurate_reason="专业研报句式并非AI腔",
    )
    summary = quality_preference_service.summarize_quality_preferences()
    assert summary["total_records"] >= 2
    assert summary["top_valued_dimensions"][0]["key"] == "fact_accuracy"

    # 未经用户确认严禁自动修改全局评分权重
    with pytest.raises(quality_preference_service.QualityPreferenceError):
        quality_preference_service.apply_learned_weights_to_rule(
            "viewpoint_micro",
            quality_repo.DEFAULT_WEIGHTS_BY_TYPE["viewpoint_micro"],
            user_confirmed=False,
        )

    # 关闭个人偏好学习后，返回明确关闭说明
    quality_repo.set_quality_learning_enabled(False)
    assert "已关闭" in quality_preference_service.build_quality_preference_prompt_block()
    quality_repo.set_quality_learning_enabled(True)
    assert "用户最重视的质量维度" in quality_preference_service.build_quality_preference_prompt_block()
