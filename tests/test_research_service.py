import json

import pytest
from streamlit.testing.v1 import AppTest

from finance_workbench.services import page_fetcher, research_service


class FakeClient:
    def __init__(self, responses, *, model="fake-model", base_url="https://fake.local"):
        self.responses = responses
        self.calls = []
        self.model = model
        self.base_url = base_url

    def complete(self, prompt, *, system=None, max_tokens=1024):
        self.calls.append({"prompt": prompt, "system": system, "max_tokens": max_tokens})
        if callable(self.responses):
            item = self.responses(len(self.calls), prompt)
        elif isinstance(self.responses, list):
            item = self.responses.pop(0) if self.responses else "{}"
        else:
            item = self.responses
        if isinstance(item, Exception):
            raise item
        return item


# ---------- 网页读取 ----------

def test_extract_page_strips_scripts_and_keeps_text():
    html = (
        "<html><head><title>测试页面</title><meta property='article:published_time' content='2026-12-01'>"
        "<script>alert(1)</script><style>.a{}</style></head>"
        "<body><nav>导航</nav><article><h1>标题一</h1><p>第一段正文。</p><p>第二段正文。</p>"
        "<footer>页脚</footer></article></body></html>"
    )
    page = page_fetcher.extract_page(html)
    assert page["title"] == "测试页面"
    assert "第一段正文" in page["text"] and "第二段正文" in page["text"]
    assert "alert(1)" not in page["text"]
    assert "导航" not in page["text"]
    assert page["published_at"] == "2026-12-01"


def test_fetch_public_page_http_errors(monkeypatch):
    class Resp:
        def __init__(self, status, text="", headers=None, url="https://example.com"):
            self.status_code = status
            self.text = text
            self.headers = headers or {"Content-Type": "text/html"}
            self.url = url
            self.encoding = "utf-8"
            self.apparent_encoding = "utf-8"

    with pytest.raises(page_fetcher.PageFetchError):
        page_fetcher.fetch_public_page("ftp://example.com/x")

    monkeypatch.setattr(page_fetcher.requests, "get", lambda *a, **k: Resp(403))
    with pytest.raises(page_fetcher.PageFetchError) as exc:
        page_fetcher.fetch_public_page("https://example.com/a")
    assert "403" in str(exc.value) and "不做绕过" in str(exc.value)

    monkeypatch.setattr(page_fetcher.requests, "get", lambda *a, **k: Resp(200, "<title>好</title><p>正文内容</p>"))
    page = page_fetcher.fetch_public_page("https://example.com/a")
    assert "正文内容" in page["text"]


# ---------- 资料整理（AI） ----------

def test_analyze_source_and_task_end_to_end(monkeypatch, tmp_path):
    from finance_workbench import config, db
    from finance_workbench.models import research, ai_logs

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "res.db")
    db.init_db()

    task_id = research.create_task("储能电池产业链研究", research_theme="储能")
    sid = research_service.add_paste_source(
        task_id, "某公司公告", "公司发布公告：签订储能电池框架协议，金额未披露。", source_name="公司公告", source_grade="A"
    )
    fake_result = {
        "summary": "某公司签订储能电池框架协议。",
        "key_facts": ["签订框架协议", "金额未披露"],
        "companies": ["某公司"],
        "industries": ["储能"],
        "related_data": ["金额未披露"],
        "credibility_note": "A级来源，可用作事实依据",
        "facts": [
            {"fact_type": "confirmed_fact", "content": "公司签订储能电池框架协议", "note": "公告原文"},
            {"fact_type": "inference", "content": "可能带来订单增长（推断）", "note": ""},
        ],
        "evidence_gap": "金额和履约期限未披露",
    }
    client = FakeClient([json.dumps(fake_result, ensure_ascii=False)])
    result = research_service.analyze_source(sid, client=client)
    assert result["facts_count"] == 2
    source = research.get_source(sid)
    assert source["summary"] == fake_result["summary"]
    assert source["ai_analyzed"] == 1
    assert source["confirmed_facts"] == ["公司签订储能电池框架协议"]
    assert source["reasonable_inferences"] == ["可能带来订单增长（推断）"]
    assert source["evidence_gap"] == "金额和履约期限未披露"
    facts = research.list_facts(task_id)
    assert {f["fact_type"] for f in facts} == {"confirmed_fact", "inference"}
    assert all(f["source_url"] == "" for f in facts)
    # 重新整理时旧事实被替换而不是累加
    client2 = FakeClient([json.dumps(fake_result, ensure_ascii=False)])
    research_service.analyze_source(sid, client=client2)
    assert research.list_facts(task_id).__len__() == 2
    logs = ai_logs.list_ai_logs()
    assert any(log["purpose"] == "research_collection" and log["ok"] == 1 for log in logs)


def test_analyze_task_summary_and_validation(tmp_path, monkeypatch):
    from finance_workbench import config, db
    from finance_workbench.models import research

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "res2.db")
    db.init_db()
    task_id = research.create_task("储能研究", research_theme="储能")
    with pytest.raises(research_service.ResearchError):
        research_service.analyze_task(task_id)  # 无资料

    research_service.add_paste_source(task_id, "资料一", "储能装机量同比增长。", source_grade="B")
    analysis_json = {
        "research_summary": "储能行业增长，但公司层面信息有限。",
        "industry_chain": {"upstream": ["锂矿"], "midstream": ["电芯"], "downstream": ["储能电站"], "description": "梳理"},
        "open_questions": ["哪家公司受益？"],
        "research_risks": ["资料仅有单一来源"],
        "research_gaps": "缺少公司公告",
        "suggested_companies": [{"name": "示例储能", "code": "300000", "reason": "资料出现"}],
    }
    client = FakeClient([json.dumps(analysis_json, ensure_ascii=False)])
    result = research_service.analyze_task(task_id, client=client)
    assert result["data"]["research_summary"] == analysis_json["research_summary"]
    task = research.get_task(task_id)
    assert task["status"] == "completed"
    assert task["research_summary"] == analysis_json["research_summary"]
    assert task["industry_chain"]["upstream"] == ["锂矿"]
    assert task["suggested_companies"][0]["name"] == "示例储能"
    assert task["analysis_updated_at"]

    with pytest.raises(Exception):
        research_service.normalize_analysis({"research_summary": ""})


def test_create_task_from_topic_imports_related_news(tmp_path, monkeypatch):
    from finance_workbench import config, db
    from finance_workbench.models import research, topics
    from finance_workbench.services import news_collector

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "res3.db")
    db.init_db()
    news_id = news_collector.add_manual_news("储能大单落地", summary="公告摘要", source_url="https://example.com/n1")["news_id"]
    topic_id = topics.create_topic(
        "储能大单点评",
        news_id=news_id,
        core_facts=["签订大单"],
        chain_direction="从电芯到系统集成",
        verification_questions=["金额多少"],
    )
    task_id = research_service.create_task_from_topic(topic_id)
    assert research_service.create_task_from_topic(topic_id) == task_id  # 幂等
    task = research.get_task(task_id)
    assert task["topic_id"] == topic_id
    assert task["related_news_ids"] == [news_id]
    sources = research.list_sources(task_id)
    assert len(sources) == 1
    assert sources[0]["collection_method"] == "news"
    assert sources[0]["url"] == "https://example.com/n1"


def test_add_link_source_fetch_and_grade(tmp_path, monkeypatch):
    from finance_workbench import config, db
    from finance_workbench.models import research

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "res4.db")
    db.init_db()
    task_id = research.create_task("链接测试")

    class FakePage:
        def __init__(self):
            self.text = "正文内容"
            self.title = "页面标题"

        def __getitem__(self, key):
            return {"text": "正文内容", "title": "页面标题", "published_at": "2026-12-01", "url": "https://example.com/final"}[key]

    monkeypatch.setattr(page_fetcher, "fetch_public_page", lambda url, **k: {"text": "正文内容", "title": "页面标题", "published_at": "2026-12-01", "url": "https://example.com/final"})
    out = research_service.add_link_source(task_id, "https://example.com/start", fetch=True)
    assert out["fetched"] is True
    source = research.get_source(out["source_id"])
    assert source["title"] == "页面标题"
    assert source["collection_method"] == "link_fetch"
    assert source["content"] == "正文内容"
    assert source["source_grade"] == "C"

    out2 = research_service.add_link_source(task_id, "https://www.sse.com.cn/disclosure/1", title="上交所公告", fetch=False)
    source2 = research.get_source(out2["source_id"])
    assert source2["source_grade"] == "A"
    assert source2["collection_method"] == "link_only"

    with pytest.raises(research_service.ResearchError):
        research_service.add_link_source(task_id, "not-a-url")

    with pytest.raises(research_service.ResearchError):
        research_service.add_paste_source(task_id, "空", "   ")


def test_analyze_sources_batch_continues_after_failure(tmp_path, monkeypatch):
    from finance_workbench import config, db
    from finance_workbench.models import research

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "res5.db")
    db.init_db()
    task_id = research.create_task("批量整理")
    s1 = research_service.add_paste_source(task_id, "资料1", "内容1")
    s2 = research_service.add_paste_source(task_id, "资料2", "内容2")
    valid = json.dumps({"summary": "摘要", "facts": []}, ensure_ascii=False)
    client = FakeClient([valid, "不是JSON"])
    summary = research_service.analyze_sources(task_id, client=client)
    # list_sources 返回 id 倒序，所以先处理 s2
    assert summary["total"] == 2 and summary["ok"] == 1 and summary["failed"] == 1
    assert research.get_source(s2)["ai_analyzed"] == 1
    assert research.get_source(s1)["ai_analyzed"] == 0


def test_build_task_from_topic_and_highlevel_service(tmp_path, monkeypatch):
    from finance_workbench import config, db
    from finance_workbench.services.research_service import ResearchError, ResearchService

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "res6.db")
    db.init_db()
    svc = ResearchService()
    assert svc.get_task(12345) is None
    with pytest.raises(ResearchError):
        svc.add_link_source(12345, "https://example.com")
    task_id = svc.create_task("服务入口任务")
    assert task_id > 0


def test_migration_phase2_db_to_phase3_keeps_data_and_backs_up(tmp_path):
    from finance_workbench import db
    from finance_workbench.models import news, topics

    path = tmp_path / "old.db"
    # 模拟第二阶段数据库：只建第一、二阶段表并写入数据
    import sqlite3

    conn = sqlite3.connect(path)
    conn.executescript(db.PHASE1_SCHEMA + db.PHASE2_SCHEMA)
    conn.execute(
        "INSERT INTO articles (title, content, status, tags, source_url, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("旧文章", "旧正文", "draft", "宏观", "", "2026-12-20 10:00:00", "2026-12-20 10:00:00"),
    )
    conn.execute(
        "INSERT INTO news_items (title, source_name, source_url, fetched_at, category, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("旧新闻", "测试来源", "https://example.com/1", "2026-12-20 10:00:00", "其他财经热点", "2026-12-20 10:00:00", "2026-12-20 10:00:00"),
    )
    conn.execute(
        "INSERT INTO topic_candidates (title, total_score, recommendation_level, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("旧选题", 71.0, "值得研究", "favorited", "2026-12-20 10:00:00", "2026-12-20 10:00:00"),
    )
    conn.commit()
    conn.close()

    backup = db.init_db(path)
    assert backup is not None and backup.exists()
    assert backup.parent == tmp_path / "backups"

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    assert conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM news_items").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM topic_candidates WHERE status = 'favorited'").fetchone()[0] == 1
    for table in (
        "research_tasks", "research_sources", "research_facts", "company_profiles",
        "company_financials", "company_announcements", "company_industry_links",
        "writing_drafts", "writing_versions",
    ):
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    conn.close()

    # 再次初始化不再备份
    assert db.init_db(path) is None


def test_phase3_data_persists_across_reopen(tmp_path, monkeypatch):
    from finance_workbench import config, db
    from finance_workbench.models import companies, writing

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "persist.db")
    db.init_db()
    task_id = research_service.create_task_from_topic(
        __import__("finance_workbench.models.topics", fromlist=["topics"]).create_topic("持久化选题", core_facts=["事实"])
    )
    research_service.add_paste_source(task_id, "资料", "正文")
    company_id = companies.create_company("持久化公司", task_id=task_id)
    companies.create_financial(company_id, "营业收入", "1.5", unit="亿元")
    draft_id = writing.create_draft(task_id=task_id, title="持久化草稿", content="正文", initial_change_type="ai_generated")
    writing.add_version(draft_id, title="持久化草稿", content="正文二稿", change_type="user_edit")

    # 模拟重启：重新初始化同一路径后数据仍在
    db.init_db()
    assert research_service.ResearchService().get_task(task_id)["title"] == "持久化选题"
    assert companies.get_company(company_id)["name"] == "持久化公司"
    assert len(companies.list_financials(company_id)) == 1
    assert writing.get_draft(draft_id)["version_count"] == 2


def test_writing_prep_answers_and_new_prompt_variables():
    from finance_workbench.services import writing_service

    normalized = writing_service.normalize_written(
        {
            "recommended_title": "标题",
            "content": "正文",
            "prep_answers": [
                {"question": "q1", "answer": "a1"},
                {"question": "q2", "answer": ""},
                "纯文本回答",
                {"question": "", "answer": ""},
            ],
            "title_options": [{"style": "a", "title": "小写风格也可"}, {"style": "X", "title": "非法风格"}],
        }
    )
    assert normalized["prep_answers"] == [
        {"question": "q1", "answer": "a1"},
        {"question": "q2", "answer": ""},
        {"question": "", "answer": "纯文本回答"},
    ]
    assert normalized["title_options"] == [{"style": "A", "title": "小写风格也可"}]
