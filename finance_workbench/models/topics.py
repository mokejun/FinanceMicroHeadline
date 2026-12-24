"""选题候选与评分仓储（topic_candidates / topic_scores）。

说明：本模块不提供 AI 自动删除选题的入口；选题只会被人工修改状态，
收藏的选题不会被生成流程覆盖或删除。
"""

from __future__ import annotations

import json
from typing import Any

from finance_workbench import db

SCORE_DIMENSIONS = [
    ("hotspot_score", "热点关注度"),
    ("relevance_score", "财经相关性"),
    ("industry_value_score", "产业研究价值"),
    ("company_link_score", "上市公司关联度"),
    ("reliability_score", "资料可靠性与可写性"),
]
SCORE_KEYS = [key for key, _ in SCORE_DIMENSIONS]
SCORE_MAX = 20
SCORE_TOTAL_MAX = 100

TOPIC_STATUSES = {
    "active": "待定",
    "favorited": "已收藏",
    "priority": "优先创作",
    "deferred": "暂缓",
    "rejected": "不采用",
}

BUCKET_LABELS = {"priority": "优先推荐", "backup": "备选", "": ""}

_JSON_FIELDS = (
    "related_news_ids",
    "core_facts",
    "related_companies",
    "verification_questions",
    "sources",
)
_EDITABLE_FIELDS = (
    "title",
    "news_id",
    "related_news_ids",
    "reason",
    "core_facts",
    "chain_direction",
    "related_companies",
    "writing_angle",
    "verification_questions",
    "sources",
    "total_score",
    "recommendation_level",
    "recommend_bucket",
    "recommended_date",
    "status",
    "user_note",
    "score_is_manual",
    "sent_to_research_at",
    "generated_date",
)


def level_for_score(total: float) -> str:
    if total >= 85:
        return "优先推荐"
    if total >= 70:
        return "值得研究"
    if total >= 60:
        return "暂时备选"
    return "暂缓创作"


def clamp_score(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"评分必须为数字：{value!r}")
    if number < 0:
        number = 0.0
    if number > SCORE_MAX:
        number = float(SCORE_MAX)
    return round(number, 1)


def _loads(value, default):
    if isinstance(value, (list, dict)):
        return value
    try:
        data = json.loads(value) if value else default
        return data
    except (TypeError, ValueError):
        return default


def _dumps(value: Any) -> str:
    if value is None:
        return "[]"
    if isinstance(value, str):
        return value if value.strip().startswith(("[", "{")) else json.dumps([value], ensure_ascii=False)
    return json.dumps(value, ensure_ascii=False)


def row_to_topic(row: Any) -> dict:
    item = dict(row)
    for field in _JSON_FIELDS:
        item[field] = _loads(item.get(field), [])
    item["score_is_manual"] = int(item.get("score_is_manual") or 0)
    item["total_score"] = float(item.get("total_score") or 0)
    return item


def row_to_score(row: Any) -> dict:
    item = dict(row)
    item["reasons"] = _loads(item.get("reasons"), {})
    item["is_manual"] = int(item.get("is_manual") or 0)
    return item


def _validate_title(title: str) -> str:
    cleaned = (title or "").strip()
    if not cleaned:
        raise ValueError("选题标题不能为空")
    return cleaned


def create_topic(
    title: str,
    *,
    news_id: int | None = None,
    related_news_ids: list | None = None,
    reason: str = "",
    core_facts: list | None = None,
    chain_direction: str = "",
    related_companies: list | None = None,
    writing_angle: str = "",
    verification_questions: list | None = None,
    sources: list | None = None,
    total_score: float = 0,
    recommendation_level: str = "",
    recommend_bucket: str = "",
    recommended_date: str = "",
    status: str = "active",
    user_note: str = "",
    score_is_manual: int = 0,
    sent_to_research_at: str = "",
    generated_date: str = "",
) -> int:
    title = _validate_title(title)
    if status not in TOPIC_STATUSES:
        raise ValueError(f"无效的选题状态：{status}")
    now = db.now_str()
    level = recommendation_level or level_for_score(float(total_score or 0))
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO topic_candidates (title, news_id, related_news_ids, reason, core_facts, chain_direction, "
            "related_companies, writing_angle, verification_questions, sources, total_score, recommendation_level, "
            "recommend_bucket, recommended_date, status, user_note, score_is_manual, sent_to_research_at, "
            "generated_date, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                title,
                news_id,
                _dumps(related_news_ids),
                reason or "",
                _dumps(core_facts),
                chain_direction or "",
                _dumps(related_companies),
                writing_angle or "",
                _dumps(verification_questions),
                _dumps(sources),
                float(total_score or 0),
                level,
                recommend_bucket or "",
                recommended_date or "",
                status,
                user_note or "",
                1 if score_is_manual else 0,
                sent_to_research_at or "",
                generated_date or "",
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_topic(topic_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(_EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _validate_title(fields["title"])
    if "status" in fields and fields["status"] not in TOPIC_STATUSES:
        raise ValueError(f"无效的选题状态：{fields['status']}")
    if "recommend_bucket" in fields and fields["recommend_bucket"] not in BUCKET_LABELS:
        raise ValueError(f"无效的推荐分层：{fields['recommend_bucket']}")
    if not fields:
        return get_topic(topic_id) is not None
    for json_field in _JSON_FIELDS:
        if json_field in fields:
            fields[json_field] = _dumps(fields[json_field])
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [topic_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE topic_candidates SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_topic(topic_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM topic_candidates WHERE id = ?", (topic_id,)).fetchone()
        if not row:
            return None
    topic = row_to_topic(row)
    topic["latest_score"] = get_latest_score(topic_id)
    return topic


def list_topics(
    *,
    status: str | None = None,
    bucket: str | None = None,
    level: str = "",
    date: str = "",
    keyword: str = "",
    order_by: str = "total_score_desc",
) -> list[dict]:
    sql = "SELECT * FROM topic_candidates WHERE 1=1"
    params: list[Any] = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if bucket is not None:
        sql += " AND recommend_bucket = ?"
        params.append(bucket)
    if level:
        sql += " AND recommendation_level = ?"
        params.append(level)
    if date:
        sql += " AND recommended_date = ?"
        params.append(date)
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (title LIKE ? OR reason LIKE ? OR writing_angle LIKE ? OR user_note LIKE ?)"
        params.extend([like, like, like, like])
    if order_by == "created_desc":
        sql += " ORDER BY created_at DESC, id DESC"
    elif order_by == "id_desc":
        sql += " ORDER BY id DESC"
    else:
        sql += " ORDER BY total_score DESC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        topics = [row_to_topic(row) for row in rows]
        for topic in topics:
            topic["latest_score"] = _get_latest_score_with_conn(conn, topic["id"])
        return topics


def count_topics() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM topic_candidates").fetchone()[0])


def count_topics_today(date: str = "") -> int:
    date = date or db.today_str()
    with db.connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM topic_candidates WHERE generated_date = ? OR recommended_date = ?",
                (date, date),
            ).fetchone()[0]
        )


def count_priority_today(date: str = "") -> int:
    date = date or db.today_str()
    with db.connect() as conn:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM topic_candidates WHERE recommend_bucket = 'priority' AND recommended_date = ?",
                (date,),
            ).fetchone()[0]
        )


def count_favorited() -> int:
    with db.connect() as conn:
        return int(
            conn.execute("SELECT COUNT(*) FROM topic_candidates WHERE status = 'favorited'").fetchone()[0]
        )


def save_topic_score(
    topic_id: int,
    scores: dict,
    reasons: dict,
    *,
    model: str = "",
    is_manual: int = 0,
) -> dict:
    """保存一次五维评分记录（保留历史），并同步候选主表的总分与推荐等级。"""
    clean: dict[str, float] = {}
    for key in SCORE_KEYS:
        clean[key] = clamp_score(scores.get(key, 0))
    total = round(sum(clean.values()), 1)
    clean_reasons = {key: str(reasons.get(key) or "") for key in SCORE_KEYS}
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO topic_scores (topic_id, hotspot_score, relevance_score, industry_value_score, "
            "company_link_score, reliability_score, total_score, reasons, is_manual, model, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                topic_id,
                clean["hotspot_score"],
                clean["relevance_score"],
                clean["industry_value_score"],
                clean["company_link_score"],
                clean["reliability_score"],
                total,
                json.dumps(clean_reasons, ensure_ascii=False),
                1 if is_manual else 0,
                model or "",
                now,
            ),
        )
        score_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE topic_candidates SET total_score = ?, recommendation_level = ?, score_is_manual = ?, "
            "updated_at = ? WHERE id = ?",
            (total, level_for_score(total), 1 if is_manual else 0, now, topic_id),
        )
    return {
        "id": score_id,
        "topic_id": topic_id,
        **clean,
        "total_score": total,
        "reasons": clean_reasons,
        "model": model or "",
        "is_manual": 1 if is_manual else 0,
    }


def _get_latest_score_with_conn(conn, topic_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM topic_scores WHERE topic_id = ? ORDER BY id DESC LIMIT 1", (topic_id,)
    ).fetchone()
    return row_to_score(row) if row else None


def get_latest_score(topic_id: int) -> dict | None:
    with db.connect() as conn:
        return _get_latest_score_with_conn(conn, topic_id)


def list_scores(topic_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM topic_scores WHERE topic_id = ? ORDER BY id DESC", (topic_id,)
        ).fetchall()
        return [row_to_score(row) for row in rows]


def set_topic_status(topic_id: int, status: str) -> bool:
    if status not in TOPIC_STATUSES:
        raise ValueError(f"无效的选题状态：{status}")
    return update_topic(topic_id, status=status)


def mark_sent_to_research(topic_id: int) -> bool:
    return update_topic(topic_id, sent_to_research_at=db.now_str())


def list_sent_to_research() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM topic_candidates WHERE sent_to_research_at != '' ORDER BY sent_to_research_at DESC, id DESC"
        ).fetchall()
        return [row_to_topic(row) for row in rows]
