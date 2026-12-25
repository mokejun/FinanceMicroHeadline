"""每日三步主线：财经过滤、推荐源、今日选题排序、一键出稿。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from finance_workbench.models import hot_topics_repo, industry_repo, sources_repo, writing_studio_repo
from finance_workbench.services import finance_filter, news_collector, quick_draft_service, radar_service, today_service
from finance_workbench.services.source_adapters import SourceItem, build_adapter

pytestmark = pytest.mark.usefixtures("fcp_workspace")


def _ts(hours_ago: float = 0) -> str:
    return (datetime.now() - timedelta(hours=hours_ago)).strftime("%Y-%m-%d %H:%M:%S")


def test_finance_filter_drops_entertainment_keeps_finance():
    cats = industry_repo.list_categories(enabled_only=True)
    assert finance_filter.is_finance_relevant("央行宣布降准0.5个百分点", "", cats)
    assert finance_filter.is_finance_relevant("某公司三季度营收同比增长20%", "", cats)
    assert not finance_filter.is_finance_relevant("某明星官宣恋情 粉丝炸锅", "", cats)


def test_refresh_skips_non_finance_items_and_counts_them():
    src_id = sources_repo.add_feed_source(name="测试源", url="https://example.com/rss", adapter_type="rss", source_category="财经媒体公开资讯")
    items = [
        SourceItem(title="财政部发布专项债新规", url="https://example.com/a", summary="", published_at=_ts(1), source_name="测试源"),
        SourceItem(title="综艺节目收视率创新高", url="https://example.com/b", summary="明星嘉宾", published_at=_ts(1), source_name="测试源"),
    ]

    class _Adapter:
        def __init__(self, source):
            pass

        def fetch_latest(self, *, limit=30):
            return items

    res = radar_service.refresh_feeds(source_ids=[src_id], adapter_factory=_Adapter)
    assert res.new == 1 and res.filtered == 1
    titles = [t["title"] for t in hot_topics_repo.list_hot_topics(limit=10)[0]]
    assert titles == ["财政部发布专项债新规"]


def test_archive_non_finance_topics_keeps_user_added():
    hot_topics_repo.create_hot_topic(title="某明星官宣恋情", source_url="https://e.com/1", published_at=_ts(1))
    hot_topics_repo.create_hot_topic(title="用户自己加的八卦", source_url="https://e.com/2", is_user_added=True)
    hot_topics_repo.create_hot_topic(title="发改委发布产业规划", source_url="https://e.com/3", published_at=_ts(1))
    assert radar_service.archive_non_finance_topics() == 1
    titles = {t["title"] for t in hot_topics_repo.list_hot_topics(limit=10)[0]}
    assert titles == {"用户自己加的八卦", "发改委发布产业规划"}


def test_ensure_recommended_sources_runs_once():
    first = sources_repo.ensure_recommended_sources()
    assert first == len(sources_repo.RECOMMENDED_FINANCE_SOURCES)
    assert any(s["adapter_type"] == "sina_finance_roll" for s in sources_repo.list_sources())
    assert sources_repo.ensure_recommended_sources() == 0


def test_sina_roll_adapter_parses_json(monkeypatch):
    class _Resp:
        def json(self):
            return {"result": {"data": [{"title": "A股三大指数集体收涨", "url": "https://finance.sina.com.cn/x", "intro": "成交额放大", "ctime": "1766540000"}]}}

    monkeypatch.setattr(news_collector, "_http_get", lambda url, timeout: _Resp())
    src = {"id": 1, "name": "新浪财经滚动", "url": "https://feed.mix.sina.com.cn/api/roll/get", "adapter_type": "sina_finance_roll"}
    items = build_adapter(src).fetch_latest(limit=5)
    assert items[0].title == "A股三大指数集体收涨"
    assert items[0].url == "https://finance.sina.com.cn/x"
    assert items[0].published_at.startswith("2025-12-")


def test_ranking_puts_policy_above_broker_rating_notes():
    hot_topics_repo.create_hot_topic(title="某券商：维持买入评级 目标价12元", source_url="https://e.com/r", published_at=_ts(1))
    hot_topics_repo.create_hot_topic(title="国务院发布关于新能源汽车产业的新政策", source_url="https://e.com/p", published_at=_ts(1))
    ranked = today_service.ranked_topics(limit=5)
    assert ranked[0]["title"].startswith("国务院")
    assert "券商评级简讯" in ranked[-1]["today_reasons"]


def test_same_story_groups_reworded_titles_only():
    assert today_service.same_story("东京12月通胀升至3.1%创年内最快 日本央行3月再加息预期升温", "东京通胀率超过3% 日本央行料继续沿着加息轨道前行")
    assert not today_service.same_story("日本经产省获7.06万亿日元预算，创历史新高", "东京通胀率超过3% 日本央行料继续沿着加息轨道前行")
    assert not today_service.same_story("央行证监会深入讨论完善资本市场稳市机制", "东京12月通胀升至3.1%创年内最快 日本央行3月再加息预期升温")


def test_auto_refresh_interval(monkeypatch):
    assert today_service.needs_auto_refresh()
    monkeypatch.setattr(radar_service, "refresh_feeds", lambda **kw: radar_service.RadarRunResult())
    monkeypatch.setattr(sources_repo, "ensure_recommended_sources", lambda: 0)
    today_service.refresh_now()
    assert not today_service.needs_auto_refresh()
    assert today_service.needs_auto_refresh(now=datetime.now() + timedelta(hours=3))


class _WriterClient:
    """第一次调用返回正文，其余检查/优化调用返回空 JSON，验证各步骤失败隔离与降级。"""

    model = "fake-writer"
    provider_name = "模拟"

    def __init__(self):
        self.calls = 0

    def complete(self, prompt, *, system=None, max_tokens=4096):
        self.calls += 1
        if self.calls == 1:
            return json.dumps(
                {
                    "variants": [
                        {
                            "variant_key": "A",
                            "title": "降准落地后，真正松口气的是谁",
                            "content": "央行宣布降准，市场第一反应是利好银行。\n\n但对中小银行来说，负债端压力缓解比放贷能力更重要。",
                            "core_viewpoint": "降准对中小银行负债端更有意义",
                        }
                    ]
                },
                ensure_ascii=False,
            )
        return "{}"


def test_quick_draft_produces_article_and_keeps_first_version():
    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准0.5个百分点", summary="释放长期资金约1万亿元", published_at=_ts(1))
    client = _WriterClient()
    steps: list[str] = []
    res = quick_draft_service.run_quick_draft(
        topic_id, angle="降准对中小银行负债端更有意义", client=client, progress=lambda label, s: steps.append(label)
    )
    assert res.ok
    art = writing_studio_repo.get_generated_article(res.article_id)
    assert art["hot_topic_id"] == topic_id
    versions = writing_studio_repo.list_article_versions(res.article_id)
    assert min(int(v["version_no"]) for v in versions) == res.draft_version_no
    assert "AI 写初稿" in steps
    assert writing_studio_repo.get_project(res.project_id)["personal_viewpoint"] == "降准对中小银行负债端更有意义"


class _OptimizerClient:
    model = "fake-opt"
    provider_name = "模拟"

    def __init__(self):
        self.prompts: list[str] = []

    def complete(self, prompt, *, system=None, max_tokens=4096):
        self.prompts.append(prompt)
        return json.dumps(
            {
                "revised_title": "降准之后，中小银行先松一口气",
                "revised_content": "央行宣布降准。\n\n对中小银行而言，负债端压力缓解更关键。",
                "change_summary": "删去套话，补齐因果",
                "unresolved_manual_confirm": ["降准释放资金规模需以央行公告为准"],
            },
            ensure_ascii=False,
        )


def test_optimizer_fills_template_and_reads_revised_keys():
    from finance_workbench.services import article_optimizer_service

    proj = writing_studio_repo.create_project(title="降准", article_type="viewpoint_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"], article_type="viewpoint_micro", title="原标题", content="原文第一段。\n\n原文第二段。"
    )
    client = _OptimizerClient()
    out = article_optimizer_service.run_targeted_optimization(art["id"], mode="auto_fix_all", client=client)
    assert "{{" not in client.prompts[0]
    assert "原标题" in client.prompts[0]
    assert out["ai_applied"] is True
    assert out["article"]["content"].startswith("央行宣布降准")
    assert out["change_notes"] == ["删去套话，补齐因果"]
    assert out["manual_confirm"] == ["降准释放资金规模需以央行公告为准"]


def test_quick_draft_requires_ai_and_micro_type():
    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准", published_at=_ts(1))
    with pytest.raises(quick_draft_service.QuickDraftError, match="深度文章"):
        quick_draft_service.run_quick_draft(topic_id, article_type="deep_article", client=_WriterClient())
    with pytest.raises(quick_draft_service.QuickDraftError, match="没有可用的 AI 模型"):
        quick_draft_service.run_quick_draft(topic_id)


def test_build_confirm_items_only_lists_unsupported_claims():
    rec = {
        "fact_claims": [
            {"paragraph_index": 1, "statement": "释放资金1万亿元", "status": "reliable_supported"},
            {"paragraph_index": 2, "statement": "中小银行息差将提升30个基点", "status": "missing_source"},
        ]
    }
    items = quick_draft_service.build_confirm_items(rec)
    assert len(items) == 1 and "30个基点" in items[0]
