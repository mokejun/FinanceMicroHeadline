"""第三阶段步骤 11 测试：个人写作风格学习闭环 + 作品管理中心检索、TXT/DOCX 导出与安全删除。"""

from __future__ import annotations

import pytest

from finance_workbench.models import (
    hot_topics_repo,
    materials_repo,
    preferences_repo,
    writing_studio_repo,
)
from finance_workbench.services import (
    material_storage,
    style_learning_service,
    works_export_service,
    writing_strategies,
)


def test_style_learning_feedback_loop_and_consent_gate(fcp_workspace):
    preferences_repo.save_preference(
        profile_name="主账号风格",
        account_positioning="专注半导体与光通信产业链解读",
        writing_style="克制清晰、数据说话",
        forbidden_phrases=["总而言之", "赋能"],
        custom_instructions="少用感叹号",
        is_active=True,
    )
    active_before = preferences_repo.get_active_preference()
    assert active_before is not None
    orig_forbidden = list(active_before["forbidden_phrases"])
    orig_custom = active_before["custom_instructions"]

    art = writing_studio_repo.create_generated_article(
        article_type="chain_micro",
        industry="光通信",
        title="1.6T光模块放量节奏拆解",
        content="北美云厂商1.6T光模块进入小批量验证，硅光方案与CW光源紧缺度高于传统组装环节。",
        core_viewpoint="CW光源与硅光芯片是1.6T世代核心瓶颈",
    )

    # 1. 提交用户反馈 + 勾选沉淀为满意正例：验证绝不擅自改动全局 writing_preferences
    fb = style_learning_service.submit_article_feedback(
        generated_article_id=art["id"],
        feedback_tags=["这篇文章满意", "缺少产业链分析"],
        liked_elements="开篇直接点出硅光与CW光源瓶颈，干脆利落",
        disliked_expressions="赛道起飞、史诗级红利",
        other_comment="下次写光通信可以多对比DSP芯片交期",
        save_as_positive_case=True,
        positive_case_reason="上下游瓶颈定位准",
    )
    assert fb["is_satisfied"] is True

    active_after_fb = preferences_repo.get_active_preference()
    assert active_after_fb["forbidden_phrases"] == orig_forbidden
    assert active_after_fb["custom_instructions"] == orig_custom

    # 2. 验证后续生成同领域（光通信 / chain_micro）文章时，动态风格上下文会自动读取该历史反馈与案例方法（且不塞入案例原文）
    ctx = writing_strategies.build_dynamic_style_context(
        theme_title="硅光模块与CW激光器扩产跟踪",
        article_type="chain_micro",
        industry="光通信",
    )
    assert "DSP芯片交期" in ctx or "缺少产业链分析" in ctx
    assert "赛道起飞" in ctx
    assert "上下游瓶颈定位准" in ctx
    # 案例正文原句不应被整段塞进 Prompt，防止洗稿复制
    assert "北美云厂商1.6T光模块进入小批量验证" not in ctx

    # 3. 汇总学习洞察，验证未经用户确认禁止修改全局偏好，用户确认后方可写入
    summary = style_learning_service.summarize_style_learning()
    assert summary["total_feedback_count"] == 1
    assert "赛道起飞" in summary["new_forbidden_candidates"]

    with pytest.raises(style_learning_service.StyleLearningError, match="未经用户明确确认"):
        style_learning_service.apply_learned_suggestions_to_global_preference(
            active_before["id"],
            user_confirmed=False,
            append_forbidden_phrases=["赛道起飞"],
        )

    updated_pref = style_learning_service.apply_learned_suggestions_to_global_preference(
        active_before["id"],
        user_confirmed=True,
        append_forbidden_phrases=summary["new_forbidden_candidates"],
        append_custom_instructions=summary["suggested_custom_rules"][0],
        opening_preference="首句直接给产业事实反差",
    )
    assert "赛道起飞" in updated_pref["forbidden_phrases"]
    assert "缺少产业链分析" in updated_pref["custom_instructions"]
    assert updated_pref["opening_preference"] == "首句直接给产业事实反差"


def test_works_center_filters_txt_docx_export_and_safe_delete_preserves_sources(fcp_workspace):
    topic_id, _ = hot_topics_repo.create_hot_topic(
        title="HBM4标准敲定推动先进封装设备资本开支",
        summary="JEDEC公布HBM4关键参数，混合键合与测试机需求提升。",
        industries=["存储芯片"],
    )
    mat = material_storage.save_pasted_material(
        title="HBM4混合键合工艺深度研报摘录",
        content="HBM4堆叠层数提升至16层，晶圆减薄与混合键合精度要求提高一倍。" * 4,
        industry="存储芯片",
        platform="半导体行业观察",
    )
    mat_id = mat["id"]
    proj = writing_studio_repo.create_project(
        title="HBM4产业链设备受益分析",
        article_type="deep_article",
        industry="存储芯片",
        hot_topic_id=topic_id,
        related_article_ids=[mat_id],
    )
    art1 = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="deep_article",
        industry="存储芯片",
        hot_topic_id=topic_id,
        related_article_ids=[mat_id],
        title="HBM4参数落定：为什么封测与键合设备比边缘模组厂更确定？",
        lead_paragraph="HBM4标准落地后，资本开支增量最集中的环节在混合键合与晶圆级测试。",
        content="## 一、标准升级改写了什么\n\nHBM4将堆叠层数推向16层，传统热压键合面临良率瓶颈。\n\n## 二、风险提示\n\n需跟踪下游AI加速器出货节奏与设备验证周期。",
        core_viewpoint="混合键合与测试机环节确定性高于下游普通模组组装",
    )
    writing_studio_repo.set_article_publish_status(art1["id"], "completed")
    writing_studio_repo.set_article_favorite(art1["id"], True)

    art2 = writing_studio_repo.create_generated_article(
        article_type="empathy_micro",
        industry="消费",
        title="县城商超调改背后：普通家庭消费更看重质价比",
        content="周末逛超市的人并不少，只是购物车里溢价联名款少了，自有品牌日用品多了。",
    )

    # 筛选与搜索验证
    assert writing_studio_repo.list_generated_articles(publish_status="completed")[1] == 1
    assert writing_studio_repo.list_generated_articles(favorite_only=True)[1] == 1
    assert writing_studio_repo.list_generated_articles(industry="存储芯片")[1] == 1
    assert writing_studio_repo.list_generated_articles(article_type="empathy_micro")[1] == 1
    assert writing_studio_repo.list_generated_articles(keyword="混合键合")[1] == 1

    # TXT 与标准库 DOCX 导出及回读校验
    txt_out = works_export_service.export_article_txt(art1["id"], include_audit_appendix=True)
    assert "HBM4参数落定" in txt_out
    assert "内部创作与审校档案" in txt_out

    docx_bytes = works_export_service.export_article_docx_bytes(art1["id"], include_audit_appendix=True)
    extracted = material_storage.extract_text_from_docx_bytes(docx_bytes)
    assert "HBM4参数落定" in extracted
    assert "传统热压键合面临良率瓶颈" in extracted

    # 删除前影响范围检查 + 删除后验证不误删关联热点与外部研究文章
    impact = writing_studio_repo.get_article_delete_impact(art1["id"])
    assert impact is not None
    assert impact["versions_count"] >= 1
    assert impact["preserves_hot_topic_id"] == topic_id
    assert mat_id in impact["preserves_research_article_ids"]

    assert writing_studio_repo.delete_generated_article(art1["id"]) is True
    assert writing_studio_repo.get_generated_article(art1["id"]) is None
    assert hot_topics_repo.get_hot_topic(topic_id) is not None
    assert materials_repo.get_material(mat_id) is not None
    assert writing_studio_repo.get_generated_article(art2["id"]) is not None
