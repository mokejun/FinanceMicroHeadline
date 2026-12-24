"""文章搜索结果（article_search_results）：与正文获取分离，可以只保存搜索结果和链接。"""

from __future__ import annotations

from finance_workbench import db

STATUS_LABELS = {"new": "未处理", "saved": "已存入资料库", "ignored": "已忽略"}


def upsert_result(
    *,
    query: str,
    industry: str,
    source_registry_id: int | None,
    source_name: str,
    adapter_type: str,
    title: str,
    url: str,
    snippet: str,
    site_name: str,
    published_at: str,
) -> tuple[int, bool]:
    """按链接去重：已存在则刷新搜索时间并返回 (id, False)。"""
    now = db.now_str()
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM article_search_results WHERE url = ? LIMIT 1", (url,)).fetchone()
        if row:
            conn.execute(
                "UPDATE article_search_results SET searched_at = ?, query = ?, updated_at = ? WHERE id = ?",
                (now, query, now, row["id"]),
            )
            return int(row["id"]), False
        cur = conn.execute(
            "INSERT INTO article_search_results (source_registry_id, query, industry, source_name, adapter_type, title, url, "
            "snippet, site_name, published_at, searched_at, status, source, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)",
            (
                source_registry_id, query, industry, source_name, adapter_type, title, url, snippet[:2000], site_name,
                published_at, now, "search_api" if adapter_type not in ("rss", "html") else adapter_type, now, now,
            ),
        )
        return int(cur.lastrowid), True


def list_results(*, status: str = "", query: str = "", limit: int = 20, offset: int = 0) -> tuple[list[dict], int]:
    where, params = [], []
    if status:
        where.append("status = ?")
        params.append(status)
    if query:
        where.append("(title LIKE ? OR snippet LIKE ? OR query LIKE ?)")
        params.extend([f"%{query}%"] * 3)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with db.connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM article_search_results{clause}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM article_search_results{clause} ORDER BY searched_at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return [dict(r) for r in rows], int(total)


def get_result(result_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_search_results WHERE id = ?", (result_id,)).fetchone()
    return dict(row) if row else None


def set_status(result_id: int, status: str, *, saved_article_id: int | None = None) -> None:
    if status not in STATUS_LABELS:
        raise ValueError("未知状态")
    with db.connect() as conn:
        conn.execute(
            "UPDATE article_search_results SET status = ?, saved_article_id = COALESCE(?, saved_article_id), updated_at = ? WHERE id = ?",
            (status, saved_article_id, db.now_str(), result_id),
        )
