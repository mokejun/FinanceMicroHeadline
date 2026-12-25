"""第三阶段模块四与模块三：创作素材整合（三类隔离）与观点引擎（7项提炼 + 5+方向 + 7维评分）测试。"""

from __future__ import annotations

import json

import pytest

from finance_workbench.models import (
    companies,
    hot_topics_repo,
    materials_repo,
    preferences_repo,
    relations_repo,
    writing_studio_repo,
)
from finance_workbench.services import (
    content_safety,
    material_integrator,
    material_storage,
    opinion_engine,
    writing_strategies,
)

pytestmark = pytest.mark.usefixtures("fcp_workspace")


class FakeOpinionClient:
    model = "fake-opinion-v1"
    provider_name = "模拟服务商"

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts: list[str] = []

    def complete(self, prompt, *, system=None, max_tokens=2048):
        self.prompts.append(prompt)
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt if isinstance(nxt, str) else json.dumps(nxt, ensure_ascii=False)


def _sample_extraction_payload():
    return {
        "extraction": {
            "most_noteworthy": "800G/1.6T 光模块资本开支向头部云厂商集中",
            "overlooked_by_news": ["上游高速光芯片与CW光源仍是产能瓶颈", "并非所有封装厂都能拿到大客户认证"],
            "core_research_questions": ["谁掌握硅光与EML核心物料配额？"],
            "independent_judgments": ["行业高增长阶段将伴随毛利率显著分化"],
            "discussion_angles": ["硬件扩产周期与AI应用商业化节奏的错配"],
            "industry_research_angles": ["光芯片—光引擎—模块封装—交换机的利润分配"],
            "reader_empathy_angles": ["普通投资者看到板块大涨盲目追逐边缘概念股的风险"],
        },
        "opinions": [
            {
                "direction_type": "产业链价值重新分配",
                "title": "AI算力扩产不等于所有光通信公司都能赚到钱",
                "core_judgment": "1.6T升级期利润向掌握上游光芯片配额和大客户直供认证的企业集中，二三线代工反而面临压价。",
                "fact_basis": "热点原文与公司公开业务资料",
                "analysis_logic": "技术迭代缩短窗口期，头部云厂锁死核心供应链，上游物料紧缺挤压无议价权厂商。",
                "content_value": "帮读者区分真壁垒与纯概念",
                "to_verify": ["具体云厂商2026年1.6T招标份额"],
            },
            {
                "direction_type": "市场现象背后的逻辑",
                "title": "为什么算力资本开支创新高，部分设备股却涨不动了",
                "core_judgment": "市场定价已从总量预期转向单季订单兑现度与净利率验证。",
                "fact_basis": "热点原文",
                "analysis_logic": "预期先行两年后，高估值要求超预期业绩支撑。",
                "content_value": "解释股价与产业景气的阶段性背离",
                "to_verify": ["二季度行业出货环比增速"],
            },
            {
                "direction_type": "行业变化背后的产业机会",
                "title": "从可插拔走向硅光与CPO，散热和电源管理成了隐形变量",
                "core_judgment": "速率翻倍带来机柜功耗密度跃升，液冷与高效率电源在算力BOM中的占比被低估。",
                "fact_basis": "产业链公开技术参数",
                "analysis_logic": "单模块功耗上升倒逼机柜级散热方案升级。",
                "content_value": "延伸出配套环节信息增量",
                "to_verify": ["单机柜液冷渗透率数据"],
            },
            {
                "direction_type": "普通投资者容易忽略的问题",
                "title": "看概念股名单买股票，最容易踩中“仅有概念关联”的坑",
                "core_judgment": "很多被贴上光通信标签的公司主营仍是传统线缆，新业务尚未形成实质收入。",
                "fact_basis": "本地上市公司业务分类",
                "analysis_logic": "概念炒作期泥沙俱下，财报季主营占比会戳破幻觉。",
                "content_value": "贴近散户真实防坑需求",
                "to_verify": ["相关公司新业务收入占比公告"],
            },
            {
                "direction_type": "短期热点与长期趋势的区别",
                "title": "硬件抢装潮之后，算力投资终究要算投入产出比这笔账",
                "core_judgment": "短期看北美与国内大厂军备竞赛，中期必须跟踪下游AI应用现金流能否覆盖折旧。",
                "fact_basis": "云厂商公开资本开支指引",
                "analysis_logic": "基础设施扩产呈周期性，下游回款决定下一轮CapEx斜率。",
                "content_value": "提供跨周期冷思考",
                "to_verify": ["头部云厂商AI业务ARR披露口径"],
            },
        ],
    }


def _sample_score_payload():
    return {
        "evaluations": [
            {
                "index": i,
                "dimensions": {
                    "independence": {"score": 90 - i * 3, "reason": "独立于快讯"},
                    "fact_basis": {"score": 85 - i * 2, "reason": "有热点与公司资料支撑"},
                    "info_increment": {"score": 88 - i * 2, "reason": "拆清上下游"},
                    "logic_completeness": {"score": 86 - i, "reason": "传导清晰"},
                    "reader_resonance": {"score": 80, "reason": "切中投资痛点"},
                    "industry_value": {"score": 89 - i * 2, "reason": "研究价值高"},
                    "discussion_space": {"score": 82, "reason": "可引发理性探讨"},
                },
                "overall_comment": f"观点 {i + 1} 综合表现扎实",
            }
            for i in range(5)
        ]
    }


def test_material_integrator_separates_fact_opinion_and_style_case():
    """验证自动关联将热点/公司归为事实素材、研究文章归为观点素材、优秀案例归为仅学方法的案例素材。"""
    tid, _ = hot_topics_repo.create_hot_topic(
        title="北美云厂商上调 800G 与 1.6T 光模块采购指引",
        summary="光模块需求持续景气，上游光芯片供应偏紧。",
        source_name="华尔街见闻",
        source_url="https://example.com/opt1",
        published_at="2026-12-23 10:00:00",
        industries=["光通信与光模块"],
    )
    aid = hot_topics_repo.start_analysis(
        tid, task_type="hotspot_analysis", prompt_name="p", prompt_version="v1", input_chars=50, input_truncated=False
    )
    hot_topics_repo.finish_analysis(
        aid,
        status="success",
        model_name="m",
        provider_name="p",
        result={
            "fact_check": {"sourced_facts": [{"fact": "800G采购指引上调", "source": "原文"}], "unverified": ["单一客户份额"]},
            "financial_value": {"why_important": "算力网络升级", "chain_segments": ["光芯片", "光模块封装"]},
            "writing_angles": [{"angle_type": "产业链研究型", "core_view": "看上游光芯片瓶颈", "data_needed": ["良率"]}],
        },
        raw_response="{}",
    )
    art = material_storage.save_pasted_material(
        title="光模块产业链深度观察",
        content="光模块行业并非雨露均沾，核心在于上游光芯片与大客户认证。" * 12,
        industry="光通信与光模块",
    )
    relations_repo.link_topic_article(tid, art["id"])

    comp_id = companies.create_company(
        "中际旭创",
        stock_code="300308",
        exchange="深圳证券交易所",
        industry="光通信与光模块",
        main_business="高端光通信收发模块的研发、生产及销售",
        chain_position="中游光模块封装龙头",
    )
    companies.create_financial(comp_id, "营业收入", "173.13", report_period="2024Q1-Q3", unit="亿元", source_name="三季报")

    preferences_repo.add_writing_example(
        title="半导体设备拆解范文",
        content="这是一篇范文原文独特句子绝不能被抄袭。" * 10,
        example_type="positive",
        excellent_reason="先给供需数据再拆上下游卡位",
        structure_notes="事件—瓶颈环节—真伪受益—风险",
        applicable_types=["产业链分析型微头条"],
    )

    proj = writing_studio_repo.create_project(
        title="中际旭创与光模块产业链分化",
        article_type="chain_micro",
        industry="光通信与光模块",
        hot_topic_id=tid,
    )
    res = material_integrator.auto_associate_materials(proj["id"])
    assert res["counts"]["fact"] >= 3  # 热点原文 + 热点已核对事实 + 公司研究卡片
    assert res["counts"]["opinion"] >= 2  # 热点分析视角 + 研究文章
    assert res["counts"]["style_case"] >= 1  # 个人优秀案例

    block, flags = material_integrator.build_materials_prompt_block(proj["id"])
    assert flags == []
    assert content_safety.DATA_BOUNDARY_BEGIN in block
    assert "=== 一、事实素材" in block
    assert "=== 二、观点与研究启发素材" in block
    assert "=== 三、写作案例方法参考" in block
    # 优秀案例正文的独特句子不会被塞进 Prompt，只注入结构与优秀原因
    assert "这是一篇范文原文独特句子绝不能被抄袭" not in block
    assert "事件—瓶颈环节—真伪受益—风险" in block


def test_opinion_engine_generates_five_opinions_computes_exact_weights_and_requires_selection():
    """验证观点引擎输出 7 项提炼、>=5 个方向、精确 7 维加权评分，支持用户编辑与选定。"""
    tid, _ = hot_topics_repo.create_hot_topic(
        title="AI算力集群升级带动高速光模块需求",
        summary="上游高速光芯片紧张",
        industries=["光通信与光模块"],
    )
    proj = writing_studio_repo.create_project(
        title="AI算力增长谁真正受益",
        article_type="viewpoint_micro",
        industry="AI算力",
        hot_topic_id=tid,
    )
    material_integrator.auto_associate_materials(proj["id"])

    fake = FakeOpinionClient([_sample_extraction_payload(), _sample_score_payload()])
    out = opinion_engine.generate_opinions_for_project(proj["id"], client=fake)

    assert len(out["opinions"]) == 5
    assert out["extraction"]["most_noteworthy"].startswith("800G")
    top = out["opinions"][0]
    # 验证精确加权分计算：90*0.2 + 85*0.2 + 88*0.15 + 86*0.15 + 80*0.1 + 89*0.05 + 82*0.15 = 85.85
    assert top["weighted_score"] == 85.85
    assert top["scores"]["disclaimer"] == opinion_engine.SCORE_DISCLAIMER
    assert set(top["scores"]["dimensions"].keys()) == {k for k, _, _ in opinion_engine.OPINION_SCORE_DIMENSIONS}
    # 尚未人工确认前，默认不强制越权勾选
    assert all(not op["is_selected"] for op in out["opinions"])

    # 用户编辑并确认选择第一个观点
    edited = writing_studio_repo.update_opinion(
        top["id"],
        core_judgment="人工微调后的核心判断：利润向掌握光芯片配额的龙头集中，边缘概念股面临证伪。",
    )
    assert edited["is_user_edited"] is True
    selected = writing_studio_repo.select_opinion(proj["id"], top["id"])
    assert selected["is_selected"] is True
    block = opinion_engine.format_selected_opinion_block(proj["id"])
    assert "人工微调后的核心判断" in block

    # 检查任务日志可完整追溯服务商、模型与 Prompt 版本
    logs = writing_studio_repo.list_task_logs(proj["id"])
    assert len(logs) == 2
    assert all(lg["status"] == "success" and lg["provider_name"] == "模拟服务商" for lg in logs)


def test_opinion_score_caps_fact_basis_when_no_fact_materials_linked():
    """没有关联任何事实素材时，事实依据维度客观封顶在 65 分以内，不给虚高事实分。"""
    dims, weighted = opinion_engine.compute_opinion_weighted_score(
        {k: {"score": 95, "reason": "模型主观高分"} for k, _, _ in opinion_engine.OPINION_SCORE_DIMENSIONS},
        has_fact_materials=False,
    )
    assert dims["fact_basis"]["score"] == 65.0
    assert "上限为 65 分" in dims["fact_basis"]["reason"]
    assert weighted < 95.0
