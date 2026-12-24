"""上市公司研究仓储：company_profiles / company_financials / company_announcements / company_industry_links。"""

from __future__ import annotations

import json
from typing import Any

from finance_workbench import db

MISSING_TEXT = "暂无可靠资料"

EXCHANGES = ["上海证券交易所", "深圳证券交易所", "北京证券交易所", "香港交易所", "其他", "未知"]

ANNOUNCEMENT_TYPES = [
    "重大合同",
    "中标公告",
    "订单公告",
    "定增及融资",
    "并购重组",
    "股权变动",
    "重大投资",
    "产能建设",
    "新产品发布",
    "业绩预告",
    "监管问询",
    "风险提示",
    "其他",
]

CONTRACT_STAGES = [
    "意向协议",
    "框架协议",
    "正式合同",
    "已生效合同",
    "已履行合同",
    "已确认收入",
    "未披露",
    "不适用",
]

BUSINESS_CATEGORIES = [
    "核心主营业务",
    "已形成收入的业务",
    "正在拓展的业务",
    "研发阶段的业务",
    "仅有概念关联的业务",
]

COMMON_FINANCIAL_METRICS = [
    "营业收入",
    "归母净利润",
    "扣非净利润",
    "毛利率",
    "净利率",
    "经营活动现金流",
    "研发投入",
    "资产负债率",
    "主要业务收入占比",
]

_PROFILE_JSON_FIELDS = ("research_sources", "business_segments", "risks", "verification_questions")
_PROFILE_EDITABLE = (
    "task_id",
    "name",
    "stock_code",
    "exchange",
    "industry",
    "main_business",
    "main_products",
    "main_customers",
    "chain_position",
    "website",
    "research_sources",
    "business_analysis",
    "business_segments",
    "hot_relation",
    "conclusion",
    "competitive_advantage",
    "risks",
    "verification_questions",
    "financial_analysis",
    "profile_ai_at",
    "financial_ai_at",
)

_ANNOUNCEMENT_JSON_FIELDS = ("contract_analysis", "key_points", "risks", "verification_questions")
_ANNOUNCEMENT_EDITABLE = (
    "announcement_type",
    "title",
    "announced_at",
    "url",
    "summary",
    "content",
    "stage",
    "contract_analysis",
    "key_points",
    "risks",
    "verification_questions",
    "ai_analysis",
    "ai_analyzed",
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


def _clean_url(url: str, label: str = "链接") -> str:
    cleaned = (url or "").strip()
    if cleaned and not cleaned.startswith(("http://", "https://")):
        raise ValueError(f"{label}需以 http:// 或 https:// 开头")
    return cleaned


def _clean_required(value: str, label: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ValueError(f"{label}不能为空")
    return cleaned


# ---------- 公司研究卡片 ----------

def company_row(row: Any) -> dict:
    item = dict(row)
    for field in _PROFILE_JSON_FIELDS:
        item[field] = _loads(item.get(field), [])
    return item


def create_company(
    name: str,
    *,
    task_id: int | None = None,
    stock_code: str = "",
    exchange: str = "",
    industry: str = "",
    main_business: str = "",
    main_products: str = "",
    main_customers: str = "",
    chain_position: str = "",
    website: str = "",
    research_sources: list | None = None,
) -> int:
    name = _clean_required(name, "公司名称")
    website = _clean_url(website, "公司官网")
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO company_profiles (task_id, name, stock_code, exchange, industry, main_business, "
            "main_products, main_customers, chain_position, website, research_sources, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task_id,
                name,
                (stock_code or "").strip(),
                (exchange or "").strip(),
                (industry or "").strip(),
                (main_business or "").strip(),
                (main_products or "").strip(),
                (main_customers or "").strip(),
                (chain_position or "").strip(),
                website,
                _dumps(research_sources or []),
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_company(company_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(_PROFILE_EDITABLE)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "name" in fields:
        fields["name"] = _clean_required(fields["name"], "公司名称")
    if "website" in fields:
        fields["website"] = _clean_url(fields["website"], "公司官网")
    if not fields:
        return get_company(company_id) is not None
    for field in _PROFILE_JSON_FIELDS:
        if field in fields:
            fields[field] = _dumps(fields[field] if fields[field] is not None else [])
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [company_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE company_profiles SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_company(company_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM company_profiles WHERE id = ?", (company_id,)).fetchone()
        return company_row(row) if row else None


def list_companies(task_id: int | None = None, keyword: str = "") -> list[dict]:
    sql = "SELECT * FROM company_profiles WHERE 1=1"
    params: list[Any] = []
    if task_id is not None:
        sql += " AND task_id = ?"
        params.append(task_id)
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (name LIKE ? OR stock_code LIKE ? OR industry LIKE ? OR main_business LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY updated_at DESC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [company_row(row) for row in rows]


def count_companies(task_id: int | None = None) -> int:
    sql = "SELECT COUNT(*) FROM company_profiles"
    params: list[Any] = []
    if task_id is not None:
        sql += " WHERE task_id = ?"
        params.append(task_id)
    with db.connect() as conn:
        return int(conn.execute(sql, params).fetchone()[0])


def delete_company(company_id: int) -> bool:
    # SQLite 默认不启用外键 ON DELETE CASCADE，这里显式清理子表
    with db.connect() as conn:
        conn.execute("DELETE FROM company_financials WHERE company_id = ?", (company_id,))
        conn.execute("DELETE FROM company_announcements WHERE company_id = ?", (company_id,))
        conn.execute("DELETE FROM company_industry_links WHERE company_id = ?", (company_id,))
        cur = conn.execute("DELETE FROM company_profiles WHERE id = ?", (company_id,))
        return cur.rowcount > 0


# ---------- 财务数据 ----------

def create_financial(
    company_id: int,
    metric_name: str,
    value: str,
    *,
    report_period: str = "",
    unit: str = "",
    yoy: str = "",
    qoq: str = "",
    source_name: str = "",
    source_url: str = "",
    note: str = "",
    is_ai: int = 0,
) -> int:
    if get_company(company_id) is None:
        raise ValueError(f"公司不存在：#{company_id}")
    metric_name = _clean_required(metric_name, "指标名称")
    value = _clean_required(str(value), "指标数值")
    source_url = _clean_url(source_url, "来源链接")
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO company_financials (company_id, report_period, metric_name, value, unit, yoy, qoq, "
            "source_name, source_url, note, is_ai, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                company_id,
                (report_period or "").strip(),
                metric_name,
                value.strip(),
                (unit or "").strip(),
                (yoy or "").strip(),
                (qoq or "").strip(),
                (source_name or "").strip(),
                source_url,
                (note or "").strip(),
                1 if is_ai else 0,
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_financial(financial_id: int, **fields: Any) -> bool:
    allowed = {
        "report_period",
        "metric_name",
        "value",
        "unit",
        "yoy",
        "qoq",
        "source_name",
        "source_url",
        "note",
        "is_ai",
    }
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "metric_name" in fields:
        fields["metric_name"] = _clean_required(fields["metric_name"], "指标名称")
    if "value" in fields:
        fields["value"] = _clean_required(str(fields["value"]), "指标数值")
    if "source_url" in fields:
        fields["source_url"] = _clean_url(fields["source_url"], "来源链接")
    if not fields:
        return get_financial(financial_id) is not None
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [financial_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE company_financials SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_financial(financial_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM company_financials WHERE id = ?", (financial_id,)).fetchone()
        return dict(row) if row else None


def list_financials(company_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM company_financials WHERE company_id = ? ORDER BY report_period DESC, id ASC",
            (company_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def replace_ai_financials(company_id: int, metrics: list[dict]) -> int:
    """替换该公司由 AI 整理出的财务数据；人工录入的条目（is_ai=0）保持不变。"""
    with db.connect() as conn:
        conn.execute("DELETE FROM company_financials WHERE company_id = ? AND is_ai = 1", (company_id,))
    count = 0
    for metric in metrics:
        try:
            create_financial(
                company_id,
                metric.get("metric_name", ""),
                str(metric.get("value", "")),
                report_period=metric.get("report_period", ""),
                unit=metric.get("unit", ""),
                yoy=metric.get("yoy", ""),
                qoq=metric.get("qoq", ""),
                source_name=metric.get("source_name", ""),
                source_url=metric.get("source_url", ""),
                note=metric.get("note", ""),
                is_ai=1,
            )
            count += 1
        except ValueError:
            continue
    return count


def delete_financial(financial_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM company_financials WHERE id = ?", (financial_id,))
        return cur.rowcount > 0


# ---------- 公告与重大事项 ----------

def announcement_row(row: Any) -> dict:
    item = dict(row)
    for field in _ANNOUNCEMENT_JSON_FIELDS:
        item[field] = _loads(item.get(field), [] if field != "contract_analysis" else {})
    item["ai_analyzed"] = int(item.get("ai_analyzed") or 0)
    return item


def create_announcement(
    company_id: int,
    title: str,
    *,
    announcement_type: str = "其他",
    announced_at: str = "",
    url: str = "",
    summary: str = "",
    content: str = "",
) -> int:
    if get_company(company_id) is None:
        raise ValueError(f"公司不存在：#{company_id}")
    title = _clean_required(title, "公告标题")
    url = _clean_url(url, "公告链接")
    now = db.now_str()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO company_announcements (company_id, announcement_type, title, announced_at, url, "
            "summary, content, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                company_id,
                (announcement_type or "其他").strip(),
                title,
                (announced_at or "").strip(),  # 未知日期保持为空
                url,
                (summary or "").strip(),
                content or "",
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def update_announcement(announcement_id: int, **fields: Any) -> bool:
    unknown = set(fields) - set(_ANNOUNCEMENT_EDITABLE)
    if unknown:
        raise ValueError(f"不支持的字段：{', '.join(sorted(unknown))}")
    if "title" in fields:
        fields["title"] = _clean_required(fields["title"], "公告标题")
    if "url" in fields:
        fields["url"] = _clean_url(fields["url"], "公告链接")
    if "stage" in fields and fields["stage"] and fields["stage"] not in CONTRACT_STAGES:
        raise ValueError(f"无效的合同阶段：{fields['stage']}")
    if not fields:
        return get_announcement(announcement_id) is not None
    for field in _ANNOUNCEMENT_JSON_FIELDS:
        if field in fields:
            default = {} if field == "contract_analysis" else []
            fields[field] = _dumps(fields[field] if fields[field] is not None else default)
    fields["updated_at"] = db.now_str()
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [announcement_id]
    with db.connect() as conn:
        cur = conn.execute(f"UPDATE company_announcements SET {assignments} WHERE id = ?", values)
        return cur.rowcount > 0


def get_announcement(announcement_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM company_announcements WHERE id = ?", (announcement_id,)).fetchone()
        return announcement_row(row) if row else None


def list_announcements(company_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM company_announcements WHERE company_id = ? ORDER BY announced_at DESC, id DESC",
            (company_id,),
        ).fetchall()
        return [announcement_row(row) for row in rows]


def delete_announcement(announcement_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM company_announcements WHERE id = ?", (announcement_id,))
        return cur.rowcount > 0


# ---------- 公司与热点/产业链关联 ----------

def upsert_industry_link(
    task_id: int,
    company_id: int,
    *,
    why_related: str = "",
    chain_segment: str = "",
    evidence: str = "",
    scale_importance: str = "",
    uncertainties: list | None = None,
) -> int:
    now = db.now_str()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT id FROM company_industry_links WHERE task_id = ? AND company_id = ?", (task_id, company_id)
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE company_industry_links SET why_related = ?, chain_segment = ?, evidence = ?, "
                "scale_importance = ?, uncertainties = ?, updated_at = ? WHERE id = ?",
                (
                    (why_related or "").strip(),
                    (chain_segment or "").strip(),
                    (evidence or "").strip(),
                    (scale_importance or "").strip(),
                    _dumps(uncertainties or []),
                    now,
                    row["id"],
                ),
            )
            return int(row["id"])
        cur = conn.execute(
            "INSERT INTO company_industry_links (task_id, company_id, why_related, chain_segment, evidence, "
            "scale_importance, uncertainties, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                task_id,
                company_id,
                (why_related or "").strip(),
                (chain_segment or "").strip(),
                (evidence or "").strip(),
                (scale_importance or "").strip(),
                _dumps(uncertainties or []),
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def get_industry_link(link_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM company_industry_links WHERE id = ?", (link_id,)).fetchone()
        if not row:
            return None
        item = dict(row)
        item["uncertainties"] = _loads(item.get("uncertainties"), [])
        return item


def list_industry_links(task_id: int | None = None, company_id: int | None = None) -> list[dict]:
    sql = "SELECT * FROM company_industry_links WHERE 1=1"
    params: list[Any] = []
    if task_id is not None:
        sql += " AND task_id = ?"
        params.append(task_id)
    if company_id is not None:
        sql += " AND company_id = ?"
        params.append(company_id)
    sql += " ORDER BY id ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["uncertainties"] = _loads(item.get("uncertainties"), [])
            result.append(item)
        return result


def delete_industry_link(link_id: int) -> bool:
    with db.connect() as conn:
        cur = conn.execute("DELETE FROM company_industry_links WHERE id = ?", (link_id,))
        return cur.rowcount > 0
