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
    hot_topics_repo.create_hot_topic(
        title="12月25日隔夜要闻：美股收涨 油价持稳 铝价跌 以色列据称正筹划对伊军事行动",
        summary="芯片 出口 关税 利率 AI 半导体",
        source_url="https://e.com/roundup",
        published_at=_ts(0.5),
    )
    hot_topics_repo.create_hot_topic(title="国务院发布关于新能源汽车产业的新政策", source_url="https://e.com/p", published_at=_ts(1))
    ranked = today_service.ranked_topics(limit=5)
    assert ranked[0]["title"].startswith("国务院")
    reasons_by_title = {r["title"]: r["today_reasons"] for r in ranked}
    assert "券商评级简讯" in reasons_by_title["某券商：维持买入评级 目标价12元"]
    assert "汇总早报" in reasons_by_title["12月25日隔夜要闻：美股收涨 油价持稳 铝价跌 以色列据称正筹划对伊军事行动"]
    assert ranked[-1]["title"].startswith("12月25日隔夜要闻")


def test_page_fetcher_extracts_article_body_without_portal_nav():
    from finance_workbench.services import page_fetcher

    body = "12月24日中国人民银行与中国证监会举行会谈，深入讨论完善资本市场稳市机制与流动性保障安排。" * 4
    html = (
        "<html><head><title>稳市机制</title></head><body>"
        "<div class='topnav'>新浪首页 新闻 体育 财经 娱乐 星座 佛学 游戏 登录 注册</div>"
        f"<div class='article' id='artibody'><img src='a.jpg'><p>{body}</p><p>海量资讯、精准解读，尽在新浪财经APP</p></div>"
        "<div class='sidebar'>VIP课程推荐 朗高科技 301685 董明珠还能为格力奋战多久</div>"
        "</body></html>"
    )
    extracted = page_fetcher.extract_page(html)
    assert "中国人民银行与中国证监会" in extracted["text"]
    assert "佛学" not in extracted["text"]
    assert "朗高科技" not in extracted["text"]
    assert "尽在新浪财经APP" not in extracted["text"]


def test_same_story_groups_reworded_titles_only():
    assert today_service.same_story("东京12月通胀升至3.1%创年内最快 日本央行3月再加息预期升温", "东京通胀率超过3% 日本央行料继续沿着加息轨道前行")
    assert not today_service.same_story("日本经产省获7.06万亿日元预算，创历史新高", "东京通胀率超过3% 日本央行料继续沿着加息轨道前行")
    assert not today_service.same_story("央行证监会深入讨论完善资本市场稳市机制", "东京12月通胀升至3.1%创年内最快 日本央行3月再加息预期升温")


def test_auto_refresh_interval(monkeypatch):
    assert today_service.needs_auto_refresh()
    monkeypatch.setattr(radar_service, "refresh_feeds", lambda **kw: radar_service.RadarRunResult())
    monkeypatch.setattr(sources_repo, "ensure_recommended_sources", lambda: 0)
    monkeypatch.setattr(today_service.toutiao_hot_service, "capture", lambda **kw: today_service.toutiao_hot_service.CaptureResult())
    today_service.refresh_now()
    assert not today_service.needs_auto_refresh()
    assert today_service.needs_auto_refresh(now=datetime.now() + timedelta(hours=3))


class _WriterClient:
    """第一次调用返回正文，其余检查/优化调用返回空 JSON，验证各步骤失败隔离与降级。"""

    model = "fake-writer"
    provider_name = "模拟"

    def __init__(self):
        self.calls = 0
        self.prompts: list[str] = []

    def complete(self, prompt, *, system=None, max_tokens=4096):
        self.calls += 1
        self.prompts.append(prompt)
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
    # 初稿没有第一人称判断、首段是新闻式开头：观点自检的问题要交给自动修复，并在结果里如实列出
    assert any("全文缺少作者第一人称的主观判断" in p for p in client.prompts)
    assert any(line.startswith("✗ 个人表达") for line in res.opinion_report)
    # 观点稿不再按 AI 腔/逻辑检查改写，这两个检查也就不调用模型
    assert not any("AI腔与模板化表达风格诊断" in p or "逻辑严密性" in p for p in client.prompts)


class _BloatingFixClient(_WriterClient):
    """初稿正常，自动修复却把正文改成一大堆对冲说法。"""

    def complete(self, prompt, *, system=None, max_tokens=4096):
        if "修改前原稿" in prompt:
            self.prompts.append(prompt)
            hedges = "当然，这未必成立，可能并非如此，恐怕还要看情况，前提是不出意外，也许不宜下结论。"
            return json.dumps(
                {"revised_title": "降准之后", "revised_content": "我认为降准利好中小银行。\n\n" + hedges * 3},
                ensure_ascii=False,
            )
        return super().complete(prompt, system=system, max_tokens=max_tokens)


def test_quick_draft_restores_draft_when_fix_makes_it_worse():
    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准0.5个百分点", published_at=_ts(1))
    client = _BloatingFixClient()
    res = quick_draft_service.run_quick_draft(topic_id, angle="降准对中小银行负债端更有意义", client=client)
    art = writing_studio_repo.get_generated_article(res.article_id)
    draft = next(
        v for v in writing_studio_repo.list_article_versions(res.article_id) if int(v["version_no"]) == res.draft_version_no
    )
    assert art["content"] == draft["content"]
    assert res.final_version_no == res.draft_version_no + 2  # 修复版和恢复版都留在历史里
    assert any("已恢复为 AI 初稿" in w for w in res.warnings)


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


def test_quick_draft_job_runs_in_background_and_only_one_at_a_time(monkeypatch):
    import threading

    from finance_workbench.services import quick_draft_jobs

    gate = threading.Event()
    real_run = quick_draft_service.run_quick_draft

    def slow_run(topic_id, **kwargs):
        gate.wait(5)
        return real_run(topic_id, client=_WriterClient(), **kwargs)

    monkeypatch.setattr(quick_draft_service, "run_quick_draft", slow_run)
    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准0.5个百分点", published_at=_ts(1))
    other_id, _ = hot_topics_repo.create_hot_topic(title="财政部发布专项债新规", published_at=_ts(1))

    job = quick_draft_jobs.start_job(topic_id, angle="降准对中小银行负债端更有意义")
    assert quick_draft_jobs.running_job() is job
    assert quick_draft_jobs.start_job(other_id) is job

    gate.set()
    done = quick_draft_jobs.wait(job.id, timeout=30)
    assert done.status == "done" and done.result.ok
    assert "AI 写初稿" in done.finished_steps
    assert quick_draft_jobs.running_job() is None
    assert quick_draft_jobs.latest_job() is job


def test_quick_draft_job_records_failure():
    from finance_workbench.services import quick_draft_jobs

    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准", published_at=_ts(1))
    job = quick_draft_jobs.start_job(topic_id, article_type="deep_article")
    done = quick_draft_jobs.wait(job.id, timeout=10)
    assert done.status == "failed" and "深度文章" in done.error


def test_build_confirm_items_only_lists_unsupported_claims():
    rec = {
        "fact_claims": [
            {"paragraph_index": 1, "statement": "释放资金1万亿元", "status": "reliable_supported"},
            {"paragraph_index": 2, "statement": "中小银行息差将提升30个基点", "status": "missing_source"},
        ]
    }
    items = quick_draft_service.build_confirm_items(rec)
    assert len(items) == 1 and "30个基点" in items[0]
