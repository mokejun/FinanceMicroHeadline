import pytest
import requests

from finance_workbench import config, db
from finance_workbench.models import news, news_sources
from finance_workbench.services import classifier, dedup, news_collector
from finance_workbench.services.news_collector import CollectionError


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init_db()


# ---------- 去重 ----------

def test_title_normalize_and_hash():
    assert dedup.normalize_title("【央行】宣布降准！0.5 个百分点") == "央行宣布降准05个百分点"
    assert dedup.title_hash("央行宣布降准") == dedup.title_hash("央行 宣布 降准！")
    assert dedup.title_similarity("央行宣布降准0.5个百分点", "央行宣布降准0.5个百分点") == 1.0
    assert dedup.title_similarity("央行宣布降准", "央行宣布降准0.5个百分点") >= 0.85
    assert dedup.title_similarity("央行宣布降准", "某车企发布新款电动车") < 0.3


def test_is_duplicate_title_and_content():
    a = {"title": "央行宣布下调存款准备金率0.5个百分点", "summary": "", "content": ""}
    b = {"title": "央行宣布下调存款准备金率0.5个百分点！", "summary": "", "content": ""}
    assert dedup.is_duplicate(a, b)

    body = "国家统计局今日发布数据显示，11月份全国规模以上工业增加值同比增长5.4%，社会消费品零售总额增长3.1%，经济运行总体平稳。"
    c = {"title": "统计局发布11月经济数据", "summary": body, "content": ""}
    d = {"title": "11月经济数据出炉", "summary": body + "（完）", "content": ""}
    assert dedup.is_duplicate(c, d)
    assert not dedup.is_duplicate(c, {"title": "完全不同的新闻", "summary": "短", "content": ""})
    assert not dedup.is_duplicate(
        {"title": "短讯A", "summary": "今天天气不错", "content": ""},
        {"title": "短讯B", "summary": "昨天天气不错", "content": ""},
    )


# ---------- 分类 ----------

def test_classifier_and_keywords():
    assert classifier.classify_category("央行宣布降准释放流动性") == "宏观经济"
    assert classifier.classify_category("英伟达发布新一代AI大模型算力平台") in ("人工智能", "半导体")
    assert classifier.classify_category("某光伏企业宣布扩产", "储能与光伏产业链") == "新能源"
    assert classifier.classify_category("完全无关的一句话xyz") == "其他财经热点"
    kws = classifier.extract_keywords("央行降准落地，银行板块走强，A股市场关注货币政策")
    assert "降准" in kws and "央行" in kws and "A股" in kws
    assert len(kws) <= 8


# ---------- RSS / HTML 解析（离线） ----------

RSS_XML = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>test</title>
<item>
  <title><![CDATA[央行宣布降准0.5个百分点]]></title>
  <link>https://example.com/a1</link>
  <pubDate>Tue, 22 Dec 2026 16:44:53 +0800</pubDate>
  <description><![CDATA[<p>央行决定下调存款准备金率&nbsp;0.5个百分点。</p>]]></description>
</item>
<item>
  <title>没有链接的条目</title>
  <description>忽略</description>
</item>
</channel></rss>""".encode("utf-8")

ATOM_XML = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>test</title>
<entry>
  <title>新能源车销量创新高</title>
  <link rel="alternate" href="https://example.com/atom1"/>
  <published>2026-12-21T08:00:00Z</published>
  <summary>11月新能源车销量同比增长</summary>
</entry>
</feed>""".encode("utf-8")

HTML_SAMPLE = """
<html><body>
<nav><a href="/about">关于我们</a><a href="/detail/2">热搜榜</a></nav>
<div class="card">
  <a href="https://s.weibo.com/weibo?q=abc" alt="热搜榜 - 划水摸鱼" class="one-pan-link-mark">
    <span class="t">芯片龙头发布三季报</span><span class="e">123</span>
  </a>
  <a href="https://s.weibo.com/weibo?q=def" alt="央行开展逆回购操作" class="one-pan-link-mark">
    <span class="t">央行开展逆回购操作</span>
  </a>
  <a href="javascript:void(0)">点我</a>
</div>
</body></html>
"""


def test_parse_rss_and_atom():
    items = news_collector.parse_rss(RSS_XML, default_source_name="测试源")
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "央行宣布降准0.5个百分点"
    assert item["source_url"] == "https://example.com/a1"
    assert "存款准备金率" in item["summary"] and "<p>" not in item["summary"]
    assert item["published_at"].startswith("2026-12-22 16:44:53")
    assert item["source_name"] == "测试源"

    atom_items = news_collector.parse_rss(ATOM_XML)
    assert atom_items[0]["title"] == "新能源车销量创新高"
    assert atom_items[0]["source_url"] == "https://example.com/atom1"
    assert atom_items[0]["published_at"].startswith("2026-12-21") or atom_items[0]["published_at"].startswith("2026-12-22")

    with pytest.raises(CollectionError):
        news_collector.parse_rss(b"<html>not rss</html>")


def test_parse_html_hotlist():
    items = news_collector.parse_html_hotlist(HTML_SAMPLE, base_url="https://huashuimoyu.com/", default_source_name="划水摸鱼")
    titles = [item["title"] for item in items]
    assert titles == ["芯片龙头发布三季报", "央行开展逆回购操作"]
    assert all(item["source_url"].startswith("https://s.weibo.com/") for item in items)


# ---------- 网络异常处理 ----------

class _FakeResp:
    def __init__(self, status_code=200, content=b"", text=""):
        self.status_code = status_code
        self.content = content
        self.text = text
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"


def test_http_error_messages(monkeypatch):
    def raise_timeout(*args, **kwargs):
        raise requests.Timeout("timeout")

    monkeypatch.setattr(news_collector.requests, "get", raise_timeout)
    with pytest.raises(CollectionError) as exc:
        news_collector.fetch_rss("https://slow.example.com/rss")
    assert "超时" in str(exc.value)

    monkeypatch.setattr(
        news_collector.requests, "get", lambda *a, **k: _FakeResp(status_code=403, text="forbidden")
    )
    with pytest.raises(CollectionError) as exc:
        news_collector.fetch_rss("https://blocked.example.com/rss")
    assert "403" in str(exc.value) and "受限" in str(exc.value)

    monkeypatch.setattr(
        news_collector.requests, "get", lambda *a, **k: _FakeResp(status_code=200, content=RSS_XML)
    )
    assert news_collector.fetch_rss("https://ok.example.com/rss")[0]["title"].startswith("央行")


# ---------- 入库、手动添加与采集合并 ----------

def test_manual_add_and_dedupe_merge():
    first = news_collector.add_manual_news(
        "央行宣布降准0.5个百分点",
        summary="央行下调存款准备金率",
        source_name="手动录入",
        source_url="https://example.com/a1",
        published_at="2026-12-22 16:00",
        category="",
    )
    assert first["action"] == "created"
    primary = news.get_news_item(first["news_id"])
    assert primary["category"] == "宏观经济"
    assert "降准" in primary["keywords"]

    second = news_collector.add_manual_news(
        "央行宣布降准0.5个百分点",
        summary="另一家媒体的报道",
        source_name="某媒体",
        source_url="https://other.com/b1",
    )
    assert second["action"] == "merged"
    assert second["primary_id"] == first["news_id"]
    assert len(news.list_news()) == 1
    active = news.list_news()[0]
    urls = [link["url"] for link in active["related_links"]]
    assert "https://other.com/b1" in urls
    duplicate = news.get_news_item(second["news_id"])
    assert duplicate["status"] == "duplicate"
    assert duplicate["duplicate_of"] == first["news_id"]
    assert duplicate["source_url"] == "https://other.com/b1"

    no_url = news_collector.add_manual_news("缺少链接的新闻条目测试")
    assert "缺少原文链接" in news.get_news_item(no_url["news_id"])["risk_flag"]
    with pytest.raises(ValueError):
        news_collector.add_manual_news("标题", source_url="javascript:alert(1)")
    with pytest.raises(ValueError):
        news_collector.add_manual_news("")


def test_collect_all_enabled_handles_success_and_failure(monkeypatch):
    sources = news_sources.list_sources(enabled_only=True)
    assert len(sources) >= 2
    ok_source, bad_source = sources[0], sources[1]

    def fake_collect(source, **kwargs):
        if source["id"] == bad_source["id"]:
            raise CollectionError("网站无法访问：ConnectionError")
        return [
            {
                "title": "半导体设备订单增长",
                "summary": "多家半导体设备公司披露订单增长",
                "source_url": "https://example.com/n1",
                "published_at": "2026-12-22 10:00:00",
                "source_name": source["name"],
                "source_id": source["id"],
            },
            {
                "title": "半导体设备订单增长！",
                "summary": "转载报道",
                "source_url": "https://mirror.com/n1",
                "published_at": "2026-12-22 10:05:00",
                "source_name": "转载媒体",
                "source_id": source["id"],
            },
        ]

    monkeypatch.setattr(news_collector, "collect_from_source", fake_collect)
    results = news_collector.collect_all_enabled()
    by_id = {result["source_id"]: result for result in results}
    assert by_id[ok_source["id"]]["ok"] is True
    assert by_id[ok_source["id"]]["created"] == 1
    assert by_id[ok_source["id"]]["merged"] == 1
    assert by_id[bad_source["id"]]["ok"] is False
    assert "无法访问" in by_id[bad_source["id"]]["message"]

    assert "采集失败" in news_sources.get_source(bad_source["id"])["last_status"]
    assert "采集成功" in news_sources.get_source(ok_source["id"])["last_status"]
    assert news_sources.get_source(ok_source["id"])["last_fetched_at"]

    active = news.list_news()
    assert len(active) == 1
    assert active[0]["title"] == "半导体设备订单增长"
    assert [link["url"] for link in active[0]["related_links"]] == ["https://mirror.com/n1"]
    assert news.count_news(status="duplicate") == 1
