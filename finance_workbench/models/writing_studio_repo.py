"""第三阶段 AI 写作中心全量数据仓储层。

覆盖 12 张核心数据表的结构化读写、事务安全与外键/级联保护：
- writing_projects / writing_sessions
- writing_materials
- writing_opinions
- article_outlines
- generated_articles / article_versions
- article_titles
- fact_check_records
- article_diagnostics
- writing_feedback
- writing_task_logs
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from finance_workbench import db


class WritingRepoError(ValueError):
    """AI 写作中心仓储业务异常。"""


ARTICLE_TYPES: dict[str, str] = {
    "viewpoint_micro": "观点型财经微头条",
    "news_micro": "热点新闻解读型微头条",
    "empathy_micro": "共情型个人观点微头条",
    "chain_micro": "产业链分析型微头条",
    "deep_article": "财经深度文章",
}

MICRO_ARTICLE_TYPES = ("viewpoint_micro", "news_micro", "empathy_micro", "chain_micro")

LENGTH_PRESETS_MICRO: dict[str, tuple[str, int]] = {
    "short": ("短版（约260字）", 260),
    "medium": ("标准版（约420字，300—500字）", 420),
    "long": ("长版（约680字）", 680),
    "custom": ("自定义字数", 420),
}

LENGTH_PRESETS_DEEP: dict[str, tuple[str, int]] = {
    "short": ("精炼深度（约1500字）", 1500),
    "medium": ("标准深度（约2500字）", 2500),
    "long": ("万字级详研（约4200字）", 4200),
    "custom": ("自定义字数", 2500),
}

MICRO_VARIANTS: dict[str, str] = {
    "A": "版本 A：观点鲜明型",
    "B": "版本 B：深度分析型",
    "C": "版本 C：共情表达型",
}

MATERIAL_ROLES: dict[str, str] = {
    "fact": "事实素材（支撑正文）",
    "opinion": "观点素材（启发分析）",
    "style_case": "写作案例（仅学结构技巧，禁抄内容）",
}

PUBLISH_STATUSES: dict[str, str] = {
    "draft": "草稿箱",
    "completed": "已完成作品",
    "pending_publish": "待发布",
    "published": "已发布",
    "on_hold": "暂缓发布",
    "abandoned": "已放弃",
}

FACT_CLAIM_STATUSES: dict[str, str] = {
    "sourced": "已有来源支持",
    "need_verify": "需要进一步核实",
    "unproven": "当前素材无法证明",
    "opinion": "属于分析判断",
}

WRITING_STAGES: list[tuple[str, str]] = [
    ("setup", "1. 新建与立项"),
    ("materials", "2. 关联素材"),
    ("opinion", "3. 观点提炼与评分"),
    ("outline", "4. 结构大纲"),
    ("draft", "5. 正文与多版本"),
    ("fact_check", "6. 财经事实核查"),
    ("diagnosis", "7. 质量诊断与优化"),
    ("completed", "8. 定稿入库"),
]

WRITING_FEEDBACK_TAGS: tuple[str, ...] = (
    "这篇文章满意",
    "观点太浅",
    "文章太像新闻",
    "缺少个人观点",
    "缺少产业链分析",
    "信息增量不足",
    "表达不够自然",
    "共情不足",
    "事实依据不足",
    "其他意见",
)


def _loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, type(default)):
        return raw
    if not raw:
        return default
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, type(default)) else default
    except (TypeError, ValueError):
        return default


def _dumps(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def count_words(text: str) -> int:
    return len("".join((text or "").split()))


# ==================== 1. Writing Projects & Sessions ====================


def _hydrate_project(row: Any) -> dict:
    item = dict(row)
    item["article_type_label"] = ARTICLE_TYPES.get(item.get("article_type", ""), item.get("article_type", ""))
    item["verifiable_data"] = _loads(item.get("verifiable_data"), [])
    item["score_basis"] = _loads(item.get("score_basis"), {})
    item["related_article_ids"] = [int(x) for x in _loads(item.get("related_article_ids"), []) if str(x).isdigit()]
    item["stage_states"] = _loads(item.get("stage_states"), {})
    item["is_archived"] = bool(item.get("is_archived", 0))
    return item


def create_project(
    *,
    title: str,
    article_type: str = "viewpoint_micro",
    industry: str = "",
    theme_input: str = "",
    hot_topic_id: int | None = None,
    legacy_topic_id: int | None = None,
    related_article_ids: list[int] | None = None,
    target_length: int | None = None,
    length_preset: str = "medium",
    style_notes: str = "",
    notes: str = "",
) -> dict:
    clean_title = (title or "").strip()
    if not clean_title:
        raise WritingRepoError("创作主题不能为空")
    if article_type not in ARTICLE_TYPES:
        raise WritingRepoError(f"不支持的创作类型：{article_type}")
    presets = LENGTH_PRESETS_DEEP if article_type == "deep_article" else LENGTH_PRESETS_MICRO
    default_len = presets.get(length_preset, presets["medium"])[1]
    final_len = max(80, int(target_length or default_len))
    rel_ids = sorted({int(i) for i in (related_article_ids or []) if int(i) > 0})
    now = db.now_str()
    stage_states = {"setup": {"status": "done", "updated_at": now}}

    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO writing_projects "
            "(hot_topic_id, legacy_topic_id, title, article_type, industry, theme_input, "
            "target_length, length_preset, style_notes, related_article_ids, current_stage, "
            "stage_states, notes, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'materials', ?, ?, 'in_progress', ?, ?)",
            (
                int(hot_topic_id) if hot_topic_id else None,
                int(legacy_topic_id) if legacy_topic_id else None,
                clean_title,
                article_type,
                (industry or "").strip(),
                (theme_input or clean_title).strip(),
                final_len,
                length_preset if length_preset in presets else "medium",
                (style_notes or "").strip(),
                _dumps(rel_ids),
                _dumps(stage_states),
                (notes or "").strip(),
                now,
                now,
            ),
        )
        project_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO writing_sessions "
            "(project_id, current_step, step_status, draft_buffer, intermediate_json, "
            "cancel_requested, last_error, started_at, updated_at) "
            "VALUES (?, 'materials', 'idle', '', '{}', 0, '', ?, ?)",
            (project_id, now, now),
        )
    return get_project(project_id)  # type: ignore[return-value]


def get_project(project_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM writing_projects WHERE id = ?", (int(project_id),)).fetchone()
        return _hydrate_project(row) if row else None


def list_projects(*, include_archived: bool = False, limit: int = 100) -> list[dict]:
    sql = "SELECT * FROM writing_projects WHERE 1=1"
    if not include_archived:
        sql += " AND COALESCE(is_archived, 0) = 0"
    sql += " ORDER BY updated_at DESC, id DESC LIMIT ?"
    with db.connect() as conn:
        rows = conn.execute(sql, (max(1, int(limit)),)).fetchall()
        return [_hydrate_project(r) for r in rows]


_PROJECT_EDITABLE = {
    "title",
    "article_type",
    "industry",
    "theme_input",
    "hot_topic_id",
    "legacy_topic_id",
    "related_article_ids",
    "target_length",
    "length_preset",
    "style_notes",
    "event_background",
    "topic_value",
    "reader_focus",
    "personal_viewpoint",
    "industry_chain_direction",
    "verifiable_data",
    "selected_opinion_id",
    "selected_outline_id",
    "active_article_id",
    "current_stage",
    "stage_states",
    "status",
    "notes",
    "is_archived",
}


def update_project(project_id: int, **fields: Any) -> dict:
    existing = get_project(project_id)
    if existing is None:
        raise WritingRepoError(f"创作项目不存在：#{project_id}")
    unknown = set(fields) - _PROJECT_EDITABLE
    if unknown:
        raise WritingRepoError(f"不支持的项目字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        clean_title = str(fields["title"] or "").strip()
        if not clean_title:
            raise WritingRepoError("创作主题不能为空")
        fields["title"] = clean_title
    if "article_type" in fields and fields["article_type"] not in ARTICLE_TYPES:
        raise WritingRepoError(f"不支持的创作类型：{fields['article_type']}")
    for jkey in ("related_article_ids", "verifiable_data", "stage_states"):
        if jkey in fields and not isinstance(fields[jkey], str):
            fields[jkey] = _dumps(fields[jkey])
    if "is_archived" in fields:
        fields["is_archived"] = 1 if fields["is_archived"] else 0
    if not fields:
        return existing
    fields["updated_at"] = db.now_str()
    cols = ", ".join(f"{k} = ?" for k in fields)
    with db.connect() as conn:
        conn.execute(f"UPDATE writing_projects SET {cols} WHERE id = ?", [*fields.values(), int(project_id)])
    return get_project(project_id)  # type: ignore[return-value]


def mark_project_stage(project_id: int, stage: str, status: str = "done", note: str = "") -> dict:
    proj = get_project(project_id)
    if proj is None:
        raise WritingRepoError(f"创作项目不存在：#{project_id}")
    states = dict(proj["stage_states"])
    states[stage] = {"status": status, "note": note, "updated_at": db.now_str()}
    return update_project(project_id, current_stage=stage, stage_states=states)


def get_or_create_session(project_id: int) -> dict:
    now = db.now_str()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM writing_sessions WHERE project_id = ?", (int(project_id),)
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO writing_sessions "
                "(project_id, current_step, step_status, draft_buffer, intermediate_json, "
                "cancel_requested, last_error, started_at, updated_at) "
                "VALUES (?, 'setup', 'idle', '', '{}', 0, '', ?, ?)",
                (int(project_id), now, now),
            )
            row = conn.execute(
                "SELECT * FROM writing_sessions WHERE project_id = ?", (int(project_id),)
            ).fetchone()
    data = dict(row)
    data["intermediate"] = _loads(data.get("intermediate_json"), {})
    data["cancel_requested"] = bool(data.get("cancel_requested", 0))
    return data


def update_session(
    project_id: int,
    *,
    current_step: str | None = None,
    step_status: str | None = None,
    draft_buffer: str | None = None,
    intermediate_patch: dict | None = None,
    cancel_requested: bool | None = None,
    last_error: str | None = None,
) -> dict:
    sess = get_or_create_session(project_id)
    updates: dict[str, Any] = {"updated_at": db.now_str()}
    if current_step is not None:
        updates["current_step"] = current_step
    if step_status is not None:
        updates["step_status"] = step_status
    if draft_buffer is not None:
        updates["draft_buffer"] = draft_buffer
    if intermediate_patch is not None:
        merged = {**sess["intermediate"], **intermediate_patch}
        updates["intermediate_json"] = _dumps(merged)
    if cancel_requested is not None:
        updates["cancel_requested"] = 1 if cancel_requested else 0
    if last_error is not None:
        updates["last_error"] = str(last_error)[:1000]
    cols = ", ".join(f"{k} = ?" for k in updates)
    with db.connect() as conn:
        conn.execute(
            f"UPDATE writing_sessions SET {cols} WHERE project_id = ?",
            [*updates.values(), int(project_id)],
        )
    return get_or_create_session(project_id)


def is_cancel_requested(project_id: int) -> bool:
    return bool(get_or_create_session(project_id).get("cancel_requested"))


# ==================== 2. Writing Materials ====================


def _hydrate_material(row: Any) -> dict:
    item = dict(row)
    item["tags"] = _loads(item.get("tags_json"), [])
    item["is_enabled"] = bool(item.get("is_enabled", 1))
    item["role_label"] = MATERIAL_ROLES.get(item.get("material_role", "fact"), item.get("material_role", ""))
    return item


def add_material(
    project_id: int,
    *,
    material_role: str = "fact",
    source_type: str = "manual",
    ref_id: int | None = None,
    title: str,
    source_name: str = "",
    source_url: str = "",
    published_at: str = "",
    reliability_grade: str = "B",
    summary: str = "",
    content_excerpt: str = "",
    full_content: str = "",
    tags: list[str] | None = None,
    is_enabled: bool = True,
) -> dict:
    if material_role not in MATERIAL_ROLES:
        raise WritingRepoError(f"无效的素材角色：{material_role}")
    clean_title = (title or "").strip()
    if not clean_title:
        raise WritingRepoError("素材标题不能为空")
    now = db.now_str()
    with db.connect() as conn:
        # 同一项目、同一来源类型与 ref_id 且同一角色不重复插入，改为更新内容
        if ref_id is not None:
            dup = conn.execute(
                "SELECT id FROM writing_materials WHERE project_id = ? AND source_type = ? AND ref_id = ? AND material_role = ?",
                (int(project_id), source_type, int(ref_id), material_role),
            ).fetchone()
            if dup:
                conn.execute(
                    "UPDATE writing_materials SET title = ?, source_name = ?, source_url = ?, published_at = ?, "
                    "reliability_grade = ?, summary = ?, content_excerpt = ?, full_content = ?, tags_json = ?, "
                    "is_enabled = ?, updated_at = ? WHERE id = ?",
                    (
                        clean_title,
                        (source_name or "").strip(),
                        (source_url or "").strip(),
                        (published_at or "").strip(),
                        (reliability_grade or "B").strip(),
                        (summary or "").strip(),
                        (content_excerpt or "").strip(),
                        full_content or "",
                        _dumps(tags or []),
                        1 if is_enabled else 0,
                        now,
                        int(dup["id"]),
                    ),
                )
                row = conn.execute("SELECT * FROM writing_materials WHERE id = ?", (int(dup["id"]),)).fetchone()
                return _hydrate_material(row)
        max_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) FROM writing_materials WHERE project_id = ?",
            (int(project_id),),
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO writing_materials "
            "(project_id, material_role, source_type, ref_id, title, source_name, source_url, "
            "published_at, reliability_grade, summary, content_excerpt, full_content, tags_json, "
            "is_enabled, sort_order, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(project_id),
                material_role,
                source_type,
                int(ref_id) if ref_id is not None else None,
                clean_title,
                (source_name or "").strip(),
                (source_url or "").strip(),
                (published_at or "").strip(),
                (reliability_grade or "B").strip(),
                (summary or "").strip(),
                (content_excerpt or "").strip(),
                full_content or "",
                _dumps(tags or []),
                1 if is_enabled else 0,
                int(max_order) + 1,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM writing_materials WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        return _hydrate_material(row)


def list_materials(
    project_id: int,
    *,
    material_role: str = "",
    enabled_only: bool = False,
) -> list[dict]:
    sql = "SELECT * FROM writing_materials WHERE project_id = ?"
    params: list[Any] = [int(project_id)]
    if material_role:
        sql += " AND material_role = ?"
        params.append(material_role)
    if enabled_only:
        sql += " AND is_enabled = 1"
    sql += " ORDER BY CASE material_role WHEN 'fact' THEN 0 WHEN 'opinion' THEN 1 ELSE 2 END, sort_order ASC, id ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate_material(r) for r in rows]


def get_material(material_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM writing_materials WHERE id = ?", (int(material_id),)).fetchone()
        return _hydrate_material(row) if row else None


def set_material_enabled(material_id: int, enabled: bool) -> bool:
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE writing_materials SET is_enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, db.now_str(), int(material_id)),
        )
        return cur.rowcount > 0


def update_material_role(material_id: int, material_role: str) -> bool:
    if material_role not in MATERIAL_ROLES:
        raise WritingRepoError(f"无效的素材角色：{material_role}")
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE writing_materials SET material_role = ?, updated_at = ? WHERE id = ?",
            (material_role, db.now_str(), int(material_id)),
        )
        return cur.rowcount > 0


def delete_material(material_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM writing_materials WHERE id = ?", (int(material_id),))
        return cur.rowcount > 0


# ==================== 3. Writing Opinions ====================


def _hydrate_opinion(row: Any) -> dict:
    item = dict(row)
    item["extraction"] = _loads(item.get("extraction_json"), {})
    item["to_verify"] = _loads(item.get("to_verify"), [])
    item["scores"] = _loads(item.get("scores_json"), {})
    item["is_selected"] = bool(item.get("is_selected", 0))
    item["is_user_edited"] = bool(item.get("is_user_edited", 0))
    return item


def save_opinion_batch(
    project_id: int,
    *,
    extraction: dict,
    opinions: list[dict],
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
) -> list[dict]:
    now = db.now_str()
    created_ids: list[int] = []
    with db.connect() as conn:
        max_batch = conn.execute(
            "SELECT COALESCE(MAX(batch_no), 0) FROM writing_opinions WHERE project_id = ?",
            (int(project_id),),
        ).fetchone()[0]
        batch_no = int(max_batch) + 1
        for op in opinions:
            cur = conn.execute(
                "INSERT INTO writing_opinions "
                "(project_id, batch_no, extraction_json, direction_type, title, core_judgment, "
                "fact_basis, analysis_logic, content_value, to_verify, scores_json, weighted_score, "
                "is_selected, is_user_edited, provider_name, model_name, prompt_name, prompt_version, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(project_id),
                    batch_no,
                    _dumps(extraction or {}),
                    str(op.get("direction_type") or "").strip(),
                    str(op.get("title") or "未命名观点").strip(),
                    str(op.get("core_judgment") or "").strip(),
                    str(op.get("fact_basis") or "").strip(),
                    str(op.get("analysis_logic") or "").strip(),
                    str(op.get("content_value") or "").strip(),
                    _dumps(op.get("to_verify") or []),
                    _dumps(op.get("scores") or {}),
                    round(float(op.get("weighted_score") or 0.0), 2),
                    1 if op.get("is_user_edited") else 0,
                    provider_name,
                    model_name,
                    prompt_name,
                    prompt_version,
                    now,
                    now,
                ),
            )
            created_ids.append(int(cur.lastrowid))
    return [get_opinion(oid) for oid in created_ids if get_opinion(oid) is not None]  # type: ignore[misc]


def get_opinion(opinion_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM writing_opinions WHERE id = ?", (int(opinion_id),)).fetchone()
        return _hydrate_opinion(row) if row else None


def list_opinions(project_id: int, *, latest_batch_only: bool = False) -> list[dict]:
    with db.connect() as conn:
        if latest_batch_only:
            max_batch = conn.execute(
                "SELECT MAX(batch_no) FROM writing_opinions WHERE project_id = ?", (int(project_id),)
            ).fetchone()[0]
            if not max_batch:
                return []
            rows = conn.execute(
                "SELECT * FROM writing_opinions WHERE project_id = ? AND batch_no = ? "
                "ORDER BY is_selected DESC, weighted_score DESC, id ASC",
                (int(project_id), int(max_batch)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM writing_opinions WHERE project_id = ? "
                "ORDER BY batch_no DESC, is_selected DESC, weighted_score DESC, id ASC",
                (int(project_id),),
            ).fetchall()
        return [_hydrate_opinion(r) for r in rows]


def select_opinion(project_id: int, opinion_id: int) -> dict:
    op = get_opinion(opinion_id)
    if op is None or int(op["project_id"]) != int(project_id):
        raise WritingRepoError(f"观点不存在：#{opinion_id}")
    now = db.now_str()
    with db.connect() as conn:
        conn.execute("UPDATE writing_opinions SET is_selected = 0 WHERE project_id = ?", (int(project_id),))
        conn.execute(
            "UPDATE writing_opinions SET is_selected = 1, updated_at = ? WHERE id = ?",
            (now, int(opinion_id)),
        )
    update_project(
        project_id,
        selected_opinion_id=int(opinion_id),
        personal_viewpoint=op["core_judgment"],
    )
    return get_opinion(opinion_id)  # type: ignore[return-value]


def update_opinion(
    opinion_id: int,
    *,
    title: str | None = None,
    core_judgment: str | None = None,
    fact_basis: str | None = None,
    analysis_logic: str | None = None,
    content_value: str | None = None,
    to_verify: list[str] | None = None,
) -> dict:
    op = get_opinion(opinion_id)
    if op is None:
        raise WritingRepoError(f"观点不存在：#{opinion_id}")
    new_title = op["title"] if title is None else title.strip()
    new_judgment = op["core_judgment"] if core_judgment is None else core_judgment.strip()
    if not new_title or not new_judgment:
        raise WritingRepoError("观点标题与核心判断不能为空")
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE writing_opinions SET title = ?, core_judgment = ?, fact_basis = ?, analysis_logic = ?, "
            "content_value = ?, to_verify = ?, is_user_edited = 1, updated_at = ? WHERE id = ?",
            (
                new_title,
                new_judgment,
                op["fact_basis"] if fact_basis is None else fact_basis.strip(),
                op["analysis_logic"] if analysis_logic is None else analysis_logic.strip(),
                op["content_value"] if content_value is None else content_value.strip(),
                _dumps(op["to_verify"] if to_verify is None else to_verify),
                now,
                int(opinion_id),
            ),
        )
    if op["is_selected"]:
        update_project(int(op["project_id"]), personal_viewpoint=new_judgment)
    return get_opinion(opinion_id)  # type: ignore[return-value]


def create_manual_opinion(
    project_id: int,
    *,
    title: str,
    core_judgment: str,
    fact_basis: str = "",
    analysis_logic: str = "",
    content_value: str = "",
    direction_type: str = "作者自拟观点",
    select_now: bool = True,
) -> dict:
    clean_title = (title or "").strip()
    clean_judgment = (core_judgment or "").strip()
    if not clean_title or not clean_judgment:
        raise WritingRepoError("自拟观点的标题和核心判断不能为空")
    saved = save_opinion_batch(
        project_id,
        extraction={"source": "manual"},
        opinions=[
            {
                "direction_type": direction_type,
                "title": clean_title,
                "core_judgment": clean_judgment,
                "fact_basis": fact_basis,
                "analysis_logic": analysis_logic,
                "content_value": content_value,
                "is_user_edited": True,
            }
        ],
        provider_name="人工自拟",
        model_name="manual",
    )[0]
    if select_now:
        return select_opinion(project_id, saved["id"])
    return saved


# ==================== 4. Article Outlines ====================


def _hydrate_outline(row: Any) -> dict:
    item = dict(row)
    item["sections"] = _loads(item.get("sections_json"), [])
    item["key_data_needed"] = _loads(item.get("key_data_needed"), [])
    item["chain_points"] = _loads(item.get("chain_points"), [])
    item["risk_points"] = _loads(item.get("risk_points"), [])
    item["is_confirmed"] = bool(item.get("is_confirmed", 0))
    item["is_user_edited"] = bool(item.get("is_user_edited", 0))
    return item


def save_outline(
    project_id: int,
    *,
    opinion_id: int | None = None,
    title_suggestion: str = "",
    lead_idea: str = "",
    target_length: int = 420,
    sections: list[dict] | None = None,
    key_data_needed: list[str] | None = None,
    chain_points: list[str] | None = None,
    risk_points: list[str] | None = None,
    closing_idea: str = "",
    is_confirmed: bool = False,
    is_user_edited: bool = False,
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
) -> dict:
    now = db.now_str()
    with db.connect() as conn:
        max_ver = conn.execute(
            "SELECT COALESCE(MAX(version_no), 0) FROM article_outlines WHERE project_id = ?",
            (int(project_id),),
        ).fetchone()[0]
        ver_no = int(max_ver) + 1
        if is_confirmed:
            conn.execute("UPDATE article_outlines SET is_confirmed = 0 WHERE project_id = ?", (int(project_id),))
        cur = conn.execute(
            "INSERT INTO article_outlines "
            "(project_id, opinion_id, version_no, title_suggestion, lead_idea, target_length, "
            "sections_json, key_data_needed, chain_points, risk_points, closing_idea, "
            "is_confirmed, is_user_edited, provider_name, model_name, prompt_name, prompt_version, "
            "created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(project_id),
                int(opinion_id) if opinion_id else None,
                ver_no,
                (title_suggestion or "").strip(),
                (lead_idea or "").strip(),
                max(80, int(target_length)),
                _dumps(sections or []),
                _dumps(key_data_needed or []),
                _dumps(chain_points or []),
                _dumps(risk_points or []),
                (closing_idea or "").strip(),
                1 if is_confirmed else 0,
                1 if is_user_edited else 0,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                now,
                now,
            ),
        )
        oid = int(cur.lastrowid)
    update_project(project_id, selected_outline_id=oid)
    return get_outline(oid)  # type: ignore[return-value]


def get_outline(outline_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_outlines WHERE id = ?", (int(outline_id),)).fetchone()
        return _hydrate_outline(row) if row else None


def list_outlines(project_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM article_outlines WHERE project_id = ? ORDER BY version_no DESC, id DESC",
            (int(project_id),),
        ).fetchall()
        return [_hydrate_outline(r) for r in rows]


def update_outline(
    outline_id: int,
    *,
    title_suggestion: str | None = None,
    lead_idea: str | None = None,
    target_length: int | None = None,
    sections: list[dict] | None = None,
    key_data_needed: list[str] | None = None,
    chain_points: list[str] | None = None,
    risk_points: list[str] | None = None,
    closing_idea: str | None = None,
    confirm: bool = True,
) -> dict:
    existing = get_outline(outline_id)
    if existing is None:
        raise WritingRepoError(f"文章大纲不存在：#{outline_id}")
    now = db.now_str()
    project_id = int(existing["project_id"])
    with db.connect() as conn:
        if confirm:
            conn.execute("UPDATE article_outlines SET is_confirmed = 0 WHERE project_id = ?", (project_id,))
        conn.execute(
            "UPDATE article_outlines SET title_suggestion = ?, lead_idea = ?, target_length = ?, "
            "sections_json = ?, key_data_needed = ?, chain_points = ?, risk_points = ?, "
            "closing_idea = ?, is_confirmed = ?, is_user_edited = 1, updated_at = ? WHERE id = ?",
            (
                existing["title_suggestion"] if title_suggestion is None else title_suggestion.strip(),
                existing["lead_idea"] if lead_idea is None else lead_idea.strip(),
                existing["target_length"] if target_length is None else max(80, int(target_length)),
                _dumps(existing["sections"] if sections is None else sections),
                _dumps(existing["key_data_needed"] if key_data_needed is None else key_data_needed),
                _dumps(existing["chain_points"] if chain_points is None else chain_points),
                _dumps(existing["risk_points"] if risk_points is None else risk_points),
                existing["closing_idea"] if closing_idea is None else closing_idea.strip(),
                1 if confirm else int(existing["is_confirmed"]),
                now,
                int(outline_id),
            ),
        )
    if confirm:
        update_project(project_id, selected_outline_id=int(outline_id))
    return get_outline(outline_id)  # type: ignore[return-value]


# ==================== 5. Generated Articles & Versions ====================


def _hydrate_article(row: Any) -> dict:
    item = dict(row)
    item["article_type_label"] = ARTICLE_TYPES.get(item.get("article_type", ""), item.get("article_type", ""))
    item["publish_status_label"] = PUBLISH_STATUSES.get(
        item.get("publish_status") or item.get("status") or "draft", "草稿箱"
    )
    item["title_candidates"] = _loads(item.get("title_candidates"), [])
    item["opening_candidates"] = _loads(item.get("opening_candidates"), [])
    item["data_sources"] = _loads(item.get("data_sources"), [])
    item["related_article_ids"] = [int(x) for x in _loads(item.get("related_article_ids"), []) if str(x).isdigit()]
    item["sections"] = _loads(item.get("sections_json"), [])
    item["comparison"] = _loads(item.get("comparison_dimensions"), {})
    item["material_snapshot"] = _loads(item.get("material_snapshot"), [])
    item["is_manual_edited"] = bool(item.get("is_manual_edited", 0))
    item["is_favorite"] = bool(item.get("is_favorite", 0))
    return item


def _hydrate_version(row: Any) -> dict:
    item = dict(row)
    item["sections"] = _loads(item.get("sections_json"), [])
    return item


def create_generated_article(
    *,
    project_id: int | None = None,
    preference_id: int | None = None,
    article_type: str = "viewpoint_micro",
    industry: str = "",
    hot_topic_id: int | None = None,
    related_article_ids: list[int] | None = None,
    opinion_id: int | None = None,
    outline_id: int | None = None,
    variant_key: str = "main",
    variant_label: str = "",
    title: str,
    lead_paragraph: str = "",
    content: str,
    core_viewpoint: str = "",
    sections: list[dict] | None = None,
    comparison: dict | None = None,
    data_sources: list | None = None,
    material_snapshot: list | None = None,
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    change_type: str = "ai_generated",
    change_note: str = "",
    set_active_on_project: bool = True,
) -> dict:
    clean_title = (title or "").strip() or "未命名作品"
    clean_content = (content or "").strip()
    if not clean_content:
        raise WritingRepoError("生成文章正文不能为空")
    wc = count_words(clean_content)
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO generated_articles "
            "(project_id, preference_id, article_type, industry, hot_topic_id, related_article_ids, "
            "opinion_id, outline_id, variant_key, variant_label, version_no, latest_version_no, "
            "title, lead_paragraph, content, core_viewpoint, sections_json, comparison_dimensions, "
            "data_sources, material_snapshot, word_count, provider_name, model_name, prompt_name, "
            "prompt_version, is_manual_edited, is_favorite, status, publish_status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'draft', 'draft', ?, ?)",
            (
                int(project_id) if project_id else None,
                int(preference_id) if preference_id else None,
                article_type,
                (industry or "").strip(),
                int(hot_topic_id) if hot_topic_id else None,
                _dumps(related_article_ids or []),
                int(opinion_id) if opinion_id else None,
                int(outline_id) if outline_id else None,
                variant_key or "main",
                (variant_label or "").strip(),
                clean_title,
                (lead_paragraph or "").strip(),
                clean_content,
                (core_viewpoint or "").strip(),
                _dumps(sections or []),
                _dumps(comparison or {}),
                _dumps(data_sources or []),
                _dumps(material_snapshot or []),
                wc,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                now,
                now,
            ),
        )
        art_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO article_versions "
            "(generated_article_id, project_id, version_no, title, lead_paragraph, content, "
            "core_viewpoint, sections_json, change_type, before_content, after_content, change_note, "
            "word_count, provider_name, model_name, prompt_name, prompt_version, created_at) "
            "VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                art_id,
                int(project_id) if project_id else None,
                clean_title,
                (lead_paragraph or "").strip(),
                clean_content,
                (core_viewpoint or "").strip(),
                _dumps(sections or []),
                change_type,
                clean_content,
                (change_note or f"初始生成（{variant_label or ARTICLE_TYPES.get(article_type, article_type)}）").strip(),
                wc,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                now,
            ),
        )
    if project_id and set_active_on_project:
        update_project(project_id, active_article_id=art_id)
    return get_generated_article(art_id)  # type: ignore[return-value]


def get_generated_article(article_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM generated_articles WHERE id = ?", (int(article_id),)).fetchone()
        return _hydrate_article(row) if row else None


def append_article_version(
    article_id: int,
    *,
    title: str | None = None,
    lead_paragraph: str | None = None,
    content: str,
    core_viewpoint: str | None = None,
    sections: list[dict] | None = None,
    change_type: str = "user_edit",
    optimization_action: str = "",
    optimization_request: str = "",
    change_note: str = "",
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    mark_manual: bool = False,
) -> dict:
    """追加新历史版本并同步当前版本指针，绝不覆盖任何旧版本记录。"""
    art = get_generated_article(article_id)
    if art is None:
        raise WritingRepoError(f"作品不存在：#{article_id}")
    clean_content = (content or "").strip()
    if not clean_content:
        raise WritingRepoError("正文内容不能为空")
    new_title = art["title"] if title is None else (title.strip() or art["title"])
    new_lead = art["lead_paragraph"] if lead_paragraph is None else lead_paragraph.strip()
    new_view = art["core_viewpoint"] if core_viewpoint is None else core_viewpoint.strip()
    new_sections = art["sections"] if sections is None else sections
    before = art["content"]
    wc = count_words(clean_content)
    now = db.now_str()

    with db.connect() as conn:
        max_ver = conn.execute(
            "SELECT COALESCE(MAX(version_no), 0) FROM article_versions WHERE generated_article_id = ?",
            (int(article_id),),
        ).fetchone()[0]
        next_ver = int(max_ver) + 1
        conn.execute(
            "INSERT INTO article_versions "
            "(generated_article_id, project_id, version_no, title, lead_paragraph, content, "
            "core_viewpoint, sections_json, change_type, optimization_action, optimization_request, "
            "before_content, after_content, change_note, word_count, provider_name, model_name, "
            "prompt_name, prompt_version, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(article_id),
                art.get("project_id"),
                next_ver,
                new_title,
                new_lead,
                clean_content,
                new_view,
                _dumps(new_sections),
                change_type,
                optimization_action,
                optimization_request,
                before,
                clean_content,
                (change_note or change_type).strip(),
                wc,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                now,
            ),
        )
        conn.execute(
            "UPDATE generated_articles SET title = ?, lead_paragraph = ?, content = ?, core_viewpoint = ?, "
            "sections_json = ?, word_count = ?, version_no = ?, latest_version_no = ?, "
            "is_manual_edited = ?, updated_at = ? WHERE id = ?",
            (
                new_title,
                new_lead,
                clean_content,
                new_view,
                _dumps(new_sections),
                wc,
                next_ver,
                next_ver,
                1 if (mark_manual or art["is_manual_edited"]) else 0,
                now,
                int(article_id),
            ),
        )
    return get_generated_article(article_id)  # type: ignore[return-value]


def list_article_versions(article_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM article_versions WHERE generated_article_id = ? ORDER BY version_no DESC, id DESC",
            (int(article_id),),
        ).fetchall()
        return [_hydrate_version(r) for r in rows]


def get_article_version(version_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_versions WHERE id = ?", (int(version_id),)).fetchone()
        return _hydrate_version(row) if row else None


def restore_article_version(article_id: int, version_id: int) -> dict:
    ver = get_article_version(version_id)
    if ver is None or int(ver["generated_article_id"]) != int(article_id):
        raise WritingRepoError(f"历史版本不存在：#{version_id}")
    return append_article_version(
        article_id,
        title=ver["title"],
        lead_paragraph=ver["lead_paragraph"],
        content=ver["content"],
        core_viewpoint=ver["core_viewpoint"],
        sections=ver["sections"],
        change_type="restore",
        change_note=f"从历史版本 v{ver['version_no']} 恢复为新版本",
        provider_name=ver.get("provider_name", ""),
        model_name=ver.get("model_name", ""),
    )


def list_generated_articles(
    *,
    project_id: int | None = None,
    publish_status: str = "",
    article_type: str = "",
    industry: str = "",
    favorite_only: bool = False,
    days: int | None = None,
    keyword: str = "",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    where = ["1=1"]
    params: list[Any] = []
    if project_id is not None:
        where.append("project_id = ?")
        params.append(int(project_id))
    if publish_status:
        where.append("publish_status = ?")
        params.append(publish_status)
    if article_type:
        where.append("article_type = ?")
        params.append(article_type)
    if industry:
        where.append("industry = ?")
        params.append(industry)
    if favorite_only:
        where.append("is_favorite = 1")
    if days is not None and days > 0:
        cutoff = (datetime.now() - timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
        where.append("updated_at >= ?")
        params.append(cutoff)
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        where.append("(title LIKE ? OR content LIKE ? OR core_viewpoint LIKE ? OR notes LIKE ?)")
        params.extend([like, like, like, like])
    clause = " AND ".join(where)
    with db.connect() as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM generated_articles WHERE {clause}", params).fetchone()[0])
        rows = conn.execute(
            f"SELECT * FROM generated_articles WHERE {clause} "
            "ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, max(1, int(limit)), max(0, int(offset))],
        ).fetchall()
    return [_hydrate_article(r) for r in rows], total


def set_article_favorite(article_id: int, favorite: bool) -> bool:
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE generated_articles SET is_favorite = ?, updated_at = ? WHERE id = ?",
            (1 if favorite else 0, db.now_str(), int(article_id)),
        )
        return cur.rowcount > 0


def set_article_publish_status(article_id: int, publish_status: str) -> dict:
    if publish_status not in PUBLISH_STATUSES:
        raise WritingRepoError(f"无效的发布状态：{publish_status}")
    with db.connect() as conn:
        conn.execute(
            "UPDATE generated_articles SET publish_status = ?, status = ?, updated_at = ? WHERE id = ?",
            (publish_status, publish_status, db.now_str(), int(article_id)),
        )
    art = get_generated_article(article_id)
    if art is None:
        raise WritingRepoError(f"作品不存在：#{article_id}")
    return art


def get_article_delete_impact(article_id: int) -> dict:
    """计算删除作品的影响范围，用于在界面向用户明确展示（绝不删除关联的热点和研究文章）。"""
    art = get_generated_article(article_id)
    if art is None:
        raise WritingRepoError(f"作品不存在：#{article_id}")
    with db.connect() as conn:
        versions = int(
            conn.execute("SELECT COUNT(*) FROM article_versions WHERE generated_article_id = ?", (int(article_id),)).fetchone()[0]
        )
        titles = int(
            conn.execute("SELECT COUNT(*) FROM article_titles WHERE generated_article_id = ?", (int(article_id),)).fetchone()[0]
        )
        diags = int(
            conn.execute("SELECT COUNT(*) FROM article_diagnostics WHERE generated_article_id = ?", (int(article_id),)).fetchone()[0]
        )
        checks = int(
            conn.execute("SELECT COUNT(*) FROM fact_check_records WHERE generated_article_id = ?", (int(article_id),)).fetchone()[0]
        )
        feedbacks = int(
            conn.execute("SELECT COUNT(*) FROM writing_feedback WHERE generated_article_id = ?", (int(article_id),)).fetchone()[0]
        )
    return {
        "article_id": int(article_id),
        "title": art["title"],
        "versions_count": versions,
        "titles_count": titles,
        "diagnostics_count": diags,
        "fact_checks_count": checks,
        "feedback_count": feedbacks,
        "preserves_hot_topic_id": art.get("hot_topic_id"),
        "preserves_research_article_ids": art.get("related_article_ids", []),
    }


def delete_generated_article(article_id: int) -> bool:
    """删除用户主动选择的作品及其版本/标题/诊断/核查子记录；绝不删除关联热点或研究资料库文章。"""
    aid = int(article_id)
    with db.connect() as conn:
        for child_table in (
            "article_versions",
            "article_titles",
            "article_diagnostics",
            "fact_check_records",
            "writing_feedback",
            "quality_score_details",
            "article_quality_reports",
            "fact_claims",
            "similarity_matches",
            "originality_check_records",
            "logic_check_records",
            "expression_check_records",
            "pre_publish_reviews",
            "article_optimization_records",
            "quality_feedback_records",
        ):
            if db._table_exists(conn, child_table):
                conn.execute(f"DELETE FROM {child_table} WHERE generated_article_id = ?", (aid,))
        conn.execute(
            "UPDATE writing_projects SET active_article_id = NULL WHERE active_article_id = ?",
            (aid,),
        )
        cur = conn.execute("DELETE FROM generated_articles WHERE id = ?", (aid,))
        return cur.rowcount > 0


# ==================== 6. Titles & Openings ====================


def _hydrate_title_item(row: Any) -> dict:
    item = dict(row)
    item["compliance_warnings"] = _loads(item.get("compliance_warnings"), [])
    item["is_selected"] = bool(item.get("is_selected", 0))
    return item


def save_title_items(
    *,
    project_id: int | None,
    generated_article_id: int | None,
    item_kind: str,
    items: list[dict],
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
) -> list[dict]:
    if item_kind not in ("title", "opening"):
        raise WritingRepoError(f"无效的类型：{item_kind}")
    now = db.now_str()
    ids: list[int] = []
    with db.connect() as conn:
        for entry in items:
            text = str(entry.get("content") or "").strip()
            if not text:
                continue
            cur = conn.execute(
                "INSERT INTO article_titles "
                "(project_id, generated_article_id, item_kind, style_type, content, attraction_point, "
                "applicable_style, potential_issue, compliance_warnings, is_selected, "
                "provider_name, model_name, prompt_name, prompt_version, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
                (
                    int(project_id) if project_id else None,
                    int(generated_article_id) if generated_article_id else None,
                    item_kind,
                    str(entry.get("style_type") or "").strip(),
                    text,
                    str(entry.get("attraction_point") or "").strip(),
                    str(entry.get("applicable_style") or "").strip(),
                    str(entry.get("potential_issue") or "").strip(),
                    _dumps(entry.get("compliance_warnings") or []),
                    provider_name,
                    model_name,
                    prompt_name,
                    prompt_version,
                    now,
                ),
            )
            ids.append(int(cur.lastrowid))
        if generated_article_id and item_kind == "title":
            all_titles = [
                str(r["content"])
                for r in conn.execute(
                    "SELECT content FROM article_titles WHERE generated_article_id = ? AND item_kind = 'title' ORDER BY id DESC LIMIT 12",
                    (int(generated_article_id),),
                ).fetchall()
            ]
            conn.execute(
                "UPDATE generated_articles SET title_candidates = ?, updated_at = ? WHERE id = ?",
                (_dumps(all_titles), now, int(generated_article_id)),
            )
        elif generated_article_id and item_kind == "opening":
            all_openings = [
                str(r["content"])
                for r in conn.execute(
                    "SELECT content FROM article_titles WHERE generated_article_id = ? AND item_kind = 'opening' ORDER BY id DESC LIMIT 10",
                    (int(generated_article_id),),
                ).fetchall()
            ]
            conn.execute(
                "UPDATE generated_articles SET opening_candidates = ?, updated_at = ? WHERE id = ?",
                (_dumps(all_openings), now, int(generated_article_id)),
            )
    with db.connect() as conn:
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(f"SELECT * FROM article_titles WHERE id IN ({marks}) ORDER BY id ASC", ids).fetchall()
        return [_hydrate_title_item(r) for r in rows]


def list_title_items(
    *,
    generated_article_id: int | None = None,
    project_id: int | None = None,
    item_kind: str = "title",
) -> list[dict]:
    sql = "SELECT * FROM article_titles WHERE item_kind = ?"
    params: list[Any] = [item_kind]
    if generated_article_id is not None:
        sql += " AND generated_article_id = ?"
        params.append(int(generated_article_id))
    elif project_id is not None:
        sql += " AND project_id = ?"
        params.append(int(project_id))
    sql += " ORDER BY is_selected DESC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate_title_item(r) for r in rows]


def apply_title_or_opening(article_id: int, item_id: int) -> dict:
    """将选中的候选标题或开头应用到文章，并自动生成新版本（绝不直接覆盖旧版本）。"""
    art = get_generated_article(article_id)
    if art is None:
        raise WritingRepoError(f"作品不存在：#{article_id}")
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_titles WHERE id = ?", (int(item_id),)).fetchone()
        if row is None:
            raise WritingRepoError(f"候选项不存在：#{item_id}")
        item = _hydrate_title_item(row)
        conn.execute(
            "UPDATE article_titles SET is_selected = 0 WHERE generated_article_id = ? AND item_kind = ?",
            (int(article_id), item["item_kind"]),
        )
        conn.execute("UPDATE article_titles SET is_selected = 1 WHERE id = ?", (int(item_id),))

    if item["item_kind"] == "title":
        return append_article_version(
            article_id,
            title=item["content"],
            content=art["content"],
            change_type="apply_title",
            optimization_action="optimize_title",
            change_note=f"采用候选标题（{item['style_type']}）：{item['content'][:36]}",
        )
    # 替换首段开头并保留后续段落
    paragraphs = [p.strip() for p in art["content"].split("\n\n") if p.strip()]
    if len(paragraphs) > 1:
        new_body = item["content"].strip() + "\n\n" + "\n\n".join(paragraphs[1:])
    else:
        new_body = item["content"].strip() + "\n\n" + art["content"].strip()
    return append_article_version(
        article_id,
        lead_paragraph=item["content"].strip(),
        content=new_body,
        change_type="apply_opening",
        optimization_action="optimize_opening",
        change_note=f"采用候选开头（{item['style_type']}）",
    )


# ==================== 7. Fact Check & Diagnostics ====================


def _hydrate_fact_check(row: Any) -> dict:
    item = dict(row)
    item["claims"] = _loads(item.get("claims_json"), [])
    item["twelve_checks"] = _loads(item.get("twelve_checks_json"), [])
    item["fifteen_checks"] = _loads(item.get("fifteen_checks_json"), [])
    item["company_warnings"] = _loads(item.get("company_guard_warnings_json"), [])
    item["investment_warnings"] = _loads(item.get("investment_compliance_warnings_json"), [])
    item["realtime_available"] = bool(item.get("realtime_available", 0))
    item["external_search_used"] = bool(item.get("external_search_used", 0))
    with db.connect() as conn:
        if db._table_exists(conn, "fact_claims") and item.get("id"):
            fc_rows = conn.execute(
                "SELECT * FROM fact_claims WHERE fact_check_record_id = ? ORDER BY claim_index ASC",
                (int(item["id"]),),
            ).fetchall()
            item["fact_claims"] = [dict(r) for r in fc_rows]
        else:
            item["fact_claims"] = []
    return item


def save_fact_check_record(
    *,
    generated_article_id: int | None,
    project_id: int | None,
    article_version_id: int | None = None,
    article_version_no: int = 1,
    title_snapshot: str = "",
    content_snapshot: str = "",
    realtime_available: bool = False,
    external_search_used: bool = False,
    realtime_notice: str = "",
    overall_status: str = "warning",
    summary: str = "",
    claims: list[dict] | None = None,
    twelve_checks: list[dict] | None = None,
    fifteen_checks: list[dict] | None = None,
    company_warnings: list[str] | None = None,
    investment_warnings: list[str] | None = None,
    conflict_count: int = 0,
    partial_count: int = 0,
    outdated_count: int = 0,
    confidence_score: float = 0.78,
    error_message: str = "",
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
) -> dict:
    claim_list = claims or []
    counts = {k: 0 for k in FACT_CLAIM_STATUSES}
    for c in claim_list:
        st = str(c.get("status") or "")
        if st in counts:
            counts[st] += 1
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO fact_check_records "
            "(generated_article_id, project_id, article_version_id, article_version_no, title_snapshot, content_snapshot, "
            "realtime_available, external_search_used, realtime_notice, overall_status, summary, claims_json, "
            "twelve_checks_json, fifteen_checks_json, company_guard_warnings_json, investment_compliance_warnings_json, "
            "sourced_count, need_verify_count, unproven_count, opinion_count, conflict_count, partial_count, "
            "outdated_count, confidence_score, error_message, provider_name, model_name, "
            "prompt_name, prompt_version, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id) if generated_article_id else None,
                int(project_id) if project_id else None,
                int(article_version_id) if article_version_id else None,
                int(article_version_no),
                title_snapshot,
                content_snapshot,
                1 if realtime_available else 0,
                1 if external_search_used else 0,
                realtime_notice,
                overall_status,
                summary,
                _dumps(claim_list),
                _dumps(twelve_checks or []),
                _dumps(fifteen_checks or []),
                _dumps(company_warnings or []),
                _dumps(investment_warnings or []),
                counts["sourced"],
                counts["need_verify"],
                counts["unproven"],
                counts["opinion"],
                int(conflict_count),
                int(partial_count),
                int(outdated_count),
                round(float(confidence_score), 2),
                error_message,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                now,
            ),
        )
        fc_id = int(cur.lastrowid)
        if generated_article_id:
            conn.execute(
                "UPDATE generated_articles SET latest_fact_check_id = ?, fact_check_status = ?, updated_at = ? WHERE id = ?",
                (fc_id, overall_status, now, int(generated_article_id)),
            )
    return get_fact_check_record(fc_id)  # type: ignore[return-value]


def get_fact_check_record(record_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM fact_check_records WHERE id = ?", (int(record_id),)).fetchone()
        return _hydrate_fact_check(row) if row else None


def list_fact_check_records(
    *, generated_article_id: int | None = None, project_id: int | None = None, limit: int = 30
) -> list[dict]:
    sql = "SELECT * FROM fact_check_records WHERE 1=1"
    params: list[Any] = []
    if generated_article_id is not None:
        sql += " AND generated_article_id = ?"
        params.append(int(generated_article_id))
    if project_id is not None:
        sql += " AND project_id = ?"
        params.append(int(project_id))
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate_fact_check(r) for r in rows]


def get_latest_fact_check(article_id: int) -> dict | None:
    items = list_fact_check_records(generated_article_id=article_id, limit=1)
    return items[0] if items else None


def _hydrate_diagnostic(row: Any) -> dict:
    item = dict(row)
    item["dimensions"] = _loads(item.get("dimension_scores_json"), {})
    item["strengths"] = _loads(item.get("strengths_json"), [])
    item["issues"] = _loads(item.get("issues_json"), [])
    item["must_fix"] = _loads(item.get("must_fix_json"), [])
    item["suggestions"] = _loads(item.get("suggestions_json"), [])
    item["optional_directions"] = _loads(item.get("optional_directions_json"), [])
    item["ai_tone_hits"] = _loads(item.get("ai_tone_hits_json"), [])
    item["originality_warnings"] = _loads(item.get("originality_warnings_json"), [])
    item["fact_accuracy_capped"] = bool(item.get("fact_accuracy_capped", 0))
    return item


def save_diagnostic_record(
    *,
    generated_article_id: int | None,
    project_id: int | None,
    article_version_no: int = 1,
    title_snapshot: str = "",
    content_snapshot: str = "",
    overall_score: float,
    dimensions: dict,
    fact_accuracy_capped: bool = False,
    strengths: list[str] | None = None,
    issues: list[str] | None = None,
    must_fix: list[str] | None = None,
    suggestions: list[str] | None = None,
    optional_directions: list[str] | None = None,
    ai_tone_hits: list[str] | None = None,
    originality_warnings: list[str] | None = None,
    summary: str = "",
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
) -> dict:
    now = db.now_str()
    score = round(float(overall_score), 2)
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO article_diagnostics "
            "(generated_article_id, project_id, article_version_no, title_snapshot, content_snapshot, "
            "overall_score, dimension_scores_json, fact_accuracy_capped, strengths_json, issues_json, "
            "must_fix_json, suggestions_json, optional_directions_json, ai_tone_hits_json, "
            "originality_warnings_json, summary, provider_name, model_name, prompt_name, prompt_version, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id) if generated_article_id else None,
                int(project_id) if project_id else None,
                int(article_version_no),
                title_snapshot,
                content_snapshot,
                score,
                _dumps(dimensions or {}),
                1 if fact_accuracy_capped else 0,
                _dumps(strengths or []),
                _dumps(issues or []),
                _dumps(must_fix or []),
                _dumps(suggestions or []),
                _dumps(optional_directions or []),
                _dumps(ai_tone_hits or []),
                _dumps(originality_warnings or []),
                summary,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                now,
            ),
        )
        diag_id = int(cur.lastrowid)
        if generated_article_id:
            conn.execute(
                "UPDATE generated_articles SET latest_diagnosis_id = ?, quality_score = ?, updated_at = ? WHERE id = ?",
                (diag_id, score, now, int(generated_article_id)),
            )
    return get_diagnostic_record(diag_id)  # type: ignore[return-value]


def get_diagnostic_record(diag_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_diagnostics WHERE id = ?", (int(diag_id),)).fetchone()
        return _hydrate_diagnostic(row) if row else None


def list_diagnostic_records(
    *, generated_article_id: int | None = None, project_id: int | None = None, limit: int = 30
) -> list[dict]:
    sql = "SELECT * FROM article_diagnostics WHERE 1=1"
    params: list[Any] = []
    if generated_article_id is not None:
        sql += " AND generated_article_id = ?"
        params.append(int(generated_article_id))
    if project_id is not None:
        sql += " AND project_id = ?"
        params.append(int(project_id))
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate_diagnostic(r) for r in rows]


# ==================== 8. Writing Feedback & Task Logs ====================


def _hydrate_feedback(row: Any) -> dict:
    item = dict(row)
    item["feedback_tags"] = _loads(item.get("feedback_tags_json"), [])
    item["learned_points"] = _loads(item.get("learned_points_json"), [])
    item["is_satisfied"] = bool(item.get("is_satisfied", 0))
    item["applied_to_pref"] = bool(item.get("applied_to_pref", 0))
    return item


def add_writing_feedback(
    *,
    generated_article_id: int | None,
    project_id: int | None = None,
    article_type: str = "",
    industry: str = "",
    feedback_tags: list[str] | None = None,
    comment: str = "",
    learned_points: list[str] | None = None,
) -> dict:
    tags = [t.strip() for t in (feedback_tags or []) if t and t.strip()]
    invalid = [t for t in tags if t not in WRITING_FEEDBACK_TAGS]
    if invalid:
        raise WritingRepoError(f"不支持的反馈标签：{', '.join(invalid)}")
    clean_comment = (comment or "").strip()
    if not tags and not clean_comment:
        raise WritingRepoError("请至少选择一个反馈标签或填写具体修改意见")
    is_satisfied = 1 if "这篇文章满意" in tags else 0
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO writing_feedback "
            "(generated_article_id, project_id, article_type, industry, feedback_tags_json, "
            "is_satisfied, comment, learned_points_json, applied_to_pref, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (
                int(generated_article_id) if generated_article_id else None,
                int(project_id) if project_id else None,
                (article_type or "").strip(),
                (industry or "").strip(),
                _dumps(tags),
                is_satisfied,
                clean_comment,
                _dumps(learned_points or []),
                now,
                now,
            ),
        )
        fid = int(cur.lastrowid)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM writing_feedback WHERE id = ?", (fid,)).fetchone()
        return _hydrate_feedback(row)


def list_writing_feedback(
    *,
    generated_article_id: int | None = None,
    article_type: str = "",
    industry: str = "",
    limit: int = 50,
) -> list[dict]:
    sql = "SELECT * FROM writing_feedback WHERE 1=1"
    params: list[Any] = []
    if generated_article_id is not None:
        sql += " AND generated_article_id = ?"
        params.append(int(generated_article_id))
    if article_type:
        sql += " AND article_type = ?"
        params.append(article_type)
    if industry:
        sql += " AND industry = ?"
        params.append(industry)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate_feedback(r) for r in rows]


def start_task_log(
    *,
    project_id: int | None,
    generated_article_id: int | None = None,
    step_name: str,
    task_type: str,
    prompt_name: str = "",
    prompt_version: str = "",
    input_chars: int = 0,
    input_summary: str = "",
) -> int:
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO writing_task_logs "
            "(project_id, generated_article_id, step_name, task_type, prompt_name, prompt_version, "
            "status, input_chars, input_summary, started_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)",
            (
                int(project_id) if project_id else None,
                int(generated_article_id) if generated_article_id else None,
                step_name,
                task_type,
                prompt_name,
                prompt_version,
                max(0, int(input_chars)),
                (input_summary or "")[:300],
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def finish_task_log(
    log_id: int,
    *,
    status: str,
    provider_name: str = "",
    model_name: str = "",
    retry_count: int = 0,
    latency_ms: int = 0,
    output_chars: int = 0,
    output_summary: str = "",
    error_message: str = "",
    generated_article_id: int | None = None,
) -> None:
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE writing_task_logs SET status = ?, provider_name = ?, model_name = ?, "
            "retry_count = ?, latency_ms = ?, output_chars = ?, output_summary = ?, "
            "error_message = ?, generated_article_id = COALESCE(?, generated_article_id), "
            "finished_at = ? WHERE id = ?",
            (
                status,
                provider_name,
                model_name,
                max(0, int(retry_count)),
                max(0, int(latency_ms)),
                max(0, int(output_chars)),
                (output_summary or "")[:300],
                (error_message or "")[:600],
                int(generated_article_id) if generated_article_id else None,
                now,
                int(log_id),
            ),
        )


def list_task_logs(project_id: int | None = None, *, limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM writing_task_logs WHERE 1=1"
    params: list[Any] = []
    if project_id is not None:
        sql += " AND project_id = ?"
        params.append(int(project_id))
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
