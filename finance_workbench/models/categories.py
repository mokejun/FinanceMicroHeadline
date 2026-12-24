"""新闻分类。"""

from __future__ import annotations

from finance_workbench import db


def list_categories() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM news_categories ORDER BY sort_order, id").fetchall()
        return [dict(row) for row in rows]


def category_names() -> list[str]:
    names = [row["name"] for row in list_categories()]
    return names or list(db.NEWS_CATEGORIES)
