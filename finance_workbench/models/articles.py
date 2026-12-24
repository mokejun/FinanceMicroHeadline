"""文章仓储：微头条文章的创建、编辑、保存与读取。"""

from __future__ import annotations

from typing import Any

from finance_workbench import db

VALID_STATUSES = ("draft", "published")
STATUS_LABELS = {"draft": "草稿", "published": "已发布"}


def _validate_title(title: str) -> str:
    cleaned = (title or "").strip()
    if not cleaned:
        raise ValueError("文章标题不能为空")
    return cleaned


def _validate_status(status: str) -> str:
    if status not in VALID_STATUSES:
        raise ValueError(f"无效的文章状态：{status}")
    return status


def create_article(
    title: str,
    content: str = "",
    status: str = "draft",
    tags: str = "",
    source_url: str = "",
) -> int:
    title = _validate_title(title)
    status = _validate_status(status)
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO articles (title, content, status, tags, source_url, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (title, content or "", status, (tags or "").strip(), (source_url or "").strip(), now, now),
        )
        return int(cur.lastrowid)


def update_article(article_id: int, **fields: Any) -> bool:
    allowed = {"title", "content", "status", "tags", "source_url"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _validate_title(fields["title"])
    if "status" in fields:
        fields["status"] = _validate_status(fields["status"])
    if not fields:
        return get_article(article_id) is not None
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [article_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE articles SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_article(article_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
        return dict(row) if row else None


def list_articles(keyword: str = "", status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM articles WHERE 1=1"
    params: list[Any] = []
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (title LIKE ? OR content LIKE ? OR tags LIKE ?)"
        params.extend([like, like, like])
    if status:
        sql += " AND status = ?"
        params.append(_validate_status(status))
    sql += " ORDER BY updated_at DESC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]


def count_articles() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0])


def delete_article(article_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM articles WHERE id = ?", (article_id,))
        return cur.rowcount > 0
