"""个人写作偏好、正反案例与修改意见记录仓储层（对应 writing_preferences / writing_examples / revision_records）。"""

from __future__ import annotations

import json
from typing import Any

from finance_workbench import db

FOCUS_SECTORS_PRESET = [
    "A股市场",
    "AI产业链",
    "半导体",
    "存储芯片",
    "光通信",
    "机器人",
    "商业航天",
    "新能源",
    "上市公司公告",
    "重大政策与产业事件",
]

ACCOUNT_GOALS_PRESET = [
    "热点流量",
    "产业链研究",
    "上市公司研究",
    "独立观点",
    "通俗表达",
    "真实信息增量",
    "避免 AI 腔",
]

APPLICABLE_CONTENT_TYPES = ["热点解读微头条", "观点型微头条", "产业链深度文章", "上市公司研究", "政策解读", "投资者共情"]

PREFERENCE_EXTRA_FIELDS = (
    "account_goals",
    "liked_styles",
    "disliked_styles",
    "common_structures",
    "title_preference",
    "opening_preference",
)

DEFAULT_FORBIDDEN_PHRASES = [
    "总而言之",
    "综上所述",
    "不难发现",
    "值得注意的是",
    "让我们拭目以待",
    "赋能",
    "抓手",
    "闭环",
]


def _parse_json_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except ValueError:
            return [s.strip() for s in raw.replace("，", ",").split(",") if s.strip()]
    return []


def _parse_json_dict(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def _hydrate_preference(row: Any) -> dict:
    data = dict(row)
    data["preferred_sectors"] = _parse_json_list(data.get("preferred_sectors"))
    data["forbidden_phrases"] = _parse_json_list(data.get("forbidden_phrases"))
    data["account_goals"] = _parse_json_list(data.get("account_goals"))
    data["is_active"] = bool(data.get("is_active"))
    return data


def _hydrate_example(row: Any) -> dict:
    data = dict(row)
    data["tags"] = _parse_json_list(data.get("tags"))
    data["applicable_types"] = _parse_json_list(data.get("applicable_types"))
    return data


def _hydrate_revision(row: Any) -> dict:
    data = dict(row)
    data["diagnosis_report"] = _parse_json_dict(data.get("diagnosis_report"))
    return data


# ==================== writing_preferences ====================


def save_preference(
    *,
    profile_name: str,
    account_positioning: str = "",
    target_audience: str = "",
    persona_tone: str = "",
    writing_style: str = "",
    preferred_sectors: list[str] | str | None = None,
    structure_template: str = "",
    forbidden_phrases: list[str] | str | None = None,
    data_citation_rule: str = "",
    ending_style: str = "",
    custom_instructions: str = "",
    is_active: bool = True,
    preference_id: int | None = None,
) -> int:
    """新建或更新一套个人写作偏好配置；当 is_active=True 时自动设为当前唯一激活方案。"""
    clean_name = (profile_name or "").strip()
    if not clean_name:
        raise ValueError("写作偏好方案名称不能为空")

    sectors_list = _parse_json_list(preferred_sectors)
    forbidden_list = _parse_json_list(forbidden_phrases)
    now = db.now_str()

    with db.connect(foreign_keys=True) as conn:
        if is_active:
            conn.execute("UPDATE writing_preferences SET is_active = 0")

        if preference_id is not None:
            existing = conn.execute(
                "SELECT id FROM writing_preferences WHERE id = ?", (int(preference_id),)
            ).fetchone()
            if existing is None:
                raise ValueError(f"写作偏好不存在：#{preference_id}")
            conn.execute(
                "UPDATE writing_preferences SET "
                "profile_name = ?, account_positioning = ?, target_audience = ?, persona_tone = ?, "
                "writing_style = ?, preferred_sectors = ?, structure_template = ?, forbidden_phrases = ?, "
                "data_citation_rule = ?, ending_style = ?, custom_instructions = ?, is_active = ?, updated_at = ? "
                "WHERE id = ?",
                (
                    clean_name,
                    (account_positioning or "").strip(),
                    (target_audience or "").strip(),
                    (persona_tone or "").strip(),
                    (writing_style or "").strip(),
                    json.dumps(sectors_list, ensure_ascii=False),
                    (structure_template or "").strip(),
                    json.dumps(forbidden_list, ensure_ascii=False),
                    (data_citation_rule or "").strip(),
                    (ending_style or "").strip(),
                    (custom_instructions or "").strip(),
                    1 if is_active else 0,
                    now,
                    int(preference_id),
                ),
            )
            return int(preference_id)

        # 按 profile_name 幂等保存（同名覆盖更新，方便个人快速保存）
        by_name = conn.execute(
            "SELECT id FROM writing_preferences WHERE profile_name = ?", (clean_name,)
        ).fetchone()
        if by_name is not None:
            pid = int(by_name["id"])
            conn.execute(
                "UPDATE writing_preferences SET "
                "account_positioning = ?, target_audience = ?, persona_tone = ?, writing_style = ?, "
                "preferred_sectors = ?, structure_template = ?, forbidden_phrases = ?, data_citation_rule = ?, "
                "ending_style = ?, custom_instructions = ?, is_active = ?, updated_at = ? WHERE id = ?",
                (
                    (account_positioning or "").strip(),
                    (target_audience or "").strip(),
                    (persona_tone or "").strip(),
                    (writing_style or "").strip(),
                    json.dumps(sectors_list, ensure_ascii=False),
                    (structure_template or "").strip(),
                    json.dumps(forbidden_list, ensure_ascii=False),
                    (data_citation_rule or "").strip(),
                    (ending_style or "").strip(),
                    (custom_instructions or "").strip(),
                    1 if is_active else 0,
                    now,
                    pid,
                ),
            )
            return pid

        cur = conn.execute(
            "INSERT INTO writing_preferences "
            "(profile_name, account_positioning, target_audience, persona_tone, writing_style, "
            "preferred_sectors, structure_template, forbidden_phrases, data_citation_rule, "
            "ending_style, custom_instructions, is_active, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                (account_positioning or "").strip(),
                (target_audience or "").strip(),
                (persona_tone or "").strip(),
                (writing_style or "").strip(),
                json.dumps(sectors_list, ensure_ascii=False),
                (structure_template or "").strip(),
                json.dumps(forbidden_list, ensure_ascii=False),
                (data_citation_rule or "").strip(),
                (ending_style or "").strip(),
                (custom_instructions or "").strip(),
                1 if is_active else 0,
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_preference_extras(preference_id: int, **fields) -> None:
    """保存第二阶段新增的账号目标与风格偏好字段。"""
    unknown = set(fields) - set(PREFERENCE_EXTRA_FIELDS)
    if unknown:
        raise ValueError(f"未知字段：{'、'.join(sorted(unknown))}")
    if not fields:
        return
    sets, params = [], []
    for key, value in fields.items():
        if key == "account_goals":
            value = json.dumps(_parse_json_list(value), ensure_ascii=False)
        else:
            value = (value or "").strip()
        sets.append(f"{key} = ?")
        params.append(value)
    sets.append("updated_at = ?")
    params.extend([db.now_str(), int(preference_id)])
    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute(f"UPDATE writing_preferences SET {', '.join(sets)} WHERE id = ?", params)
        if cur.rowcount == 0:
            raise ValueError(f"写作偏好不存在：#{preference_id}")


def get_preference(preference_id: int) -> dict | None:
    with db.connect(foreign_keys=True) as conn:
        row = conn.execute("SELECT * FROM writing_preferences WHERE id = ?", (int(preference_id),)).fetchone()
        return _hydrate_preference(row) if row else None


def get_active_preference() -> dict | None:
    with db.connect(foreign_keys=True) as conn:
        row = conn.execute(
            "SELECT * FROM writing_preferences WHERE is_active = 1 ORDER BY updated_at DESC, id DESC LIMIT 1"
        ).fetchone()
        return _hydrate_preference(row) if row else None


def list_preferences() -> list[dict]:
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute(
            "SELECT * FROM writing_preferences ORDER BY is_active DESC, updated_at DESC, id DESC"
        ).fetchall()
        return [_hydrate_preference(r) for r in rows]


def set_active_preference(preference_id: int) -> bool:
    existing = get_preference(preference_id)
    if existing is None:
        raise ValueError(f"写作偏好不存在：#{preference_id}")
    now = db.now_str()
    with db.connect(foreign_keys=True) as conn:
        conn.execute("UPDATE writing_preferences SET is_active = 0")
        conn.execute(
            "UPDATE writing_preferences SET is_active = 1, updated_at = ? WHERE id = ?",
            (now, int(preference_id)),
        )
    return True


def delete_preference(preference_id: int) -> bool:
    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute("DELETE FROM writing_preferences WHERE id = ?", (int(preference_id),))
        return cur.rowcount > 0


# ==================== writing_examples ====================


def add_writing_example(
    *,
    title: str,
    content: str,
    example_type: str = "positive",
    article_type: str = "micro_headline",
    preference_id: int | None = None,
    source_info: str = "",
    highlights_or_issues: str = "",
    tags: list[str] | str | None = None,
    article_id: int | None = None,
    source_url: str = "",
    excellent_reason: str = "",
    structure_notes: str = "",
    expression_notes: str = "",
    applicable_types: list[str] | str | None = None,
) -> int:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("案例标题不能为空")
    clean_url = (source_url or "").strip()
    if clean_url and not clean_url.startswith(("http://", "https://")):
        raise ValueError("案例链接必须以 http:// 或 https:// 开头")
    if example_type not in ("positive", "negative"):
        raise ValueError("example_type 仅支持 positive（优秀案例）或 negative（不满意案例）")
    now = db.now_str()
    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute(
            "INSERT INTO writing_examples "
            "(preference_id, example_type, article_type, title, content, source_info, "
            "highlights_or_issues, tags, article_id, source_url, excellent_reason, structure_notes, "
            "expression_notes, applicable_types, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                preference_id,
                example_type,
                (article_type or "micro_headline").strip(),
                clean_title,
                (content or "").strip(),
                (source_info or "").strip(),
                (highlights_or_issues or "").strip(),
                json.dumps(_parse_json_list(tags), ensure_ascii=False),
                article_id,
                clean_url,
                (excellent_reason or "").strip(),
                (structure_notes or "").strip(),
                (expression_notes or "").strip(),
                json.dumps(_parse_json_list(applicable_types), ensure_ascii=False),
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def list_writing_examples(
    *,
    example_type: str | None = None,
    preference_id: int | None = None,
) -> list[dict]:
    sql = "SELECT * FROM writing_examples WHERE 1=1"
    params: list[Any] = []
    if example_type:
        sql += " AND example_type = ?"
        params.append(example_type)
    if preference_id is not None:
        sql += " AND preference_id = ?"
        params.append(int(preference_id))
    sql += " ORDER BY id DESC"
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate_example(r) for r in rows]


def delete_writing_example(example_id: int) -> bool:
    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute("DELETE FROM writing_examples WHERE id = ?", (int(example_id),))
        return cur.rowcount > 0


# ==================== revision_records ====================


def add_revision_record(
    *,
    title: str,
    original_content: str,
    revised_content: str = "",
    user_feedback: str = "",
    diagnosis_report: dict | None = None,
    generated_article_id: int | None = None,
    legacy_draft_id: int | None = None,
    overall_score: float = 0.0,
    model_name: str = "",
) -> int:
    """记录原稿、修改稿与用户修改意见（绝不覆盖原文）。"""
    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute(
            "INSERT INTO revision_records "
            "(generated_article_id, legacy_draft_id, title, original_content, revised_content, "
            "diagnosis_report, user_feedback, overall_score, model_name, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'recorded', ?)",
            (
                generated_article_id,
                legacy_draft_id,
                (title or "").strip(),
                original_content or "",
                revised_content or "",
                json.dumps(diagnosis_report or {}, ensure_ascii=False),
                (user_feedback or "").strip(),
                float(overall_score),
                (model_name or "").strip(),
                db.now_str(),
            ),
        )
        return int(cur.lastrowid)


def list_revision_records(limit: int = 30) -> list[dict]:
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute(
            "SELECT * FROM revision_records ORDER BY id DESC LIMIT ?", (max(1, int(limit)),)
        ).fetchall()
        return [_hydrate_revision(r) for r in rows]
