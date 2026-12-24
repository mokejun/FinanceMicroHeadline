"""AI 热点分析结果仓储（topic_analyses）。"""

from __future__ import annotations

import json

from finance_workbench import db

_LIST_FIELDS = (
    "key_facts",
    "industries",
    "listed_companies",
    "uncertainties",
    "writing_angles",
    "confirmed_facts",
    "media_reports",
    "reasonable_inferences",
    "ai_opinions",
)

_TEXT_FIELDS = (
    "summary",
    "why_attention",
    "chain_impact",
    "short_term_value",
    "long_term_value",
    "evidence_gap",
)


def _loads(value) -> list:
    try:
        data = json.loads(value or "[]")
        return data if isinstance(data, list) else []
    except (TypeError, ValueError):
        return []


def save_analysis(
    news_id: int,
    data: dict,
    *,
    model: str = "",
    prompt_name: str = "hotspot_analysis",
    raw_response: str = "",
) -> int:
    now = db.now_str()
    fields: dict[str, str] = {}
    for field in _LIST_FIELDS:
        value = data.get(field) or []
        if not isinstance(value, list):
            value = [value]
        fields[field] = json.dumps(value, ensure_ascii=False)
    for field in _TEXT_FIELDS:
        fields[field] = str(data.get(field) or "")
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO topic_analyses (news_id, model, prompt_name, summary, key_facts, why_attention, "
            "industries, listed_companies, chain_impact, short_term_value, long_term_value, uncertainties, "
            "writing_angles, confirmed_facts, media_reports, reasonable_inferences, ai_opinions, evidence_gap, "
            "raw_response, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                news_id,
                model,
                prompt_name,
                fields["summary"],
                fields["key_facts"],
                fields["why_attention"],
                fields["industries"],
                fields["listed_companies"],
                fields["chain_impact"],
                fields["short_term_value"],
                fields["long_term_value"],
                fields["uncertainties"],
                fields["writing_angles"],
                fields["confirmed_facts"],
                fields["media_reports"],
                fields["reasonable_inferences"],
                fields["ai_opinions"],
                fields["evidence_gap"],
                raw_response or "",
                now,
            ),
        )
        return int(cur.lastrowid)


def _row_to_analysis(row) -> dict:
    item = dict(row)
    for field in _LIST_FIELDS:
        item[field] = _loads(item.get(field))
    return item


def get_latest_analysis(news_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM topic_analyses WHERE news_id = ? ORDER BY id DESC LIMIT 1", (news_id,)
        ).fetchone()
        return _row_to_analysis(row) if row else None


def list_analyses(news_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM topic_analyses WHERE news_id = ? ORDER BY id DESC", (news_id,)
        ).fetchall()
        return [_row_to_analysis(row) for row in rows]


def count_analyses() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM topic_analyses").fetchone()[0])
