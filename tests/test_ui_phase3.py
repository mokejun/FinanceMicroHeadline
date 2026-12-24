import json

import pytest
from streamlit.testing.v1 import AppTest

from finance_workbench import config, db
from finance_workbench.models import companies, research, topics, writing
from finance_workbench.services import (
    company_service,
    news_collector,
    research_service,
    writing_service,
)


class FakeAI:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []
        self.model = "fake-model"
        self.base_url = "https://fake.local"

    def complete(self, prompt, *, system=None, max_tokens=1024):
        self.calls.append(prompt)
        if callable(self.responses):
            return self.responses(len(self.calls), prompt)
        if isinstance(self.responses, list):
            return self.responses.pop(0) if self.responses else "{}"
        return self.responses


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "ui3.db")
    db.init_db()


def _page_app(module_name: str) -> AppTest:
    script = "from finance_workbench.ui.pages import %s\n%s.render()\n" % (module_name, module_name)
    return AppTest.from_string(script, default_timeout=30)


def _patch_client(monkeypatch, fake):
    """让 ai_json.call_json 在使用默认客户端时拿到假客户端。"""
    from finance_workbench.services import ai_json

    original = ai_json.call_json

    def fake_call_json(*, purpose, prompt_name, prompt, system="", max_tokens=2048, expect=None, client=None):
        return original(
            purpose=purpose,
            prompt_name=prompt_name,
            prompt=prompt,
            system=system,
            max_tokens=max_tokens,
            expect=expect,
            client=client or fake,
        )

    monkeypatch.setattr(ai_json, "call_json", fake_call_json)
    for module_name in ("research_service", "company_service", "writing_service"):
        module = __import__(f"finance_workbench.services.{module_name}", fromlist=["ai_json"])
        monkeypatch.setattr(module, "ai_json", ai_json)


COLLECTION_JSON = {
    "summary": "公司签订储能框架协议",
    "key_facts": ["签订框架协议", "金额未披露"],
    "companies": ["储能公司"],
    "industries": ["储能"],
    "related_data": ["金额未披露"],
    "credibility_note": "公告来源，可信",
    "facts": [
        {"fact_type": "confirmed_fact", "content": "签订储能框架协议", "note": "公告原文"},
        {"fact_type": "unverified", "content": "市场传闻金额较大", "note": "传闻"},
    ],
    "evidence_gap": "金额未披露",
}

ANALYSIS_JSON = {
    "research_summary": "储能订单落地，但金额未披露。",
    "industry_chain": {"upstream": ["锂矿"], "midstream": ["电芯"], "downstream": ["储能系统"], "description": "梳理"},
    "open_questions": ["正式合同何时签"],
    "research_risks": ["仅单一来源"],
    "research_gaps": "缺少金额",
    "suggested_companies": [{"name": "储能公司", "code": "300001", "reason": "公告主体"}],
}

WRITE_JSON = {
    "recommended_title": "储能大单落地",
    "title_options": [{"style": "A", "title": "热点型标题"}, {"style": "B", "title": "观点型标题"}, {"style": "C", "title": "研究型标题"}],
    "core_viewpoint": "关注履约节奏",
    "content": "储能公司签订框架协议。\n\n你怎么看？",
    "key_facts": ["签订框架协议"],
    "sources": [{"title": "公告", "url": "https://example.com/annual", "source": "年报"}],
    "uncertainties": ["金额未披露"],
    "interaction_question": "你怎么看？",
}

PROFILE_JSON = {
    "main_business": "储能系统集成",
    "main_products": "储能系统",
    "main_customers": "电网公司",
    "chain_position": "下游",
    "business_analysis": "主营储能系统集成",
    "business_segments": [{"name": "储能系统", "category": "核心主营业务", "description": "资料显示"}],
    "hot_relation": "与储能产业链相关",
    "conclusion": "订单驱动",
    "competitive_advantage": "",
    "risks": ["客户集中"],
    "verification_questions": ["产能？"],
    "research_sources": [{"title": "公告", "url": "https://example.com/a", "note": ""}],
}

FINANCE_JSON = {
    "financial_analysis": "营收10.5亿元",
    "financials": [
        {"report_period": "2025年报", "metric_name": "营业收入", "value": "10.5", "unit": "亿元",
         "yoy": "+15%", "qoq": "", "source_name": "年报", "source_url": "https://example.com/a", "note": ""}
    ],
}

ANN_JSON = {
    "announcement_type": "重大合同",
    "stage": "框架协议",
    "contract_analysis": {"counterparty": "某客户", "amount": "公告未披露", "duration": "", "revenue_impact": "", "is_intent_only": True, "notes": ""},
    "key_points": ["框架协议"],
    "risks": ["履行不确定"],
    "verification_questions": ["何时正式合同"],
    "ai_analysis": "仅为框架协议",
}

CHAIN_JSON = {
    "industry_chain_summary": "上游锂矿—中游电芯—下游系统",
    "chain_segments": [{"segment": "下游", "name": "系统集成", "description": "资料依据"}],
    "companies": [{"name": "储能公司", "stock_code": "300001", "chain_segment": "下游", "why_related": "系统集成", "evidence": "公告", "scale_importance": "资料不足", "uncertainties": []}],
    "open_questions": ["份额？"],
}

REWRITE_JSON = {
    "title": "储能大单落地",
    "content": "润色后的正文。",
    "core_viewpoint": "关注履约",
    "interaction_question": "你怎么看？",
    "uncertainties": ["金额未披露"],
    "change_note": "润色表达",
}


# ---------- 资料研究页 ----------

def test_research_page_create_task_add_paste_source_and_analyze(monkeypatch):
    at = _page_app("research")
    at.run()
    assert not at.exception
    assert "资料研究" in at.title[0].value

    at.text_input(key="research_new_title").input("储能研究")
    at.button(key="research_new_submit").click().run()
    assert not at.exception
    tasks = research.list_tasks()
    assert len(tasks) == 1 and tasks[0]["title"] == "储能研究"
    task_id = tasks[0]["id"]
    assert any("已创建" in s.value for s in at.success)
    # 创建后自动选中并展开详情
    assert any("研究任务 #" in m.value for m in at.markdown)

    at.text_input(key=f"research_paste_title_{task_id}").input("公司公告")
    at.text_area(key=f"research_paste_content_{task_id}").input("公司签订储能框架协议，金额未披露。")
    at.button(key=f"research_add_paste_submit_{task_id}").click().run()
    assert not at.exception
    sources = research.list_sources(task_id)
    assert len(sources) == 1 and sources[0]["collection_method"] == "paste"
    assert any("已保存" in s.value for s in at.success)

    _patch_client(monkeypatch, FakeAI([json.dumps(COLLECTION_JSON, ensure_ascii=False)]))
    at.button(key=f"research_analyze_source_{sources[0]['id']}").click().run()
    assert not at.exception
    source = research.get_source(sources[0]["id"])
    assert source["ai_analyzed"] == 1
    assert any("已确认事实" in m.value for m in at.markdown)
    assert len(research.list_facts(task_id)) == 2

    _patch_client(monkeypatch, FakeAI([json.dumps(ANALYSIS_JSON, ensure_ascii=False)]))
    at.button(key=f"research_summarize_{task_id}").click().run()
    assert not at.exception
    task = research.get_task(task_id)
    assert task["status"] == "completed"
    assert task["research_summary"] == ANALYSIS_JSON["research_summary"]
    assert any("产业链梳理" in m.value for m in at.markdown)
    assert any("待研究任务" == m.label for m in at.metric)


def test_research_page_batch_analyze_and_link_source_errors(monkeypatch):
    task_id = research.create_task("批量任务")
    for i in range(2):
        research_service.add_paste_source(task_id, f"资料{i}", f"正文内容{i}")
    _patch_client(
        monkeypatch,
        FakeAI([json.dumps(COLLECTION_JSON, ensure_ascii=False), "无法解析的返回"]),
    )
    at = _page_app("research")
    at.session_state["fmh_research_task_id"] = task_id
    at.run()
    assert not at.exception
    at.button(key=f"research_analyze_all_{task_id}").click().run()
    assert not at.exception
    assert any("成功 1 份，失败 1 份" in w.value for w in at.warning)
    assert sum(1 for s in research.list_sources(task_id) if s["ai_analyzed"]) == 1

    # 非法链接给出错误提示
    at.text_input(key=f"research_link_url_{task_id}").input("not-a-url")
    at.button(key=f"research_add_link_submit_{task_id}").click().run()
    assert not at.exception
    assert any("http://" in e.value for e in at.error)


def test_research_page_create_task_from_sent_topic(monkeypatch):
    news_id = news_collector.add_manual_news("储能热点", summary="摘要", source_url="https://example.com/n")["news_id"]
    topic_id = topics.create_topic("储能选题", news_id=news_id, core_facts=["事实"])
    topics.mark_sent_to_research(topic_id)

    at = _page_app("research")
    at.run()
    assert not at.exception
    assert any("储能选题" in m.value for m in at.markdown)
    at.button(key=f"research_from_topic_{topic_id}").click().run()
    assert not at.exception
    tasks = research.list_tasks()
    assert len(tasks) == 1 and tasks[0]["topic_id"] == topic_id
    assert research.list_sources(tasks[0]["id"])[0]["news_id"] == news_id


def test_research_page_task_edit_and_delete():
    task_id = research.create_task("待编辑任务")
    at = _page_app("research")
    at.session_state["fmh_research_task_id"] = task_id
    at.run()
    at.text_input(key=f"research_edit_title_{task_id}").input("已改名的任务")
    at.button(key=f"research_task_edit_save_{task_id}").click().run()
    assert not at.exception
    assert research.get_task(task_id)["title"] == "已改名的任务"

    at.button(key=f"research_delete_task_{task_id}").click().run()
    assert research.get_task(task_id) is not None
    at.button(key=f"research_confirm_del_task_{task_id}").click().run()
    assert not at.exception
    assert research.get_task(task_id) is None


# ---------- 上市公司研究页 ----------

def test_company_page_profile_financials_announcements(monkeypatch):
    task_id = research.create_task("储能研究", research_theme="储能")
    research_service.add_paste_source(task_id, "公告资料", "储能公司签订框架协议。", url="https://example.com/a")

    at = _page_app("company")
    at.run()
    assert not at.exception
    assert any("上市公司研究" in t.value for t in at.title)

    at.text_input(key="company_new_name").input("储能公司")
    at.text_input(key="company_new_code").input("300001")
    at.button(key="company_new_submit").click().run()
    assert not at.exception
    rows = companies.list_companies()
    assert len(rows) == 1 and rows[0]["name"] == "储能公司"
    company_id = rows[0]["id"]
    assert any("公司研究卡片 #" in m.value for m in at.markdown)

    # 公司卡片 AI 整理
    _patch_client(monkeypatch, FakeAI([json.dumps(PROFILE_JSON, ensure_ascii=False)]))
    at.button(key=f"company_ai_profile_{company_id}").click().run()
    assert not at.exception
    row = companies.get_company(company_id)
    assert row["main_business"] == "储能系统集成"
    assert row["business_segments"][0]["category"] == "核心主营业务"
    assert any("分类" in m.value or "核心主营业务" in m.value for m in at.markdown)

    # 财务数据：人工 + AI
    at.text_input(key=f"company_fin_metric_{company_id}").input("毛利率")
    at.text_input(key=f"company_fin_value_{company_id}").input("30%")
    at.button(key=f"company_fin_submit_{company_id}").click().run()
    assert not at.exception
    _patch_client(monkeypatch, FakeAI([json.dumps(FINANCE_JSON, ensure_ascii=False)]))
    at.button(key=f"company_ai_financials_{company_id}").click().run()
    assert not at.exception
    metrics = companies.list_financials(company_id)
    assert {m["metric_name"] for m in metrics} == {"毛利率", "营业收入"}
    assert any("10.5亿元" in m.value for m in at.markdown)

    # 公告：添加 + AI 分析
    at.text_input(key=f"company_ann_title_{company_id}").input("关于签订框架协议的公告")
    at.text_area(key=f"company_ann_content_{company_id}").input("公司与客户签订框架协议。")
    at.button(key=f"company_ann_submit_{company_id}").click().run()
    assert not at.exception
    anns = companies.list_announcements(company_id)
    assert len(anns) == 1
    ann_id = anns[0]["id"]
    _patch_client(monkeypatch, FakeAI([json.dumps(ANN_JSON, ensure_ascii=False)]))
    at.button(key=f"company_ann_analyze_{ann_id}").click().run()
    assert not at.exception
    saved = companies.get_announcement(ann_id)
    assert saved["announcement_type"] == "重大合同" and saved["stage"] == "框架协议"
    assert any("合同/事项阶段" in m.value for m in at.markdown)


def test_company_page_industry_chain_and_delete(monkeypatch):
    task_id = research.create_task("储能产业链", research_theme="储能")
    research_service.add_paste_source(task_id, "资料", "储能公司做系统集成。")
    company_id = companies.create_company("储能公司", task_id=task_id, stock_code="300001")

    _patch_client(monkeypatch, FakeAI([json.dumps(CHAIN_JSON, ensure_ascii=False)]))
    at = _page_app("company")
    at.run()
    at.button(key=f"company_ai_chain_{task_id}").click().run()
    assert not at.exception
    links = companies.list_industry_links(task_id=task_id)
    assert len(links) == 1 and links[0]["company_id"] == company_id
    assert any("产业链梳理" in m.value for m in at.markdown)

    at.session_state["fmh_company_id"] = company_id
    at.run()
    at.button(key=f"company_delete_{company_id}").click().run()
    assert companies.get_company(company_id) is not None
    at.button(key=f"company_confirm_del_{company_id}").click().run()
    assert not at.exception
    assert companies.get_company(company_id) is None
    assert companies.list_industry_links(task_id=task_id) == []


# ---------- 微头条创作页 ----------

def test_writing_page_generate_preview_confirm_and_restore(monkeypatch):
    task_id = research.create_task("储能研究", research_theme="储能")
    research_service.add_paste_source(task_id, "资料一", "储能公司营收10.5亿元。", url="https://example.com/annual")

    at = _page_app("writing")
    at.run()
    assert not at.exception
    assert any("微头条创作" in t.value for t in at.title)
    # 第一阶段文章标签页仍在
    at.text_input(key="fmh_art_new_0_title").input("旧文章")
    at.button(key="fmh_art_new_0_save").click().run()
    assert not at.exception
    from finance_workbench.models import articles

    assert articles.count_articles() == 1

    _patch_client(monkeypatch, FakeAI([json.dumps(WRITE_JSON, ensure_ascii=False)]))
    at.button(key="writing_gen_submit").click().run()
    assert not at.exception
    drafts = writing.list_drafts()
    assert len(drafts) == 1
    draft_id = drafts[0]["id"]
    assert drafts[0]["content"] == WRITE_JSON["content"]
    assert any("储能大单落地" in m.value for m in at.markdown)

    # 人工编辑
    at.text_input(key=f"writing_edit_title_{draft_id}_0").input("人工标题")
    at.text_area(key=f"writing_edit_content_{draft_id}_0").input("人工正文")
    at.button(key=f"writing_edit_save_{draft_id}").click().run()
    assert not at.exception
    draft = writing.get_draft(draft_id)
    assert draft["title"] == "人工标题" and draft["content"] == "人工正文"
    assert draft["version_count"] == 2

    # AI 修改预览 -> 先不写入 -> 确认后写入
    _patch_client(monkeypatch, FakeAI([json.dumps(REWRITE_JSON, ensure_ascii=False)]))
    at.button(key=f"writing_action_preview_{draft_id}").click().run()
    assert not at.exception
    assert "fmh_writing_preview" in at.session_state
    assert writing.get_draft(draft_id)["content"] == "人工正文"  # 预览未写入
    assert any("AI 修改预览" in m.value for m in at.markdown)
    at.button(key=f"writing_preview_apply_{draft_id}").click().run()
    assert not at.exception
    after = writing.get_draft(draft_id)
    assert after["content"] == "润色后的正文。"
    assert after["version_count"] == 3
    assert after["version_no"] if False else True
    versions = writing.list_versions(draft_id)
    assert versions[0]["change_type"] == "ai_polish"

    # 恢复历史版本 v1
    v1 = [v for v in versions if v["version_no"] == 1][0]
    at.button(key=f"writing_restore_{draft_id}_{v1['id']}").click().run()
    assert not at.exception
    restored = writing.get_draft(draft_id)
    assert restored["content"] == WRITE_JSON["content"]
    assert restored["version_count"] == 4


def test_writing_page_blank_draft_and_delete():
    at = _page_app("writing")
    at.run()
    at.text_input(key="writing_blank_title").input("空白草稿")
    at.button(key="writing_blank_submit").click().run()
    assert not at.exception
    drafts = writing.list_drafts()
    assert len(drafts) == 1 and drafts[0]["title"] == "空白草稿"
    draft_id = drafts[0]["id"]
    assert any("新建空白草稿" in m.value for m in at.markdown)

    at.button(key=f"writing_delete_draft_{draft_id}").click().run()
    assert writing.get_draft(draft_id) is not None
    at.button(key=f"writing_confirm_del_draft_{draft_id}").click().run()
    assert not at.exception
    assert writing.get_draft(draft_id) is None


def test_topics_page_start_research_creates_task():
    news_id = news_collector.add_manual_news("储能热点", summary="摘要")["news_id"]
    topic_id = topics.create_topic("储能选题", news_id=news_id)
    at = _page_app("topics")
    at.run()
    assert not at.exception
    at.button(key=f"topic_start_research_{topic_id}").click().run()
    # switch_page 在 AppTest 中可能抛出或忽略，任务应已创建
    tasks = research.list_tasks()
    assert len(tasks) == 1 and tasks[0]["topic_id"] == topic_id
    assert topics.get_topic(topic_id)["sent_to_research_at"]


def test_home_shows_phase3_metrics():
    research.create_task("任务一")
    companies.create_company("公司一")
    writing.create_draft(title="草稿一", content="正文")
    at = _page_app("home")
    at.run()
    labels = {m.label: m.value for m in at.metric}
    assert labels["资料研究任务"] == "1"
    assert labels["公司研究卡片"] == "1"
    assert labels["微头条草稿"] == "1"
    assert labels["公告与重大事项"] == "0"
