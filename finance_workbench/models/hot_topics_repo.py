"""财经热点雷达数据访问：hot_topics 与 topic_analysis。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from finance_workbench import db
from finance_workbench.services import dedup

TIME_RANGES = {
    "latest": ("最新", None),
    "today": ("今日", 0),
    "3d": ("近三天", 3),
    "7d": ("近七天", 7),
}

CONTENT_STATUS_LABELS = {
    "not_fetched": "未获取正文",
    "fetched": "已获取正文",
    "manual": "手动录入正文",
    "unavailable": "正文无法获取",
}

ORIGIN_LABELS = {
    "manual": "用户手动添加",
    "rss": "RSS 公开订阅",
    "html": "公开网页热榜",
    "search_api": "搜索 API",
    "legacy_news": "原新闻采集库",
}

_EFFECTIVE_TIME = "COALESCE(NULLIF(published_at, ''), collected_at)"
_JSON_FIELDS = ("industries", "keywords", "related_links", "industry_chains", "writing_angles")


class HotTopicError(ValueError):
    pass


def url_hash(url: str) -> str:
    norm = (url or "").strip().rstrip("/").lower()
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16] if norm else ""


def normalize_time(value: str) -> str:
    """统一为 YYYY-MM-DD HH:MM:SS；无法确认的时间返回空字符串（界面显示"未知"，不臆造）。"""
    value = (value or "").strip()
    if not value:
        return ""
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y/%m/%d"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(value)
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, IndexError):
        return ""


def _loads(value, default):
    try:
        return json.loads(value) if value else default
    except (TypeError, json.JSONDecodeError):
        return default


def _row(row) -> dict:
    item = dict(row)
    for key in _JSON_FIELDS:
        if key in item:
            item[key] = _loads(item[key], [])
    return item


def _dumps(value) -> str:
    return json.dumps(list(value or []), ensure_ascii=False)


def create_hot_topic(
    *,
    title: str,
    summary: str = "",
    source_name: str = "",
    source_url: str = "",
    published_at: str = "",
    event_time: str = "",
    industries: list[str] | None = None,
    keywords: list[str] | None = None,
    raw_content: str = "",
    content_status: str = "",
    origin: str = "manual",
    source_category: str = "",
    source_registry_id: int | None = None,
    news_item_id: int | None = None,
    is_user_added: bool = False,
    user_note: str = "",
    dedup_window: int = 300,
) -> tuple[int, bool]:
    """新增热点并去重。返回 (热点 id, 是否新建)；重复时把新来源链接合并到已有条目。"""
    title = (title or "").strip()
    if not title:
        raise HotTopicError("热点标题不能为空")
    source_url = (source_url or "").strip()
    now = db.now_str()
    u_hash = url_hash(source_url)
    t_hash = dedup.title_hash(title)
    with db.connect() as conn:
        existing = None
        if u_hash:
            existing = conn.execute("SELECT * FROM hot_topics WHERE url_hash = ? LIMIT 1", (u_hash,)).fetchone()
        if existing is None:
            existing = conn.execute("SELECT * FROM hot_topics WHERE title_hash = ? LIMIT 1", (t_hash,)).fetchone()
        if existing is None:
            recent = conn.execute(
                "SELECT id, title, summary, source_url, status FROM hot_topics ORDER BY id DESC LIMIT ?",
                (dedup_window,),
            ).fetchall()
            match = dedup.find_duplicate(
                {"title": title, "summary": summary, "source_url": source_url},
                [dict(r) for r in recent if r["status"] != "duplicate"],
            )
            if match:
                existing = conn.execute("SELECT * FROM hot_topics WHERE id = ?", (match["id"],)).fetchone()
        if existing is not None:
            links = _loads(existing["related_links"], [])
            known = {url_hash(existing["source_url"])} | {url_hash(l.get("url", "")) for l in links}
            if source_url and u_hash not in known:
                links.append({"source_name": source_name, "url": source_url, "title": title, "collected_at": now})
                conn.execute(
                    "UPDATE hot_topics SET related_links = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(links, ensure_ascii=False), now, existing["id"]),
                )
            return int(existing["id"]), False

        status = content_status or ("manual" if raw_content and origin == "manual" else ("fetched" if raw_content else "not_fetched"))
        cur = conn.execute(
            "INSERT INTO hot_topics (news_item_id, title, summary, source_name, source_url, event_time, published_at, "
            "collected_at, focus_sector, industries, keywords, raw_content, content_status, origin, source_category, "
            "source_registry_id, url_hash, title_hash, is_user_added, user_note, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (
                news_item_id,
                title,
                (summary or "").strip(),
                (source_name or "").strip(),
                source_url,
                normalize_time(event_time),
                normalize_time(published_at),
                now,
                (industries or [""])[0] if industries else "",
                _dumps(industries),
                _dumps(keywords),
                raw_content or "",
                status,
                origin,
                source_category,
                source_registry_id,
                u_hash,
                t_hash,
                1 if is_user_added else 0,
                user_note,
                now,
                now,
            ),
        )
        return int(cur.lastrowid), True


def get_hot_topic(topic_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM hot_topics WHERE id = ?", (topic_id,)).fetchone()
    return _row(row) if row else None


def _cutoff(days: int) -> str:
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=max(days - 1, 0) if days else 0)
    return start.strftime("%Y-%m-%d %H:%M:%S")


def _filters(
    *,
    time_range: str = "latest",
    industry: str = "",
    keyword: str = "",
    source_name: str = "",
    favorite_only: bool = False,
    unread_only: bool = False,
    analyzed: bool | None = None,
    include_archived: bool = False,
) -> tuple[str, list]:
    where, params = [], []
    if not include_archived:
        where.append("status != 'archived'")
    days = TIME_RANGES.get(time_range, ("", None))[1]
    if days is not None:
        where.append(f"{_EFFECTIVE_TIME} >= ?")
        params.append(_cutoff(days))
    if industry:
        where.append("(industries LIKE ? OR focus_sector = ?)")
        params.extend([f'%"{industry}"%', industry])
    if keyword:
        for kw in keyword.split():
            where.append("(title LIKE ? OR summary LIKE ? OR keywords LIKE ? OR raw_content LIKE ?)")
            like = f"%{kw}%"
            params.extend([like, like, like, like])
    if source_name:
        where.append("source_name = ?")
        params.append(source_name)
    if favorite_only:
        where.append("is_favorite = 1")
    if unread_only:
        where.append("is_read = 0")
    if analyzed is not None:
        where.append("is_analyzed = ?")
        params.append(1 if analyzed else 0)
    return (" WHERE " + " AND ".join(where)) if where else "", params


def list_hot_topics(*, limit: int = 20, offset: int = 0, **filters) -> tuple[list[dict], int]:
    where, params = _filters(**filters)
    with db.connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM hot_topics{where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM hot_topics{where} ORDER BY {_EFFECTIVE_TIME} DESC, id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return [_row(r) for r in rows], int(total)


def list_source_names() -> list[str]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT source_name FROM hot_topics WHERE source_name != '' ORDER BY source_name"
        ).fetchall()
    return [r[0] for r in rows]


def radar_stats() -> dict:
    today = _cutoff(0)
    with db.connect() as conn:
        row = conn.execute(
            f"SELECT COUNT(*) AS total, "
            f"SUM(CASE WHEN {_EFFECTIVE_TIME} >= ? THEN 1 ELSE 0 END) AS today, "
            "SUM(CASE WHEN is_read = 0 THEN 1 ELSE 0 END) AS unread, "
            "SUM(is_favorite) AS favorites, SUM(is_analyzed) AS analyzed "
            "FROM hot_topics WHERE status != 'archived'",
            (today,),
        ).fetchone()
    return {k: int(row[k] or 0) for k in ("total", "today", "unread", "favorites", "analyzed")}


def _set_flag(ids: list[int], column: str, value: int) -> int:
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    with db.connect() as conn:
        cur = conn.execute(
            f"UPDATE hot_topics SET {column} = ?, updated_at = ? WHERE id IN ({marks})",
            [value, db.now_str(), *ids],
        )
        return cur.rowcount


def set_favorite(ids: list[int], favorite: bool = True) -> int:
    return _set_flag(ids, "is_favorite", 1 if favorite else 0)


def mark_read(ids: list[int], read: bool = True) -> int:
    return _set_flag(ids, "is_read", 1 if read else 0)


def archive_topics(ids: list[int]) -> int:
    ids = [int(i) for i in ids]
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    with db.connect() as conn:
        return conn.execute(
            f"UPDATE hot_topics SET status = 'archived', updated_at = ? WHERE id IN ({marks})",
            [db.now_str(), *ids],
        ).rowcount


def delete_user_added(ids: list[int]) -> tuple[int, int]:
    """只删除用户手动添加的热点；返回 (删除数, 因非手动添加而跳过的数)。"""
    ids = [int(i) for i in ids]
    if not ids:
        return 0, 0
    marks = ",".join("?" * len(ids))
    with db.connect(foreign_keys=True) as conn:
        deletable = [
            r[0]
            for r in conn.execute(
                f"SELECT id FROM hot_topics WHERE id IN ({marks}) AND is_user_added = 1", ids
            ).fetchall()
        ]
        if deletable:
            dm = ",".join("?" * len(deletable))
            conn.execute(f"DELETE FROM research_tags WHERE entity_type = 'hot_topic' AND entity_id IN ({dm})", deletable)
            conn.execute(f"DELETE FROM hot_topics WHERE id IN ({dm})", deletable)
    return len(deletable), len(ids) - len(deletable)


def update_topic(topic_id: int, **fields) -> None:
    allowed = {"title", "summary", "event_time", "published_at", "industries", "keywords", "user_note", "source_name", "source_url"}
    sets, params = [], []
    for key, value in fields.items():
        if key not in allowed:
            raise HotTopicError(f"不允许修改字段：{key}")
        if key in ("industries", "keywords"):
            value = _dumps(value)
            if key == "industries":
                sets.append("focus_sector = ?")
                params.append((fields["industries"] or [""])[0] if fields["industries"] else "")
        elif key in ("event_time", "published_at"):
            value = normalize_time(value)
        elif key == "title" and not (value or "").strip():
            raise HotTopicError("热点标题不能为空")
        sets.append(f"{key} = ?")
        params.append(value)
    if not sets:
        return
    sets.append("updated_at = ?")
    params.extend([db.now_str(), topic_id])
    with db.connect() as conn:
        conn.execute(f"UPDATE hot_topics SET {', '.join(sets)} WHERE id = ?", params)


def set_content(topic_id: int, *, raw_content: str, content_status: str, fetch_error: str = "") -> None:
    if content_status not in CONTENT_STATUS_LABELS:
        raise HotTopicError(f"未知正文状态：{content_status}")
    with db.connect() as conn:
        if content_status == "unavailable":
            # 获取失败不清空已有正文
            conn.execute(
                "UPDATE hot_topics SET content_status = CASE WHEN raw_content = '' THEN 'unavailable' ELSE content_status END, "
                "fetch_error = ?, updated_at = ? WHERE id = ?",
                (fetch_error, db.now_str(), topic_id),
            )
        else:
            conn.execute(
                "UPDATE hot_topics SET raw_content = ?, content_status = ?, fetch_error = '', updated_at = ? WHERE id = ?",
                (raw_content, content_status, db.now_str(), topic_id),
            )


def set_converted(topic_id: int, legacy_topic_id: int) -> None:
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE hot_topics SET converted_topic_id = ?, converted_at = ?, updated_at = ? WHERE id = ?",
            (legacy_topic_id, now, now, topic_id),
        )


# ---------------- topic_analysis ----------------


def _analysis_row(row) -> dict:
    item = dict(row)
    item["result"] = _loads(item.get("result_json"), {})
    return item


def start_analysis(topic_id: int, *, task_type: str, prompt_name: str, prompt_version: str, input_chars: int, input_truncated: bool) -> int:
    now = db.now_str()
    with db.connect() as conn:
        version = conn.execute(
            "SELECT COALESCE(MAX(version_no), 0) + 1 FROM topic_analysis WHERE hot_topic_id = ?", (topic_id,)
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO topic_analysis (hot_topic_id, version_no, task_type, prompt_name, prompt_version, status, "
            "input_chars, input_truncated, started_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)",
            (topic_id, version, task_type, prompt_name, prompt_version, input_chars, 1 if input_truncated else 0, now, now, now),
        )
        return int(cur.lastrowid)


def finish_analysis(
    analysis_id: int,
    *,
    status: str,
    result: dict | None = None,
    raw_response: str = "",
    provider_name: str = "",
    model_name: str = "",
    error_message: str = "",
) -> None:
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE topic_analysis SET status = ?, result_json = ?, raw_response = ?, provider_name = ?, model_name = ?, "
            "error_message = ?, finished_at = ?, updated_at = ? WHERE id = ?",
            (
                status,
                json.dumps(result or {}, ensure_ascii=False),
                raw_response[:60000],
                provider_name,
                model_name,
                error_message[:2000],
                now,
                now,
                analysis_id,
            ),
        )
        if status in ("success", "partial"):
            topic_id = conn.execute("SELECT hot_topic_id FROM topic_analysis WHERE id = ?", (analysis_id,)).fetchone()[0]
            conn.execute("UPDATE hot_topics SET is_analyzed = 1, updated_at = ? WHERE id = ?", (now, topic_id))


def list_analyses(topic_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM topic_analysis WHERE hot_topic_id = ? ORDER BY version_no DESC", (topic_id,)
        ).fetchall()
    return [_analysis_row(r) for r in rows]


def get_analysis(analysis_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM topic_analysis WHERE id = ?", (analysis_id,)).fetchone()
    return _analysis_row(row) if row else None
