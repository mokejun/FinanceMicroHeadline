"""用户对 AI 分析结果的反馈（user_feedback）。"""

from __future__ import annotations

import json

from finance_workbench import db

FEEDBACK_TYPES = (
    "准确",
    "不准确",
    "观点有价值",
    "分析太浅",
    "结构不合理",
    "需要更多产业链分析",
    "需要更多数据",
    "表达不自然",
)
TARGET_TYPES = ("topic_analysis", "article_analysis", "generated_article", "other")
TARGET_LABELS = {"topic_analysis": "热点分析", "article_analysis": "文章拆解", "generated_article": "生成文章", "other": "其他"}


class FeedbackError(ValueError):
    pass


def add_feedback(target_type: str, target_id: int, feedback_types: list[str], comment: str = "") -> int:
    if target_type not in TARGET_TYPES:
        raise FeedbackError("未知的反馈对象")
    types = [t for t in feedback_types if t]
    unknown = [t for t in types if t not in FEEDBACK_TYPES]
    if unknown:
        raise FeedbackError(f"未知的反馈类型：{'、'.join(unknown)}")
    comment = (comment or "").strip()
    if not types and not comment:
        raise FeedbackError("请至少选择一个反馈类型或填写自定义意见")
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO user_feedback (target_type, target_id, feedback_types, comment, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (target_type, int(target_id), json.dumps(types, ensure_ascii=False), comment, now, now),
        )
        return int(cur.lastrowid)


def _row(row) -> dict:
    item = dict(row)
    try:
        item["feedback_types"] = json.loads(item["feedback_types"] or "[]")
    except json.JSONDecodeError:
        item["feedback_types"] = []
    return item


def list_feedback(*, target_type: str | None = None, target_id: int | None = None, limit: int = 100) -> list[dict]:
    where, params = [], []
    if target_type:
        where.append("target_type = ?")
        params.append(target_type)
    if target_id is not None:
        where.append("target_id = ?")
        params.append(int(target_id))
    sql = "SELECT * FROM user_feedback" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
    with db.connect() as conn:
        return [_row(r) for r in conn.execute(sql, [*params, limit]).fetchall()]


def delete_feedback(feedback_id: int) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM user_feedback WHERE id = ?", (feedback_id,))


def feedback_summary(limit: int = 200) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in list_feedback(limit=limit):
        for t in item["feedback_types"]:
            counts[t] = counts.get(t, 0) + 1
    return counts
