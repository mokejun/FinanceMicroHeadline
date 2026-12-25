"""今日头条热榜监控：分类过滤、快照与趋势、选题排序、子领域统计、一键出稿提示。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from finance_workbench.models import hot_topics_repo
from finance_workbench.services import quick_draft_service, today_service, toutiao_hot_service as hot

pytestmark = pytest.mark.usefixtures("fcp_workspace")

T0 = datetime(2026, 12, 25, 10, 0, 0)


def _board(*items):
    data = [
        {"Title": t, "ClusterIdStr": cid, "HotValue": str(v), "InterestCategory": cats, "Label": ""}
        for t, cid, v, cats in items
    ]

    class _Resp:
        def json(self):
            return {"data": data}

    return lambda url, timeout: _Resp()


BOARD_1 = _board(
    ("京东2026年终奖公告", "1", 9_000_000, ["finance"]),
    ("俞敏洪卸任东方甄选法定代表人", "2", 4_100_000, ["finance"]),
    ("多地统一医保最低缴费年限男30女25年", "3", 5_000_000, ["finance"]),
    ("马天宇张萌居然没和好", "4", 5_500_000, ["entertainment"]),
    ("92号汽油重回7元时代", "5", 1_000_000, ["finance"]),
)
BOARD_2 = _board(
    ("京东2026年终奖公告", "1", 12_000_000, ["finance"]),
    ("多地统一医保最低缴费年限男30女25年", "3", 3_000_000, ["finance"]),
    ("专家：A股稳市这次动真格了吗", "6", 2_700_000, ["finance"]),
)


@pytest.mark.parametrize(
    ("title", "cats", "kept", "subfield"),
    [
        ("京东2026年终奖公告", ["finance"], True, "收入就业"),
        ("多地统一医保最低缴费年限男30女25年", ["finance"], True, "社保医保养老"),
        ("92号汽油重回7元时代", ["finance"], True, "物价油价"),
        ("专家：A股稳市这次动真格了吗", ["finance"], True, "股市基金"),
        ("财政部：2027年更加注重投资于人", ["finance"], True, "宏观政策"),
        ("美国真正的敌人是美联储吗", ["finance"], True, "国际财经"),
        ("俞敏洪卸任东方甄选法定代表人", ["finance"], False, None),
        ("马斯克警告日本正在走向衰亡", ["finance"], False, None),
        ("追觅再获巨额贷款", ["finance"], False, None),
        ("马天宇张萌居然没和好", ["entertainment"], False, None),
        ("上海交通委回应打车变慢", [], False, None),
        ("个税专项附加扣除新规明年起实施", [], True, "收入就业"),
    ],
)
def test_classify_keeps_policy_market_wallet_and_drops_gossip(title, cats, kept, subfield):
    sub, ok, _ = hot.classify(title, cats)
    assert ok is kept
    if subfield:
        assert sub == subfield


def test_capture_links_existing_news_and_creates_title_only_topics():
    news_id, _ = hot_topics_repo.create_hot_topic(
        title="多地统一医保最低缴费年限：男性30年、女性25年", source_url="https://news.example.com/yb", origin="rss",
        published_at=T0.strftime("%Y-%m-%d %H:%M:%S"),
    )
    res = hot.capture(http_get=BOARD_1, now=T0)
    assert res.total == 5 and len(res.kept) == 3
    assert res.dropped_gossip == ["俞敏洪卸任东方甄选法定代表人"]
    assert res.linked == 1 and res.new_topics == 2
    heat = hot.current_heat(now=T0)
    assert all(h["trend"] == "" for h in heat)
    yb = next(h for h in heat if h["cluster_id"] == "3")
    assert yb["hot_topic_id"] == news_id
    jd = next(h for h in heat if h["cluster_id"] == "1")
    topic = hot_topics_repo.get_hot_topic(jd["hot_topic_id"])
    assert topic["origin"] == hot.ORIGIN and topic["source_url"] == "https://www.toutiao.com/trending/1/"


def test_trend_across_captures():
    hot.capture(http_get=BOARD_1, now=T0)
    hot.capture(http_get=BOARD_2, now=T0 + timedelta(hours=1))
    heat = {h["cluster_id"]: h for h in hot.current_heat(now=T0 + timedelta(hours=1))}
    assert heat["1"]["trend"] == "升温" and heat["1"]["peak"] == 12_000_000
    assert heat["3"]["trend"] == "降温"
    assert heat["6"]["trend"] == "新上榜"
    assert heat["5"]["trend"] == "已下榜" and not heat["5"]["on_board"]


def test_ranking_prefers_board_topics_and_news_version_of_same_story():
    now = T0 + timedelta(minutes=5)
    ts = T0.strftime("%Y-%m-%d %H:%M:%S")
    hot_topics_repo.create_hot_topic(title="某券商：维持买入评级 目标价12元", source_url="https://e.com/r", published_at=ts)
    hot_topics_repo.create_hot_topic(title="发改委发布产业规划 新能源储能订单放量", source_url="https://e.com/p", published_at=ts)
    hot.capture(http_get=BOARD_1, now=T0)
    news_id, _ = hot_topics_repo.create_hot_topic(
        title="京东发布2026年终奖公告，平均涨幅明显", source_url="https://news.example.com/jd", origin="rss", published_at=ts
    )
    ranked = today_service.ranked_topics(limit=10, now=now)
    titles = [t["title"] for t in ranked]
    assert titles[0] == "京东发布2026年终奖公告，平均涨幅明显"
    assert "京东2026年终奖公告" not in titles  # 只有标题的热榜条目被同一事件的新闻原文替代
    assert ranked[0]["toutiao_heat"]["hot_value"] == 9_000_000
    assert titles.index("多地统一医保最低缴费年限男30女25年") < titles.index("发改委发布产业规划 新能源储能订单放量")
    assert "俞敏洪卸任东方甄选法定代表人" not in titles


def test_subfield_stats_counts_each_topic_once_by_peak():
    hot.capture(http_get=BOARD_1, now=T0)
    hot.capture(http_get=BOARD_2, now=T0 + timedelta(hours=1))
    stats = hot.subfield_stats(days=7, now=T0 + timedelta(hours=2))
    rows = {r["子领域"]: r for r in stats["rows"]}
    assert rows["收入就业"]["上榜话题数"] == 1 and rows["收入就业"]["峰值热度合计"] == 12_000_000
    assert rows["社保医保养老"]["峰值热度合计"] == 5_000_000
    assert stats["rows"][0]["子领域"] == "收入就业"
    assert stats["captures"] == 2 and stats["gossip_dropped"] == 1


class _Writer:
    model = "fake-writer"
    provider_name = "模拟"

    def __init__(self):
        self.calls = 0
        self.prompts: list[str] = []

    def complete(self, prompt, *, system=None, max_tokens=4096):
        self.calls += 1
        self.prompts.append(prompt)
        if self.calls == 1:
            v = {"variant_key": "A", "title": "我认为年终奖公告背后是人才争夺", "content": "我认为京东这次年终奖公告，真正的信号是人才争夺。\n\n这对打工人意味着跳槽窗口。", "core_viewpoint": "年终奖是人才争夺信号"}
            return json.dumps({"variants": [v]}, ensure_ascii=False)
        return "{}"


def test_quick_draft_on_title_only_board_topic_warns_and_adds_wallet_angle():
    hot.capture(http_get=BOARD_1)
    topic = next(t for t in hot_topics_repo.list_hot_topics(limit=20)[0] if t["title"] == "京东2026年终奖公告")
    client = _Writer()
    res = quick_draft_service.run_quick_draft(int(topic["id"]), angle="年终奖是人才争夺信号", client=client, editor_review=False)
    assert any(w.startswith("原文正文未获取：这是头条热榜话题") for w in res.warnings)
    assert "钱包" in client.prompts[0]
