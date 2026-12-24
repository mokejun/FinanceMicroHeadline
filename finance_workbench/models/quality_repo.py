"""第四阶段质量诊断、原创性检查、发布前审核、规则配置与个人质量偏好仓储层。

严格保障：
1. 每次诊断、核查、原创性检查、逻辑检查、表达检查、发布前审核、优化均新增独立记录，绝不覆盖历史结果。
2. 保留系统默认规则（default_config_json），用户修改规则时记录历史且可随时一键恢复默认、导入导出。
3. 个人质量偏好学习支持开关控制，未经用户显式确认绝不修改全局配置。
"""

from __future__ import annotations

import copy
import json
import sqlite3
from typing import Any

from finance_workbench import db
from finance_workbench.models import articles as legacy_articles_repo
from finance_workbench.models import materials_repo, writing_studio_repo


class QualityRepoError(ValueError):
    """质量诊断与审核仓储异常。"""


# 9大综合评分维度（满分合计 100 分）
SCORE_DIMENSIONS: list[tuple[str, str]] = [
    ("fact_accuracy", "事实准确性"),
    ("independent_view", "独立观点"),
    ("info_increment", "信息增量"),
    ("logic_completeness", "逻辑完整性"),
    ("opening_attraction", "开头吸引力"),
    ("title_quality", "标题质量"),
    ("natural_expression", "表达自然度"),
    ("industry_value", "产业分析价值"),
    ("reader_resonance", "读者共鸣"),
]

# 五种文章体裁的默认 100 分制权重配置
DEFAULT_WEIGHTS_BY_TYPE: dict[str, dict[str, float]] = {
    "viewpoint_micro": {
        "fact_accuracy": 20.0,
        "independent_view": 15.0,
        "info_increment": 15.0,
        "logic_completeness": 10.0,
        "opening_attraction": 10.0,
        "title_quality": 10.0,
        "natural_expression": 10.0,
        "industry_value": 5.0,
        "reader_resonance": 5.0,
    },
    "news_micro": {
        "fact_accuracy": 24.0,
        "independent_view": 14.0,
        "info_increment": 20.0,
        "logic_completeness": 10.0,
        "opening_attraction": 10.0,
        "title_quality": 10.0,
        "natural_expression": 6.0,
        "industry_value": 4.0,
        "reader_resonance": 2.0,
    },
    "empathy_micro": {
        "fact_accuracy": 15.0,
        "independent_view": 15.0,
        "info_increment": 8.0,
        "logic_completeness": 10.0,
        "opening_attraction": 10.0,
        "title_quality": 10.0,
        "natural_expression": 15.0,
        "industry_value": 2.0,
        "reader_resonance": 15.0,
    },
    "chain_micro": {
        "fact_accuracy": 24.0,
        "independent_view": 12.0,
        "info_increment": 16.0,
        "logic_completeness": 12.0,
        "opening_attraction": 8.0,
        "title_quality": 8.0,
        "natural_expression": 6.0,
        "industry_value": 12.0,
        "reader_resonance": 2.0,
    },
    "deep_article": {
        "fact_accuracy": 25.0,
        "independent_view": 15.0,
        "info_increment": 16.0,
        "logic_completeness": 15.0,
        "opening_attraction": 5.0,
        "title_quality": 6.0,
        "natural_expression": 5.0,
        "industry_value": 10.0,
        "reader_resonance": 3.0,
    },
}

# 阶段四 7 类事实核查状态（兼容映射阶段三 4 类状态）
FACT_CLAIM_STATUSES_V4: dict[str, str] = {
    "reliable_supported": "已有可靠来源支持",
    "partial_supported": "存在部分来源支持",
    "missing_source": "缺少可靠来源",
    "source_conflict": "存在来源冲突",
    "possibly_outdated": "数据可能过时",
    "need_user_confirm": "需要用户进一步确认",
    "author_opinion": "属于作者分析判断，不属于客观事实",
}

PRE_PUBLISH_DECISIONS: dict[str, str] = {
    "ready_for_manual_confirm": "可以进入人工发布确认",
    "revise_before_publish": "建议修改后再发布",
    "hold_major_issues": "存在重大问题，暂不建议发布",
}

MANUAL_FINAL_STATUSES: dict[str, str] = {
    "pending_publish": "待发布",
    "published": "已发布",
    "on_hold": "暂缓发布",
    "abandoned": "已放弃",
}

QUALITY_FEEDBACK_TYPES: dict[str, str] = {
    "accept_fix": "接受诊断修改建议",
    "reject_fix": "拒绝诊断修改建议",
    "manual_sentence_edit": "手动改写句子",
    "approve_article": "认可当前文章质量",
    "inaccurate_diagnosis": "认为某项诊断不准确",
    "priority_dimensions": "更新最重视的质量维度",
}

DEFAULT_GLOBAL_COMMON_RULES: dict[str, Any] = {
    "fact_check_rules": {
        "cap_score_without_sources": 58.0,
        "cap_score_with_missing_or_conflict": 52.0,
        "cap_score_with_partial_or_confirm": 74.0,
        "outdated_year_cutoff": 2024,
        "strict_stock_code_check": True,
        "strict_order_contract_check": True,
    },
    "title_rules": {
        "min_length": 10,
        "max_length": 36,
        "forbid_clickbait_words": [
            "震惊",
            "刚刚突发内幕",
            "史诗级暴涨",
            "全线涨停",
            "翻十倍",
            "再不看就晚了",
            "一夜暴富",
            "绝密名单",
        ],
        "vague_buzzwords": ["赋能", "抓手", "生态闭环", "底层逻辑重构", "降维打击"],
    },
    "ai_style_blacklist": {
        "words": [
            "毋庸置疑",
            "不言而喻",
            "总而言之",
            "综上所述",
            "众所周知",
            "值得注意的是",
            "不容忽视的是",
            "一场没有硝烟的战争",
            "双刃剑",
        ],
        "sentence_patterns": [
            "真正值得关注的是",
            "真正值得思考的是",
            "这才是最值得思考的地方",
            "不仅……而且……更……",
            "你怎么看？欢迎在评论区留言",
            "让我们拭目以待",
            "在当今快速发展的时代背景下",
            "表面上看是……实则是……",
        ],
        "paragraph_structures": [
            "开头先用宏大时代背景铺垫三句以上才进入具体事件",
            "每段机械使用『第一、第二、第三』并列罗列且缺乏递进",
            "结尾固定用空洞展望加反问句收尾",
        ],
        "replacements": {
            "真正值得关注的是": "更关键的变化在于",
            "这才是最值得思考的地方": "往深一层看",
            "值得注意的是": "具体来看",
            "不容忽视的是": "同时需要留意",
            "总而言之": "回到投资与产业常识来看",
            "综上所述": "综合上下游账本来看",
            "让我们拭目以待": "后续可重点跟踪下季度订单与财报兑现情况",
            "你怎么看？欢迎在评论区留言": "",
        },
    },
    "forbidden_expressions": [
        "稳赚",
        "保本",
        "包赚",
        "确定上涨",
        "必涨",
        "保证收益",
        "无风险套利",
        "赶紧买入",
        "满仓干",
        "无脑抄底",
        "目标价看到",
    ],
    "logic_rules": {
        "max_paragraph_chars": 260,
        "max_sentence_chars": 95,
        "check_six_finance_fallacies": True,
    },
    "originality_rules": {
        "exact_span_min_chars": 15,
        "high_similarity_threshold": 0.42,
        "medium_similarity_threshold": 0.25,
        "single_doc_reliance_threshold": 0.38,
    },
}


def _dumps(val: Any) -> str:
    return json.dumps(val, ensure_ascii=False)


def _loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return copy.deepcopy(default)
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return copy.deepcopy(default)


def _default_type_rule_payload(article_type: str) -> dict[str, Any]:
    weights = copy.deepcopy(DEFAULT_WEIGHTS_BY_TYPE.get(article_type, DEFAULT_WEIGHTS_BY_TYPE["viewpoint_micro"]))
    min_words = 1200 if article_type == "deep_article" else 180
    max_words = 8000 if article_type == "deep_article" else 1200
    min_viewpoint_ratio = 0.25 if article_type == "news_micro" else 0.35
    return {
        "weights": weights,
        "min_words": min_words,
        "max_words": max_words,
        "min_non_news_viewpoint_ratio": min_viewpoint_ratio,
        "require_chain_depth": article_type in ("chain_micro", "deep_article"),
        "require_empathy_check": article_type in ("viewpoint_micro", "empathy_micro"),
    }


def seed_default_quality_rules_conn(conn: sqlite3.Connection) -> int:
    """幂等初始化系统默认规则配置（已存在的规则绝不覆盖用户修改）。"""
    existing = {
        str(r["rule_key"])
        for r in conn.execute("SELECT rule_key FROM quality_rule_configs").fetchall()
    }
    now = db.now_str()
    added = 0

    specs: list[tuple[str, str, str, dict[str, Any]]] = [
        ("global_common", "", "全局通用核查、AI腔黑名单与原创性规则", DEFAULT_GLOBAL_COMMON_RULES),
    ]
    for atype, label in writing_studio_repo.ARTICLE_TYPES.items():
        specs.append(
            (f"type_{atype}", atype, f"{label} · 评分权重与体裁标准", _default_type_rule_payload(atype))
        )

    for rkey, atype, name, payload in specs:
        if rkey in existing:
            continue
        raw = _dumps(payload)
        conn.execute(
            "INSERT INTO quality_rule_configs "
            "(rule_key, article_type, name, config_json, default_config_json, is_enabled, version_no, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, 1, ?, ?)",
            (rkey, atype, name, raw, raw, now, now),
        )
        conn.execute(
            "INSERT INTO quality_rule_history "
            "(rule_key, version_no, action_type, before_json, after_json, change_note, created_at) "
            "VALUES (?, 1, 'init', '{}', ?, '系统默认规则初始化', ?)",
            (rkey, raw, now),
        )
        added += 1
    return added


# ==================== 1. 规则与配置中心 CRUD ====================


def _hydrate_rule(row: Any) -> dict:
    item = dict(row)
    item["config"] = _loads(item.get("config_json"), {})
    item["default_config"] = _loads(item.get("default_config_json"), {})
    item["is_enabled"] = bool(item.get("is_enabled", 1))
    return item


def list_rule_configs() -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM quality_rule_configs ORDER BY id ASC").fetchall()
        return [_hydrate_rule(r) for r in rows]


def get_rule_config(rule_key: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM quality_rule_configs WHERE rule_key = ?", (rule_key,)).fetchone()
        return _hydrate_rule(row) if row else None


def get_effective_rules(article_type: str = "viewpoint_micro") -> dict[str, Any]:
    """读取当前体裁生效的权重与全局规则；若某规则被停用则自动回退到系统默认配置。"""
    atype = article_type if article_type in writing_studio_repo.ARTICLE_TYPES else "viewpoint_micro"
    common_row = get_rule_config("global_common")
    type_row = get_rule_config(f"type_{atype}")

    common_cfg = (
        common_row["config"]
        if common_row and common_row["is_enabled"]
        else copy.deepcopy(DEFAULT_GLOBAL_COMMON_RULES)
    )
    type_cfg = (
        type_row["config"]
        if type_row and type_row["is_enabled"]
        else _default_type_rule_payload(atype)
    )
    weights = copy.deepcopy(type_cfg.get("weights") or DEFAULT_WEIGHTS_BY_TYPE[atype])
    total_w = sum(max(0.0, float(weights.get(k, 0.0))) for k, _ in SCORE_DIMENSIONS)
    if total_w <= 0:
        weights = copy.deepcopy(DEFAULT_WEIGHTS_BY_TYPE[atype])
    elif abs(total_w - 100.0) > 0.01:
        # 归一化为 100 分制满分
        weights = {k: round(max(0.0, float(weights.get(k, 0.0))) * 100.0 / total_w, 2) for k, _ in SCORE_DIMENSIONS}

    return {
        "article_type": atype,
        "weights": weights,
        "type_standards": type_cfg,
        "common": common_cfg,
        "version_no": int((type_row or {}).get("version_no", 1)),
    }


def update_rule_config(
    rule_key: str,
    config_data: dict[str, Any],
    *,
    is_enabled: bool | None = None,
    change_note: str = "用户修改规则配置",
) -> dict:
    existing = get_rule_config(rule_key)
    if existing is None:
        raise QualityRepoError(f"规则配置不存在：{rule_key}")
    if not isinstance(config_data, dict):
        raise QualityRepoError("规则配置必须为 JSON 对象")
    if "weights" in config_data:
        w = config_data["weights"]
        if not isinstance(w, dict) or sum(max(0.0, float(v)) for v in w.values()) <= 0:
            raise QualityRepoError("评分权重之和必须大于 0")

    before_raw = _dumps(existing["config"])
    after_raw = _dumps(config_data)
    next_ver = int(existing["version_no"]) + 1
    new_enabled = existing["is_enabled"] if is_enabled is None else bool(is_enabled)
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE quality_rule_configs SET config_json = ?, is_enabled = ?, version_no = ?, updated_at = ? "
            "WHERE rule_key = ?",
            (after_raw, 1 if new_enabled else 0, next_ver, now, rule_key),
        )
        conn.execute(
            "INSERT INTO quality_rule_history "
            "(rule_key, version_no, action_type, before_json, after_json, change_note, created_at) "
            "VALUES (?, ?, 'update', ?, ?, ?, ?)",
            (rule_key, next_ver, before_raw, after_raw, change_note.strip() or "更新配置", now),
        )
    return get_rule_config(rule_key)  # type: ignore[return-value]


def set_rule_enabled(rule_key: str, enabled: bool) -> dict:
    existing = get_rule_config(rule_key)
    if existing is None:
        raise QualityRepoError(f"规则配置不存在：{rule_key}")
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE quality_rule_configs SET is_enabled = ?, updated_at = ? WHERE rule_key = ?",
            (1 if enabled else 0, now, rule_key),
        )
        conn.execute(
            "INSERT INTO quality_rule_history "
            "(rule_key, version_no, action_type, before_json, after_json, change_note, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                rule_key,
                existing["version_no"],
                "enable" if enabled else "disable",
                _dumps(existing["config"]),
                _dumps(existing["config"]),
                "启用规则" if enabled else "停用规则（自动回退默认）",
                now,
            ),
        )
    return get_rule_config(rule_key)  # type: ignore[return-value]


def reset_rule_to_default(rule_key: str) -> dict:
    existing = get_rule_config(rule_key)
    if existing is None:
        raise QualityRepoError(f"规则配置不存在：{rule_key}")
    default_cfg = existing["default_config"]
    next_ver = int(existing["version_no"]) + 1
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE quality_rule_configs SET config_json = ?, is_enabled = 1, version_no = ?, updated_at = ? "
            "WHERE rule_key = ?",
            (_dumps(default_cfg), next_ver, now, rule_key),
        )
        conn.execute(
            "INSERT INTO quality_rule_history "
            "(rule_key, version_no, action_type, before_json, after_json, change_note, created_at) "
            "VALUES (?, ?, 'reset_default', ?, ?, '恢复系统默认规则设置', ?)",
            (rule_key, next_ver, _dumps(existing["config"]), _dumps(default_cfg), now),
        )
    return get_rule_config(rule_key)  # type: ignore[return-value]


def export_all_rules_json() -> str:
    payload = {
        "schema": "fcp_quality_rules_v4",
        "exported_at": db.now_str(),
        "rules": [
            {
                "rule_key": r["rule_key"],
                "article_type": r["article_type"],
                "name": r["name"],
                "is_enabled": r["is_enabled"],
                "config": r["config"],
            }
            for r in list_rule_configs()
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def import_rules_json(raw_json: str) -> int:
    try:
        parsed = json.loads(raw_json)
    except ValueError as exc:
        raise QualityRepoError(f"JSON 格式无效：{exc}") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("rules"), list):
        raise QualityRepoError("导入文件缺少 rules 数组")
    updated = 0
    for entry in parsed["rules"]:
        if not isinstance(entry, dict):
            continue
        rkey = str(entry.get("rule_key") or "").strip()
        cfg = entry.get("config")
        if rkey and isinstance(cfg, dict) and get_rule_config(rkey) is not None:
            update_rule_config(
                rkey,
                cfg,
                is_enabled=bool(entry.get("is_enabled", True)),
                change_note="通过配置文件导入更新",
            )
            updated += 1
    return updated


def list_rule_history(rule_key: str = "", limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM quality_rule_history WHERE 1=1"
    params: list[Any] = []
    if rule_key:
        sql += " AND rule_key = ?"
        params.append(rule_key)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    out: list[dict] = []
    for r in rows:
        item = dict(r)
        item["before"] = _loads(item.get("before_json"), {})
        item["after"] = _loads(item.get("after_json"), {})
        out.append(item)
    return out


# ==================== 2. 跨入口文章接入与版本获取 ====================


def get_current_version_row(article_id: int) -> dict | None:
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        return None
    versions = writing_studio_repo.list_article_versions(article_id)
    if not versions:
        return None
    target_no = int(art.get("version_no") or versions[0]["version_no"])
    return next((v for v in versions if int(v["version_no"]) == target_no), versions[0])


def restore_article_to_version(article_id: int, target_version_no: int, note: str = "") -> dict:
    """将历史版本恢复为新的当前最新版本（创建一条新的恢复记录，不删除中间历史版本）。"""
    versions = writing_studio_repo.list_article_versions(article_id)
    target = next((v for v in versions if int(v["version_no"]) == int(target_version_no)), None)
    if target is None:
        raise QualityRepoError(f"未找到历史版本 v{target_version_no}")
    return writing_studio_repo.append_article_version(
        article_id,
        title=target["title"],
        lead_paragraph=target.get("lead_paragraph") or "",
        content=target["content"],
        core_viewpoint=target.get("core_viewpoint") or "",
        sections=target.get("sections") or [],
        change_type="restore_version",
        change_note=(note or f"从历史版本 v{target_version_no} 恢复").strip(),
        mark_manual=True,
    )


def ensure_diagnosable_from_research_article(
    research_article_id: int, article_type: str = "viewpoint_micro"
) -> dict:
    """从第二阶段手动导入的研究文章创建或复用可诊断作品记录（不修改原 research_articles）。"""
    mat = materials_repo.get_material(research_article_id)
    if mat is None:
        raise QualityRepoError(f"导入文章不存在：#{research_article_id}")
    if not (mat.get("content") or "").strip():
        raise QualityRepoError("该导入文章尚未包含正文内容，无法诊断。")
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT id FROM generated_articles WHERE source_origin = 'imported_research' AND source_origin_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (int(research_article_id),),
        ).fetchone()
    if existing:
        return writing_studio_repo.get_generated_article(int(existing["id"]))  # type: ignore[return-value]

    proj = writing_studio_repo.create_project(
        title=f"导入文章诊断：{mat['title'][:40]}",
        article_type=article_type,
        industry=mat.get("industry") or "",
        theme_input=mat["title"],
    )
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type=article_type,
        industry=mat.get("industry") or "",
        title=mat["title"],
        content=mat["content"],
        change_type="imported_article",
    )
    with db.connect() as conn:
        conn.execute(
            "UPDATE generated_articles SET source_origin = 'imported_research', source_origin_id = ?, is_manual_edited = 1 WHERE id = ?",
            (int(research_article_id), int(art["id"])),
        )
    return writing_studio_repo.get_generated_article(int(art["id"]))  # type: ignore[return-value]


def ensure_diagnosable_from_legacy_article(
    legacy_article_id: int, article_type: str = "viewpoint_micro"
) -> dict:
    """从原有内容管理历史文章（articles 表）创建或复用可诊断作品记录（不修改原历史文章）。"""
    row = legacy_articles_repo.get_article(legacy_article_id)
    if row is None:
        raise QualityRepoError(f"历史文章不存在：#{legacy_article_id}")
    if not (row.get("content") or "").strip():
        raise QualityRepoError("该历史文章正文为空，无法诊断。")
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT id FROM generated_articles WHERE source_origin = 'legacy_article' AND source_origin_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (int(legacy_article_id),),
        ).fetchone()
    if existing:
        return writing_studio_repo.get_generated_article(int(existing["id"]))  # type: ignore[return-value]

    pub_st = "published" if row.get("status") == "published" else "draft"
    proj = writing_studio_repo.create_project(
        title=f"历史文章诊断：{row['title'][:40]}",
        article_type=article_type,
        theme_input=row["title"],
    )
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type=article_type,
        title=row["title"],
        content=row["content"],
        change_type="legacy_article",
    )
    if pub_st != "draft":
        writing_studio_repo.set_article_publish_status(int(art["id"]), pub_st)
    with db.connect() as conn:
        conn.execute(
            "UPDATE generated_articles SET source_origin = 'legacy_article', source_origin_id = ?, is_manual_edited = 1 WHERE id = ?",
            (int(legacy_article_id), int(art["id"])),
        )
    return writing_studio_repo.get_generated_article(int(art["id"]))  # type: ignore[return-value]


# ==================== 3. 质量报告与明细持久化 ====================


def save_quality_report(
    *,
    generated_article_id: int,
    article_version_id: int | None,
    article_version_no: int,
    project_id: int | None,
    article_type: str,
    report_scope: str = "full",
    title_snapshot: str,
    content_snapshot: str,
    overall_score: float,
    confidence_score: float,
    confidence_level: str,
    confidence_reason: str,
    weights: dict[str, float],
    summary: str,
    top_issues: list[str] | None = None,
    strengths: list[str] | None = None,
    must_fix: list[str] | None = None,
    suggestions: list[str] | None = None,
    sub_reports: dict[str, Any] | None = None,
    score_details: list[dict[str, Any]] | None = None,
    fact_check_record_id: int | None = None,
    originality_record_id: int | None = None,
    logic_record_id: int | None = None,
    expression_record_id: int | None = None,
    rule_config_version: int = 1,
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    status: str = "completed",
    error_message: str = "",
) -> dict:
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO article_quality_reports "
            "(generated_article_id, article_version_id, article_version_no, project_id, article_type, "
            "report_scope, title_snapshot, content_snapshot, overall_score, confidence_score, "
            "confidence_level, confidence_reason, weights_json, summary, top_issues_json, strengths_json, "
            "must_fix_json, suggestions_json, sub_reports_json, fact_check_record_id, originality_record_id, "
            "logic_record_id, expression_record_id, rule_config_version, provider_name, model_name, "
            "prompt_name, prompt_version, status, error_message, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id),
                int(article_version_id) if article_version_id else None,
                int(article_version_no),
                int(project_id) if project_id else None,
                article_type,
                report_scope,
                title_snapshot,
                content_snapshot,
                round(float(overall_score), 2),
                round(float(confidence_score), 2),
                confidence_level,
                confidence_reason,
                _dumps(weights),
                summary,
                _dumps(top_issues or []),
                _dumps(strengths or []),
                _dumps(must_fix or []),
                _dumps(suggestions or []),
                _dumps(sub_reports or {}),
                fact_check_record_id,
                originality_record_id,
                logic_record_id,
                expression_record_id,
                int(rule_config_version),
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                status,
                error_message,
                now,
            ),
        )
        report_id = int(cur.lastrowid)
        for d in score_details or []:
            conn.execute(
                "INSERT INTO quality_score_details "
                "(report_id, generated_article_id, article_version_id, dimension_key, dimension_label, "
                "score, max_score, raw_score_100, basis, issues_json, suggestions_json, status_tag, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report_id,
                    int(generated_article_id),
                    int(article_version_id) if article_version_id else None,
                    str(d["dimension_key"]),
                    str(d["dimension_label"]),
                    round(float(d.get("score", 0.0)), 2),
                    round(float(d.get("max_score", 10.0)), 2),
                    round(float(d.get("raw_score_100", 0.0)), 1),
                    str(d.get("basis") or ""),
                    _dumps(d.get("issues") or []),
                    _dumps(d.get("suggestions") or []),
                    str(d.get("status_tag") or "正常"),
                    now,
                ),
            )
        if report_scope == "full":
            conn.execute(
                "UPDATE generated_articles SET latest_quality_report_id = ?, quality_score = ?, updated_at = ? WHERE id = ?",
                (report_id, round(float(overall_score), 2), now, int(generated_article_id)),
            )
    return get_quality_report(report_id)  # type: ignore[return-value]


def _hydrate_quality_report(row: Any, details: list[dict]) -> dict:
    item = dict(row)
    item["weights"] = _loads(item.get("weights_json"), {})
    item["top_issues"] = _loads(item.get("top_issues_json"), [])
    item["strengths"] = _loads(item.get("strengths_json"), [])
    item["must_fix"] = _loads(item.get("must_fix_json"), [])
    item["suggestions"] = _loads(item.get("suggestions_json"), [])
    item["sub_reports"] = _loads(item.get("sub_reports_json"), {})
    item["score_details"] = details
    return item


def get_quality_report(report_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_quality_reports WHERE id = ?", (int(report_id),)).fetchone()
        if not row:
            return None
        d_rows = conn.execute(
            "SELECT * FROM quality_score_details WHERE report_id = ? ORDER BY id ASC", (int(report_id),)
        ).fetchall()
    details = []
    for dr in d_rows:
        d = dict(dr)
        d["issues"] = _loads(d.get("issues_json"), [])
        d["suggestions"] = _loads(d.get("suggestions_json"), [])
        details.append(d)
    return _hydrate_quality_report(row, details)


def list_quality_reports(
    *, generated_article_id: int | None = None, report_scope: str = "", limit: int = 30
) -> list[dict]:
    sql = "SELECT id FROM article_quality_reports WHERE 1=1"
    params: list[Any] = []
    if generated_article_id is not None:
        sql += " AND generated_article_id = ?"
        params.append(int(generated_article_id))
    if report_scope:
        sql += " AND report_scope = ?"
        params.append(report_scope)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect() as conn:
        ids = [int(r["id"]) for r in conn.execute(sql, params).fetchall()]
    return [r for rid in ids if (r := get_quality_report(rid)) is not None]


def get_latest_quality_report(generated_article_id: int, report_scope: str = "") -> dict | None:
    items = list_quality_reports(generated_article_id=generated_article_id, report_scope=report_scope, limit=1)
    return items[0] if items else None


# ==================== 4. 事实声明表 / 原创性 / 逻辑 / 表达 / 发布前审核 / 优化记录 ====================


def save_fact_claims_batch(
    *,
    fact_check_record_id: int,
    generated_article_id: int | None,
    article_version_id: int | None,
    claims: list[dict[str, Any]],
) -> list[dict]:
    now = db.now_str()
    with db.connect() as conn:
        for idx, c in enumerate(claims, 1):
            conn.execute(
                "INSERT INTO fact_claims "
                "(fact_check_record_id, generated_article_id, article_version_id, claim_index, paragraph_index, "
                "statement, category, status, supporting_material, source_url, source_published_at, "
                "conflict_detail, modify_reason, recommended_fix, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(fact_check_record_id),
                    int(generated_article_id) if generated_article_id else None,
                    int(article_version_id) if article_version_id else None,
                    idx,
                    int(c.get("paragraph_index") or 1),
                    str(c.get("statement") or ""),
                    str(c.get("category") or "事实声明"),
                    str(c.get("status_v4") or c.get("status") or "need_user_confirm"),
                    str(c.get("supporting_material") or c.get("evidence_or_issue") or ""),
                    str(c.get("source_url") or ""),
                    str(c.get("source_published_at") or ""),
                    str(c.get("conflict_detail") or ""),
                    str(c.get("modify_reason") or ""),
                    str(c.get("recommended_fix") or c.get("fix_suggestion") or ""),
                    now,
                ),
            )
    return list_fact_claims(fact_check_record_id)


def list_fact_claims(fact_check_record_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM fact_claims WHERE fact_check_record_id = ? ORDER BY claim_index ASC",
            (int(fact_check_record_id),),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["status_label"] = FACT_CLAIM_STATUSES_V4.get(d["status"], d["status"])
        out.append(d)
    return out


def save_originality_record(
    *,
    generated_article_id: int,
    article_version_id: int | None,
    article_version_no: int,
    scope_mode: str,
    scope_notice: str,
    overall_risk_level: str,
    compared_doc_count: int,
    max_similarity_ratio: float,
    over_reliance_doc_title: str,
    summary: str,
    matches: list[dict[str, Any]],
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    confidence_score: float = 0.85,
    error_message: str = "",
) -> dict:
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO originality_check_records "
            "(generated_article_id, article_version_id, article_version_no, scope_mode, scope_notice, "
            "overall_risk_level, compared_doc_count, max_similarity_ratio, over_reliance_doc_title, summary, "
            "provider_name, model_name, prompt_name, prompt_version, confidence_score, error_message, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id),
                int(article_version_id) if article_version_id else None,
                int(article_version_no),
                scope_mode,
                scope_notice,
                overall_risk_level,
                int(compared_doc_count),
                round(float(max_similarity_ratio), 4),
                over_reliance_doc_title,
                summary,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                round(float(confidence_score), 2),
                error_message,
                now,
            ),
        )
        rec_id = int(cur.lastrowid)
        for m in matches:
            conn.execute(
                "INSERT INTO similarity_matches "
                "(originality_record_id, generated_article_id, match_type, paragraph_index, article_excerpt, "
                "article_position, ref_source_type, ref_source_id, ref_title, ref_url, ref_excerpt, "
                "similarity_score, risk_reason, fix_suggestion, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rec_id,
                    int(generated_article_id),
                    str(m.get("match_type") or "exact_span"),
                    int(m.get("paragraph_index") or 1),
                    str(m.get("article_excerpt") or ""),
                    str(m.get("article_position") or f"第{int(m.get('paragraph_index') or 1)}段"),
                    str(m.get("ref_source_type") or ""),
                    int(m["ref_source_id"]) if m.get("ref_source_id") else None,
                    str(m.get("ref_title") or ""),
                    str(m.get("ref_url") or ""),
                    str(m.get("ref_excerpt") or ""),
                    round(float(m.get("similarity_score", 0.0)), 4),
                    str(m.get("risk_reason") or ""),
                    str(m.get("fix_suggestion") or ""),
                    now,
                ),
            )
    return get_originality_record(rec_id)  # type: ignore[return-value]


def get_originality_record(record_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM originality_check_records WHERE id = ?", (int(record_id),)).fetchone()
        if not row:
            return None
        m_rows = conn.execute(
            "SELECT * FROM similarity_matches WHERE originality_record_id = ? ORDER BY similarity_score DESC, id ASC",
            (int(record_id),),
        ).fetchall()
    item = dict(row)
    item["matches"] = [dict(m) for m in m_rows]
    return item


def list_originality_records(generated_article_id: int, limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute(
                "SELECT id FROM originality_check_records WHERE generated_article_id = ? ORDER BY id DESC LIMIT ?",
                (int(generated_article_id), max(1, int(limit))),
            ).fetchall()
        ]
    return [r for rid in ids if (r := get_originality_record(rid)) is not None]


def save_logic_record(
    *,
    generated_article_id: int,
    article_version_id: int | None,
    article_version_no: int,
    logic_score: float,
    readability_score: float,
    summary: str,
    issues: list[dict],
    finance_fallacies: list[dict],
    readability_metrics: dict,
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    confidence_score: float = 0.8,
    error_message: str = "",
) -> dict:
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO logic_check_records "
            "(generated_article_id, article_version_id, article_version_no, logic_score, readability_score, "
            "summary, issues_json, finance_fallacies_json, readability_metrics_json, provider_name, model_name, "
            "prompt_name, prompt_version, confidence_score, error_message, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id),
                int(article_version_id) if article_version_id else None,
                int(article_version_no),
                round(float(logic_score), 1),
                round(float(readability_score), 1),
                summary,
                _dumps(issues),
                _dumps(finance_fallacies),
                _dumps(readability_metrics),
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                round(float(confidence_score), 2),
                error_message,
                now,
            ),
        )
        rid = int(cur.lastrowid)
    return get_logic_record(rid)  # type: ignore[return-value]


def get_logic_record(record_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM logic_check_records WHERE id = ?", (int(record_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["issues"] = _loads(item.get("issues_json"), [])
    item["finance_fallacies"] = _loads(item.get("finance_fallacies_json"), [])
    item["readability_metrics"] = _loads(item.get("readability_metrics_json"), {})
    return item


def list_logic_records(generated_article_id: int, limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute(
                "SELECT id FROM logic_check_records WHERE generated_article_id = ? ORDER BY id DESC LIMIT ?",
                (int(generated_article_id), max(1, int(limit))),
            ).fetchall()
        ]
    return [r for rid in ids if (r := get_logic_record(rid)) is not None]


def save_expression_record(
    *,
    generated_article_id: int,
    article_version_id: int | None,
    article_version_no: int,
    naturalness_score: float,
    style_risk_level: str,
    disclaimer: str,
    summary: str,
    ten_checks: dict,
    issues: list[dict],
    blacklist_hits: list[dict],
    replacements: list[dict],
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    confidence_score: float = 0.85,
    error_message: str = "",
) -> dict:
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO expression_check_records "
            "(generated_article_id, article_version_id, article_version_no, naturalness_score, style_risk_level, "
            "disclaimer, summary, ten_checks_json, issues_json, blacklist_hits_json, replacements_json, "
            "provider_name, model_name, prompt_name, prompt_version, confidence_score, error_message, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id),
                int(article_version_id) if article_version_id else None,
                int(article_version_no),
                round(float(naturalness_score), 1),
                style_risk_level,
                disclaimer,
                summary,
                _dumps(ten_checks),
                _dumps(issues),
                _dumps(blacklist_hits),
                _dumps(replacements),
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                round(float(confidence_score), 2),
                error_message,
                now,
            ),
        )
        rid = int(cur.lastrowid)
    return get_expression_record(rid)  # type: ignore[return-value]


def get_expression_record(record_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM expression_check_records WHERE id = ?", (int(record_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["ten_checks"] = _loads(item.get("ten_checks_json"), {})
    item["issues"] = _loads(item.get("issues_json"), [])
    item["blacklist_hits"] = _loads(item.get("blacklist_hits_json"), [])
    item["replacements"] = _loads(item.get("replacements_json"), [])
    return item


def list_expression_records(generated_article_id: int, limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute(
                "SELECT id FROM expression_check_records WHERE generated_article_id = ? ORDER BY id DESC LIMIT ?",
                (int(generated_article_id), max(1, int(limit))),
            ).fetchall()
        ]
    return [r for rid in ids if (r := get_expression_record(rid)) is not None]


def save_pre_publish_review(
    *,
    generated_article_id: int,
    article_version_id: int | None,
    article_version_no: int,
    review_decision: str,
    decision_reason: str,
    major_blockers: list[str],
    checklist_a_basic: dict,
    checklist_b_fact: dict,
    checklist_c_quality: dict,
    checklist_d_originality: dict,
    checklist_e_finance_risk: dict,
    manual_confirm_items: list[str] | None = None,
    quality_report_id: int | None = None,
    fact_check_record_id: int | None = None,
    originality_record_id: int | None = None,
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    confidence_score: float = 0.85,
    error_message: str = "",
) -> dict:
    if review_decision not in PRE_PUBLISH_DECISIONS:
        review_decision = "revise_before_publish"
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO pre_publish_reviews "
            "(generated_article_id, article_version_id, article_version_no, review_decision, decision_reason, "
            "major_blockers_json, checklist_a_basic_json, checklist_b_fact_json, checklist_c_quality_json, "
            "checklist_d_originality_json, checklist_e_finance_risk_json, manual_confirm_items_json, "
            "quality_report_id, fact_check_record_id, originality_record_id, user_final_status, "
            "provider_name, model_name, prompt_name, prompt_version, confidence_score, error_message, "
            "created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id),
                int(article_version_id) if article_version_id else None,
                int(article_version_no),
                review_decision,
                decision_reason,
                _dumps(major_blockers),
                _dumps(checklist_a_basic),
                _dumps(checklist_b_fact),
                _dumps(checklist_c_quality),
                _dumps(checklist_d_originality),
                _dumps(checklist_e_finance_risk),
                _dumps(manual_confirm_items or []),
                quality_report_id,
                fact_check_record_id,
                originality_record_id,
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                round(float(confidence_score), 2),
                error_message,
                now,
                now,
            ),
        )
        rid = int(cur.lastrowid)
        conn.execute(
            "UPDATE generated_articles SET latest_pre_publish_id = ?, updated_at = ? WHERE id = ?",
            (rid, now, int(generated_article_id)),
        )
    return get_pre_publish_review(rid)  # type: ignore[return-value]


def set_pre_publish_user_decision(review_id: int, final_status: str) -> dict:
    """仅根据用户的显式人工操作更新最终发布状态（绝不自动发布到外部平台）。"""
    if final_status not in MANUAL_FINAL_STATUSES:
        raise QualityRepoError(f"无效的人工发布确认状态：{final_status}")
    rev = get_pre_publish_review(review_id)
    if rev is None:
        raise QualityRepoError(f"发布前审核记录不存在：#{review_id}")
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE pre_publish_reviews SET user_final_status = ?, updated_at = ? WHERE id = ?",
            (final_status, now, int(review_id)),
        )
    writing_studio_repo.set_article_publish_status(int(rev["generated_article_id"]), final_status)
    return get_pre_publish_review(review_id)  # type: ignore[return-value]


def get_pre_publish_review(review_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM pre_publish_reviews WHERE id = ?", (int(review_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["decision_label"] = PRE_PUBLISH_DECISIONS.get(item["review_decision"], item["review_decision"])
    item["major_blockers"] = _loads(item.get("major_blockers_json"), [])
    item["checklist_a_basic"] = _loads(item.get("checklist_a_basic_json"), {})
    item["checklist_b_fact"] = _loads(item.get("checklist_b_fact_json"), {})
    item["checklist_c_quality"] = _loads(item.get("checklist_c_quality_json"), {})
    item["checklist_d_originality"] = _loads(item.get("checklist_d_originality_json"), {})
    item["checklist_e_finance_risk"] = _loads(item.get("checklist_e_finance_risk_json"), {})
    item["manual_confirm_items"] = _loads(item.get("manual_confirm_items_json"), [])
    return item


def list_pre_publish_reviews(generated_article_id: int, limit: int = 20) -> list[dict]:
    with db.connect() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute(
                "SELECT id FROM pre_publish_reviews WHERE generated_article_id = ? ORDER BY id DESC LIMIT ?",
                (int(generated_article_id), max(1, int(limit))),
            ).fetchall()
        ]
    return [r for rid in ids if (r := get_pre_publish_review(rid)) is not None]


def save_optimization_record(
    *,
    generated_article_id: int,
    from_version_id: int | None,
    to_version_id: int | None,
    from_version_no: int,
    to_version_no: int,
    optimization_mode: str,
    selected_actions: list[str],
    selected_issues: list[str],
    target_paragraph_index: int | None,
    custom_requirement: str,
    before_title: str,
    after_title: str,
    before_content: str,
    after_content: str,
    change_summary: str,
    diff_summary: dict,
    provider_name: str = "",
    model_name: str = "",
    prompt_name: str = "",
    prompt_version: str = "",
    status: str = "success",
    error_message: str = "",
) -> dict:
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO article_optimization_records "
            "(generated_article_id, from_version_id, to_version_id, from_version_no, to_version_no, "
            "optimization_mode, selected_actions_json, selected_issues_json, target_paragraph_index, "
            "custom_requirement, before_title, after_title, before_content, after_content, change_summary, "
            "diff_summary_json, provider_name, model_name, prompt_name, prompt_version, status, error_message, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id),
                from_version_id,
                to_version_id,
                int(from_version_no),
                int(to_version_no),
                optimization_mode,
                _dumps(selected_actions),
                _dumps(selected_issues),
                target_paragraph_index,
                custom_requirement,
                before_title,
                after_title,
                before_content,
                after_content,
                change_summary,
                _dumps(diff_summary),
                provider_name,
                model_name,
                prompt_name,
                prompt_version,
                status,
                error_message,
                now,
            ),
        )
        rid = int(cur.lastrowid)
    return get_optimization_record(rid)  # type: ignore[return-value]


def get_optimization_record(record_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_optimization_records WHERE id = ?", (int(record_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["selected_actions"] = _loads(item.get("selected_actions_json"), [])
    item["selected_issues"] = _loads(item.get("selected_issues_json"), [])
    item["diff_summary"] = _loads(item.get("diff_summary_json"), {})
    return item


def list_optimization_records(generated_article_id: int, limit: int = 30) -> list[dict]:
    with db.connect() as conn:
        ids = [
            int(r["id"])
            for r in conn.execute(
                "SELECT id FROM article_optimization_records WHERE generated_article_id = ? ORDER BY id DESC LIMIT ?",
                (int(generated_article_id), max(1, int(limit))),
            ).fetchall()
        ]
    return [r for rid in ids if (r := get_optimization_record(rid)) is not None]


# ==================== 5. 个人质量偏好学习 ====================


def is_quality_learning_enabled() -> bool:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = 'quality_preference_learning_enabled'"
        ).fetchone()
    return str(row["value"]) != "0" if row else True


def set_quality_learning_enabled(enabled: bool) -> bool:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('quality_preference_learning_enabled', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            ("1" if enabled else "0",),
        )
    return enabled


def record_quality_feedback(
    *,
    feedback_type: str,
    generated_article_id: int | None = None,
    article_version_id: int | None = None,
    report_id: int | None = None,
    optimization_record_id: int | None = None,
    target_module: str = "",
    original_text: str = "",
    revised_text: str = "",
    valued_dimensions: list[str] | None = None,
    inaccurate_reason: str = "",
    comment: str = "",
) -> dict:
    if feedback_type not in QUALITY_FEEDBACK_TYPES:
        raise QualityRepoError(f"不支持的质量反馈类型：{feedback_type}")
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO quality_feedback_records "
            "(generated_article_id, article_version_id, report_id, optimization_record_id, feedback_type, "
            "target_module, original_text, revised_text, valued_dimensions_json, inaccurate_reason, comment, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(generated_article_id) if generated_article_id else None,
                int(article_version_id) if article_version_id else None,
                int(report_id) if report_id else None,
                int(optimization_record_id) if optimization_record_id else None,
                feedback_type,
                target_module.strip(),
                original_text.strip(),
                revised_text.strip(),
                _dumps(valued_dimensions or []),
                inaccurate_reason.strip(),
                comment.strip(),
                now,
            ),
        )
        rid = int(cur.lastrowid)
        row = conn.execute("SELECT * FROM quality_feedback_records WHERE id = ?", (rid,)).fetchone()
    item = dict(row)
    item["valued_dimensions"] = _loads(item.get("valued_dimensions_json"), [])
    item["feedback_label"] = QUALITY_FEEDBACK_TYPES[feedback_type]
    return item


def list_quality_feedback(
    *, generated_article_id: int | None = None, feedback_type: str = "", limit: int = 50
) -> list[dict]:
    sql = "SELECT * FROM quality_feedback_records WHERE 1=1"
    params: list[Any] = []
    if generated_article_id is not None:
        sql += " AND generated_article_id = ?"
        params.append(int(generated_article_id))
    if feedback_type:
        sql += " AND feedback_type = ?"
        params.append(feedback_type)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["valued_dimensions"] = _loads(item.get("valued_dimensions_json"), [])
        item["feedback_label"] = QUALITY_FEEDBACK_TYPES.get(item["feedback_type"], item["feedback_type"])
        out.append(item)
    return out


def delete_quality_feedback(feedback_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM quality_feedback_records WHERE id = ?", (int(feedback_id),))
        return cur.rowcount > 0
