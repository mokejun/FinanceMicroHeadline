"""微头条草稿与历史版本仓储：writing_drafts / writing_versions。

约定：草稿主表保存当前生效内容；每次 AI 生成、人工编辑、确认应用 AI 修改、恢复历史版本
都会在 writing_versions 追加一条新版本，旧版本永不删除（除非用户确认删除整篇草稿）。
"""

from __future__ import annotations

import json
import re
from typing import Any

from finance_workbench import db

STYLE_VERSIONS = {
    "hotspot_view": "热点观点型",
    "industry_chain": "产业链分析型",
    "company_research": "上市公司研究型",
}

TITLE_STYLES = {
    "A": "财经热点型",
    "B": "个人观点型",
    "C": "产业研究型",
}

CHANGE_TYPES = {
    "ai_generated": "AI 生成",
    "user_edit": "人工编辑",
    "manual_new": "新建空白草稿",
    "ai_polish": "AI 润色",
    "ai_expand": "AI 扩写",
    "ai_shorten": "AI 精简",
    "ai_adjust_viewpoint": "AI 调整观点",
    "ai_adjust_style": "AI 调整风格",
    "ai_regenerate": "AI 重新生成",
    "restore": "恢复历史版本",
}

DEFAULT_LENGTH = 400

_DRAFT_JSON_FIELDS = ("title_options", "key_facts", "sources", "uncertainties", "prep_answers")
_DRAFT_EDITABLE = (
    "task_id",
    "topic_id",
    "title",
    "recommended_title",
    "title_options",
    "content",
    "core_viewpoint",
    "key_facts",
    "sources",
    "uncertainties",
    "interaction_question",
    "prep_answers",
    "version_style",
    "target_length",
    "word_count",
    "status",
)
_VERSION_SNAPSHOT_FIELDS = (
    "recommended_title",
    "title_options",
    "key_facts",
    "sources",
    "uncertainties",
    "prep_answers",
    "version_style",
    "target_length",
)


def count_chars(content: str) -> int:
    """正文字数（去除空白字符后的字符数，包含标点）。"""
    return len(re.sub(r"\s+", "", content or ""))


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


def _clean_title(title: str) -> str:
    cleaned = (title or "").strip()
    if not cleaned:
        raise ValueError("草稿标题不能为空")
    return cleaned


def draft_row(row: Any) -> dict:
    item = dict(row)
    for field in _DRAFT_JSON_FIELDS:
        item[field] = _loads(item.get(field), [])
    item["word_count"] = int(item.get("word_count") or 0)
    item["target_length"] = int(item.get("target_length") or DEFAULT_LENGTH)
    return item


def version_row(row: Any) -> dict:
    item = dict(row)
    item["snapshot"] = _loads(item.get("snapshot"), {})
    item["version_no"] = int(item.get("version_no") or 0)
    return item


def _snapshot_from_draft(draft: dict) -> dict:
    return {field: draft.get(field) for field in _VERSION_SNAPSHOT_FIELDS}


def create_draft(
    *,
    task_id: int | None = None,
    topic_id: int | None = None,
    title: str = "",
    recommended_title: str = "",
    title_options: list | None = None,
    content: str = "",
    core_viewpoint: str = "",
    key_facts: list | None = None,
    sources: list | None = None,
    uncertainties: list | None = None,
    interaction_question: str = "",
    prep_answers: list | None = None,
    version_style: str = "hotspot_view",
    target_length: int = DEFAULT_LENGTH,
    initial_change_type: str = "ai_generated",
    initial_change_note: str = "",
) -> int:
    title = _clean_title(title)
    if version_style not in STYLE_VERSIONS:
        raise ValueError(f"无效的创作角度：{version_style}")
    if initial_change_type not in CHANGE_TYPES:
        raise ValueError(f"无效的版本变更类型：{initial_change_type}")
    now = db.now_str()
    word_count = count_chars(content)
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO writing_drafts (task_id, topic_id, title, recommended_title, title_options, content, "
            "core_viewpoint, key_facts, sources, uncertainties, interaction_question, prep_answers, version_style, "
            "target_length, word_count, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)",
            (
                task_id,
                topic_id,
                title,
                recommended_title or title,
                _dumps(title_options or []),
                content or "",
                (core_viewpoint or "").strip(),
                _dumps(key_facts or []),
                _dumps(sources or []),
                _dumps(uncertainties or []),
                (interaction_question or "").strip(),
                _dumps(prep_answers or []),
                version_style,
                int(target_length),
                word_count,
                now,
                now,
            ),
        )
        draft_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO writing_versions (draft_id, version_no, title, content, core_viewpoint, "
            "interaction_question, change_type, change_note, snapshot, created_at) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                draft_id,
                title,
                content or "",
                (core_viewpoint or "").strip(),
                (interaction_question or "").strip(),
                initial_change_type,
                initial_change_note or "",
                json.dumps(
                    {
                        "recommended_title": recommended_title or title,
                        "title_options": title_options or [],
                        "key_facts": key_facts or [],
                        "sources": sources or [],
                        "uncertainties": uncertainties or [],
                        "prep_answers": prep_answers or [],
                        "version_style": version_style,
                        "target_length": int(target_length),
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )
        return draft_id


def update_draft(draft_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(_DRAFT_EDITABLE)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _clean_title(fields["title"])
    if "version_style" in fields and fields["version_style"] not in STYLE_VERSIONS:
        raise ValueError(f"无效的创作角度：{fields['version_style']}")
    if not fields:
        return get_draft(draft_id) is not None
    if "content" in fields and "word_count" not in fields:
        fields["word_count"] = count_chars(fields["content"])
    for field in _DRAFT_JSON_FIELDS:
        if field in fields:
            fields[field] = _dumps(fields[field] if fields[field] is not None else [])
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [draft_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE writing_drafts SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_draft(draft_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM writing_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not row:
            return None
        draft = draft_row(row)
        stats = conn.execute(
            "SELECT COUNT(*) AS c, MAX(version_no) AS v FROM writing_versions WHERE draft_id = ?", (draft_id,)
        ).fetchone()
        draft["version_count"] = int(stats["c"] or 0)
        draft["latest_version_no"] = int(stats["v"] or 0)
        return draft


def list_drafts(task_id: int | None = None, topic_id: int | None = None, keyword: str = "") -> list[dict]:
    sql = "SELECT * FROM writing_drafts WHERE 1=1"
    params: list[Any] = []
    if task_id is not None:
        sql += " AND task_id = ?"
        params.append(task_id)
    if topic_id is not None:
        sql += " AND topic_id = ?"
        params.append(topic_id)
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (title LIKE ? OR content LIKE ? OR core_viewpoint LIKE ?)"
        params.extend([like, like, like])
    sql += " ORDER BY updated_at DESC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        drafts = [draft_row(row) for row in rows]
        for draft in drafts:
            stats = conn.execute(
                "SELECT COUNT(*) AS c, MAX(version_no) AS v FROM writing_versions WHERE draft_id = ?",
                (draft["id"],),
            ).fetchone()
            draft["version_count"] = int(stats["c"] or 0)
            draft["latest_version_no"] = int(stats["v"] or 0)
        return drafts


def count_drafts(task_id: int | None = None) -> int:
    sql = "SELECT COUNT(*) FROM writing_drafts"
    params: list[Any] = []
    if task_id is not None:
        sql += " WHERE task_id = ?"
        params.append(task_id)
    with db.connect() as conn:
        return int(conn.execute(sql, params).fetchone()[0])


def delete_draft(draft_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM writing_drafts WHERE id = ?", (draft_id,))
        return cur.rowcount > 0


# ---------- 历史版本 ----------

def add_version(
    draft_id: int,
    *,
    title: str,
    content: str,
    core_viewpoint: str = "",
    interaction_question: str = "",
    change_type: str = "user_edit",
    change_note: str = "",
    snapshot: dict | None = None,
) -> dict:
    if change_type not in CHANGE_TYPES:
        raise ValueError(f"无效的版本变更类型：{change_type}")
    title = _clean_title(title)
    now = db.now_str()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(version_no), 0) AS v FROM writing_versions WHERE draft_id = ?", (draft_id,)
        ).fetchone()
        next_no = int(row["v"]) + 1
        cur = conn.execute(
            "INSERT INTO writing_versions (draft_id, version_no, title, content, core_viewpoint, "
            "interaction_question, change_type, change_note, snapshot, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                draft_id,
                next_no,
                title,
                content or "",
                (core_viewpoint or "").strip(),
                (interaction_question or "").strip(),
                change_type,
                (change_note or "").strip(),
                json.dumps(snapshot or {}, ensure_ascii=False),
                now,
            ),
        )
        version_id = int(cur.lastrowid)
    return get_version(version_id) or {"id": version_id, "draft_id": draft_id, "version_no": next_no}


def get_version(version_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM writing_versions WHERE id = ?", (version_id,)).fetchone()
        return version_row(row) if row else None


def list_versions(draft_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM writing_versions WHERE draft_id = ? ORDER BY version_no DESC, id DESC", (draft_id,)
        ).fetchall()
        return [version_row(row) for row in rows]


def count_versions(draft_id: int) -> int:
    with db.connect() as conn:
        return int(
            conn.execute("SELECT COUNT(*) FROM writing_versions WHERE draft_id = ?", (draft_id,)).fetchone()[0]
        )
