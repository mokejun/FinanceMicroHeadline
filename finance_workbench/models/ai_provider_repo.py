"""AI 服务商、模型、任务路由与调用审计仓储层。

严格遵守安全要求：
1. 数据库中绝不存储 API Key，仅存 secret_ref 与非敏感配置。
2. 只有实际完成连接测试并成功的模型（is_verified == 1），才允许视为可用、设为默认/备用或分配给创作任务。
3. 当服务商的连接参数（base_url / protocol / secret_ref 密钥）发生修改时，自动将该服务商下模型重置为未验证（is_verified = 0）。
"""

from __future__ import annotations

import json
import re
from typing import Any

from finance_workbench import db
from finance_workbench.logging_utils import redact_secrets
from finance_workbench.services import secret_store

PROTOCOLS: dict[str, str] = {
    "openai": "OpenAI 官方 API",
    "anthropic": "Anthropic API",
    "gemini": "Google Gemini API",
    "openai_compatible": "OpenAI 兼容接口",
    "custom": "其他自定义 API 服务",
}

TASK_TYPES: dict[str, str] = {
    "hotspot_analysis": "热点分析模型",
    "viral_article_analysis": "爆款文章分析模型",
    "opinion_analysis": "观点分析模型",
    "micro_headline_writing": "微头条写作模型",
    "deep_article_writing": "深度文章写作模型",
    "title_optimization": "标题分析与优化模型",
    "article_quality_check": "文章综合诊断模型",
    "fact_check_assist": "事实核查辅助模型",
    "logic_analysis": "逻辑分析模型",
    "originality_risk_analysis": "原创性风险分析模型",
    "expression_optimization": "表达优化模型",
    "editor_review": "主编复核润色模型（一键出稿最后一步，建议与写稿模型不同）",
    "news_interpretation": "新闻解读模型",
    "article_structure_analysis": "文章结构分析模型",
    "writing_method_summary": "写作方法总结模型",
}

# 细分任务未单独分配模型时，沿用其上级任务的路由
TASK_ROUTE_PARENT: dict[str, str] = {
    "news_interpretation": "hotspot_analysis",
    "article_structure_analysis": "viral_article_analysis",
    "writing_method_summary": "viral_article_analysis",
    "opinion_analysis": "micro_headline_writing",
    "title_optimization": "micro_headline_writing",
    "fact_check_assist": "article_quality_check",
    "logic_analysis": "article_quality_check",
    "originality_risk_analysis": "article_quality_check",
    "expression_optimization": "micro_headline_writing",
}

# 将系统内细分调用 purpose 归一映射到核心创作任务
PURPOSE_TO_TASK_TYPE: dict[str, str] = {
    "hotspot_analysis": "hotspot_analysis",
    "topic_generation": "hotspot_analysis",
    "topic_scoring": "hotspot_analysis",
    "viral_article_analysis": "viral_article_analysis",
    "research_collection": "viral_article_analysis",
    "research_analysis": "viral_article_analysis",
    "opinion_analysis": "opinion_analysis",
    "hotspot_understanding": "opinion_analysis",
    "material_synthesis": "opinion_analysis",
    "opinion_extraction": "opinion_analysis",
    "opinion_scoring": "opinion_analysis",
    "micro_headline_writing": "micro_headline_writing",
    "micro_headline_generation": "micro_headline_writing",
    "micro_headline_rewrite": "micro_headline_writing",
    "article_optimization": "expression_optimization",
    "expression_optimization": "expression_optimization",
    "expression_optimize": "expression_optimization",
    "editor_review": "editor_review",
    "ai_style_check": "expression_optimization",
    "empathy_check": "article_quality_check",
    "deep_article_writing": "deep_article_writing",
    "deep_article_generation": "deep_article_writing",
    "outline_generation": "deep_article_writing",
    "company_profile": "deep_article_writing",
    "company_financial_analysis": "deep_article_writing",
    "company_announcement_analysis": "deep_article_writing",
    "industry_chain_analysis": "deep_article_writing",
    "industry_chain_check": "article_quality_check",
    "title_optimization": "title_optimization",
    "title_generation": "title_optimization",
    "title_review": "title_optimization",
    "opening_optimization": "title_optimization",
    "opening_review": "title_optimization",
    "article_quality_check": "article_quality_check",
    "article_diagnosis": "article_quality_check",
    "quality_score": "article_quality_check",
    "opinion_check": "article_quality_check",
    "information_gain_check": "article_quality_check",
    "pre_publish_review": "article_quality_check",
    "fact_check_assist": "fact_check_assist",
    "logic_analysis": "logic_analysis",
    "logic_check": "logic_analysis",
    "originality_risk_analysis": "originality_risk_analysis",
    "originality_check": "originality_risk_analysis",
    "news_interpretation": "news_interpretation",
    "article_structure_analysis": "article_structure_analysis",
    "writing_method_summary": "writing_method_summary",
}


def resolve_task_type(purpose: str) -> str:
    cleaned = (purpose or "").strip()
    if cleaned in TASK_TYPES:
        return cleaned
    return PURPOSE_TO_TASK_TYPE.get(cleaned, "general")


def _slugify_ref(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", (name or "").strip().lower()).strip("_")
    return f"fcp_prov_{slug or 'provider'}"


def _validate_url(url: str) -> str:
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned.startswith(("http://", "https://")):
        raise ValueError("API Base URL 必须以 http:// 或 https:// 开头")
    return cleaned


def _parse_json_dict(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _enrich_provider(row: Any) -> dict:
    data = dict(row)
    data["extra_headers"] = _parse_json_dict(data.get("extra_headers"))
    data["custom_config"] = _parse_json_dict(data.get("custom_config"))
    data["protocol_label"] = PROTOCOLS.get(data["protocol"], data["protocol"])
    sec = secret_store.get_secret_status(data["secret_ref"], env_key_name=data.get("env_key_name", ""))
    data["is_key_configured"] = sec.is_configured
    data["masked_api_key"] = sec.masked_value
    data["key_backend"] = sec.backend
    return data


def _enrich_model(row: Any, provider_map: dict[int, dict] | None = None) -> dict:
    data = dict(row)
    prov = None
    if provider_map is not None:
        prov = provider_map.get(int(data["provider_id"]))
    if prov is None and "provider_name" in data:
        sec = secret_store.get_secret_status(
            data.get("provider_secret_ref", ""),
            env_key_name=data.get("provider_env_key_name", ""),
        )
        is_prov_enabled = bool(data.get("provider_enabled", 1))
        is_key_ok = sec.is_configured
    elif prov is not None:
        data["provider_name"] = prov["name"]
        data["protocol"] = prov["protocol"]
        data["protocol_label"] = prov["protocol_label"]
        data["base_url"] = prov["base_url"]
        is_prov_enabled = bool(prov["enabled"])
        is_key_ok = bool(prov["is_key_configured"])
    else:
        is_prov_enabled = True
        is_key_ok = False

    data["is_available"] = bool(
        data.get("enabled")
        and data.get("is_verified")
        and is_prov_enabled
        and is_key_ok
    )
    data["has_reliable_pricing"] = (
        data.get("input_price_per_1m") is not None
        and data.get("output_price_per_1m") is not None
    )
    return data


# ==================== Providers CRUD ====================


def create_provider(
    *,
    name: str,
    protocol: str,
    base_url: str,
    api_key: str = "",
    env_key_name: str = "",
    secret_ref: str = "",
    extra_headers: dict | None = None,
    custom_config: dict | None = None,
    timeout_seconds: float = 60.0,
    max_retries: int = 2,
    enabled: bool = True,
    notes: str = "",
) -> int:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("服务商名称不能为空")
    if protocol not in PROTOCOLS:
        raise ValueError(f"不支持的协议类型：{protocol}")
    clean_url = _validate_url(base_url)
    now = db.now_str()

    with db.connect(foreign_keys=True) as conn:
        dup = conn.execute("SELECT id FROM ai_providers WHERE name = ?", (clean_name,)).fetchone()
        if dup:
            raise ValueError(f"服务商名称「{clean_name}」已存在")
        ref = (secret_ref or "").strip() or f"{_slugify_ref(clean_name)}_{int(max(0, timeout_seconds))}"
        cur = conn.execute(
            "INSERT INTO ai_providers "
            "(name, protocol, base_url, secret_ref, env_key_name, extra_headers, custom_config, "
            "timeout_seconds, max_retries, enabled, notes, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                protocol,
                clean_url,
                ref,
                (env_key_name or "").strip(),
                json.dumps(extra_headers or {}, ensure_ascii=False),
                json.dumps(custom_config or {}, ensure_ascii=False),
                float(timeout_seconds),
                max(0, int(max_retries)),
                1 if enabled else 0,
                (notes or "").strip(),
                now,
                now,
            ),
        )
        provider_id = int(cur.lastrowid)
        # 用含 provider_id 的唯一 secret_ref 避免重名后冲突
        if not (secret_ref or "").strip():
            final_ref = f"fcp_provider_{provider_id}"
            conn.execute("UPDATE ai_providers SET secret_ref = ? WHERE id = ?", (final_ref, provider_id))
        else:
            final_ref = ref

    if (api_key or "").strip():
        secret_store.save_provider_secret(final_ref, api_key.strip())
    return provider_id


def get_provider(provider_id: int) -> dict | None:
    with db.connect(foreign_keys=True) as conn:
        row = conn.execute("SELECT * FROM ai_providers WHERE id = ?", (int(provider_id),)).fetchone()
        return _enrich_provider(row) if row else None


def list_providers(*, enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM ai_providers"
    if enabled_only:
        sql += " WHERE enabled = 1"
    sql += " ORDER BY id ASC"
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute(sql).fetchall()
        return [_enrich_provider(row) for row in rows]


def _invalidate_provider_models_conn(conn, provider_id: int, reason: str) -> None:
    now = db.now_str()
    model_ids = [
        int(r["id"])
        for r in conn.execute("SELECT id FROM ai_models WHERE provider_id = ?", (int(provider_id),)).fetchall()
    ]
    conn.execute(
        "UPDATE ai_models SET is_verified = 0, is_default = 0, is_fallback = 0, "
        "last_test_ok = 0, last_test_message = ?, updated_at = ? WHERE provider_id = ?",
        (reason, now, int(provider_id)),
    )
    if model_ids:
        placeholders = ",".join("?" for _ in model_ids)
        conn.execute(f"DELETE FROM ai_task_routes WHERE model_id IN ({placeholders})", model_ids)


def update_provider(
    provider_id: int,
    *,
    name: str | None = None,
    protocol: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    env_key_name: str | None = None,
    extra_headers: dict | None = None,
    custom_config: dict | None = None,
    timeout_seconds: float | None = None,
    max_retries: int | None = None,
    enabled: bool | None = None,
    notes: str | None = None,
) -> bool:
    existing = get_provider(provider_id)
    if existing is None:
        raise ValueError(f"服务商不存在：#{provider_id}")

    updates: dict[str, Any] = {}
    connection_changed = False

    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("服务商名称不能为空")
        updates["name"] = clean_name
    if protocol is not None:
        if protocol not in PROTOCOLS:
            raise ValueError(f"不支持的协议类型：{protocol}")
        if protocol != existing["protocol"]:
            connection_changed = True
        updates["protocol"] = protocol
    if base_url is not None:
        clean_url = _validate_url(base_url)
        if clean_url != existing["base_url"]:
            connection_changed = True
        updates["base_url"] = clean_url
    if env_key_name is not None:
        updates["env_key_name"] = env_key_name.strip()
    if extra_headers is not None:
        updates["extra_headers"] = json.dumps(extra_headers, ensure_ascii=False)
        connection_changed = True
    if custom_config is not None:
        updates["custom_config"] = json.dumps(custom_config, ensure_ascii=False)
        connection_changed = True
    if timeout_seconds is not None:
        updates["timeout_seconds"] = max(1.0, float(timeout_seconds))
    if max_retries is not None:
        updates["max_retries"] = max(0, int(max_retries))
    if enabled is not None:
        updates["enabled"] = 1 if enabled else 0
    if notes is not None:
        updates["notes"] = notes.strip()

    if clear_api_key:
        secret_store.delete_provider_secret(existing["secret_ref"])
        connection_changed = True
    elif api_key is not None and api_key.strip():
        secret_store.save_provider_secret(existing["secret_ref"], api_key.strip())
        connection_changed = True

    with db.connect(foreign_keys=True) as conn:
        if "name" in updates and updates["name"] != existing["name"]:
            dup = conn.execute(
                "SELECT id FROM ai_providers WHERE name = ? AND id != ?",
                (updates["name"], int(provider_id)),
            ).fetchone()
            if dup:
                raise ValueError(f"服务商名称「{updates['name']}」已存在")
        if updates:
            updates["updated_at"] = db.now_str()
            cols = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(f"UPDATE ai_providers SET {cols} WHERE id = ?", [*updates.values(), int(provider_id)])
        if connection_changed:
            _invalidate_provider_models_conn(conn, provider_id, "连接配置已变更，需重新执行连接测试后方可使用")
    return True


def delete_provider(provider_id: int, *, delete_secret: bool = True) -> bool:
    existing = get_provider(provider_id)
    if existing is None:
        return False
    # 保护共享环境变量命名的默认兼容槽位密钥，只删除专属 fcp_ 密钥
    if delete_secret and str(existing["secret_ref"]).startswith("fcp_"):
        secret_store.delete_provider_secret(existing["secret_ref"])
    with db.connect(foreign_keys=True) as conn:
        model_ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM ai_models WHERE provider_id = ?", (int(provider_id),)).fetchall()
        ]
        if model_ids:
            placeholders = ",".join("?" for _ in model_ids)
            conn.execute(f"DELETE FROM ai_task_routes WHERE model_id IN ({placeholders})", model_ids)
        conn.execute("DELETE FROM ai_models WHERE provider_id = ?", (int(provider_id),))
        cur = conn.execute("DELETE FROM ai_providers WHERE id = ?", (int(provider_id),))
        return cur.rowcount > 0


# ==================== Models CRUD & Verification ====================


def create_model(
    *,
    provider_id: int,
    model_name: str,
    display_name: str = "",
    context_window: int = 128000,
    max_output_tokens: int = 4096,
    input_price_per_1m: float | None = None,
    output_price_per_1m: float | None = None,
    currency: str = "USD",
    enabled: bool = True,
) -> int:
    provider = get_provider(provider_id)
    if provider is None:
        raise ValueError(f"所属服务商不存在：#{provider_id}")
    clean_model = (model_name or "").strip()
    if not clean_model:
        raise ValueError("模型名称（Model ID）不能为空")
    clean_display = (display_name or "").strip() or clean_model
    in_price = float(input_price_per_1m) if input_price_per_1m is not None else None
    out_price = float(output_price_per_1m) if output_price_per_1m is not None else None
    if (in_price is not None and in_price < 0) or (out_price is not None and out_price < 0):
        raise ValueError("模型单价不能为负数")

    now = db.now_str()
    with db.connect(foreign_keys=True) as conn:
        dup = conn.execute(
            "SELECT id FROM ai_models WHERE provider_id = ? AND model_name = ?",
            (int(provider_id), clean_model),
        ).fetchone()
        if dup:
            raise ValueError(f"该服务商下已存在模型「{clean_model}」")
        cur = conn.execute(
            "INSERT INTO ai_models "
            "(provider_id, model_name, display_name, context_window, max_output_tokens, "
            "input_price_per_1m, output_price_per_1m, currency, is_verified, enabled, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)",
            (
                int(provider_id),
                clean_model,
                clean_display,
                max(256, int(context_window)),
                max(16, int(max_output_tokens)),
                in_price,
                out_price,
                (currency or "USD").strip().upper(),
                1 if enabled else 0,
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def get_model(model_id: int) -> dict | None:
    with db.connect(foreign_keys=True) as conn:
        row = conn.execute("SELECT * FROM ai_models WHERE id = ?", (int(model_id),)).fetchone()
        if not row:
            return None
        prov_row = conn.execute("SELECT * FROM ai_providers WHERE id = ?", (int(row["provider_id"]),)).fetchone()
        prov_map = {int(prov_row["id"]): _enrich_provider(prov_row)} if prov_row else {}
        return _enrich_model(row, prov_map)


def list_models(
    *,
    provider_id: int | None = None,
    verified_only: bool = False,
    available_only: bool = False,
) -> list[dict]:
    providers = {p["id"]: p for p in list_providers()}
    sql = "SELECT * FROM ai_models WHERE 1=1"
    params: list[Any] = []
    if provider_id is not None:
        sql += " AND provider_id = ?"
        params.append(int(provider_id))
    if verified_only:
        sql += " AND is_verified = 1"
    sql += " ORDER BY is_default DESC, is_verified DESC, provider_id ASC, id ASC"
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute(sql, params).fetchall()
    enriched = [_enrich_model(r, providers) for r in rows]
    if available_only:
        return [m for m in enriched if m["is_available"]]
    return enriched


def update_model(
    model_id: int,
    *,
    model_name: str | None = None,
    display_name: str | None = None,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    input_price_per_1m: float | None = ...,  # type: ignore[assignment]
    output_price_per_1m: float | None = ...,  # type: ignore[assignment]
    currency: str | None = None,
    enabled: bool | None = None,
) -> bool:
    existing = get_model(model_id)
    if existing is None:
        raise ValueError(f"模型不存在：#{model_id}")
    updates: dict[str, Any] = {}
    reset_verify = False

    if model_name is not None:
        clean_name = model_name.strip()
        if not clean_name:
            raise ValueError("模型名称不能为空")
        if clean_name != existing["model_name"]:
            reset_verify = True
        updates["model_name"] = clean_name
    if display_name is not None:
        updates["display_name"] = display_name.strip() or existing["model_name"]
    if context_window is not None:
        updates["context_window"] = max(256, int(context_window))
    if max_output_tokens is not None:
        updates["max_output_tokens"] = max(16, int(max_output_tokens))
    if input_price_per_1m is not ...:
        updates["input_price_per_1m"] = float(input_price_per_1m) if input_price_per_1m is not None else None
    if output_price_per_1m is not ...:
        updates["output_price_per_1m"] = float(output_price_per_1m) if output_price_per_1m is not None else None
    if currency is not None:
        updates["currency"] = currency.strip().upper() or "USD"
    if enabled is not None:
        updates["enabled"] = 1 if enabled else 0

    if reset_verify:
        updates["is_verified"] = 0
        updates["is_default"] = 0
        updates["is_fallback"] = 0
        updates["last_test_ok"] = 0
        updates["last_test_message"] = "模型 ID 已变更，需重新连接测试"

    if not updates:
        return True
    updates["updated_at"] = db.now_str()
    with db.connect(foreign_keys=True) as conn:
        cols = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(f"UPDATE ai_models SET {cols} WHERE id = ?", [*updates.values(), int(model_id)])
        if reset_verify or updates.get("enabled") == 0:
            conn.execute("DELETE FROM ai_task_routes WHERE model_id = ?", (int(model_id),))
    return True


def delete_model(model_id: int) -> bool:
    with db.connect(foreign_keys=True) as conn:
        conn.execute("DELETE FROM ai_task_routes WHERE model_id = ?", (int(model_id),))
        cur = conn.execute("DELETE FROM ai_models WHERE id = ?", (int(model_id),))
        return cur.rowcount > 0


def record_model_test_result(
    model_id: int,
    *,
    ok: bool,
    message: str,
    latency_ms: int,
) -> dict | None:
    now = db.now_str()
    safe_msg = redact_secrets(message)[:500]
    with db.connect(foreign_keys=True) as conn:
        if ok:
            conn.execute(
                "UPDATE ai_models SET is_verified = 1, last_tested_at = ?, last_test_ok = 1, "
                "last_test_message = ?, last_latency_ms = ?, updated_at = ? WHERE id = ?",
                (now, safe_msg, max(0, int(latency_ms)), now, int(model_id)),
            )
        else:
            conn.execute(
                "UPDATE ai_models SET is_verified = 0, is_default = 0, is_fallback = 0, "
                "last_tested_at = ?, last_test_ok = 0, last_test_message = ?, last_latency_ms = ?, updated_at = ? "
                "WHERE id = ?",
                (now, safe_msg, max(0, int(latency_ms)), now, int(model_id)),
            )
            conn.execute("DELETE FROM ai_task_routes WHERE model_id = ?", (int(model_id),))
    return get_model(model_id)


def _require_available_model(model_id: int, action_label: str) -> dict:
    model = get_model(model_id)
    if model is None:
        raise ValueError(f"模型不存在：#{model_id}")
    if not model["is_verified"]:
        raise ValueError(f"模型「{model['model_name']}」尚未通过连接测试，不能设为{action_label}。请先完成连接测试。")
    if not model["is_available"]:
        raise ValueError(f"模型「{model['model_name']}」当前不可用（请检查服务商启用状态与 API Key 配置）。")
    return model


def set_default_model(model_id: int) -> dict:
    _require_available_model(model_id, "默认主模型")
    now = db.now_str()
    with db.connect(foreign_keys=True) as conn:
        conn.execute("UPDATE ai_models SET is_default = 0")
        conn.execute("UPDATE ai_models SET is_default = 1, updated_at = ? WHERE id = ?", (now, int(model_id)))
    return get_model(model_id)  # type: ignore[return-value]


def set_fallback_model(model_id: int | None) -> dict | None:
    now = db.now_str()
    if model_id is None:
        with db.connect(foreign_keys=True) as conn:
            conn.execute("UPDATE ai_models SET is_fallback = 0, updated_at = ? WHERE is_fallback = 1", (now,))
        return None
    _require_available_model(model_id, "备用模型")
    with db.connect(foreign_keys=True) as conn:
        conn.execute("UPDATE ai_models SET is_fallback = 0")
        conn.execute("UPDATE ai_models SET is_fallback = 1, updated_at = ? WHERE id = ?", (now, int(model_id)))
    return get_model(model_id)


def get_default_model() -> dict | None:
    models = list_models(available_only=True)
    for m in models:
        if m.get("is_default"):
            return m
    return None


def get_fallback_model() -> dict | None:
    models = list_models(available_only=True)
    for m in models:
        if m.get("is_fallback"):
            return m
    return None


def set_task_route(task_type: str, model_id: int | None) -> None:
    if task_type not in TASK_TYPES:
        raise ValueError(f"未知创作任务类型：{task_type}")
    now = db.now_str()
    if model_id is None:
        with db.connect(foreign_keys=True) as conn:
            conn.execute("DELETE FROM ai_task_routes WHERE task_type = ?", (task_type,))
        return
    _require_available_model(model_id, f"「{TASK_TYPES[task_type]}」")
    with db.connect(foreign_keys=True) as conn:
        conn.execute(
            "INSERT INTO ai_task_routes (task_type, model_id, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(task_type) DO UPDATE SET model_id = excluded.model_id, updated_at = excluded.updated_at",
            (task_type, int(model_id), now),
        )


def get_task_routes() -> dict[str, dict | None]:
    available_map = {m["id"]: m for m in list_models(available_only=True)}
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute("SELECT task_type, model_id FROM ai_task_routes").fetchall()
    stored = {str(r["task_type"]): int(r["model_id"]) if r["model_id"] is not None else None for r in rows}
    result: dict[str, dict | None] = {}
    for key in TASK_TYPES:
        mid = stored.get(key)
        result[key] = available_map.get(mid) if mid is not None else None
    return result


# ==================== Usage & Cost Logs ====================


def compute_reliable_cost(
    prompt_tokens: int,
    completion_tokens: int,
    input_price_per_1m: float | None,
    output_price_per_1m: float | None,
) -> float | None:
    """仅当输入与输出单价均可靠配置时返回精确费用，否则返回 None（绝不估算虚构价格）。"""
    if input_price_per_1m is None or output_price_per_1m is None:
        return None
    if input_price_per_1m < 0 or output_price_per_1m < 0:
        return None
    cost = (max(0, int(prompt_tokens)) * float(input_price_per_1m) + max(0, int(completion_tokens)) * float(output_price_per_1m)) / 1_000_000.0
    return round(cost, 6)


def log_usage(
    *,
    provider_id: int | None = None,
    model_id: int | None = None,
    provider_name: str = "",
    protocol: str = "",
    model_name: str = "",
    task_type: str = "general",
    prompt_name: str = "",
    ok: bool = False,
    is_fallback_used: bool = False,
    retry_count: int = 0,
    latency_ms: int = 0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    tokens_estimated: bool = False,
    estimated_cost: float | None = None,
    currency: str = "USD",
    prompt_chars: int = 0,
    response_chars: int = 0,
    response_excerpt: str = "",
    error_message: str = "",
) -> int:
    safe_excerpt = redact_secrets(response_excerpt)[:1000]
    safe_error = redact_secrets(error_message)[:1000]
    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute(
            "INSERT INTO ai_usage_logs "
            "(provider_id, model_id, provider_name, protocol, model_name, task_type, prompt_name, "
            "ok, is_fallback_used, retry_count, latency_ms, prompt_tokens, completion_tokens, total_tokens, "
            "tokens_estimated, estimated_cost, currency, prompt_chars, response_chars, response_excerpt, "
            "error_message, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                provider_id,
                model_id,
                provider_name,
                protocol,
                model_name,
                task_type,
                prompt_name,
                1 if ok else 0,
                1 if is_fallback_used else 0,
                max(0, int(retry_count)),
                max(0, int(latency_ms)),
                max(0, int(prompt_tokens)),
                max(0, int(completion_tokens)),
                max(0, int(total_tokens)),
                1 if tokens_estimated else 0,
                estimated_cost,
                (currency or "USD").upper(),
                max(0, int(prompt_chars)),
                max(0, int(response_chars)),
                safe_excerpt,
                safe_error,
                db.now_str(),
            ),
        )
        return int(cur.lastrowid)


def list_usage_logs(
    *,
    limit: int = 100,
    task_type: str | None = None,
    provider_id: int | None = None,
) -> list[dict]:
    sql = "SELECT * FROM ai_usage_logs WHERE 1=1"
    params: list[Any] = []
    if task_type:
        sql += " AND task_type = ?"
        params.append(task_type)
    if provider_id is not None:
        sql += " AND provider_id = ?"
        params.append(int(provider_id))
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, int(limit)))
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def get_usage_summary() -> dict:
    with db.connect(foreign_keys=True) as conn:
        row = conn.execute(
            "SELECT "
            "COUNT(*) AS total_calls, "
            "SUM(CASE WHEN ok = 1 THEN 1 ELSE 0 END) AS success_calls, "
            "SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS failed_calls, "
            "SUM(CASE WHEN is_fallback_used = 1 THEN 1 ELSE 0 END) AS fallback_calls, "
            "COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens, "
            "COALESCE(SUM(completion_tokens), 0) AS completion_tokens, "
            "COALESCE(SUM(total_tokens), 0) AS total_tokens, "
            "SUM(CASE WHEN estimated_cost IS NOT NULL THEN 1 ELSE 0 END) AS priced_calls "
            "FROM ai_usage_logs"
        ).fetchone()
        cost_rows = conn.execute(
            "SELECT currency, ROUND(SUM(estimated_cost), 6) AS total_cost "
            "FROM ai_usage_logs WHERE estimated_cost IS NOT NULL GROUP BY currency"
        ).fetchall()
    costs_by_currency = {str(r["currency"]): float(r["total_cost"] or 0.0) for r in cost_rows}
    return {
        "total_calls": int(row["total_calls"] or 0),
        "success_calls": int(row["success_calls"] or 0),
        "failed_calls": int(row["failed_calls"] or 0),
        "fallback_calls": int(row["fallback_calls"] or 0),
        "prompt_tokens": int(row["prompt_tokens"] or 0),
        "completion_tokens": int(row["completion_tokens"] or 0),
        "total_tokens": int(row["total_tokens"] or 0),
        "priced_calls": int(row["priced_calls"] or 0),
        "costs_by_currency": costs_by_currency,
    }
