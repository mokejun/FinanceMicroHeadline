"""第三阶段步骤 9 & 10 测试：标题开头优化、14项文章优化器、12项财经事实核查、8维质量诊断。"""

from __future__ import annotations

import json

from finance_workbench import db
from finance_workbench.models import ai_provider_repo, companies, writing_studio_repo
from finance_workbench.services import (
    article_diagnosis_service,
    article_optimizer,
    fact_check_service,
    title_opening_optimizer,
)
class _Phase3Step9And10Client:
    model = "mock-step910-v1"
    provider_name = "OpenAI"

    def complete(self, prompt, *, system=None, max_tokens=4096) -> str:
        if "至少 5 个备选标题" in prompt or '"titles"' in prompt:
            data = {
                "titles": [
                    {
                        "style_type": "观点型",
                        "content": "储能招标单价企稳，行业终于告别低价硬卷",
                        "attraction_point": "直给行业拐点判断",
                        "applicable_style": "观点型财经微头条",
                        "potential_issue": "需确保文中说明招标批次",
                    },
                    {
                        "style_type": "悬念型",
                        "content": "储能均价止跌回升，为什么只有两类厂商先喘过气？",
                        "attraction_point": "用分化制造理性好奇",
                        "applicable_style": "产业链解读",
                        "potential_issue": "正文中需明确哪两类厂商",
                    },
                    {
                        "style_type": "信息差型",
                        "content": "刚刚！储能暴涨 95%，龙头必涨内幕曝光",
                        "attraction_point": "反面测试样本",
                        "applicable_style": "测试违规",
                        "potential_issue": "",
                    },
                    {
                        "style_type": "产业分析型",
                        "content": "从拼电芯报价到拼PCS与运维，储能利润池正在挪位",
                        "attraction_point": "点出价值链转移",
                        "applicable_style": "产业链分析型微头条",
                        "potential_issue": "术语略偏专业",
                    },
                    {
                        "style_type": "情绪共鸣型",
                        "content": "熬过两年价格战，新能源从业者等来的不是普涨而是洗牌",
                        "attraction_point": "贴合从业者与股民真实体感",
                        "applicable_style": "共情型微头条",
                        "potential_issue": "避免过度悲观",
                    },
                ]
            }
            return json.dumps(data, ensure_ascii=False)

        if "至少 3 个不同切入方式的开头" in prompt or '"openings"' in prompt:
            data = {
                "openings": [
                    {
                        "style_type": "事件切入",
                        "content": "最新一批网侧储能集采开标，系统均价稳在0.62元/Wh，连续六个季度的阴跌第一次按下了暂停键。",
                        "attraction_point": "真实开标数字直奔主题",
                        "applicable_style": "热点解读",
                        "potential_issue": "需核对开标口径",
                    },
                    {
                        "style_type": "观点切入",
                        "content": "价格战打到连头部都微利的时候，比低价更重要的指标已经变成了谁敢签十年质保。",
                        "attraction_point": "首句亮出反共识判断",
                        "applicable_style": "观点型",
                        "potential_issue": "第二段需迅速补事实",
                    },
                    {
                        "style_type": "反差或共情切入",
                        "content": "很多持仓新能源两年的散户看到止跌消息第一反应不是兴奋，而是先问一句：这次利润真的能进报表吗？",
                        "attraction_point": "道出投资者久跌后的审慎心态",
                        "applicable_style": "共情型",
                        "potential_issue": "后续需接产业逻辑",
                    },
                ]
            }
            return json.dumps(data, ensure_ascii=False)

        if '"revised_content"' in prompt:
            data = {
                "revised_title": "储能集采均价稳住0.62元/Wh：利润正向构网型PCS环节集中",
                "revised_lead": "网侧储能集采均价稳在0.62元/Wh，行业竞争焦点从卷低价转向长周期运维与电网支撑能力。",
                "revised_content": "最新网侧储能集采均价稳在0.62元/Wh。表面看是报价止跌，实质是业主评标权重转向全生命周期度电成本。\n\n上游电芯同质化产能仍在消化，真正具备技术溢价的是构网型PCS与高压级联方案商；缺乏核心算法与海外渠道的纯组装厂仍面临出清压力。",
                "core_viewpoint": "储能价格企稳后利润将向构网型PCS与海外集成商分化集中",
                "change_summary": "删除套话并补强了电芯、PCS与纯组装厂的上下游分化逻辑",
                "remaining_to_verify": ["核对具体批次招标容量"],
            }
            return json.dumps(data, ensure_ascii=False)

        if '"twelve_checks"' in prompt:
            data = {
                "overall_status": "warning",
                "summary": "开标均价有素材支撑，但个别未引述数字与公司断言需核实。",
                "claims": [
                    {
                        "statement": "网侧储能集采均价稳在0.62元/Wh",
                        "category": "行业数据",
                        "status": "sourced",
                        "evidence_or_issue": "关联事实素材明确记载均价0.62元/Wh",
                        "fix_suggestion": "",
                    },
                    {
                        "statement": "利润将向构网型PCS环节分化集中",
                        "category": "产业链逻辑",
                        "status": "opinion",
                        "evidence_or_issue": "属于作者基于评标规则变化的产业推演判断",
                        "fix_suggestion": "",
                    },
                ],
                "twelve_checks": [
                    {"check_no": i, "check_name": name, "status": "sourced", "finding": "已对照关联素材检查"}
                    for i, name in fact_check_service.TWELVE_CHECK_ITEMS
                ],
                "company_warnings": [],
                "investment_warnings": [],
            }
            return json.dumps(data, ensure_ascii=False)

        if '"optional_directions"' in prompt and '"must_fix"' in prompt:
            # 故意让模型给事实准确性打 95 高分，验证无来源/高风险时会被客观规则封顶！
            data = {
                "dimensions": {
                    "fact_accuracy": {"score": 95, "reason": "数据详实"},
                    "independent_view": {"score": 86, "reason": "明确区分了电芯与PCS环节"},
                    "info_increment": {"score": 83, "reason": "解释了评标权重变化机制"},
                    "logic_completeness": {"score": 84, "reason": "因果链完整"},
                    "opening_attraction": {"score": 82, "reason": "开标数字直接切入"},
                    "natural_expression": {"score": 88, "reason": "行文自然"},
                    "industry_value": {"score": 85, "reason": "上下游位置清晰"},
                    "reader_resonance": {"score": 79, "reason": "贴近投资者关注点"},
                },
                "strengths": ["产业链环节拆解清楚", "观点边界清晰"],
                "issues": ["个别扩产数字未注明出处"],
                "must_fix": [],
                "suggestions": ["补充具体招标业主披露来源"],
                "optional_directions": ["可延伸对比欧洲大储毛利率"],
                "summary": "观点独立且产业链传导清晰。",
            }
            return json.dumps(data, ensure_ascii=False)

        raise AssertionError(f"未识别 Prompt: {prompt[:160]}")


def test_title_opening_and_14_actions_optimizer_keep_versions(fcp_workspace):
    assert len(article_optimizer.OPTIMIZATION_ACTIONS) == 15  # 14 项标准优化 + custom

    proj = writing_studio_repo.create_project(
        title="储能集采企稳分析",
        article_type="chain_micro",
        industry="新能源",
        theme_input="网侧储能集采均价稳在0.62元/Wh",
    )
    writing_studio_repo.add_material(
        project_id=proj["id"],
        source_type="manual",
        material_role="fact",
        title="某省网侧储能集采开标公示",
        full_content="2026年Q4网侧储能集采开标均价稳在0.62元/Wh，评标技术分权重上调至55%。",
        source_name="行业招标网",
    )
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="chain_micro",
        industry="新能源",
        title="储能集采初稿",
        content="最新网侧储能集采均价稳在0.62元/Wh。真正值得关注的是行业逻辑变了，你怎么看？",
        core_viewpoint="价格企稳后利润向高壁垒PCS集中",
    )
    original_body = art["content"]
    fake = _Phase3Step9And10Client()

    # 1. 生成 >=5 个标题并验证防标题党/虚假数字拦截
    titles = title_opening_optimizer.generate_titles_for_article(art["id"], client=fake)
    assert len(titles) == 5
    bad_title = next(t for t in titles if "95%" in t["content"])
    assert any("刚刚！" in msg or "内幕" in msg or "必涨" in msg for msg in bad_title["compliance_warnings"])
    assert any("95%" in msg for msg in bad_title["compliance_warnings"])

    # 2. 生成 >=3 个开头并选用第 1 个开头（产生新版本，不覆盖 v1）
    openings = title_opening_optimizer.generate_openings_for_article(art["id"], client=fake)
    assert len(openings) == 3
    after_open = writing_studio_repo.apply_title_or_opening(art["id"], openings[0]["id"])
    assert after_open["version_no"] == 2

    # 3. 执行单项优化（降低 AI 腔 / 增加产业链分析）
    opt_res = article_optimizer.optimize_article(
        art["id"], "reduce_ai_tone", custom_instructions="去掉生硬反问", client=fake
    )
    assert opt_res["before_content"] == after_open["content"]
    assert "你怎么看" not in opt_res["after_content"]
    assert opt_res["article"]["version_no"] == 3

    # 4. 校验历史版本完整保留 v1 原稿、v2 换开头、v3 AI 优化及修改前后记录
    versions = writing_studio_repo.list_article_versions(art["id"])
    assert [v["version_no"] for v in versions] == [3, 2, 1]
    assert versions[-1]["content"] == original_body
    assert versions[0]["optimization_action"] == "reduce_ai_tone"
    assert versions[0]["before_content"] == after_open["content"]
    assert versions[0]["after_content"] == opt_res["after_content"]


def test_fact_check_and_diagnosis_cap_unverified_and_flag_risks(fcp_workspace):
    companies.create_company(name="阳光电源", stock_code="300274", exchange="SZSE", industry="新能源", main_business="光伏逆变器与储能系统")
    fake = _Phase3Step9And10Client()

    # 场景 A：无事实素材且包含违规承诺、未核实数字、错误股票代码映射与未经证实订单
    proj_risky = writing_studio_repo.create_project(
        title="无素材高风险稿测试",
        article_type="viewpoint_micro",
        industry="新能源",
        theme_input="储能行情",
    )
    risky_art = writing_studio_repo.create_generated_article(
        project_id=proj_risky["id"],
        article_type="viewpoint_micro",
        industry="新能源",
        title="储能大爆发",
        content=(
            "真正值得关注的是，某储能小厂（300274）刚刚拿下订单88亿元，市占率达65%！"
            "毫无疑问，明天开盘必涨，散户现在赶紧上车稳赚翻倍空间，你怎么看？"
        ),
        core_viewpoint="盲目看多测试",
    )

    fc = fact_check_service.run_fact_check(risky_art["id"], client=fake)
    assert fc["realtime_available"] is False
    assert "当前无法完成实时事实核查" in fc["realtime_notice"]
    assert len(fc["twelve_checks"]) == 12
    assert fc["overall_status"] == "high_risk"
    assert len(fc["investment_warnings"]) >= 2  # 必涨 / 稳赚 / 赶紧上车 / 翻倍空间
    assert len(fc["company_warnings"]) >= 2  # 300274 对应阳光电源却未提名称 + 拿下订单無出处
    # 无事实素材时，即使模型返回了 sourced 也会被强制降级为 unproven
    assert fc["sourced_count"] == 0
    assert fc["unproven_count"] >= 1

    # 诊断时尽管假模型给 fact_accuracy 打了 95 分，系统必须客观封顶 <= 58 分并写入 must_fix，且抓出 AI 腔套话！
    diag = article_diagnosis_service.diagnose_article(risky_art["id"], client=fake)
    assert diag["fact_accuracy_capped"] is True
    assert diag["dimensions"]["fact_accuracy"]["score"] <= 58.0
    assert "待核实" in diag["dimensions"]["fact_accuracy"]["status_tag"]
    assert len(diag["ai_tone_hits"]) >= 2  # 真正值得关注的是 / 毫无疑问 / 你怎么看
    assert any("待核实" in m for m in diag["must_fix"])
    assert "不代表今日头条等平台的实际推荐概率" in diag["dimensions"]["_disclaimer"]
