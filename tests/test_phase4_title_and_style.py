"""阶段四模块六 & 模块七（标题与开头诊断、AI腔与个人黑名单一键替换）单元测试。"""

from __future__ import annotations

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import quality_preference_service, title_style_checks


def test_title_and_opening_review_detects_clickbait_and_outputs_5_titles_3_openings(fcp_workspace):
    proj = writing_studio_repo.create_project(title="标题开头测试", article_type="viewpoint_micro", industry="半导体")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        industry="半导体",
        title="震惊！史诗级暴涨赋能生态闭环",
        content=(
            "在当今快速发展的时代背景下，随着科技的飞速发展，半导体存储价格在三季度企稳。\n\n"
            "因为头部原厂严格控制晶圆投片率，HBM挤占了传统DRAM产能，供需天平正在向高毛利环节倾斜。"
        ),
    )

    res = title_style_checks.run_title_and_opening_diagnosis(art, allow_ai=False)
    tr = res["title_review"]
    opr = res["opening_review"]

    assert tr["checks"]["is_clickbait"] is True
    assert tr["checks"]["uses_vague_buzzwords"] is True
    assert tr["title_score_100"] <= 58.0
    assert len(tr["optimized_titles"]) == 5

    assert opr["checks"]["has_useless_preamble"] is True
    assert len(opr["alternative_openings"]) == 3


def test_ai_style_check_single_occurrence_tolerance_blacklist_and_one_click_replace(fcp_workspace):
    proj = writing_studio_repo.create_project(title="表达自然度测试", article_type="viewpoint_micro")

    # 1. 仅偶然出现 1 次普通词的文章不应被武断判为高风险 AI 腔，且绝不伪造 AI 概率
    natural_art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        title="从电网招标结构看特高压交付节奏",
        content="今年前五批输变电设备招标金额平稳增长，值得注意的是柔直换流阀占比明显抬升。\n\n交付周期通常在12个月左右，明年二季度将是头部厂商毛利率兑现的观察窗口。",
    )
    nat_rec = title_style_checks.run_ai_style_expression_check(natural_art, allow_ai=False)
    assert nat_rec["style_risk_level"] == "low"
    assert nat_rec["naturalness_score"] >= 80.0
    assert "绝不虚构『AI生成概率』" in nat_rec["disclaimer"]

    # 2. 添加个人黑名单并对重度套路文章执行诊断 + 一键替换（原稿保留 v1，新稿存为 v2）
    quality_preference_service.add_ai_blacklist_entry("words", "史诗级风口", "阶段性行业催化")
    heavy_art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        title="套路文章测试",
        content=(
            "在当今快速发展的时代背景下，这无疑是一次史诗级风口。\n\n"
            "真正值得关注的是，不仅上游受益而且中游爆发更让下游腾飞。这才是最值得思考的地方。\n\n"
            "总而言之，让我们拭目以待，你怎么看？欢迎在评论区留言"
        ),
    )
    heavy_rec = title_style_checks.run_ai_style_expression_check(heavy_art, allow_ai=False)
    assert heavy_rec["style_risk_level"] == "high"
    assert heavy_rec["naturalness_score"] <= 65.0
    assert any(h["expression"] == "史诗级风口" for h in heavy_rec["blacklist_hits"])
    assert len(heavy_rec["replacements"]) >= 3

    rep_res = title_style_checks.apply_expression_replacements(heavy_art["id"], heavy_rec["replacements"])
    assert rep_res["applied_count"] >= 3
    assert rep_res["article"]["version_no"] == 2
    assert "阶段性行业催化" in rep_res["article"]["content"]
    assert "真正值得关注的是" not in rep_res["article"]["content"]

    versions = writing_studio_repo.list_article_versions(heavy_art["id"])
    assert len(versions) == 2
    v1 = next(v for v in versions if v["version_no"] == 1)
    assert "史诗级风口" in v1["content"]


def test_ai_style_check_detects_named_stock_phrases_even_on_migrated_config(fcp_workspace):
    """需求点名的『真正值得思考的是』『值得关注的是』等套话必须能被定位并给出替代表达。"""
    proj = writing_studio_repo.create_project(title="点名套话", article_type="viewpoint_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        title="套话定位测试",
        content="光模块订单增加。\n\n真正值得思考的是，产能能否兑现。\n\n值得关注的是，毛利率走势。不容忽视的是，客户集中度。",
    )
    rec = title_style_checks.run_ai_style_expression_check(art, allow_ai=False)
    hits = {h["expression"]: h for h in rec["blacklist_hits"]}
    assert "真正值得思考的是" in hits and hits["真正值得思考的是"]["paragraph_indices"] == [2]
    assert hits["值得关注的是"]["natural_replacement"]
    assert hits["不容忽视的是"]["paragraph_indices"] == [3]
