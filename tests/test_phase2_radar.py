"""第二阶段：财经热点雷达后端（迁移、去重、筛选、搜索适配器、正文获取、转选题）。"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest
import requests

from finance_workbench import db
from finance_workbench.models import hot_topics_repo, industry_repo, sources_repo, topics
from finance_workbench.services import content_fetch_service, page_fetcher, radar_service, secret_store
from finance_workbench.services.source_adapters import (
    BochaSearchAdapter,
    BraveNewsSearchAdapter,
    SourceAdapterError,
    SourceItem,
    TavilySearchAdapter,
    build_adapter,
)

pytestmark = pytest.mark.usefixtures("fcp_workspace")


def _ts(days_ago: float = 0) -> str:
    return (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


class FakeFeedAdapter:
    """模拟公开订阅源：返回固定条目，可设置抛错。"""

    supports_web_search = False

    def __init__(self, source, items=None, error=None):
        self.source = source
        self._items = items or []
        self._error = error

    def is_configured(self):
        return True, ""

    def fetch_latest(self, *, limit=30):
        if self._error:
            raise SourceAdapterError(self._error)
        return self._items[:limit]

    def search(self, query, *, days=None, limit=10):
        from finance_workbench.services.source_adapters import filter_items_by_query

        return filter_items_by_query(self.fetch_latest(limit=60), query)[:limit]


def _factory(items=None, error=None, search_items=None):
    def factory(source):
        if source["adapter_type"] in sources_repo.SEARCH_ADAPTERS:
            return build_adapter(source)
        return FakeFeedAdapter(source, items=items, error=error)

    return factory


# ---------- 数据库迁移 ----------


def test_phase2_migration_adds_columns_and_preserves_legacy_rows(tmp_path):
    legacy = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy)
    conn.executescript(db.PHASE1_SCHEMA + db.PHASE2_SCHEMA + db.PHASE3_SCHEMA + db.FCP_PHASE1_SCHEMA)
    now = db.now_str()
    conn.execute(
        "INSERT INTO hot_topics (title, collected_at, created_at, updated_at) VALUES ('旧热点', ?, ?, ?)", (now, now, now)
    )
    conn.execute(
        "INSERT INTO research_articles (title, content, collected_at, created_at, updated_at) VALUES ('旧文章', '正文', ?, ?, ?)",
        (now, now, now),
    )
    conn.commit()
    conn.close()

    backup = db.init_db(legacy)
    assert backup is not None and "fcp_phase2" in backup.name and backup.exists()
    with db.connect(legacy) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert c.execute("SELECT title FROM hot_topics").fetchone()[0] == "旧热点"
        assert c.execute("SELECT content FROM research_articles").fetchone()[0] == "正文"
        cols = db.table_columns(c, "hot_topics")
        assert {"is_favorite", "is_read", "keywords", "content_status", "url_hash"} <= cols
        for table in db.FCP_PHASE2_TABLES:
            assert c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        assert c.execute("SELECT COUNT(*) FROM industry_categories").fetchone()[0] == 15
    # 再次初始化：幂等，不再备份
    assert db.init_db(legacy) is None


def test_industry_categories_editable_and_classify():
    names = industry_repo.category_names()
    assert names[0] == "A股市场" and "光通信与光模块" in names and len(names) == 15
    new_id = industry_repo.add_category("低空经济", "eVTOL，低空经济、无人机")
    cat = next(c for c in industry_repo.list_categories() if c["id"] == new_id)
    assert cat["keywords"] == ["eVTOL", "低空经济", "无人机"]
    industries, keywords = industry_repo.classify_text("英伟达发布新 GPU，800G 光模块需求旺盛")
    assert "AI算力" in industries and "光通信与光模块" in industries
    assert "GPU" in keywords
    # "AI" 不应命中 "MAIN"
    assert "AI与人工智能" not in industry_repo.classify_text("MAIN STREET report")[0]
    builtin = next(c for c in industry_repo.list_categories() if c["is_builtin"])
    with pytest.raises(industry_repo.IndustryError):
        industry_repo.delete_category(builtin["id"])
    industry_repo.update_category(builtin["id"], enabled=False)
    assert builtin["name"] not in industry_repo.category_names()
    industry_repo.delete_category(new_id)


# ---------- 去重 ----------


def test_duplicate_hotspots_are_merged_not_duplicated():
    tid, created = hot_topics_repo.create_hot_topic(title="工信部发布人形机器人产业指导意见", source_url="https://a.com/1", source_name="A")
    assert created
    tid2, created2 = hot_topics_repo.create_hot_topic(title="工信部发布人形机器人产业指导意见", source_url="https://b.com/2", source_name="B")
    assert not created2 and tid2 == tid
    tid3, created3 = hot_topics_repo.create_hot_topic(title="完全不同的标题", source_url="https://a.com/1/")
    assert not created3 and tid3 == tid  # 同一链接
    topic = hot_topics_repo.get_hot_topic(tid)
    assert [l["url"] for l in topic["related_links"]] == ["https://b.com/2"]
    assert hot_topics_repo.list_hot_topics()[1] == 1


# ---------- 筛选 ----------


def _seed_topics():
    ids = {}
    ids["today"], _ = hot_topics_repo.create_hot_topic(title="今日半导体设备订单新闻", published_at=_ts(0), industries=["半导体"], keywords=["晶圆"])
    ids["2d"], _ = hot_topics_repo.create_hot_topic(title="两天前光模块出货数据", published_at=_ts(2), industries=["光通信与光模块"])
    ids["5d"], _ = hot_topics_repo.create_hot_topic(title="五天前央行降准落地", published_at=_ts(5), industries=["消费与宏观经济"])
    ids["20d"], _ = hot_topics_repo.create_hot_topic(title="二十天前商业航天发射", published_at=_ts(20), industries=["商业航天"])
    return ids


def test_time_range_filters_use_publish_time():
    ids = _seed_topics()

    def got(rng):
        return {t["id"] for t in hot_topics_repo.list_hot_topics(time_range=rng, limit=50)[0]}

    assert got("today") == {ids["today"]}
    assert got("3d") == {ids["today"], ids["2d"]}
    assert got("7d") == {ids["today"], ids["2d"], ids["5d"]}
    latest = hot_topics_repo.list_hot_topics(time_range="latest", limit=50)[0]
    assert [t["id"] for t in latest] == [ids["today"], ids["2d"], ids["5d"], ids["20d"]]


def test_industry_keyword_favorite_filters_and_pagination():
    ids = _seed_topics()
    rows, total = hot_topics_repo.list_hot_topics(industry="半导体")
    assert total == 1 and rows[0]["id"] == ids["today"]
    assert hot_topics_repo.list_hot_topics(keyword="光模块")[1] == 1
    assert hot_topics_repo.list_hot_topics(keyword="晶圆")[1] == 1  # 关键词字段
    hot_topics_repo.set_favorite([ids["5d"], ids["20d"]])
    assert {t["id"] for t in hot_topics_repo.list_hot_topics(favorite_only=True)[0]} == {ids["5d"], ids["20d"]}
    hot_topics_repo.mark_read([ids["today"]])
    assert hot_topics_repo.list_hot_topics(unread_only=True)[1] == 3
    page1, total = hot_topics_repo.list_hot_topics(limit=3, offset=0)
    page2, _ = hot_topics_repo.list_hot_topics(limit=3, offset=3)
    assert total == 4 and len(page1) == 3 and len(page2) == 1
    stats = hot_topics_repo.radar_stats()
    assert stats["total"] == 4 and stats["favorites"] == 2 and stats["unread"] == 3


def test_only_user_added_topics_can_be_deleted():
    collected, _ = hot_topics_repo.create_hot_topic(title="RSS 采集的新闻", origin="rss")
    manual, _, _ = radar_service.add_manual_hotspot(title="我手动加的热点", url="https://x.com/a")
    deleted, skipped = hot_topics_repo.delete_user_added([collected, manual])
    assert (deleted, skipped) == (1, 1)
    assert hot_topics_repo.get_hot_topic(manual) is None
    assert hot_topics_repo.get_hot_topic(collected) is not None
    hot_topics_repo.archive_topics([collected])
    assert hot_topics_repo.list_hot_topics()[1] == 0


# ---------- 搜索与刷新 ----------


def test_search_without_api_key_is_honest_and_uses_local_feed_filter():
    items = [
        SourceItem(title="存储芯片 HBM 涨价", url="https://n.com/1", summary="DRAM 合约价上调", published_at=_ts(0)),
        SourceItem(title="消费数据平稳", url="https://n.com/2", published_at=_ts(0)),
    ]
    res = radar_service.search_hotspots("HBM", adapter_factory=_factory(items=items))
    assert res.used_web_search is False
    assert any("不是全网搜索" in n for n in res.notices)
    assert res.new == 1
    topic = hot_topics_repo.get_hot_topic(res.topic_ids[0])
    assert topic["title"] == "存储芯片 HBM 涨价" and "存储芯片" in topic["industries"]
    # 搜索 API 槽位默认停用，不会被调用
    assert all(not s["enabled"] for s in sources_repo.list_sources(adapter_types=sources_repo.SEARCH_ADAPTERS))


def test_search_failure_is_reported_not_faked():
    res = radar_service.search_hotspots("机器人", adapter_factory=_factory(error="访问受限（HTTP 403），已停止采集，不做绕过"))
    assert res.new == 0 and res.found == 0
    assert res.errors and "403" in res.errors[0][1]
    logs = sources_repo.list_fetch_logs()
    assert logs[0]["status"] == "failed"


def test_refresh_feeds_dedups_and_records_status():
    items = [SourceItem(title="光模块龙头扩产", url="https://n.com/9", published_at=_ts(0))]
    res1 = radar_service.refresh_feeds(adapter_factory=_factory(items=items))
    res2 = radar_service.refresh_feeds(adapter_factory=_factory(items=items))
    assert res1.new >= 1 and res2.new == 0 and res2.merged >= 1
    src = sources_repo.list_sources(enabled_only=True, adapter_types=("rss",))[0]
    assert src["last_status"].startswith("成功")


def test_enabled_search_api_with_key_is_called(monkeypatch):
    src = next(s for s in sources_repo.list_sources() if s["adapter_type"] == "tavily")
    sources_repo.update_source(src["id"], enabled=True)
    secret_store.save_provider_secret(src["secret_ref"], "tvly-test-key-123456")
    captured = {}

    class Resp:
        status_code = 200

        def json(self):
            return {"results": [{"title": "AI 制药公司获批临床", "url": "https://t.com/1", "content": "摘要", "published_date": "2026-12-22"}]}

    class Session:
        def post(self, url, **kw):
            captured.update(kw)
            return Resp()

    def factory(source):
        return build_adapter(source, session=Session())

    res = radar_service.search_hotspots("AI制药", days=3, source_ids=[src["id"]], adapter_factory=factory)
    assert res.used_web_search and res.new == 1
    assert captured["json"]["days"] == 3 and captured["json"]["topic"] == "news"
    assert captured["headers"]["Authorization"] == "Bearer tvly-test-key-123456"
    topic = hot_topics_repo.get_hot_topic(res.topic_ids[0])
    assert topic["origin"] == "search_api" and topic["published_at"] == "2026-12-22 00:00:00"


@pytest.mark.parametrize("cls", [BochaSearchAdapter, TavilySearchAdapter, BraveNewsSearchAdapter])
def test_search_adapters_require_key_and_map_http_errors(cls):
    adapter = cls({"name": "x", "secret_ref": "none"}, secret_resolver=lambda ref: "")
    ok, reason = adapter.is_configured()
    assert not ok and "API Key" in reason
    with pytest.raises(SourceAdapterError):
        adapter.search("测试")

    class Resp:
        status_code = 401

    class Session:
        def post(self, url, **kw):
            return Resp()

        def get(self, url, **kw):
            return Resp()

    adapter = cls({"name": "x", "secret_ref": "k"}, session=Session(), secret_resolver=lambda ref: "key")
    with pytest.raises(SourceAdapterError, match="401"):
        adapter.search("测试")

    class TimeoutSession:
        def post(self, url, **kw):
            raise requests.Timeout()

        get = post

    adapter = cls({"name": "x", "secret_ref": "k"}, session=TimeoutSession(), secret_resolver=lambda ref: "key")
    with pytest.raises(SourceAdapterError, match="超时"):
        adapter.search("测试")


def test_bocha_and_brave_response_parsing():
    class Resp:
        def __init__(self, payload):
            self.status_code = 200
            self._p = payload

        def json(self):
            return self._p

    bocha_payload = {"code": 200, "data": {"webPages": {"value": [
        {"name": "商业航天发射成功", "url": "https://b.com/1", "snippet": "片段", "siteName": "某网", "datePublished": "2026-12-20T08:00:00+08:00"}
    ]}}}
    adapter = BochaSearchAdapter({"name": "博查", "secret_ref": "k"}, session=type("S", (), {"post": lambda self, u, **k: Resp(bocha_payload)})(), secret_resolver=lambda r: "key")
    items = adapter.search("商业航天", days=7)
    assert items[0].site_name == "某网" and items[0].title == "商业航天发射成功"

    brave_payload = {"results": [{"title": "Robot", "url": "https://r.com", "description": "d", "page_age": "2026-12-21T00:00:00", "meta_url": {"hostname": "r.com"}}]}
    captured = {}

    class S:
        def get(self, url, **kw):
            captured.update(kw)
            return Resp(brave_payload)

    items = BraveNewsSearchAdapter({"name": "brave", "secret_ref": "k"}, session=S(), secret_resolver=lambda r: "key").search("robot", days=1)
    assert items[0].site_name == "r.com" and captured["params"]["freshness"] == "pd"
    assert captured["headers"]["X-Subscription-Token"] == "key"


# ---------- 手动添加 / 正文获取 / 原新闻导入 / 转选题 ----------


def test_manual_hotspot_with_unfetchable_link_is_marked_unavailable():
    def blocked(url):
        raise page_fetcher.PageFetchError("访问受限（HTTP 403），已停止读取，不做绕过，可改为手动粘贴正文")

    tid, created, msg = radar_service.add_manual_hotspot(
        title="某公司公告回购", url="https://blocked.com/a", fetch_content=True, fetcher=blocked
    )
    assert created and "未获取" in msg
    topic = hot_topics_repo.get_hot_topic(tid)
    assert topic["content_status"] == "unavailable" and "403" in topic["fetch_error"]
    assert topic["raw_content"] == "" and topic["is_user_added"] == 1
    assert "上市公司公告" in topic["industries"]
    radar_service.save_manual_content(tid, "手动粘贴的公告正文")
    assert hot_topics_repo.get_hot_topic(tid)["content_status"] == "manual"


def test_short_page_is_not_treated_as_fetched():
    res = content_fetch_service.fetch_body("https://x.com", fetcher=lambda url: {"title": "t", "text": "请登录后查看", "url": url})
    assert not res.ok and "无法可靠获取" in res.error
    long_text = "正文内容。" * 100
    res = content_fetch_service.fetch_body("https://x.com", fetcher=lambda url: {"title": "t", "text": long_text, "url": url})
    assert res.ok and res.text.startswith("正文内容")


def test_import_legacy_news_and_convert_to_topic():
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO news_items (title, summary, source_name, source_url, published_at, fetched_at, status, created_at, updated_at) "
            "VALUES ('国务院发布低空经济政策', '摘要', '新华社', 'https://xh.com/1', ?, ?, 'new', ?, ?)",
            (now, now, now, now),
        )
    new, skipped = radar_service.import_legacy_news()
    assert (new, skipped) == (1, 0)
    assert radar_service.import_legacy_news() == (0, 0)
    topic = hot_topics_repo.list_hot_topics()[0][0]
    assert topic["origin"] == "legacy_news" and topic["news_item_id"]
    legacy_id = radar_service.convert_to_writing_topic(topic["id"])
    assert topics.get_topic(legacy_id)["title"] == "国务院发布低空经济政策"
    assert radar_service.convert_to_writing_topic(topic["id"]) == legacy_id
    assert hot_topics_repo.get_hot_topic(topic["id"])["converted_topic_id"] == legacy_id


def test_add_feed_source_validation():
    with pytest.raises(sources_repo.SourceError):
        sources_repo.add_feed_source(name="x", url="ftp://x", adapter_type="rss", source_category="行业资讯")
    with pytest.raises(sources_repo.SourceError):
        sources_repo.add_feed_source(name="x", url="https://x.com/rss", adapter_type="bocha", source_category="行业资讯")
    sid = sources_repo.add_feed_source(name="行业 RSS", url="https://x.com/rss", adapter_type="rss", source_category="行业资讯", default_industry="新能源")
    assert sources_repo.get_source(sid)["adapter_type"] == "rss"
    slot = sources_repo.list_sources(adapter_types=("bocha",))[0]
    with pytest.raises(sources_repo.SourceError):
        sources_repo.delete_source(slot["id"])
    sources_repo.delete_source(sid)
