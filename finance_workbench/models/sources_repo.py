"""信息源注册表（source_registry）与抓取/搜索日志（source_fetch_logs）。"""

from __future__ import annotations

import json

from finance_workbench import db

SOURCE_CATEGORIES = (
    "财经新闻搜索",
    "财经媒体公开资讯",
    "政策与政府公开信息",
    "上市公司公告",
    "行业资讯",
    "用户手动导入",
)

ADAPTER_LABELS = {
    "rss": "RSS / Atom 订阅",
    "html": "公开网页热榜（链接列表）",
    "sina_finance_roll": "新浪财经滚动新闻（公开 JSON）",
    "bocha": "博查 Web Search API",
    "tavily": "Tavily Search API",
    "brave_news": "Brave News Search API",
}

FEED_ADAPTERS = ("rss", "html", "sina_finance_roll")

RECOMMENDED_FINANCE_SOURCES: tuple[dict, ...] = (
    {
        "name": "中新网财经",
        "url": "https://www.chinanews.com.cn/rss/finance.xml",
        "adapter_type": "rss",
        "source_category": "财经媒体公开资讯",
    },
    {
        "name": "新浪财经滚动",
        "url": "https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516&k=&num=50&page=1",
        "adapter_type": "sina_finance_roll",
        "source_category": "财经媒体公开资讯",
    },
)
SEARCH_ADAPTERS = ("bocha", "tavily", "brave_news")


class SourceError(ValueError):
    pass


def _row(row) -> dict:
    item = dict(row)
    try:
        item["config"] = json.loads(item.get("config_json") or "{}")
    except json.JSONDecodeError:
        item["config"] = {}
    item["adapter_type"] = item.get("adapter_type") or item.get("source_type") or ""
    return item


def list_sources(*, enabled_only: bool = False, adapter_types: tuple[str, ...] | None = None) -> list[dict]:
    sql, params = "SELECT * FROM source_registry", []
    where = []
    if enabled_only:
        where.append("enabled = 1")
    if adapter_types:
        where.append(f"COALESCE(NULLIF(adapter_type, ''), source_type) IN ({','.join('?' * len(adapter_types))})")
        params.extend(adapter_types)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id"
    with db.connect() as conn:
        return [_row(r) for r in conn.execute(sql, params).fetchall()]


def get_source(source_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM source_registry WHERE id = ?", (source_id,)).fetchone()
    return _row(row) if row else None


def add_feed_source(
    *, name: str, url: str, adapter_type: str, source_category: str, default_industry: str = "", notes: str = ""
) -> int:
    name, url = (name or "").strip(), (url or "").strip()
    if not name:
        raise SourceError("来源名称不能为空")
    if not url.startswith(("http://", "https://")):
        raise SourceError("来源地址必须以 http:// 或 https:// 开头")
    if adapter_type not in FEED_ADAPTERS:
        raise SourceError("手动添加的来源只支持 RSS 或公开网页热榜；搜索 API 请在预置槽位中配置 Key")
    if source_category not in SOURCE_CATEGORIES:
        raise SourceError("未知的信息源类型")
    now = db.now_str()
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM source_registry WHERE url = ?", (url,)).fetchone():
            raise SourceError("该地址已存在")
        cur = conn.execute(
            "INSERT INTO source_registry (name, platform, url, source_type, sector_focus, access_method, reliability_grade, "
            "enabled, adapter_type, source_category, default_industry, notes, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 'public_http', 'B', 1, ?, ?, ?, ?, ?, ?)",
            (name, name, url, adapter_type, default_industry or "综合财经", adapter_type, source_category, default_industry, notes, now, now),
        )
        return int(cur.lastrowid)


def ensure_recommended_sources() -> int:
    """首次调用时补充推荐的公开财经源；只执行一次，用户之后删除或停用不会被重新加回。"""
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM app_meta WHERE key = 'recommended_finance_sources_v1'").fetchone():
            return 0
        existing = {r["url"] for r in conn.execute("SELECT url FROM source_registry").fetchall()}
    added = 0
    for spec in RECOMMENDED_FINANCE_SOURCES:
        if spec["url"] in existing:
            continue
        add_feed_source(**spec, notes="系统推荐的公开财经源")
        added += 1
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO app_meta (key, value) VALUES ('recommended_finance_sources_v1', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (db.now_str(),),
        )
    return added


def update_source(source_id: int, **fields) -> None:
    allowed = {"name", "url", "enabled", "source_category", "default_industry", "notes", "config_json"}
    sets, params = [], []
    for key, value in fields.items():
        if key not in allowed:
            raise SourceError(f"不允许修改字段：{key}")
        if key == "enabled":
            value = 1 if value else 0
        sets.append(f"{key} = ?")
        params.append(value)
    if not sets:
        return
    sets.append("updated_at = ?")
    params.extend([db.now_str(), source_id])
    with db.connect() as conn:
        conn.execute(f"UPDATE source_registry SET {', '.join(sets)} WHERE id = ?", params)


def delete_source(source_id: int) -> None:
    """只允许删除用户自建的订阅源；原有迁移来源与搜索 API 槽位只能停用。"""
    src = get_source(source_id)
    if src is None:
        raise SourceError("来源不存在")
    if src.get("legacy_source_id") or src["adapter_type"] in SEARCH_ADAPTERS:
        raise SourceError("原有来源和搜索 API 槽位不能删除，可以停用")
    with db.connect() as conn:
        conn.execute("DELETE FROM source_registry WHERE id = ?", (source_id,))


def record_status(source_id: int | None, status_text: str, *, fetched: bool = False) -> None:
    if not source_id:
        return
    now = db.now_str()
    with db.connect() as conn:
        if fetched:
            conn.execute(
                "UPDATE source_registry SET last_status = ?, last_fetched_at = ?, updated_at = ? WHERE id = ?",
                (status_text[:300], now, now, source_id),
            )
        else:
            conn.execute(
                "UPDATE source_registry SET last_status = ?, updated_at = ? WHERE id = ?",
                (status_text[:300], now, source_id),
            )


def log_fetch(
    *,
    source_id: int | None,
    source_name: str,
    action: str,
    status: str,
    query: str = "",
    items_found: int = 0,
    items_new: int = 0,
    error_message: str = "",
) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO source_fetch_logs (source_registry_id, source_name, action, query, status, items_found, "
            "items_new, error_message, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (source_id, source_name, action, query, status, items_found, items_new, error_message[:500], db.now_str()),
        )


def list_fetch_logs(limit: int = 50) -> list[dict]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM source_fetch_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()]
