"""资料研究仓储：research_tasks / research_sources / research_facts。"""

from __future__ import annotations

import json
from typing import Any

from finance_workbench import db

RESEARCH_STATUSES = {
    "pending": "待研究",
    "in_progress": "研究中",
    "completed": "已完成",
}

SOURCE_GRADES = {
    "A": "A级 · 官方/监管/交易所/公告",
    "B": "B级 · 权威财经媒体",
    "C": "C级 · 行业媒体/研究机构/协会",
    "D": "D级 · 社交/自媒体/传闻（仅作线索）",
}

COLLECTION_METHODS = {
    "link_fetch": "公开网页抓取",
    "link_only": "仅保存链接",
    "paste": "手动粘贴",
    "news": "已采集热点新闻",
}

FACT_TYPES = {
    "confirmed_fact": "已确认事实",
    "media_report": "媒体报道",
    "unverified": "尚待核实",
    "inference": "合理推断",
    "opinion": "作者观点",
}

_TASK_JSON_FIELDS = ("related_news_ids", "keywords", "open_questions", "research_risks", "suggested_companies")
_TASK_EDITABLE = (
    "topic_id",
    "title",
    "source_info",
    "related_news_ids",
    "research_theme",
    "keywords",
    "status",
    "user_note",
    "research_summary",
    "industry_chain",
    "open_questions",
    "research_risks",
    "research_gaps",
    "suggested_companies",
    "analysis_updated_at",
)

_SOURCE_JSON_FIELDS = (
    "key_facts",
    "companies",
    "industries",
    "related_data",
    "confirmed_facts",
    "media_reports",
    "unverified_info",
    "reasonable_inferences",
    "author_opinions",
)
_SOURCE_EDITABLE = (
    "title",
    "source_name",
    "source_grade",
    "url",
    "published_at",
    "collection_method",
    "news_id",
    "content",
    "summary",
    "key_facts",
    "companies",
    "industries",
    "related_data",
    "credibility_note",
    "confirmed_facts",
    "media_reports",
    "unverified_info",
    "reasonable_inferences",
    "author_opinions",
    "evidence_gap",
    "ai_analyzed",
    "ai_updated_at",
)


def _loads(value: Any, default):
    if isinstance(value, (list, dict)):
        return value
    if not value:
        return default
    try:
        data = json.loads(value)
        return data if isinstance(data, type(default)) else default
    except (TypeError, ValueError):
        return default


def _dumps(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _clean_url(url: str) -> str:
    cleaned = (url or "").strip()
    if cleaned and not cleaned.startswith(("http://", "https://")):
        raise ValueError("链接需以 http:// 或 https:// 开头")
    return cleaned


def _clean_title(title: str, label: str = "标题") -> str:
    cleaned = (title or "").strip()
    if not cleaned:
        raise ValueError(f"{label}不能为空")
    return cleaned


# ---------- 研究任务 ----------

def task_row(row: Any) -> dict:
    item = dict(row)
    for field in _TASK_JSON_FIELDS:
        item[field] = _loads(item.get(field), [])
    item["industry_chain"] = _loads(item.get("industry_chain"), {})
    return item


def create_task(
    title: str,
    *,
    topic_id: int | None = None,
    source_info: str = "",
    related_news_ids: list | None = None,
    research_theme: str = "",
    keywords: list | None = None,
    status: str = "pending",
    user_note: str = "",
) -> int:
    title = _clean_title(title, "研究任务名称")
    if status not in RESEARCH_STATUSES:
        raise ValueError(f"无效的研究状态：{status}")
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO research_tasks (topic_id, title, source_info, related_news_ids, research_theme, keywords, "
            "status, user_note, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                topic_id,
                title,
                (source_info or "").strip(),
                _dumps(related_news_ids or []),
                (research_theme or "").strip(),
                _dumps(keywords or []),
                status,
                (user_note or "").strip(),
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_task(task_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(_TASK_EDITABLE)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _clean_title(fields["title"], "研究任务名称")
    if "status" in fields and fields["status"] not in RESEARCH_STATUSES:
        raise ValueError(f"无效的研究状态：{fields['status']}")
    if not fields:
        return get_task(task_id) is not None
    for field in _TASK_JSON_FIELDS + ("industry_chain",):
        if field in fields:
            fields[field] = _dumps(fields[field] if fields[field] is not None else ([] if field in _TASK_JSON_FIELDS else {}))
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [task_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE research_tasks SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_task(task_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM research_tasks WHERE id = ?", (task_id,)).fetchone()
        return task_row(row) if row else None


def list_tasks(status: str | None = None, keyword: str = "") -> list[dict]:
    sql = "SELECT * FROM research_tasks WHERE 1=1"
    params: list[Any] = []
    if status:
        if status not in RESEARCH_STATUSES:
            raise ValueError(f"无效的研究状态：{status}")
        sql += " AND status = ?"
        params.append(status)
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (title LIKE ? OR research_theme LIKE ? OR user_note LIKE ? OR research_summary LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY updated_at DESC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [task_row(row) for row in rows]


def find_task_by_topic(topic_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM research_tasks WHERE topic_id = ? ORDER BY id DESC LIMIT 1", (topic_id,)
        ).fetchone()
        return task_row(row) if row else None


def count_tasks() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM research_tasks").fetchone()[0])


def delete_task(task_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM research_tasks WHERE id = ?", (task_id,))
        return cur.rowcount > 0


# ---------- 研究资料 ----------

def source_row(row: Any) -> dict:
    item = dict(row)
    for field in _SOURCE_JSON_FIELDS:
        item[field] = _loads(item.get(field), [])
    item["ai_analyzed"] = int(item.get("ai_analyzed") or 0)
    return item


def create_source(
    task_id: int,
    title: str,
    *,
    source_name: str = "",
    source_grade: str = "C",
    url: str = "",
    published_at: str = "",
    collection_method: str = "paste",
    news_id: int | None = None,
    content: str = "",
    summary: str = "",
    key_facts: list | None = None,
    companies: list | None = None,
    industries: list | None = None,
    related_data: list | None = None,
    credibility_note: str = "",
) -> int:
    if get_task(task_id) is None:
        raise ValueError(f"研究任务不存在：#{task_id}")
    title = _clean_title(title, "资料标题")
    if source_grade not in SOURCE_GRADES:
        raise ValueError(f"无效的来源等级：{source_grade}")
    if collection_method not in COLLECTION_METHODS:
        raise ValueError(f"无效的采集方式：{collection_method}")
    url = _clean_url(url)
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO research_sources (task_id, title, source_name, source_grade, url, published_at, "
            "collected_at, collection_method, news_id, content, summary, key_facts, companies, industries, "
            "related_data, credibility_note, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task_id,
                title,
                (source_name or "").strip(),
                source_grade,
                url,
                (published_at or "").strip(),  # 未知时间保持为空，不自动编造日期
                now,
                collection_method,
                news_id,
                content or "",
                (summary or "").strip(),
                _dumps(key_facts or []),
                _dumps(companies or []),
                _dumps(industries or []),
                _dumps(related_data or []),
                (credibility_note or "").strip(),
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_source(source_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(_SOURCE_EDITABLE)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _clean_title(fields["title"], "资料标题")
    if "source_grade" in fields and fields["source_grade"] not in SOURCE_GRADES:
        raise ValueError(f"无效的来源等级：{fields['source_grade']}")
    if "url" in fields:
        fields["url"] = _clean_url(fields["url"])
    if not fields:
        return get_source(source_id) is not None
    for field in _SOURCE_JSON_FIELDS:
        if field in fields:
            fields[field] = _dumps(fields[field] if fields[field] is not None else [])
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [source_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE research_sources SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_source(source_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM research_sources WHERE id = ?", (source_id,)).fetchone()
        return source_row(row) if row else None


def list_sources(task_id: int, grade: str | None = None, keyword: str = "") -> list[dict]:
    sql = "SELECT * FROM research_sources WHERE task_id = ?"
    params: list[Any] = [task_id]
    if grade:
        sql += " AND source_grade = ?"
        params.append(grade)
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (title LIKE ? OR source_name LIKE ? OR summary LIKE ? OR content LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [source_row(row) for row in rows]


def count_sources(task_id: int) -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM research_sources WHERE task_id = ?", (task_id,)).fetchone()[0])


def delete_source(source_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM research_sources WHERE id = ?", (source_id,))
        return cur.rowcount > 0


# ---------- 研究事实（A-E 分类） ----------

def add_fact(
    task_id: int,
    source_id: int | None,
    fact_type: str,
    content: str,
    *,
    source_name: str = "",
    source_grade: str = "",
    source_url: str = "",
    note: str = "",
) -> int:
    if fact_type not in FACT_TYPES:
        raise ValueError(f"无效的事实类型：{fact_type}")
    content = (content or "").strip()
    if not content:
        raise ValueError("事实内容不能为空")
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO research_facts (task_id, source_id, fact_type, content, source_name, source_grade, "
            "source_url, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, source_id, fact_type, content, source_name, source_grade, source_url, note, db.now_str()),
        )
        return int(cur.lastrowid)


def replace_source_facts(task_id: int, source_id: int, facts: list[dict]) -> int:
    """替换某份资料的事实条目（同一事务内删除旧的再写入新的）。"""
    with db.connect() as conn:
        conn.execute("DELETE FROM research_facts WHERE source_id = ?", (source_id,))
        now = db.now_str()
        count = 0
        for fact in facts:
            fact_type = fact.get("fact_type")
            content = (fact.get("content") or "").strip()
            if fact_type not in FACT_TYPES or not content:
                continue
            conn.execute(
                "INSERT INTO research_facts (task_id, source_id, fact_type, content, source_name, source_grade, "
                "source_url, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    task_id,
                    source_id,
                    fact_type,
                    content,
                    fact.get("source_name", ""),
                    fact.get("source_grade", ""),
                    fact.get("source_url", ""),
                    fact.get("note", ""),
                    now,
                ),
            )
            count += 1
        return count


def list_facts(task_id: int, *, source_id: int | None = None, fact_type: str | None = None) -> list[dict]:
    sql = "SELECT * FROM research_facts WHERE task_id = ?"
    params: list[Any] = [task_id]
    if source_id is not None:
        sql += " AND source_id = ?"
        params.append(source_id)
    if fact_type:
        if fact_type not in FACT_TYPES:
            raise ValueError(f"无效的事实类型：{fact_type}")
        sql += " AND fact_type = ?"
        params.append(fact_type)
    sql += " ORDER BY id ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]


def delete_fact(fact_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM research_facts WHERE id = ?", (fact_id,))
        return cur.rowcount > 0
