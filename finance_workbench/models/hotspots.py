"""热点仓储：保存热点标题、来源链接、发布时间和摘要。"""

from __future__ import annotations

from typing import Any

from finance_workbench import db

EDITABLE_FIELDS = ("title", "source_url", "published_at", "summary")


def _validate_title(title: str) -> str:
    cleaned = (title or "").strip()
    if not cleaned:
        raise ValueError("热点标题不能为空")
    return cleaned


def create_hotspot(
    title: str,
    source_url: str = "",
    published_at: str = "",
    summary: str = "",
) -> int:
    title = _validate_title(title)
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO hotspots (title, source_url, published_at, summary, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (title, (source_url or "").strip(), (published_at or "").strip(), (summary or "").strip(), now),
        )
        return int(cur.lastrowid)


def update_hotspot(hotspot_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _validate_title(fields["title"])
    if not fields:
        return get_hotspot(hotspot_id) is not None
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [hotspot_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE hotspots SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_hotspot(hotspot_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM hotspots WHERE id = ?", (hotspot_id,)).fetchone()
        return dict(row) if row else None


def list_hotspots(keyword: str = "") -> list[dict]:
    sql = "SELECT * FROM hotspots"
    params: list[Any] = []
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " WHERE title LIKE ? OR summary LIKE ? OR source_url LIKE ?"
        params.extend([like, like, like])
    sql += " ORDER BY created_at DESC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]


def count_hotspots() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM hotspots").fetchone()[0])


def delete_hotspot(hotspot_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM hotspots WHERE id = ?", (hotspot_id,))
        return cur.rowcount > 0
