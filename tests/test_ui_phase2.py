import json

import pytest
from streamlit.testing.v1 import AppTest

from finance_workbench import config, db
from finance_workbench.models import news, news_sources, topics
from finance_workbench.services import claude_client, news_collector
from finance_workbench.services.news_collector import CollectionError

ANALYSIS_JSON = {
    "summary": "测试新闻摘要",
    "key_facts": ["核心事实一"],
    "why_attention": "值得关注",
    "industries": ["半导体"],
    "listed_companies": [{"name": "示例公司", "code": "000001", "angle": "关联点"}],
    "chain_impact": "产业链影响",
    "short_term_value": "高",
    "long_term_value": "中",
    "uncertainties": ["未披露细节"],
    "writing_angles": ["写作角度一"],
    "confirmed_facts": ["公告事实"],
    "media_reports": ["媒体报道"],
    "reasonable_inferences": ["合理推测"],
    "ai_opinions": ["AI观点"],
    "evidence_gap": "资料不足，需要进一步核实",
}

SCORE_REASONS = {
    "hotspot_score": "热点理由",
    "relevance_score": "相关性理由",
    "industry_value_score": "产业理由",
    "company_link_score": "公司理由",
    "reliability_score": "可靠性理由",
}


def _score_payload(total: int = 80) -> str:
    each = total / 5
    return json.dumps(
        {
            "hotspot_score": each,
            "relevance_score": each,
            "industry_value_score": each,
            "company_link_score": each,
            "reliability_score": each,
            "reasons": SCORE_REASONS,
        },
        ensure_ascii=False,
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
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "ui2.db")
    db.init_db()


def _page_app(module_name: str) -> AppTest:
    script = "from finance_workbench.ui.pages import %s\n%s.render()\n" % (module_name, module_name)
    return AppTest.from_string(script, default_timeout=30)


def _add_news(title="半导体设备订单增长", url="https://example.com/n1", **kwargs):
    return news_collector.add_manual_news(title, summary=kwargs.pop("summary", "摘要"), source_url=url, **kwargs)["news_id"]


# ---------- 热点雷达：来源管理 ----------

def test_sources_tab_add_toggle_edit_delete():
    at = _page_app("hotspots")
    at.run()
    assert not at.exception
    assert any("华尔街见闻" in m.value for m in at.markdown)

    at.text_input(key="src_name").input("测试来源")
    at.text_input(key="src_url").input("https://example.com/rss")
    at.button(key="src_submit").click().run()
    assert not at.exception
    source = news_sources.find_source_by_url("https://example.com/rss")
    assert source is not None and source["name"] == "测试来源"
    assert any("已添加" in s.value for s in at.success)

    at.button(key=f"src_toggle_{source['id']}").click().run()
    assert news_sources.get_source(source["id"])["enabled"] == 0
    at.button(key=f"src_toggle_{source['id']}").click().run()
    assert news_sources.get_source(source["id"])["enabled"] == 1

    at.text_input(key=f"src_edit_name_{source['id']}").input("改名来源")
    at.button(key=f"src_edit_save_{source['id']}").click().run()
    assert news_sources.get_source(source["id"])["name"] == "改名来源"

    at.button(key=f"src_delete_{source['id']}").click().run()
    assert news_sources.get_source(source["id"]) is not None
    at.button(key=f"confirm_delete_source_{source['id']}").click().run()
    assert news_sources.get_source(source["id"]) is None


def test_sources_tab_invalid_url_and_preset_add():
    at = _page_app("hotspots")
    at.run()
    at.text_input(key="src_name").input("坏来源")
    at.text_input(key="src_url").input("ftp://bad")
    at.button(key="src_submit").click().run()
    assert any("http" in e.value for e in at.error)
    assert news_sources.find_source_by_url("ftp://bad") is None

    before = news_sources.count_sources()
    at.button(key="src_add_preset").click().run()
    assert not at.exception
    assert news_sources.count_sources() == before + 1


# ---------- 热点雷达：手动添加、采集、分析 ----------

def test_manual_add_news_and_dedupe_in_ui():
    at = _page_app("hotspots")
    at.run()
    at.text_input(key="fmh_news_title").input("半导体设备订单增长")
    at.text_input(key="fmh_news_url").input("https://example.com/n1")
    at.text_area(key="fmh_news_summary").input("多家公司披露订单增长")
    at.text_input(key="fmh_news_companies").input("示例公司,乙公司")
    at.button(key="fmh_news_submit").click().run()
    assert not at.exception
    rows = news.list_news()
    assert len(rows) == 1
    assert rows[0]["title"] == "半导体设备订单增长"
    assert rows[0]["source_url"] == "https://example.com/n1"
    assert rows[0]["companies"] == ["示例公司", "乙公司"]

    # 同名新闻不同链接 → 合并保留多来源
    at.text_input(key="fmh_news_title").input("半导体设备订单增长")
    at.text_input(key="fmh_news_url").input("https://mirror.example/n1")
    at.button(key="fmh_news_submit").click().run()
    assert not at.exception
    assert len(news.list_news()) == 1
    active = news.list_news()[0]
    assert [link["url"] for link in active["related_links"]] == ["https://mirror.example/n1"]
    assert news.count_news(status="duplicate") == 1

    at.text_input(key="fmh_news_title").input("坏链接新闻")
    at.text_input(key="fmh_news_url").input("javascript:alert(1)")
    at.button(key="fmh_news_submit").click().run()
    assert any("http" in e.value for e in at.error)


def test_collect_button_with_mocked_sources(monkeypatch):
    sources = news_sources.list_sources(enabled_only=True)
    ok_source, bad_source = sources[0], sources[1]

    def fake_collect(source, **kwargs):
        if source["id"] == bad_source["id"]:
            raise CollectionError("网站无法访问：ConnectionError")
        return [
            {
                "title": "AI算力中心建设提速",
                "summary": "多地披露算力中心项目进展",
                "source_url": "https://example.com/ai1",
                "published_at": "2026-12-22 10:00:00",
                "source_name": source["name"],
                "source_id": source["id"],
            }
        ]

    monkeypatch.setattr(news_collector, "collect_from_source", fake_collect)
    at = _page_app("hotspots")
    at.run()
    at.button(key="news_collect_now").click().run()
    assert not at.exception
    assert news.count_news(status="active") == 1
    assert news.list_news()[0]["title"] == "AI算力中心建设提速"
    results = at.session_state["fmh_collect_results"]
    assert len(results) == 2
    assert any("采集失败" in r["message"] for r in results)
    assert any("采集完成" in s.value for s in at.success)
    assert "采集失败" in news_sources.get_source(bad_source["id"])["last_status"]


def test_single_and_batch_analysis_buttons_with_fake_ai(monkeypatch):
    first = _add_news("半导体设备订单增长", "https://example.com/n1")
    second = _add_news("新能源车销量公布", "https://example.com/n2")
    fake = FakeAI(lambda index, prompt: json.dumps(ANALYSIS_JSON, ensure_ascii=False))
    monkeypatch.setattr(claude_client, "get_configured_client", lambda: fake)

    at = _page_app("hotspots")
    at.run()
    at.button(key=f"news_analyze_{first}").click().run()
    assert not at.exception
    assert news.get_news_item(first)["is_analyzed"] == 1
    assert any("已完成 AI 热点分析" in s.value for s in at.success)

    at.button(key="news_analyze_batch").click().run()
    assert not at.exception
    assert news.get_news_item(second)["is_analyzed"] == 1
    summary = at.session_state["fmh_analyze_result"]
    assert summary["ok"] == 1 and summary["failed"] == 0
    # 分析详情中的事实/推测区分展示
    assert any("AI 分析详情" in e.label for e in at.expander)


def test_analysis_failure_shows_error_not_crash(monkeypatch):
    news_id = _add_news()

    class BrokenAI:
        model = "fake-model"
        base_url = "https://fake.local"

        def complete(self, prompt, *, system=None, max_tokens=1024):
            raise RuntimeError("接口不可用")

    monkeypatch.setattr(claude_client, "get_configured_client", lambda: BrokenAI())
    at = _page_app("hotspots")
    at.run()
    at.button(key=f"news_analyze_{news_id}").click().run()
    assert not at.exception
    assert any("连接失败" in e.value for e in at.error)
    assert news.get_news_item(news_id)["is_analyzed"] == 0


# ---------- 智能选题 ----------

def _seed_topic(title="半导体设备订单增长点评", total=80):
    topic_id = topics.create_topic(
        title,
        core_facts=["核心事实"],
        sources=[{"title": "原文", "url": "https://example.com/n1", "source": "华尔街见闻"}],
    )
    topics.save_topic_score(
        topic_id,
        {key: total / 5 for key in topics.SCORE_KEYS},
        SCORE_REASONS,
        model="fake-model",
    )
    return topic_id


def test_topics_page_actions_and_persistence():
    topic_id = _seed_topic()
    at = _page_app("topics")
    at.run()
    assert not at.exception
    assert any("半导体设备订单增长点评" in m.value for m in at.markdown)

    at.button(key=f"topic_fav_{topic_id}").click().run()
    assert topics.get_topic(topic_id)["status"] == "favorited"
    at.button(key=f"topic_priority_{topic_id}").click().run()
    assert topics.get_topic(topic_id)["status"] == "priority"
    at.button(key=f"topic_defer_{topic_id}").click().run()
    assert topics.get_topic(topic_id)["status"] == "deferred"
    at.button(key=f"topic_reject_{topic_id}").click().run()
    assert topics.get_topic(topic_id)["status"] == "rejected"
    at.button(key=f"topic_send_research_{topic_id}").click().run()
    assert topics.get_topic(topic_id)["sent_to_research_at"]

    # 修改标题与备注
    at.text_input(key=f"topic_title_input_{topic_id}").input("修改后的选题标题")
    at.button(key=f"topic_title_save_{topic_id}").click().run()
    assert topics.get_topic(topic_id)["title"] == "修改后的选题标题"
    at.text_area(key=f"topic_note_input_{topic_id}").input("我的个人备注")
    at.button(key=f"topic_note_save_{topic_id}").click().run()
    assert topics.get_topic(topic_id)["user_note"] == "我的个人备注"

    # 手动修改评分
    for key in topics.SCORE_KEYS:
        at.number_input(key=f"topic_manual_{key}_{topic_id}").set_value(19.0)
    at.button(key=f"topic_manual_save_{topic_id}").click().run()
    assert not at.exception
    updated = topics.get_topic(topic_id)
    assert updated["total_score"] == 95.0
    assert updated["score_is_manual"] == 1
    assert updated["recommendation_level"] == "优先推荐"


def test_topics_rescore_with_fake_ai(monkeypatch):
    topic_id = _seed_topic(total=70)
    fake = FakeAI([_score_payload(90)])
    monkeypatch.setattr(claude_client, "get_configured_client", lambda: fake)
    at = _page_app("topics")
    at.run()
    at.button(key=f"topic_rescore_{topic_id}").click().run()
    assert not at.exception
    updated = topics.get_topic(topic_id)
    assert updated["total_score"] == 90.0
    assert updated["recommendation_level"] == "优先推荐"
    assert len(topics.list_scores(topic_id)) == 2


def test_topics_generate_button_with_fake_ai(monkeypatch):
    news_id = _add_news("半导体设备订单增长", "https://example.com/n1", companies=["示例公司"])
    recommendation = {
        "topics": [
            {
                "title": "选题一：设备订单增长",
                "news_id": news_id,
                "reason": "理由一",
                "core_facts": ["事实"],
                "related_companies": [{"name": "示例公司", "code": "", "angle": "关联"}],
                "sources": [{"url": "https://example.com/n1"}],
            },
            {"title": "选题二：产业链观察", "news_id": news_id, "reason": "理由二"},
            {"title": "选题三：设备国产替代", "news_id": news_id, "reason": "理由三"},
            {"title": "选题四：行业景气跟踪", "news_id": news_id, "reason": "理由四"},
        ]
    }
    score_values = iter([88, 72, 65, 61])

    def responses(index, prompt):
        if "选题评分提示词" in prompt:
            return _score_payload(next(score_values))
        return json.dumps(recommendation, ensure_ascii=False)

    fake = FakeAI(responses)
    monkeypatch.setattr(claude_client, "get_configured_client", lambda: fake)
    at = _page_app("topics")
    at.run()
    at.button(key="topics_generate").click().run()
    assert not at.exception
    assert topics.count_topics_today() == 4
    all_topics = topics.list_topics()
    assert len(all_topics) == 4
    buckets = {t["title"]: t["recommend_bucket"] for t in all_topics}
    assert buckets["选题一：设备订单增长"] == "priority"
    assert buckets["选题二：产业链观察"] == "priority"
    assert buckets["选题三：设备国产替代"] == "priority"
    assert buckets["选题四：行业景气跟踪"] == "backup"
    assert any("今日选题生成完成" in s.value for s in at.success)


def test_topics_generate_error_when_no_news(monkeypatch):
    monkeypatch.setattr(
        claude_client, "get_configured_client", lambda: FakeAI(lambda i, p: "{}")
    )
    at = _page_app("topics")
    at.run()
    at.button(key="topics_generate").click().run()
    assert not at.exception
    assert any("暂无可用的热点新闻" in e.value for e in at.error)


# ---------- 首页统计与资料研究联动 ----------

def test_home_stats_and_research_received_topics():
    _add_news("新闻一", "https://example.com/a")
    _add_news("新闻二", "https://example.com/b")
    topic_id = _seed_topic()
    topics.mark_sent_to_research(topic_id)

    home = _page_app("home")
    home.run()
    assert not home.exception
    labels = [metric.label for metric in home.metric]
    for label in ("今日发现热点", "待分析热点", "今日新增选题", "优先推荐选题", "已收藏选题"):
        assert label in labels
    metric_map = {metric.label: metric.value for metric in home.metric}
    assert str(metric_map["今日发现热点"]) == "2"
    assert str(metric_map["待分析热点"]) == "2"
    assert str(metric_map["今日新增选题"]) == "0"

    research = _page_app("research")
    research.run()
    assert not research.exception
    assert any("半导体设备订单增长点评" in m.value for m in research.markdown)
    assert any("来自智能选题" in c.value for c in research.caption)
