"""阶段四模块八、九、十（原创性相似风险、逻辑与6大财经谬误、共情与反焦虑诊断）单元测试。"""

from __future__ import annotations

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import logic_empathy_checks, material_storage, originality_check_service


def test_originality_check_identifies_local_similarity_positions_and_scope_notice(fcp_workspace):
    # 在本地研究资料库放入一篇参考文章
    ref = material_storage.save_pasted_material(
        title="高速光模块扩产周期与硅光演进深度拆解",
        content=(
            "上游高速光芯片与磷化铟衬底扩产周期通常需要十八个月以上，掌握核心外延产能的厂商拥有极强定价权。\n\n"
            "反观中游传统组装封装环节，如果不能进入北美头部云厂商直供体系，很容易在产能释放期遭遇毛利率挤压。"
        ),
        industry="光通信",
    )

    proj = writing_studio_repo.create_project(title="相似测试", article_type="chain_micro", industry="光通信")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="chain_micro",
        industry="光通信",
        title="光模块上下游谁更赚钱",
        content=(
            "上游高速光芯片与磷化铟衬底扩产周期通常需要十八个月以上，掌握核心外延产能的厂商拥有极强定价权。\n\n"
            "因此我们在研究算力硬件时要重点跟踪上游芯片交期。"
        ),
    )

    rec = originality_check_service.run_originality_check(art["id"], use_external_search=False, allow_ai=False)
    assert rec["scope_mode"] == "local_only"
    assert rec["scope_notice"] == "本次检查仅覆盖本地资料库，不代表全网查重。"
    assert rec["overall_risk_level"] == "high"
    assert rec["compared_doc_count"] >= 1
    assert len(rec["matches"]) >= 1
    top_match = rec["matches"][0]
    assert ref["title"] in top_match["ref_title"]
    assert "第1段" in top_match["article_position"] or "全文" in top_match["article_position"]


def test_logic_fallacies_and_empathy_anti_anxiety_checks(fcp_workspace):
    proj = writing_studio_repo.create_project(title="逻辑共情测试", article_type="empathy_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="empathy_micro",
        title="固态电池突破",
        content=(
            "实验室原型机技术突破，商业化已无悬念，行业需求爆发必将带动全行业公司业绩爆发。\n\n"
            "不买就会被时代抛弃，只要坚持就一定能财富自由。"
        ),
    )

    logic_rec = logic_empathy_checks.run_logic_and_readability_check(art, allow_ai=False)
    fallacy_types = {f["fallacy_type"] for f in logic_rec["finance_fallacies"]}
    assert "将技术突破直接等同于商业化成功" in fallacy_types
    assert "将行业增长等同于公司业绩增长" in fallacy_types
    assert logic_rec["logic_score"] <= 65.0
    assert any(i.get("recommended_rewrite") for i in logic_rec["issues"])

    emp_res = logic_empathy_checks.run_empathy_and_reader_value_check(art, allow_ai=False)
    assert emp_res["checks"]["manufactures_anxiety"] is True
    assert emp_res["checks"]["empty_chicken_soup"] is True
    assert emp_res["empathy_score_100"] <= 65.0
