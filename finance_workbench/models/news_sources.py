"""新闻来源仓储：添加、修改、删除、启停、最近采集时间。"""

from __future__ import annotations

from typing import Any

from finance_workbench import db

SOURCE_TYPES = {
    "rss": "RSS / Atom 订阅",
    "html": "公开网页（链接列表）",
}

SITE_CATEGORIES = [
    "财经媒体",
    "热搜聚合",
    "政府及监管",
    "交易所",
    "上市公司公告",
    "行业网站",
    "其他",
]

# 推荐来源目录（界面中可一键添加；不自动全部启用）
RECOMMENDED_SOURCES = [
    {
        "name": "华尔街见闻",
        "url": "https://dedicated.wallstreetcn.com/rss.xml",
        "source_type": "rss",
        "site_category": "财经媒体",
    },
    {
        "name": "划水摸鱼",
        "url": "https://huashuimoyu.com/",
        "source_type": "html",
        "site_category": "热搜聚合",
    },
    {
        "name": "中国证监会",
        "url": "https://www.csrc.gov.cn/",
        "source_type": "html",
        "site_category": "政府及监管",
    },
    {
        "name": "上海证券交易所",
        "url": "https://www.sse.com.cn/",
        "source_type": "html",
        "site_category": "交易所",
    },
    {
        "name": "深圳证券交易所",
        "url": "https://www.szse.cn/",
        "source_type": "html",
        "site_category": "交易所",
    },
    {
        "name": "巨潮资讯网",
        "url": "http://www.cninfo.com.cn/",
        "source_type": "html",
        "site_category": "上市公司公告",
    },
    {
        "name": "东方财富网",
        "url": "https://www.eastmoney.com/",
        "source_type": "html",
        "site_category": "财经媒体",
    },
    {
        "name": "证券时报网",
        "url": "https://www.stcn.com/",
        "source_type": "html",
        "site_category": "财经媒体",
    },
]

EDITABLE_FIELDS = ("name", "url", "source_type", "site_category", "enabled")


def _validate_url(url: str) -> str:
    cleaned = (url or "").strip()
    if not cleaned.startswith(("http://", "https://")):
        raise ValueError("来源地址需以 http:// 或 https:// 开头")
    return cleaned


def _validate(name: str, url: str, source_type: str, site_category: str) -> tuple[str, str, str, str]:
    name = (name or "").strip()
    if not name:
        raise ValueError("来源名称不能为空")
    url = _validate_url(url)
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"不支持的来源类型：{source_type}")
    if site_category not in SITE_CATEGORIES:
        raise ValueError(f"不支持的来源分类：{site_category}")
    return name, url, source_type, site_category


def create_source(
    name: str,
    url: str,
    source_type: str = "rss",
    site_category: str = "财经媒体",
    enabled: bool = True,
) -> int:
    name, url, source_type, site_category = _validate(name, url, source_type, site_category)
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO news_sources (name, url, source_type, site_category, enabled, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, url, source_type, site_category, 1 if enabled else 0, now, now),
        )
        return int(cur.lastrowid)


def update_source(source_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    existing = get_source(source_id)
    if existing is None:
        return False
    if not fields:
        return True
    merged = {
        "name": existing["name"],
        "url": existing["url"],
        "source_type": existing["source_type"],
        "site_category": existing["site_category"],
    }
    merged.update({key: value for key, value in fields.items() if key in merged})
    name, url, source_type, site_category = _validate(
        merged["name"], merged["url"], merged["source_type"], merged["site_category"]
    )
    assignments = ["name = ?", "url = ?", "source_type = ?", "site_category = ?", "updated_at = ?"]
    values: list[Any] = [name, url, source_type, site_category, db.now_str()]
    if "enabled" in fields:
        assignments.append("enabled = ?")
        values.append(1 if fields["enabled"] else 0)
    values.append(source_id)
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE news_sources SET {', '.join(assignments)} WHERE id = ?", values)
        return cur.rowcount > 0


def set_enabled(source_id: int, enabled: bool) -> bool:
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE news_sources SET enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, db.now_str(), source_id),
        )
        return cur.rowcount > 0


def touch_source(source_id: int, status_text: str) -> None:
    """记录最近采集时间与采集结果。"""
    with db.connect() as conn:
        conn.execute(
            "UPDATE news_sources SET last_fetched_at = ?, last_status = ? WHERE id = ?",
            (db.now_str(), (status_text or "")[:500], source_id),
        )


def get_source(source_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM news_sources WHERE id = ?", (source_id,)).fetchone()
        return dict(row) if row else None


def list_sources(enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM news_sources"
    if enabled_only:
        sql += " WHERE enabled = 1"
    sql += " ORDER BY id ASC"
    with db.connect() as conn:
        rows = conn.execute(sql).fetchall()
        return [dict(row) for row in rows]


def find_source_by_url(url: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM news_sources WHERE url = ?", ((url or "").strip(),)).fetchone()
        return dict(row) if row else None


def count_sources() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM news_sources").fetchone()[0])


def delete_source(source_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM news_sources WHERE id = ?", (source_id,))
        return cur.rowcount > 0
