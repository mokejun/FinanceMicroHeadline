"""今日选题：按需自动刷新公开财经源和头条热榜，在榜财经话题优先，其余按写作价值排序（纯本地规则，不调用 AI）。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from finance_workbench import db
from finance_workbench.logging_utils import get_logger
from finance_workbench.models import hot_topics_repo, sources_repo
from finance_workbench.services import dedup, radar_service, toutiao_hot_service

logger = get_logger(__name__)

REFRESH_META_KEY = "today_last_auto_refresh"
AUTO_REFRESH_INTERVAL = timedelta(hours=2)

POLICY_MACRO_WORDS: tuple[str, ...] = (
    "国务院", "央行", "人民银行", "发改委", "证监会", "财政部", "商务部", "工信部", "金融监管",
    "降准", "降息", "LPR", "利率", "PMI", "CPI", "PPI", "GDP", "社融", "关税", "出口", "进口",
    "规划", "政策", "新规", "通知", "意见", "补贴", "专项债", "国债", "汇率", "人民币",
)
INDUSTRY_SIGNAL_WORDS: tuple[str, ...] = (
    "产业", "产业链", "订单", "产能", "涨价", "降价", "突破", "首次", "创新高", "新高", "并购", "重组",
    "IPO", "上市", "财报", "业绩", "营收", "净利润", "扩产", "量产", "出货", "供应链", "国产替代",
    "AI", "芯片", "半导体", "新能源", "储能", "锂电", "光伏", "机器人", "汽车", "算力",
)
_BROKER_NOTE_RE = re.compile(r"维持.{0,6}评级|目标价|(买入|增持|中性|推荐|跑赢行业)评级|首次覆盖|给予.{0,6}评级")
_ROUNDUP_TITLE_RE = re.compile(
    r"隔夜要闻|外盘头条|财经早报|早间要闻|午间要闻|晚间要闻|[早晚]报[：:|｜_\s]|盘前必读|股海导航|公告与交易提示|昨夜今晨|一文读懂昨夜"
)


def is_roundup_topic(title: str, summary: str = "") -> bool:
    """判断是否为『隔夜要闻 / 外盘头条 / 早报 / 公告提示』等多条无关简讯拼盘帖。"""
    if _ROUNDUP_TITLE_RE.search(title or ""):
        return True
    if "全球财经媒体昨夜今晨共同关注的头条新闻主要有" in (summary or ""):
        return True
    return False


def last_refresh_at() -> datetime | None:
    with db.connect() as conn:
        row = conn.execute("SELECT value FROM app_meta WHERE key = ?", (REFRESH_META_KEY,)).fetchone()
    if not row:
        return None
    try:
        return datetime.strptime(row["value"], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _mark_refreshed() -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO app_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (REFRESH_META_KEY, db.now_str()),
        )


def needs_auto_refresh(now: datetime | None = None) -> bool:
    last = last_refresh_at()
    return last is None or (now or datetime.now()) - last >= AUTO_REFRESH_INTERVAL


def refresh_now(*, adapter_factory=None, hot_board_http_get=None) -> radar_service.RadarRunResult:
    """补齐推荐源后刷新全部已启用的公开订阅源，再抓一次头条热榜，并记录刷新时间。"""
    try:
        sources_repo.ensure_recommended_sources()
    except Exception as exc:  # noqa: BLE001
        logger.warning("ensure_recommended_sources failed: %s", exc)
    kwargs = {"adapter_factory": adapter_factory} if adapter_factory else {}
    result = radar_service.refresh_feeds(limit=50, **kwargs)
    hot = toutiao_hot_service.capture(http_get=hot_board_http_get) if hot_board_http_get else toutiao_hot_service.capture()
    if hot.error:
        result.errors.append((toutiao_hot_service.SOURCE_NAME, hot.error))
    else:
        result.notices.append(f"头条热榜 {hot.total} 条，其中财经话题 {len(hot.kept)} 条（过滤企业/人物动态 {len(hot.dropped_gossip)} 条）")
    _mark_refreshed()
    return result


def score_topic(topic: dict, *, now: datetime | None = None, heat: dict | None = None) -> tuple[float, list[str]]:
    """返回 (排序分, 理由标签)。分数只用于排序；``heat`` 是该话题在头条热榜上的公开热度（没上榜为 None）。"""
    title = topic.get("title", "") or ""
    summary = topic.get("summary", "") or ""
    text = f"{title} {summary}"
    score, reasons = 50.0, []
    if heat:
        score += toutiao_hot_service.heat_bonus(heat)
        reasons.append("头条热榜")
    if topic.get("origin") == toutiao_hot_service.ORIGIN and topic.get("content_status") not in ("fetched", "manual"):
        # 热榜只给标题；同一件事有新闻原文时让原文那条排在前面
        score -= 8
        reasons.append("只有标题")
    roundup = is_roundup_topic(title, summary)
    if roundup:
        # 汇总早报把十几条不相关标题拼在一起，不适合直接当单篇微头条选题，也不应靠堆关键词刷高分
        score -= 45
        reasons.append("汇总早报")
    if _BROKER_NOTE_RE.search(text):
        score -= 35
        reasons.append("券商评级简讯")
    if not roundup:
        policy_hits = [w for w in POLICY_MACRO_WORDS if w in text]
        if policy_hits:
            score += min(24, 8 * len(policy_hits))
            reasons.append("政策/宏观")
        industry_hits = [w for w in INDUSTRY_SIGNAL_WORDS if w in text]
        if industry_hits:
            score += min(18, 6 * len(industry_hits))
            reasons.append("产业动向")
        if topic.get("industries"):
            score += 6
        if re.search(r"\d", title):
            score += 4
    if topic.get("is_favorite"):
        score += 10
        reasons.append("已收藏")
    published = hot_topics_repo.normalize_time(topic.get("published_at") or "") or topic.get("collected_at") or ""
    try:
        age_h = ((now or datetime.now()) - datetime.strptime(published[:19], "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600
        score += 12 if age_h <= 6 else 6 if age_h <= 24 else 0 if age_h <= 72 else -15
    except ValueError:
        pass
    return round(score, 1), reasons


def _title_bigrams(title: str) -> set[str]:
    clean = re.sub(r"[^\u4e00-\u9fffA-Za-z]", "", title or "")
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def same_story(a: str, b: str) -> bool:
    """不同媒体对同一事件的标题措辞差异大，用字符二元组重合度（按较短标题归一）判断是否同一件事。"""
    if dedup.title_similarity(a, b) >= 0.6:
        return True
    ba, bb = _title_bigrams(a), _title_bigrams(b)
    if not ba or not bb:
        return False
    return len(ba & bb) / min(len(ba), len(bb)) >= 0.28


def ranked_topics(*, limit: int = 12, time_range: str = "3d", now: datetime | None = None) -> list[dict]:
    """取近期未归档热点排序：正在头条热榜上的在前，组内按分数；合并标题高度相似的重复条目。"""
    rows, _ = hot_topics_repo.list_hot_topics(limit=300, time_range=time_range)
    heat_list = toutiao_hot_service.current_heat(now=now)
    scored = []
    for t in rows:
        h = toutiao_hot_service.heat_for_topic(t, heat_list)
        s, reasons = score_topic(t, now=now, heat=h)
        scored.append({**t, "today_score": s, "today_reasons": reasons, "toutiao_heat": h})
    scored.sort(key=lambda x: (bool(x["toutiao_heat"] and x["toutiao_heat"]["on_board"]), x["today_score"]), reverse=True)
    picked: list[dict] = []
    for t in scored:
        if any(same_story(t["title"], p["title"]) for p in picked):
            continue
        picked.append(t)
        if len(picked) >= limit:
            break
    return picked


def latest_angles(topic_id: int) -> list[dict]:
    latest = next(
        (a for a in hot_topics_repo.list_analyses(topic_id) if a["status"] in ("success", "partial")), None
    )
    angles = ((latest or {}).get("result") or {}).get("writing_angles") or []
    return [a for a in angles if isinstance(a, dict) and (a.get("title") or a.get("core_view"))]
