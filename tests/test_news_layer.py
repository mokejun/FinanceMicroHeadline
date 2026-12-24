import sqlite3

import pytest

from finance_workbench import config, db
from finance_workbench.models import (
    ai_logs,
    analyses,
    articles,
    categories,
    news,
    news_sources,
    topics,
)


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init_db()


def test_migration_from_phase1_preserves_data(tmp_path, monkeypatch):
    legacy_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_path)
    conn.executescript(db.PHASE1_SCHEMA)
    conn.execute(
        "INSERT INTO articles (title, content, status, tags, source_url, created_at, updated_at) "
        "VALUES ('旧文章', '内容', 'draft', '', '', '2026-12-01 10:00:00', '2026-12-01 10:00:00')"
    )
    conn.execute(
        "INSERT INTO hotspots (title, source_url, published_at, summary, created_at) "
        "VALUES ('旧热点', 'https://example.com', '2026-12-01', '摘要', '2026-12-01 10:00:00')"
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(config, "DB_PATH", legacy_path)
    db.init_db()
    db.init_db()  # 重复初始化不应重复写入种子数据

    assert articles.count_articles() == 1
    assert articles.list_articles()[0]["title"] == "旧文章"
    from finance_workbench.models import hotspots as legacy_hotspots

    assert legacy_hotspots.count_hotspots() == 1
    assert len(news_sources.list_sources()) == len(db.DEFAULT_SOURCES)
    assert len(categories.category_names()) == len(db.NEWS_CATEGORIES)
    assert news.count_news_items() == 0
    assert topics.count_topics() == 0


def test_source_crud_and_validation():
    existing = news_sources.count_sources()
    source_id = news_sources.create_source(
        "测试来源", "https://example.com/rss", source_type="rss", site_category="财经媒体"
    )
    source = news_sources.get_source(source_id)
    assert source["name"] == "测试来源"
    assert source["enabled"] == 1

    assert news_sources.update_source(source_id, name="改名来源", url="https://example.com/feed")
    assert news_sources.get_source(source_id)["name"] == "改名来源"
    assert news_sources.set_enabled(source_id, False)
    assert news_sources.get_source(source_id)["enabled"] == 0
    news_sources.touch_source(source_id, "采集成功：新增 3 条")
    touched = news_sources.get_source(source_id)
    assert touched["last_fetched_at"]
    assert "新增 3 条" in touched["last_status"]
    assert news_sources.find_source_by_url("https://example.com/feed")["id"] == source_id

    for bad in ("", "ftp://x", "javascript:alert(1)"):
        with pytest.raises(ValueError):
            news_sources.create_source("坏来源", bad)
    with pytest.raises(ValueError):
        news_sources.create_source("", "https://example.com")
    with pytest.raises(ValueError):
        news_sources.create_source("名", "https://example.com", source_type="api")
    with pytest.raises(ValueError):
        news_sources.create_source("名", "https://example.com", site_category="未知分类")
    with pytest.raises(ValueError):
        news_sources.update_source(source_id, unknown=1)

    assert news_sources.delete_source(source_id)
    assert news_sources.count_sources() == existing


def test_news_crud_filters_and_stats():
    source_id = news_sources.list_sources()[0]["id"]
    n1 = news.create_news_item(
        "央行宣布降准",
        summary="央行下调存款准备金率",
        content="详细内容",
        source_name="华尔街见闻",
        source_id=source_id,
        source_url="https://example.com/1",
        published_at="2026-12-22 09:00:00",
        category="宏观经济",
        keywords=["降准", "货币政策"],
        companies=[],
    )
    n2 = news.create_news_item(
        "某芯片公司发布新品",
        summary="半导体新品",
        source_name="手动录入",
        source_url="https://example.com/2",
        published_at="2026-12-21 10:00:00",
        category="半导体",
        keywords=["芯片"],
        is_analyzed=1,
    )
    n3 = news.create_news_item("重复新闻", status="duplicate", duplicate_of=n1)

    assert news.get_news_item(n1)["keywords"] == ["降准", "货币政策"]
    assert news.count_news_items() == 3
    assert [x["id"] for x in news.list_news()] == [n2, n1]  # 默认只显示 active
    assert news.list_news(category="宏观经济")[0]["id"] == n1
    assert [x["id"] for x in news.list_news(keyword="芯片")] == [n2]
    assert [x["id"] for x in news.list_news(keyword="货币政策")] == [n1]
    assert [x["id"] for x in news.list_news(source_id=source_id)] == [n1]
    assert [x["id"] for x in news.list_news(analyzed=0)] == [n1]
    assert len(news.list_news(status="all")) == 3
    assert news.count_news(status="duplicate") == 1
    assert news.count_new_today() == 2  # 仅统计 active，重复条目不计入
    assert news.count_pending_analysis() == 1
    assert news.list_news_ids_for_analysis() == [n1]

    news.mark_analyzed(n1, companies=["某银行"], industries=["银行"], keywords=["降准", "银行"])
    updated = news.get_news_item(n1)
    assert updated["is_analyzed"] == 1
    assert updated["companies"] == ["某银行"]
    assert news.count_pending_analysis() == 0

    assert news.append_related_link(n1, {"url": "https://other.com/1", "source": "其他媒体"})
    assert not news.append_related_link(n1, {"url": "https://other.com/1", "source": "重复添加"})
    assert news.get_news_item(n1)["related_links"][0]["source"] == "其他媒体"

    duplicate = news.get_news_item(n3)
    news.merge_metadata_into_primary(n1, {**duplicate, "source_url": "https://example.com/dup", "source_name": "媒体B"})
    merged = news.get_news_item(n1)
    urls = [link["url"] for link in merged["related_links"]]
    assert "https://example.com/dup" in urls and "https://other.com/1" in urls

    with pytest.raises(ValueError):
        news.create_news_item("")
    with pytest.raises(ValueError):
        news.update_news_item(n1, bad_field=1)
    with pytest.raises(ValueError):
        news.list_news(status="weird")

    assert news.delete_news_item(n2)
    assert news.get_news_item(n2) is None


def test_keywords_dictionary_and_analysis():
    nid = news.create_news_item("新闻", keywords=["人工智能", "算力"])
    with db.connect() as conn:
        kws = [row["keyword"] for row in conn.execute("SELECT keyword FROM news_keywords").fetchall()]
    assert set(kws) == {"人工智能", "算力"}

    aid = analyses.save_analysis(
        nid,
        {
            "summary": "讲了什么",
            "key_facts": ["事实1"],
            "industries": ["人工智能"],
            "listed_companies": [{"name": "示例公司", "code": "", "angle": "算力"}],
            "confirmed_facts": ["上市公司公告内容"],
            "media_reports": ["媒体报道内容"],
            "reasonable_inferences": ["合理推测"],
            "ai_opinions": ["AI观点"],
            "evidence_gap": "资料不足，需要进一步核实",
        },
        model="test-model",
        raw_response="{...}",
    )
    latest = analyses.get_latest_analysis(nid)
    assert latest["id"] == aid
    assert latest["key_facts"] == ["事实1"]
    assert latest["listed_companies"][0]["name"] == "示例公司"
    assert latest["evidence_gap"] == "资料不足，需要进一步核实"

    analyses.save_analysis(nid, {"summary": "第二次"}, model="test-model")
    assert analyses.get_latest_analysis(nid)["summary"] == "第二次"
    assert len(analyses.list_analyses(nid)) == 2


def test_ai_logs_do_not_store_secrets():
    ai_logs.log_ai_call(
        purpose="hotspot_analysis",
        prompt_name="hotspot_analysis",
        model="claude-sonnet-4-6",
        base_url="https://example.com",
        ok=True,
        latency_ms=1200,
        prompt_chars=100,
        response_chars=50,
        response_excerpt="{}",
    )
    logs = ai_logs.list_ai_logs()
    assert logs[0]["ok"] == 1
    assert "api_key" not in logs[0]
    assert "anthropic_auth_token" not in str(logs[0]).lower()
    assert ai_logs.count_ai_logs() == 1


def test_topics_scores_status_and_research_flow():
    topic_id = topics.create_topic(
        "央行降准对银行股的影响",
        news_id=1,
        core_facts=["央行宣布降准"],
        related_companies=[{"name": "示例银行", "code": "000000"}],
        verification_questions=["降准幅度是否属实"],
        sources=[{"title": "新闻", "url": "https://example.com/1", "source": "华尔街见闻"}],
    )
    score = topics.save_topic_score(
        topic_id,
        {
            "hotspot_score": 18,
            "relevance_score": 20,
            "industry_value_score": 17,
            "company_link_score": 15,
            "reliability_score": 16,
        },
        {key: f"{key} 理由" for key in topics.SCORE_KEYS},
        model="test-model",
    )
    assert score["total_score"] == 86.0
    topic = topics.get_topic(topic_id)
    assert topic["total_score"] == 86.0
    assert topic["recommendation_level"] == "优先推荐"
    assert topic["latest_score"]["reasons"]["hotspot_score"] == "hotspot_score 理由"

    # 分数越界会被截断；等级边界正确
    assert topics.clamp_score(25) == 20.0
    assert topics.clamp_score(-3) == 0.0
    assert topics.level_for_score(85) == "优先推荐"
    assert topics.level_for_score(84.9) == "值得研究"
    assert topics.level_for_score(70) == "值得研究"
    assert topics.level_for_score(60) == "暂时备选"
    assert topics.level_for_score(59.9) == "暂缓创作"
    manual = topics.save_topic_score(
        topic_id,
        {key: 10 for key in topics.SCORE_KEYS},
        {key: "人工调整" for key in topics.SCORE_KEYS},
        is_manual=1,
    )
    assert manual["total_score"] == 50.0
    assert topics.get_topic(topic_id)["score_is_manual"] == 1
    assert len(topics.list_scores(topic_id)) == 2

    with pytest.raises(ValueError):
        topics.save_topic_score(topic_id, {"hotspot_score": "abc"}, {})
    with pytest.raises(ValueError):
        topics.set_topic_status(topic_id, "deleted")

    assert topics.set_topic_status(topic_id, "favorited")
    assert topics.count_favorited() == 1
    assert topics.set_topic_status(topic_id, "priority")
    assert topics.get_topic(topic_id)["status"] == "priority"
    assert topics.mark_sent_to_research(topic_id)
    assert [t["id"] for t in topics.list_sent_to_research()] == [topic_id]

    # 重新连接后数据仍在（持久化）
    fresh = sqlite3.connect(config.DB_PATH)
    fresh.row_factory = sqlite3.Row
    row = fresh.execute("SELECT title, status FROM topic_candidates WHERE id = ?", (topic_id,)).fetchone()
    fresh.close()
    assert row["title"] == "央行降准对银行股的影响"
    assert row["status"] == "priority"
