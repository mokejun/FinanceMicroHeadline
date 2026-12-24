"""阶段四模块三、四、五（观点独立性、信息增量、产业链分析诊断）单元测试。"""

from __future__ import annotations

from finance_workbench.models import companies, writing_studio_repo
from finance_workbench.services import deep_content_checks


def test_news_retelling_article_triggers_insufficient_viewpoint_and_3_directions(fcp_workspace):
    proj = writing_studio_repo.create_project(title="纯新闻复述测试", article_type="viewpoint_micro", industry="半导体")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        industry="半导体",
        title="某行业协会发布最新统计数据",
        content=(
            "近日，据报道某行业协会发布了最新月度产销数据。数据显示，上月全行业出货量达到1200万件。\n\n"
            "据悉，多家企业参加了本次行业会议，会议通报了相关工作进展与下阶段安排。"
        ),
    )

    op_res = deep_content_checks.run_opinion_independence_check(art, allow_ai=False)
    assert op_res["insufficient_viewpoint_warning"] is True
    assert op_res["warning_banner"] == "文章目前以新闻信息为主，独立观点不足。"
    assert op_res["non_news_viewpoint_ratio"] < 0.30
    assert len(op_res["suggested_new_directions"]) >= 3
    assert len(op_res["news_retelling_paragraphs"]) >= 1


def test_info_gain_detects_empty_finance_jargon_and_chain_checks_company_concept_risk(fcp_workspace):
    companies.create_company(
        name="某概念科技",
        stock_code="300999",
        exchange="SZSE",
        industry="传统包装",
        main_business="纸箱包装印刷",
    )
    proj = writing_studio_repo.create_project(title="伪深度测试", article_type="chain_micro", industry="AI算力")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="chain_micro",
        industry="AI算力",
        title="AI算力迎来大爆发",
        content=(
            "AI算力需求持续增长，国产替代空间广阔，整个行业迎来历史性机遇。\n\n"
            "因此某概念科技作为热门算力概念股也将直接受益。"
        ),
    )

    ig_res = deep_content_checks.run_information_gain_check(art, allow_ai=False)
    phrases = {u["term_or_phrase"] for u in ig_res["unexplained_jargon"]}
    assert "AI算力需求持续增长" in phrases
    assert "国产替代空间广阔" in phrases
    assert ig_res["info_gain_score_100"] <= 68.0

    chain_res = deep_content_checks.run_industry_chain_check(art, fact_mats=[], allow_ai=False)
    assert len(chain_res["ten_checks"]) == 10
    comp_entry = next(c for c in chain_res["company_relevance_checks"] if c["company_name"] == "某概念科技")
    assert comp_entry["concept_only_risk"] is True
    assert comp_entry["is_directly_related"] is False
