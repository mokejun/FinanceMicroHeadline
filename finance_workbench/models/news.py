"""新闻信息仓储：news_items 与 news_keywords。"""

from __future__ import annotations

import json
from typing import Any

from finance_workbench import db

_JSON_FIELDS = ("companies", "industries", "keywords", "related_links")
_EDITABLE_FIELDS = (
    "title",
    "summary",
    "content",
    "source_name",
    "source_id",
    "source_url",
    "published_at",
    "category",
    "companies",
    "industries",
    "keywords",
    "related_links",
    "status",
    "duplicate_of",
    "title_hash",
    "risk_flag",
    "is_analyzed",
)


def _loads(value: Any) -> list:
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        data = json.loads(value)
        return data if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def _dumps(value: Any) -> str:
    if value is None:
        return "[]"
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return json.dumps(parsed, ensure_ascii=False)
        except ValueError:
            pass
        return json.dumps([value], ensure_ascii=False)
    return json.dumps(list(value), ensure_ascii=False)


def row_to_news(row: Any) -> dict:
    item = dict(row)
    for field in _JSON_FIELDS:
        item[field] = _loads(item.get(field))
    item["is_analyzed"] = int(item.get("is_analyzed") or 0)
    return item


def _validate_title(title: str) -> str:
    cleaned = (title or "").strip()
    if not cleaned:
        raise ValueError("新闻标题不能为空")
    return cleaned


def create_news_item(
    title: str,
    *,
    summary: str = "",
    content: str = "",
    source_name: str = "",
    source_id: int | None = None,
    source_url: str = "",
    published_at: str = "",
    fetched_at: str = "",
    category: str = "其他财经热点",
    companies: list | None = None,
    industries: list | None = None,
    keywords: list | None = None,
    related_links: list | None = None,
    status: str = "active",
    duplicate_of: int | None = None,
    title_hash: str = "",
    risk_flag: str = "",
    is_analyzed: int = 0,
) -> int:
    title = _validate_title(title)
    now = db.now_str()
    fetched_at = fetched_at or now
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO news_items (title, summary, content, source_name, source_id, source_url, published_at, "
            "fetched_at, category, companies, industries, keywords, related_links, status, duplicate_of, "
            "title_hash, risk_flag, is_analyzed, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                title,
                summary or "",
                content or "",
                (source_name or "").strip(),
                source_id,
                (source_url or "").strip(),
                (published_at or "").strip(),
                fetched_at,
                category or "其他财经热点",
                _dumps(companies),
                _dumps(industries),
                _dumps(keywords),
                _dumps(related_links),
                status,
                duplicate_of,
                title_hash or "",
                risk_flag or "",
                1 if is_analyzed else 0,
                now,
                now,
            ),
        )
        news_id = int(cur.lastrowid)
        _upsert_keywords(conn, _loads(_dumps(keywords)))
        return news_id


def _upsert_keywords(conn, keywords: list) -> None:
    now = db.now_str()
    for keyword in keywords:
        kw = str(keyword).strip()
        if kw:
            conn.execute(
                "INSERT OR IGNORE INTO news_keywords (keyword, created_at) VALUES (?, ?)",
                (kw, now),
            )


def update_news_item(news_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(_EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _validate_title(fields["title"])
    if not fields:
        return get_news_item(news_id) is not None
    for json_field in _JSON_FIELDS:
        if json_field in fields:
            fields[json_field] = _dumps(fields[json_field])
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [news_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE news_items SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_news_item(news_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM news_items WHERE id = ?", (news_id,)).fetchone()
        return row_to_news(row) if row else None


def _build_filters(
    keyword: str = "",
    category: str = "",
    source_id: int | None = None,
    source_name: str = "",
    analyzed: int | None = None,
    status: str | None = "active",
    date_from: str = "",
    date_to: str = "",
) -> tuple[str, list]:
    sql = "WHERE 1=1"
    params: list[Any] = []
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += (
            " AND (title LIKE ? OR summary LIKE ? OR content LIKE ?"
            " OR keywords LIKE ? OR companies LIKE ?)"
        )
        params.extend([like, like, like, like, like])
    if category and category.strip():
        sql += " AND category = ?"
        params.append(category.strip())
    if source_id is not None:
        sql += " AND source_id = ?"
        params.append(source_id)
    if source_name and source_name.strip():
        sql += " AND source_name = ?"
        params.append(source_name.strip())
    if analyzed is not None:
        sql += " AND is_analyzed = ?"
        params.append(1 if analyzed else 0)
    if status:
        if status == "all":
            pass
        elif status in ("active", "duplicate"):
            sql += " AND status = ?"
            params.append(status)
        else:
            raise ValueError(f"不支持的新闻状态：{status}")
    else:
        sql += " AND status = 'active'"
    if date_from and date_from.strip():
        sql += " AND substr(fetched_at, 1, 10) >= ?"
        params.append(date_from.strip())
    if date_to and date_to.strip():
        sql += " AND substr(fetched_at, 1, 10) <= ?"
        params.append(date_to.strip())
    return sql, params


def list_news(
    keyword: str = "",
    category: str = "",
    source_id: int | None = None,
    source_name: str = "",
    analyzed: int | None = None,
    status: str = "active",
    date_from: str = "",
    date_to: str = "",
    limit: int | None = None,
) -> list[dict]:
    where, params = _build_filters(
        keyword, category, source_id, source_name, analyzed, status, date_from, date_to
    )
    sql = f"SELECT * FROM news_items {where} ORDER BY fetched_at DESC, id DESC"
    if limit:
        sql += " LIMIT ?"
        params.append(int(limit))
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [row_to_news(row) for row in rows]


def count_news(
    keyword: str = "",
    category: str = "",
    source_id: int | None = None,
    source_name: str = "",
    analyzed: int | None = None,
    status: str = "active",
    date_from: str = "",
    date_to: str = "",
) -> int:
    where, params = _build_filters(
        keyword, category, source_id, source_name, analyzed, status, date_from, date_to
    )
    with db.connect() as conn:
        return int(conn.execute(f"SELECT COUNT(*) FROM news_items {where}", params).fetchone()[0])


def list_news_ids_for_analysis(limit: int | None = None) -> list[int]:
    sql = "SELECT id FROM news_items WHERE status = 'active' AND is_analyzed = 0 ORDER BY fetched_at DESC, id DESC"
    params: list[Any] = []
    if limit:
        sql += " LIMIT ?"
        params.append(int(limit))
    with db.connect() as conn:
        return [int(row["id"]) for row in conn.execute(sql, params).fetchall()]


def mark_analyzed(
    news_id: int,
    *,
    companies: list | None = None,
    industries: list | None = None,
    keywords: list | None = None,
    risk_flag: str | None = None,
) -> bool:
    fields: dict[str, Any] = {"is_analyzed": 1}
    if companies is not None:
        fields["companies"] = companies
    if industries is not None:
        fields["industries"] = industries
    if keywords is not None:
        fields["keywords"] = keywords
    if risk_flag is not None:
        fields["risk_flag"] = risk_flag
    return update_news_item(news_id, **fields)


def append_related_link(news_id: int, link: dict) -> bool:
    """向主条目的相关链接列表追加来源；相同 URL 不重复追加。"""
    item = get_news_item(news_id)
    if item is None:
        return False
    links = item["related_links"]
    url = (link.get("url") or "").strip()
    if not url or any((existing.get("url") or "").strip() == url for existing in links):
        return False
    links.append(
        {
            "url": url,
            "source": (link.get("source") or "").strip(),
            "title": (link.get("title") or "").strip(),
            "published_at": (link.get("published_at") or "").strip(),
        }
    )
    return update_news_item(news_id, related_links=links)


def merge_metadata_into_primary(primary_id: int, duplicate: dict) -> None:
    """把重复条目的来源链接合并到主条目，并取并集补充公司/行业/关键词。"""
    primary = get_news_item(primary_id)
    if primary is None:
        return
    if (duplicate.get("source_url") or "").strip():
        append_related_link(
            primary_id,
            {
                "url": duplicate["source_url"],
                "source": duplicate.get("source_name", ""),
                "title": duplicate.get("title", ""),
                "published_at": duplicate.get("published_at", ""),
            },
        )
    fields: dict[str, Any] = {}
    for field in ("companies", "industries", "keywords"):
        merged = list(dict.fromkeys(list(primary.get(field) or []) + list(duplicate.get(field) or [])))
        if merged != list(primary.get(field) or []):
            fields[field] = merged
    if fields:
        update_news_item(primary_id, **fields)


def count_new_today() -> int:
    with db.connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM news_items WHERE status = 'active' AND substr(fetched_at, 1, 10) = ?",
                (db.today_str(),),
            ).fetchone()[0]
        )


def count_pending_analysis() -> int:
    with db.connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM news_items WHERE status = 'active' AND is_analyzed = 0"
            ).fetchone()[0]
        )


def count_news_items() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM news_items").fetchone()[0])


def delete_news_item(news_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM news_items WHERE id = ?", (news_id,))
        return cur.rowcount > 0
