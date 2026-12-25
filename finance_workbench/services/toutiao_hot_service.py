"""今日头条热榜监控：定时抓取公开热榜，留下财经话题，记录热度变化，供今日选题排序和子领域统计。

热榜接口公开、无需登录，只提供标题、热度值和头条自己的兴趣分类；话题页是前端渲染的，拿不到正文。
热度值是平台给出的话题热度，不是某篇文章的阅读量，界面和统计里都只按原值展示，不做换算。
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from finance_workbench import db
from finance_workbench.logging_utils import get_logger
from finance_workbench.models import hot_topics_repo
from finance_workbench.services import news_collector

logger = get_logger(__name__)

HOT_BOARD_URL = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"
ORIGIN = "toutiao_hot"
SOURCE_NAME = "今日头条热榜"
CAPTURE_INTERVAL = timedelta(hours=1)
HEAT_WINDOW_HOURS = 24

# 按顺序匹配，取第一个命中的子领域
SUBFIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("社保医保养老", ("医保", "社保", "养老金", "养老", "退休", "缴费年限", "公积金")),
    ("收入就业", ("工资", "年终奖", "奖金", "就业", "裁员", "失业", "薪资", "薪酬", "个税", "收入", "招聘", "最低工资")),
    ("物价油价", ("油价", "汽油", "柴油", "物价", "菜价", "猪肉", "金价", "黄金", "电价", "水价", "涨价", "降价", "CPI")),
    ("楼市房贷", ("房价", "楼市", "房贷", "房地产", "二手房", "新房", "房企", "住房", "租房", "首付")),
    ("股市基金", ("A股", "股市", "牛市", "熊市", "大盘", "沪指", "深成指", "创业板", "科创板", "港股", "美股", "股民",
              "基金", "证监会", "IPO", "涨停", "跌停", "券商", "长牛", "稳市", "股价")),
    ("存款理财消费", ("存款", "理财", "利率", "银行", "信用卡", "消费券", "以旧换新", "国补", "消费")),
    ("宏观政策", ("财政部", "央行", "人民银行", "国务院", "发改委", "降准", "降息", "LPR", "GDP", "PMI", "经济",
              "政策", "专项债", "国债", "投资于人", "稳增长", "民生")),
    ("国际财经", ("美联储", "关税", "美元", "日元", "欧元", "汇率", "出口管制", "贸易", "美国", "日本", "欧盟")),
)
WALLET_SUBFIELDS = {"社保医保养老", "收入就业", "物价油价", "楼市房贷", "股市基金", "存款理财消费"}
POLICY_MARKET_SUBFIELDS = WALLET_SUBFIELDS | {"宏观政策"}

_GOSSIP_RE = re.compile(
    r"卸任|辞任|辞职|离职|法定代表人|董事长|创始人|CEO|总裁|离婚|身家|首富|富豪|道歉|塌房|被曝|直播间"
    r"|获.{0,4}(?:贷款|融资|投资)|融资"
    r"|马斯克|雷军|董明珠|俞敏洪|刘强东|马云|马化腾|黄仁勋|宗庆后|宗馥莉|罗永浩|李佳琦|贾跃亭|许家印|王健林|董宇辉|巴菲特"
)


@dataclass
class BoardItem:
    rank: int
    cluster_id: str
    title: str
    hot_value: int
    categories: list[str]
    label: str = ""


@dataclass
class CaptureResult:
    total: int = 0
    kept: list[str] = field(default_factory=list)
    dropped_gossip: list[str] = field(default_factory=list)
    new_topics: int = 0
    linked: int = 0
    error: str = ""


def classify(title: str, categories: list[str]) -> tuple[str, bool, str]:
    """返回 (子领域, 是否留下, 不留原因)。只要政策、市场和民生钱包类，人物与企业动态过滤掉。"""
    subfield = next((name for name, words in SUBFIELDS if any(w in title for w in words)), "")
    is_finance = "finance" in (categories or [])
    if not is_finance and subfield not in WALLET_SUBFIELDS:
        return subfield, False, "非财经"
    if _GOSSIP_RE.search(title) and subfield not in POLICY_MARKET_SUBFIELDS:
        return subfield or "企业人物动态", False, "企业/人物动态"
    return subfield or "其他财经", True, ""


def fetch_board(*, http_get=None) -> list[BoardItem]:
    resp = (http_get or news_collector._http_get)(HOT_BOARD_URL, 15)
    data = resp.json().get("data") or []
    items: list[BoardItem] = []
    for i, it in enumerate(data, start=1):
        title = str(it.get("Title") or "").strip()
        cid = str(it.get("ClusterIdStr") or it.get("ClusterId") or "").strip()
        if not title or not cid:
            continue
        try:
            hot = int(it.get("HotValue") or 0)
        except (TypeError, ValueError):
            hot = 0
        items.append(BoardItem(i, cid, title, hot, list(it.get("InterestCategory") or []), str(it.get("Label") or "")))
    return items


def _topic_url(cluster_id: str) -> str:
    return f"https://www.toutiao.com/trending/{cluster_id}/"


def _match_existing_topic(title: str) -> int | None:
    from finance_workbench.services import today_service

    rows, _ = hot_topics_repo.list_hot_topics(limit=300, time_range="3d")
    for t in rows:
        if t.get("origin") != ORIGIN and today_service.same_story(title, t["title"]):
            return int(t["id"])
    return None


def capture(*, http_get=None, now: datetime | None = None) -> CaptureResult:
    """抓一次热榜：全部写快照；留下的财经话题能对上已采集新闻就挂到那条新闻上，否则新建一条只有标题的热点。"""
    result = CaptureResult()
    try:
        items = fetch_board(http_get=http_get)
    except Exception as exc:  # noqa: BLE001
        result.error = str(exc)
        logger.warning("toutiao hot board fetch failed: %s", exc)
        return result
    captured_at = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    result.total = len(items)
    rows = []
    for it in items:
        subfield, kept, reason = classify(it.title, it.categories)
        topic_id = None
        if kept:
            result.kept.append(it.title)
            topic_id = _match_existing_topic(it.title)
            if topic_id is not None:
                result.linked += 1
            else:
                try:
                    topic_id, created = hot_topics_repo.create_hot_topic(
                        title=it.title,
                        source_name=SOURCE_NAME,
                        source_url=_topic_url(it.cluster_id),
                        origin=ORIGIN,
                        source_category="平台热榜",
                    )
                    result.new_topics += int(created)
                except hot_topics_repo.HotTopicError:
                    topic_id = None
        elif reason == "企业/人物动态":
            result.dropped_gossip.append(it.title)
        rows.append(
            (captured_at, it.rank, it.cluster_id, it.title, it.hot_value, json.dumps(it.categories), it.label,
             subfield, int(kept), reason, topic_id)
        )
    with db.connect() as conn:
        conn.executemany(
            "INSERT INTO toutiao_hot_snapshots (captured_at, rank, cluster_id, title, hot_value, categories, label, "
            "subfield, kept, drop_reason, hot_topic_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
    return result


def last_capture_at() -> datetime | None:
    with db.connect() as conn:
        row = conn.execute("SELECT MAX(captured_at) FROM toutiao_hot_snapshots").fetchone()
    try:
        return datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S") if row and row[0] else None
    except ValueError:
        return None


def current_heat(*, hours: int = HEAT_WINDOW_HOURS, now: datetime | None = None) -> list[dict]:
    """近 N 小时上过榜的财经话题：最新热度、峰值、最新名次和趋势（升温/降温/新上榜/已下榜）。"""
    now = now or datetime.now()
    cutoff = (now - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    with db.connect() as conn:
        latest_cap = conn.execute("SELECT MAX(captured_at) FROM toutiao_hot_snapshots").fetchone()[0]
        rows = conn.execute(
            "SELECT * FROM toutiao_hot_snapshots WHERE kept = 1 AND captured_at >= ? ORDER BY captured_at ASC",
            (cutoff,),
        ).fetchall()
    by_cluster: dict[str, list] = {}
    for r in rows:
        by_cluster.setdefault(r["cluster_id"], []).append(r)
    first_cap = rows[0]["captured_at"] if rows else ""
    out = []
    for cid, snaps in by_cluster.items():
        last = snaps[-1]
        on_board = last["captured_at"] == latest_cap
        if not on_board:
            trend = "已下榜"
        elif len(snaps) == 1:
            # 窗口内第一次抓取就在榜上的，无从判断是不是刚上榜
            trend = "" if snaps[0]["captured_at"] == first_cap else "新上榜"
        else:
            prev = snaps[-2]["hot_value"] or 1
            ratio = last["hot_value"] / prev
            trend = "升温" if ratio >= 1.2 else "降温" if ratio <= 0.8 else "持平"
        out.append(
            {
                "cluster_id": cid,
                "title": last["title"],
                "hot_value": int(last["hot_value"]),
                "peak": max(int(s["hot_value"]) for s in snaps),
                "rank": int(last["rank"]),
                "subfield": last["subfield"],
                "trend": trend,
                "on_board": on_board,
                "hot_topic_id": last["hot_topic_id"],
                "first_seen": snaps[0]["captured_at"],
            }
        )
    out.sort(key=lambda x: (not x["on_board"], -x["hot_value"]))
    return out


def heat_for_topic(topic: dict, heat: list[dict]) -> dict | None:
    from finance_workbench.services import today_service

    tid = int(topic.get("id") or 0)
    for h in heat:
        if h["hot_topic_id"] == tid or today_service.same_story(h["title"], topic.get("title", "")):
            return h
    return None


def heat_bonus(h: dict | None) -> float:
    """热度换算成排序加分：十万级 10 分，百万级 30 分，千万级 50 分；已下榜减半。在榜话题整体排在前面由 ranked_topics 保证。"""
    if not h:
        return 0.0
    bonus = 10 + max(0.0, min(40.0, 20 * math.log10(max(h["hot_value"], 1) / 1e5)))
    if h["trend"] == "升温":
        bonus += 4
    if not h["on_board"]:
        bonus /= 2
    return round(bonus, 1)


def format_heat(value: int) -> str:
    return f"{value / 1e4:.0f}万" if value >= 1e4 else str(value)


def subfield_stats(*, days: int = 7, now: datetime | None = None) -> dict:
    """按子领域统计上榜情况。每个话题只按其峰值热度计一次。"""
    now = now or datetime.now()
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT cluster_id, title, subfield, MAX(hot_value) AS peak, MIN(captured_at) AS first_seen "
            "FROM toutiao_hot_snapshots WHERE kept = 1 AND captured_at >= ? GROUP BY cluster_id",
            (cutoff,),
        ).fetchall()
        meta = conn.execute(
            "SELECT COUNT(DISTINCT captured_at), COUNT(DISTINCT substr(captured_at, 1, 10)), "
            "COUNT(DISTINCT CASE WHEN kept = 0 AND drop_reason = '企业/人物动态' THEN cluster_id END) "
            "FROM toutiao_hot_snapshots WHERE captured_at >= ?",
            (cutoff,),
        ).fetchone()
    groups: dict[str, list] = {}
    for r in rows:
        groups.setdefault(r["subfield"] or "其他财经", []).append(r)
    table = []
    for name, items in groups.items():
        items.sort(key=lambda r: -r["peak"])
        peaks = [int(r["peak"]) for r in items]
        table.append(
            {
                "子领域": name,
                "上榜话题数": len(items),
                "峰值热度合计": sum(peaks),
                "平均峰值热度": int(sum(peaks) / len(peaks)),
                "代表话题": "；".join(r["title"] for r in items[:3]),
            }
        )
    table.sort(key=lambda x: -x["峰值热度合计"])
    return {"rows": table, "captures": int(meta[0] or 0), "days_covered": int(meta[1] or 0), "gossip_dropped": int(meta[2] or 0)}


def dropped_today(*, now: datetime | None = None) -> list[str]:
    day = (now or datetime.now()).strftime("%Y-%m-%d")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT title, MAX(hot_value) AS peak FROM toutiao_hot_snapshots "
            "WHERE drop_reason = '企业/人物动态' AND substr(captured_at, 1, 10) = ? GROUP BY cluster_id ORDER BY peak DESC",
            (day,),
        ).fetchall()
    return [r["title"] for r in rows]


def capture_if_due(*, now: datetime | None = None) -> CaptureResult | None:
    last = last_capture_at()
    if last is not None and (now or datetime.now()) - last < CAPTURE_INTERVAL - timedelta(minutes=5):
        return None
    return capture(now=now)


_BG_LOCK = threading.Lock()
_BG_STARTED = False


def start_background_capture() -> None:
    """应用运行期间每小时抓一次热榜（关掉应用就不抓）。同一进程只启动一次。"""
    global _BG_STARTED
    with _BG_LOCK:
        if _BG_STARTED:
            return
        _BG_STARTED = True

    def _loop() -> None:
        while True:
            try:
                capture_if_due()
            except Exception:  # noqa: BLE001
                logger.exception("toutiao hot board background capture failed")
            time.sleep(600)

    threading.Thread(target=_loop, name="toutiao-hot-board", daemon=True).start()
