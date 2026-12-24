import json

import pytest

from finance_workbench import config, db
from finance_workbench.models import companies, research
from finance_workbench.services import company_service, research_service


class FakeClient:
    def __init__(self, responses, *, model="fake-model", base_url="https://fake.local"):
        self.responses = responses
        self.calls = []
        self.model = model
        self.base_url = base_url

    def complete(self, prompt, *, system=None, max_tokens=1024):
        self.calls.append({"prompt": prompt, "system": system, "max_tokens": max_tokens})
        item = self.responses.pop(0) if isinstance(self.responses, list) else self.responses
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "company.db")
    db.init_db()


def _fake_analysis(**kw):
    return {
        "announcement_type": "重大合同",
        "stage": "框架协议",
        "contract_analysis": {
            "counterparty": "某客户",
            "amount": "公告未披露",
            "duration": "公告未披露",
            "revenue_impact": "公告称对业绩影响存在不确定性（分析判断）",
            "is_intent_only": True,
            "notes": "尚需正式合同",
        },
        "key_points": ["签订框架协议", "金额未披露"],
        "risks": ["协议履行存在不确定性"],
        "verification_questions": ["正式合同何时签订？"],
        "ai_analysis": "公告显示仅为框架协议（事实），推测后续仍需正式合同。",
    }


def test_company_profile_crud_and_validation():
    company_id = companies.create_company(
        "测试科技",
        stock_code="000001",
        industry="半导体",
        website="https://example.com",
        research_sources=[{"title": "官网", "url": "https://example.com"}],
    )
    row = companies.get_company(company_id)
    assert row["name"] == "测试科技"
    assert row["research_sources"][0]["title"] == "官网"
    assert companies.count_companies() == 1
    assert companies.list_companies(keyword="000001")[0]["id"] == company_id
    assert companies.update_company(company_id, main_business="芯片设计", business_segments=[{"name": "芯片", "category": "核心主营业务"}])
    assert companies.get_company(company_id)["business_segments"][0]["name"] == "芯片"

    with pytest.raises(ValueError):
        companies.create_company("   ")
    with pytest.raises(ValueError):
        companies.create_company("甲", website="example.com")
    with pytest.raises(ValueError):
        companies.update_company(company_id, not_a_field="x")
    assert companies.delete_company(company_id)
    assert companies.get_company(company_id) is None


def test_analyze_profile_partial_fields_and_source_link():
    task_id = research.create_task("测试任务", research_theme="半导体")
    research_service.add_paste_source(task_id, "资料一", "某科技公司主营芯片设计，客户包括甲、乙。", source_grade="A")
    company_id = companies.create_company("某科技", task_id=task_id, stock_code="000001")

    profile_json = {
        "main_business": "芯片设计",
        "main_products": "电源管理芯片",
        "main_customers": "甲、乙",
        "chain_position": "中游",
        "business_analysis": "事实：主营芯片设计；推断：受益于新能源需求（推测）",
        "business_segments": [
            {"name": "电源管理芯片", "category": "核心主营业务", "description": "资料显示已形成收入"},
            {"name": "AI 芯片", "category": "不存在的分类", "description": "仅有概念"},
        ],
        "hot_relation": "与新能源产业链相关",
        "conclusion": "研究结论",
        "competitive_advantage": "",
        "risks": ["客户集中度未知"],
        "verification_questions": ["主要客户占比？"],
        "research_sources": [
            {"title": "资料一", "url": "https://example.com/ok", "note": "主营依据"},
            {"title": "无链接资料", "url": "", "note": ""},
        ],
    }
    client = FakeClient([json.dumps(profile_json, ensure_ascii=False)])
    result = company_service.analyze_profile(company_id, client=client)
    assert result["model"] == "fake-model"
    row = companies.get_company(company_id)
    assert row["main_business"] == "芯片设计"
    assert row["competitive_advantage"] == ""  # 空字段不覆盖
    assert row["business_segments"][0]["category"] == "核心主营业务"
    assert row["business_segments"][1]["category"] == "仅有概念关联的业务"  # 非法分类兜底
    assert row["profile_ai_at"]
    assert "某科技" in client.calls[0]["prompt"]
    assert "资料一" in client.calls[0]["prompt"]

    # 无关联资料时也不报错，但资料不足字段保持
    empty_company = companies.create_company("无资料公司")
    client2 = FakeClient([json.dumps({"main_business": "", "risks": [], "business_segments": []}, ensure_ascii=False)])
    company_service.analyze_profile(empty_company, client=client2)
    assert companies.get_company(empty_company)["main_business"] == ""


def test_extract_financials_keeps_manual_and_filters_urls():
    task_id = research.create_task("财务提取")
    research_service.add_paste_source(
        task_id, "年报摘要", "2025年营收10.5亿元，同比增长15%。", source_name="年报", source_grade="A", url="https://example.com/annual"
    )
    company_id = companies.create_company("某科技", task_id=task_id)
    manual_id = companies.create_financial(company_id, "人工录入指标", "100", unit="万元")

    payload = {
        "financial_analysis": "营收增长15%（资料原文）。",
        "financials": [
            {"report_period": "2025年报", "metric_name": "营业收入", "value": "10.5", "unit": "亿元",
             "yoy": "+15%", "qoq": "", "source_name": "年报", "source_url": "https://example.com/annual", "note": ""},
            {"report_period": "2025年报", "metric_name": "净利润", "value": "2", "unit": "亿元",
             "source_name": "年报", "source_url": "https://evil.example.com/fake", "note": ""},
            {"report_period": "", "metric_name": "", "value": "1"},
        ],
    }
    client = FakeClient([json.dumps(payload, ensure_ascii=False)])
    result = company_service.extract_financials(company_id, client=client)
    assert result["saved_metrics"] == 2
    rows = companies.list_financials(company_id)
    assert len(rows) == 3  # 人工条目保留 + 2 条 AI
    assert any(row["id"] == manual_id and row["is_ai"] == 0 for row in rows)
    ai_rows = [row for row in rows if row["is_ai"] == 1]
    revenue = next(row for row in ai_rows if row["metric_name"] == "营业收入")
    assert revenue["source_url"] == "https://example.com/annual"
    net = next(row for row in ai_rows if row["metric_name"] == "净利润")
    assert net["source_url"] == ""  # 不在给定资料中的链接被清空
    assert companies.get_company(company_id)["financial_analysis"] == "营收增长15%（资料原文）。"

    # 再次提取：替换旧的 AI 条目，人工条目仍在
    client2 = FakeClient([json.dumps({"financial_analysis": "暂无数据", "financials": []}, ensure_ascii=False)])
    company_service.extract_financials(company_id, client=client2)
    assert [row["id"] for row in companies.list_financials(company_id)] == [manual_id]


def test_announcement_normalize_and_analyze():
    company_id = companies.create_company("某科技")
    ann_id = companies.create_announcement(
        company_id, "关于签订框架协议的公告", announcement_type="其他", announced_at="2026-12-20", url="https://example.com/ann"
    )
    with pytest.raises(company_service.CompanyError):
        company_service.analyze_announcement(ann_id, client=FakeClient(["{}"]))  # 没有正文/摘要

    companies.update_announcement(ann_id, content="公司与某客户签订框架协议。")
    client = FakeClient([json.dumps(_fake_analysis(), ensure_ascii=False)])
    result = company_service.analyze_announcement(ann_id, client=client)
    saved = companies.get_announcement(ann_id)
    assert saved["announcement_type"] == "重大合同"
    assert saved["stage"] == "框架协议"
    assert saved["ai_analyzed"] == 1
    assert saved["contract_analysis"]["is_intent_only"] is True
    assert saved["key_points"] == ["签订框架协议", "金额未披露"]
    assert result["data"]["ai_analysis"].startswith("公告显示")

    # 非法类型与阶段：不覆盖原值
    bad = {"announcement_type": "瞎编类型", "stage": "已确定中标", "key_points": "单条", "risks": [], "verification_questions": []}
    normalized = company_service.normalize_announcement_analysis(bad)
    assert normalized["announcement_type"] == ""
    assert normalized["stage"] == ""
    assert normalized["key_points"] == ["单条"]
    assert normalized["contract_analysis"] == {
        "counterparty": "", "amount": "", "duration": "", "effective": "", "conditions": "",
        "revenue_impact": "", "recognized_revenue": "", "is_intent_only": False, "notes": ""
    }


def test_industry_chain_analysis_links_companies_and_drops_unknown():
    task_id = research.create_task("储能产业链", research_theme="储能")
    research_service.add_paste_source(task_id, "资料一", "某储能公司与某电池厂合作。", source_grade="B")
    known = companies.create_company("某储能", task_id=task_id, stock_code="300001")
    other = companies.create_company("其他任务公司")
    research.update_task(task_id, suggested_companies=["某电池厂"])

    payload = {
        "industry_chain_summary": "上游锂矿—中游电芯—下游系统集成。",
        "chain_segments": [{"segment": "上游", "name": "锂矿", "description": "资料未直接涉及"}],
        "companies": [
            {"name": "某储能", "stock_code": "300001", "chain_segment": "下游", "why_related": "系统集成商",
             "evidence": "资料一出现", "scale_importance": "资料不足", "uncertainties": ["规模未知"]},
            {"name": "某电池厂", "chain_segment": "中游", "why_related": "电芯供应", "evidence": "资料一"},  # 自动建卡片
            {"name": "东方财富", "chain_segment": "其他", "why_related": "编造"},  # 不在资料/卡片中，丢弃
        ],
        "open_questions": ["各公司份额？"],
    }
    client = FakeClient([json.dumps(payload, ensure_ascii=False)])
    result = company_service.industry_chain_analysis(task_id, client=client)
    assert result["summary"].startswith("上游锂矿")
    assert result["skipped_companies"] == ["东方财富"]
    assert {link["name"] for link in result["links"]} == {"某储能", "某电池厂"}
    links = companies.list_industry_links(task_id=task_id)
    assert len(links) == 2
    link_by_company = {link["company_id"]: link for link in links}
    assert link_by_company[known]["chain_segment"] == "下游"
    assert link_by_company[known]["uncertainties"] == ["规模未知"]
    auto_created = companies.list_companies(task_id=task_id, keyword="某电池厂")
    assert auto_created and auto_created[0]["name"] == "某电池厂"
    assert companies.get_company(other)["name"] == "其他任务公司"
    task = research.get_task(task_id)
    assert task["industry_chain"]["summary"].startswith("上游锂矿")
    assert task["industry_chain"]["segments"][0]["name"] == "锂矿"

    # 重复分析：同公司同任务更新关联而不是新增
    client2 = FakeClient([json.dumps({"industry_chain_summary": "更新", "companies": [
        {"name": "某储能", "chain_segment": "中游", "why_related": "更新关联"}
    ]}, ensure_ascii=False)])
    company_service.industry_chain_analysis(task_id, client=client2)
    links2 = companies.list_industry_links(task_id=task_id)
    assert len(links2) == 2
    updated = next(link for link in links2 if link["company_id"] == known)
    assert updated["chain_segment"] == "中游"

    # 无资料任务应报错
    empty_task = research.create_task("空任务")
    with pytest.raises(company_service.CompanyError):
        company_service.industry_chain_analysis(empty_task, client=FakeClient(["{}"]))


def test_industry_chain_drivers_and_announcement_extra_contract_fields():
    task_id = research.create_task("产业链附加字段")
    research_service.add_paste_source(task_id, "资料", "某公司。")
    payload = {
        "industry_chain_summary": "总结",
        "chain_drivers": {"key_technologies": "固态电池", "competition": "资料不足", "policy": "", "unknown_key": "忽略"},
        "chain_segments": [{"segment": "中游", "name": "电芯", "description": "描述"}],
        "companies": [],
        "open_questions": ["问题一"],
    }
    client = FakeClient([json.dumps(payload, ensure_ascii=False)])
    company_service.industry_chain_analysis(task_id, client=client)
    chain = research.get_task(task_id)["industry_chain"]
    assert chain["drivers"] == {"key_technologies": "固态电池", "competition": "资料不足"}
    assert chain["open_questions"] == ["问题一"]

    company_id = companies.create_company("某公司")
    ann_id = companies.create_announcement(company_id, "公告", content="正文")
    data = dict(_fake_analysis())
    data["contract_analysis"] = {
        "counterparty": "某客户", "amount": "1亿元", "duration": "3年", "effective": "尚需正式合同",
        "conditions": "公告未披露", "revenue_impact": "未披露", "recognized_revenue": "不等于已确认收入",
        "is_intent_only": True, "notes": "",
    }
    company_service.analyze_announcement(ann_id, client=FakeClient([json.dumps(data, ensure_ascii=False)]))
    contract = companies.get_announcement(ann_id)["contract_analysis"]
    assert contract["effective"] == "尚需正式合同"
    assert contract["conditions"] == "公告未披露"
    assert contract["recognized_revenue"] == "不等于已确认收入"
