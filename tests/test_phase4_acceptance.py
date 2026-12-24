"""阶段四最终验收：八大真实业务场景测试与系统稳定性全套回归测试（对应任务书第二十二节）。"""

from __future__ import annotations

import json
import sqlite3

from finance_workbench import config, db
from finance_workbench.models import (
    articles as legacy_articles_repo,
    companies as companies_repo,
    quality_repo,
    sources_repo,
    writing_studio_repo,
)
from finance_workbench.services import (
    article_optimizer_service,
    fact_check_service,
    material_storage,
    originality_check_service,
    pre_publish_service,
    quality_diagnosis_engine,
    title_style_checks,
    version_diff_service,
)


class _StructuredMockClient:
    """按 Prompt 类型返回真实合理的结构化 JSON，用于验证 AI 语义链路与规则引擎协同。"""

    model = "mock-fcp-v4"
    provider_name = "mock_provider"

    def __init__(self, mode: str = "high_quality"):
        self.mode = mode

    def complete(self, prompt: str, *, system: str | None = None, max_tokens: int = 2000, temperature: float = 0.3) -> str:
        if self.mode == "api_failure":
            raise RuntimeError("Simulated upstream 503 Service Unavailable")
        if self.mode == "bad_json":
            return "抱歉，我无法输出JSON：{{{invalid_json_fragment"

        # 高质量财经观点微头条语义响应
        if "core_viewpoint" in prompt and "non_news_viewpoint_ratio" in prompt:
            return json.dumps(
                {
                    "opinion_score_100": 88,
                    "core_viewpoint": "存储芯片涨价能否转化为模组厂净利，取决于低价库存厚度与企业级客户导入比例，而非单纯跟随现货提价。",
                    "is_clear": True,
                    "has_evidence": True,
                    "is_independent": True,
                    "non_news_viewpoint_ratio": 0.68,
                    "insufficient_viewpoint_warning": False,
                    "news_retelling_paragraphs": [],
                    "lacking_explanation_paragraphs": [],
                    "remaining_after_removing_news": "删去三季报数字后，仍完整保留了『库存周期错配+企业级认证壁垒决定利润留存』的独立分析框架。",
                    "strengthen_suggestions": ["可补充对比消费级与服务器级SSD合同价结算周期差异"],
                    "suggested_new_directions": [
                        {"title": "库存周转视角", "judgment": "对比原厂控产策略对下游渠道商现金流周转的影响", "logic": "账期与安全库存匹配度决定回款质量"},
                        {"title": "主控壁垒视角", "judgment": "拆解企业级PCIe 5.0主控自研能力带来的毛利溢价", "logic": "自研固件降低晶圆适配损耗"},
                        {"title": "终端需求风险", "judgment": "提示四季度消费电子备货放缓可能带来的现货价格分化风险", "logic": "消费级需求价格弹性更高"},
                    ],
                },
                ensure_ascii=False,
            )
        if "info_gain_score_100" in prompt:
            return json.dumps(
                {
                    "info_gain_score_100": 86,
                    "existing_increments": ["拆解了原厂减产向上游晶圆与下游模组传导的时滞机制", "提供了三季报存货周转与毛利率改善验证逻辑"],
                    "missing_information": ["尚未对比海外HBM扩产对传统NAND晶圆产能的挤占幅度"],
                    "shallow_buzzwords_found": [],
                    "research_directions": ["跟踪头部云厂商四季度服务器采购资本开支"],
                    "recommended_additions": ["补充一句下游客户长协锁价比例对毛利率波动的平滑作用"],
                },
                ensure_ascii=False,
            )
        if "fact_accuracy" in prompt and "independent_view" in prompt:
            return json.dumps(
                {
                    "summary": "事实来源扎实、核心判断独立清晰，兼具产业传导拆解与风险边界提示。",
                    "strengths": ["直接引用三季报披露数据支撑论点", "清晰区分了行业涨价与公司真实盈利兑现条件"],
                    "must_fix": [],
                    "suggestions": ["可在结尾补充下游终端需求复苏斜率的观察指标"],
                    "dimensions": {
                        "fact_accuracy": {"raw_score_100": 90, "basis": "营收与毛利率数据均有三季报公告原文对应", "issues": [], "suggestions": ["保持披露口径一致"]},
                        "independent_view": {"raw_score_100": 88, "basis": "明确提出企业级占比决定业绩弹性的独立观点", "issues": [], "suggestions": ["可进一步对比同行分化"]},
                        "info_increment": {"raw_score_100": 86, "basis": "解释了低价库存结转与晶圆投片周期的传导链条", "issues": [], "suggestions": ["可补充下游验证周期"]},
                        "logic_completeness": {"raw_score_100": 87, "basis": "数据切入—机制拆解—风险边界层层递进", "issues": [], "suggestions": []},
                        "opening_attraction": {"raw_score_100": 85, "basis": "首段直接用三季报毛利率反差切入，无废话铺垫", "issues": [], "suggestions": []},
                        "title_quality": {"raw_score_100": 84, "basis": "标题兼顾核心财务变化与分析视角", "issues": [], "suggestions": []},
                        "natural_expression": {"raw_score_100": 88, "basis": "行文克制平实，无套话堆砌", "issues": [], "suggestions": []},
                        "industry_value": {"raw_score_100": 86, "basis": "区分了原厂晶圆与模组环节议价权", "issues": [], "suggestions": []},
                        "reader_resonance": {"raw_score_100": 82, "basis": "帮助普通投资者看懂涨价概念背后的财报真伪", "issues": [], "suggestions": []},
                    },
                },
                ensure_ascii=False,
            )
        return json.dumps({"summary": "已完成结构化分析"}, ensure_ascii=False)


# ==================== 测试一：高质量财经微头条 ====================


def test_case_1_high_quality_finance_micro_headline(fcp_workspace):
    comp_id = companies_repo.create_company(
        name="江波龙", stock_code="301308.SZ", industry="存储芯片", main_business="半导体存储应用产品研发、设计与销售"
    )
    companies_repo.create_announcement(
        comp_id,
        title="江波龙2025年三季报摘要",
        announced_at="2025-10-28",
        url="https://www.cninfo.com.cn/new/disclosure/detail?stockCode=301308",
        summary="2025年前三季度实现营业收入132.4亿元，同比增长62.5%，综合毛利率回升至21.8%，企业级存储业务收入占比提升。",
    )
    proj = writing_studio_repo.create_project(title="存储模组财报解读", article_type="viewpoint_micro", industry="存储芯片")
    writing_studio_repo.add_material(
        project_id=proj["id"],
        source_type="manual",
        material_role="fact",
        title="江波龙2025年三季报披露数据",
        source_url="https://www.cninfo.com.cn/new/disclosure/detail?stockCode=301308",
        published_at="2025-10-28",
        full_content="公告显示：江波龙（301308.SZ）2025年前三季度营业收入132.4亿元，同比增长62.5%，毛利率回升至21.8%。",
    )
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        industry="存储芯片",
        title="从三季报21.8%毛利率看存储模组厂的业绩分水岭",
        content=(
            "三季报披露，江波龙（301308.SZ）前三季度营收达132.4亿元、同比增长62.5%，综合毛利率回升至21.8%。\n\n"
            "我认为，存储晶圆涨价周期里，模组厂能否真正留住利润，核心不在于现货跟涨速度，而在于企业级存储认证壁垒与自研主控导入比例。"
            "上游原厂控产向中游传导存在季度时滞，只有进入服务器客户长协体系的厂商才能平滑渠道价格波动。\n\n"
            "当然，后续仍需观察四季度消费电子终端补库斜率，若传统PC与手机需求偏弱，纯渠道型产品毛利率可能面临分化风险。"
        ),
    )

    mock_client = _StructuredMockClient("high_quality")
    rep = quality_diagnosis_engine.run_quality_diagnosis(art["id"], scope="full", allow_ai=True, client=mock_client)

    assert 75.0 <= rep["overall_score"] <= 95.0
    sub = rep["sub_reports"]
    assert "企业级" in sub["opinion_diagnosis"]["core_viewpoint"] or "库存" in sub["opinion_diagnosis"]["core_viewpoint"]
    assert len(sub["info_gain_diagnosis"]["existing_increments"]) >= 1
    fc = writing_studio_repo.get_fact_check_record(rep["fact_check_record_id"])
    assert fc["sourced_count"] >= 1
    assert any(d["suggestions"] for d in rep["score_details"])


# ==================== 测试二：新闻复述型文章 ====================


def test_case_2_news_retelling_article(fcp_workspace):
    proj = writing_studio_repo.create_project(title="纯新闻复述测试", article_type="news_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="news_micro",
        title="某部门今日发布最新行业统计通报",
        content=(
            "据新华社今日报道，有关部门上午举行新闻发布会，通报了今年前十个月规上工业运行统计情况。\n\n"
            "通报显示，十月份装备制造业增加值同比增长6.6%，相关负责人表示下一步将继续落实既定产业支持政策。"
        ),
    )
    rep = quality_diagnosis_engine.run_quality_diagnosis(art["id"], scope="full", allow_ai=False)
    op = rep["sub_reports"]["opinion_diagnosis"]
    ig = rep["sub_reports"]["info_gain_diagnosis"]

    assert op["insufficient_viewpoint_warning"] is True
    assert "文章目前以新闻信息为主，独立观点不足。" in op["warning_banner"]
    assert len(op["suggested_new_directions"]) >= 3
    assert ig["info_gain_score_100"] < 75.0


# ==================== 测试三：事实错误文章 ====================


def test_case_3_fact_error_article_never_fabricates_sources(fcp_workspace):
    companies_repo.create_company(name="中际旭创", stock_code="300308.SZ", industry="光通信")
    proj = writing_studio_repo.create_project(title="事实错误测试", article_type="chain_micro")
    writing_studio_repo.add_material(
        project_id=proj["id"],
        source_type="manual",
        material_role="fact",
        title="行业月度简报",
        source_url="https://example.org/report-oct",
        published_at="2026-10-15",
        full_content="行业简报披露：前三季度高速光模块出口额同比增长34.2%。",
    )
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="chain_micro",
        title="中际旭创签下880亿神秘大单",
        content=(
            "中际旭创（600036.SH）昨日秘密拿下了北美某巨头880亿元独家订单，前三季度高速光模块出口额暴增195.8%！\n\n"
            "市场传闻其明年产能已经全部包销，毫无疑问将推动利润翻三倍。"
        ),
    )
    fc = fact_check_service.run_comprehensive_fact_check(art["id"], use_external_search=False, allow_ai=False)
    assert fc["overall_status"] == "high_risk"
    assert fc["unproven_count"] >= 1
    assert any("300308" in w or "600036" in w for w in fc["company_warnings"])
    assert "当前无法进行实时外部事实核查，以下结果仅基于已有素材分析。" in fc["realtime_notice"]
    # 绝不编造任何未在参考材料中出现的虚假 URL
    for cl in fc["fact_claims"]:
        if cl["source_url"]:
            assert cl["source_url"] == "https://example.org/report-oct"


# ==================== 测试四：AI腔明显文章 ====================


def test_case_4_heavy_ai_style_article(fcp_workspace):
    proj = writing_studio_repo.create_project(title="AI腔测试", article_type="viewpoint_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        title="算力生态赋能新范式",
        content=(
            "在当今快速发展的时代背景下，随着科技的飞速发展，算力产业正在构建全新的生态闭环。\n\n"
            "首先，值得关注的是硬件底座持续升级；其次，不容忽视的是应用场景百花齐放；最后，真正值得思考的是如何把握底层逻辑抓手。\n\n"
            "综上所述，总而言之，未来已来，让我们拭目以待，对此你怎么看？欢迎在评论区留言！"
        ),
    )
    style_rec = title_style_checks.run_ai_style_expression_check(art, allow_ai=False)
    assert style_rec["style_risk_level"] == "high"
    assert style_rec["naturalness_score"] < 65.0
    assert len(style_rec["issues"]) >= 3
    assert any(it.get("paragraph_index") in (1, 2, 3) for it in style_rec["issues"])
    assert len(style_rec["replacements"]) >= 2
    assert "不是能够证明文章是否由 AI 生成的技术检测" in style_rec["disclaimer"]


# ==================== 测试五：相似内容检查 ====================


def test_case_5_local_similarity_risk_check(fcp_workspace):
    ref = material_storage.save_pasted_material(
        title="电网设备出海变压器交期与铜价成本传导研究",
        content=(
            "北美公用事业级大型电力变压器交付周期已拉长至一百二十周以上，具备取向硅钢稳定供应与海外UL认证的头部厂商议价能力显著提升。\n\n"
            "相比之下，仅从事国内低压配电柜组装而缺乏海外并网认证资质的企业，很难真正分享本轮海外电网改造红利。"
        ),
        industry="电力设备",
    )
    proj = writing_studio_repo.create_project(title="相似内容测试", article_type="chain_micro", industry="电力设备")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="chain_micro",
        industry="电力设备",
        title="电力设备出海观察",
        content=(
            "北美公用事业级大型电力变压器交付周期已拉长至一百二十周以上，具备取向硅钢稳定供应与海外UL认证的头部厂商议价能力显著提升。\n\n"
            "仅从事国内低压配电柜组装而缺乏海外并网认证资质的企业，很难真正分享本轮海外电网改造红利。"
        ),
    )
    orig = originality_check_service.run_originality_check(art["id"], use_external_search=False, allow_ai=False)
    assert orig["overall_risk_level"] == "high"
    assert orig["scope_notice"] == "本次检查仅覆盖本地资料库，不代表全网查重。"
    assert len(orig["matches"]) >= 1
    assert any(ref["title"] in m["ref_title"] for m in orig["matches"])
    assert any("第1段" in m["article_position"] or "第2段" in m["article_position"] for m in orig["matches"])


# ==================== 测试六：文章优化与版本对比恢复 ====================


def test_case_6_article_optimization_diff_and_restore(fcp_workspace):
    proj = writing_studio_repo.create_project(title="优化闭环测试", article_type="viewpoint_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        title="震惊！人形机器人史诗级赋能",
        content=(
            "随着科技的飞速发展，行星滚柱丝杠是核心零部件，企业净资产收益律持续受关注。\n\n"
            "丝杠量产良率与磨床设备折旧决定了单机BOM成本能否降至商业化区间。"
        ),
    )
    v1_title, v1_body = art["title"], art["content"]

    # 1. 定点重写第1段生成 v2
    r1 = article_optimizer_service.run_targeted_optimization(
        art["id"], mode="paragraph_only", target_paragraph_index=1, custom_instruction="突出磨床产能瓶颈", allow_ai=False
    )
    assert r1["to_version_no"] == 2
    # 2. 全文优化生成 v3
    r2 = article_optimizer_service.run_targeted_optimization(art["id"], mode="auto_fix_all", allow_ai=False)
    assert r2["to_version_no"] == 3
    assert "震惊！" not in r2["article"]["title"]
    assert "净资产收益率" in r2["article"]["content"]

    # 3. 前后逐段对比
    diff = version_diff_service.compare_article_versions(art["id"], 1, 3)
    assert diff["title_changed"] is True
    assert len(diff["paragraph_blocks"]) >= 2

    # 4. 恢复回 v1 原稿，验证原稿毫发无损
    restored = version_diff_service.restore_to_version(art["id"], 1, reason="恢复原稿复核")
    assert restored["version_no"] == 4
    assert restored["title"] == v1_title
    assert restored["content"] == v1_body


# ==================== 测试七：发布前审核 ====================


def test_case_7_pre_publish_review_blocks_risky_article(fcp_workspace):
    proj = writing_studio_repo.create_project(title="发布审核测试", article_type="news_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="news_micro",
        title="某概念龙头即将连板",
        content="据传某龙头今晚将公告百亿合同，股价下周必涨无疑，大家赶紧满仓干，明年业绩100%翻倍稳赚不赔！",
    )
    rev = pre_publish_service.run_pre_publish_review(art["id"], allow_ai=False)
    assert rev["review_decision"] == "hold_major_issues"
    assert rev["decision_label"] == "存在重大问题，暂不建议发布"
    assert len(rev["major_blockers"]) >= 2
    assert rev["checklist_e_finance_risk"]["passed"] is False
    # 验证绝不自动发布
    assert writing_studio_repo.get_generated_article(art["id"])["publish_status"] == "draft"


# ==================== 测试八：系统稳定性（无Key/API失败/外部搜索失败/异常JSON/长文/重启/迁移） ====================


def test_case_8_system_stability_and_safe_migration(fcp_workspace, tmp_path, monkeypatch):
    # 8.1 启用预置搜索源并指向不可达地址，验证外部搜索失败不会导致核查或原创度崩溃
    search_slots = sources_repo.list_sources(adapter_types=sources_repo.SEARCH_ADAPTERS)
    if search_slots:
        sources_repo.update_source(search_slots[0]["id"], url="http://127.0.0.1:9/unreachable", enabled=1)

    # 8.2 构造 6500+ 字大篇幅深度财经文章
    long_paras = [
        f"第{i}节分析：围绕算力服务器液冷板、CDU分配单元与快接头供应链，我们需要对比冷板式与浸没式在不同机柜功率密度下的TCO成本回收期，并核验实际订单交付节奏与毛利率弹性。"
        * 3
        for i in range(1, 28)
    ]
    long_content = "\n\n".join(long_paras)
    assert len(long_content) > 5500

    art = quality_diagnosis_engine.create_standalone_article_for_diagnosis(
        title="数据中心液冷产业链TCO测算与竞争格局深度报告",
        content=long_content,
        article_type="deep_article",
        industry="AI算力",
    )

    # 8.3 无 API Key 状态完整运行
    rep_no_key = quality_diagnosis_engine.run_quality_diagnosis(
        art["id"], scope="full", use_external_search=True, allow_ai=False
    )
    assert rep_no_key["status"] == "completed"
    assert rep_no_key["overall_score"] > 0

    # 8.4 模型 API 抛出异常时自动降级，绝不崩溃且不覆盖上一份报告
    rep_api_fail = quality_diagnosis_engine.run_quality_diagnosis(
        art["id"], scope="full", use_external_search=True, allow_ai=True, client=_StructuredMockClient("api_failure")
    )
    assert rep_api_fail["status"] == "completed"
    assert rep_api_fail["id"] != rep_no_key["id"]

    # 8.5 模型返回非法乱码 JSON 时容错降级
    rep_bad_json = quality_diagnosis_engine.run_quality_diagnosis(
        art["id"], scope="full", allow_ai=True, client=_StructuredMockClient("bad_json")
    )
    assert rep_bad_json["status"] == "completed"
    assert len(quality_repo.list_quality_reports(generated_article_id=art["id"])) == 3

    # 8.6 跨入口无损接入（第二阶段导入文章 + 原有内容管理历史文章）
    mat = material_storage.save_pasted_material(title="外部导入测试稿", content="央行今日开展逆回购操作维护流动性合理充裕，短端资金利率保持平稳。")
    bridged_mat = quality_repo.ensure_diagnosable_from_research_article(mat["id"])
    leg_id = legacy_articles_repo.create_article(title="历史发布旧稿", content="制造业PMI重回扩张区间，出口新订单分项边际改善值得跟踪。", status="published")
    bridged_leg = quality_repo.ensure_diagnosable_from_legacy_article(leg_id)
    assert bridged_mat["id"] != bridged_leg["id"]

    # 8.7 模拟软件重启（重复执行 db.init_db() 迁移）验证历史文章、诊断记录、自定义规则毫发无损
    quality_repo.update_rule_config("global_common", {**quality_repo.DEFAULT_GLOBAL_COMMON_RULES, "custom_marker": "keep_me"})
    db.init_db()
    assert quality_repo.get_rule_config("global_common")["config"]["custom_marker"] == "keep_me"
    assert len(quality_repo.list_quality_reports(generated_article_id=art["id"])) == 3
    assert legacy_articles_repo.get_article(leg_id)["title"] == "历史发布旧稿"

    # 8.8 模拟旧版数据库平滑升级迁移（先建仅含旧表的 sqlite，再跑 init_db 验证备份与列扩展）
    old_db = tmp_path / "legacy_phase3_sim.db"
    with sqlite3.connect(old_db) as conn:
        conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO settings (key, value) VALUES ('llm_model', 'deepseek-chat')")
    monkeypatch.setattr(config, "DB_PATH", old_db)
    db.init_db()
    with db.connect() as conn:
        assert conn.execute("SELECT value FROM settings WHERE key='llm_model'").fetchone()[0] == "deepseek-chat"
        assert db._table_exists(conn, "article_quality_reports")
        assert db._table_exists(conn, "pre_publish_reviews")
