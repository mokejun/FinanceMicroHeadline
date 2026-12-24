"""上市公司研究服务：公司卡片、财务数据提取、公告/合同分析、产业链关联分析。"""

from __future__ import annotations

import json

from finance_workbench import db
from finance_workbench.models import companies, research
from finance_workbench.services import ai_json, prompts
from finance_workbench.services.ai_json import AIOutputError

SYSTEM_PROMPT = "你是严谨的上市公司研究助理。只根据给定资料整理，不编造业务、客户、合同或财务数据，不输出买卖建议，只输出合法 JSON。"
MAX_SOURCE_CHARS = 4000


class CompanyError(Exception):
    """上市公司研究业务错误（面向用户的中文说明）。"""


# ---------- 输入文本组装 ----------

def _str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _task_sources_text(task_id: int | None) -> tuple[str, list[str]]:
    """返回某研究任务下资料的文本摘要，以及其中可用的链接集合。"""
    if not task_id:
        return "（无关联研究任务资料）", []
    sources = research.list_sources(task_id)
    if not sources:
        return "（无关联研究任务资料）", []
    lines: list[str] = []
    urls: list[str] = []
    for source in sources[:10]:
        title = source["title"]
        url = source["url"] or ""
        if url:
            urls.append(url)
        lines.append(
            f"--- 资料《{title}》 来源：{source['source_name'] or '未知'}（{source['source_grade']}级） "
            f"时间：{source['published_at'] or '未知'} 链接：{url or '无'} ---"
        )
        if source.get("summary"):
            lines.append(f"摘要：{source['summary']}")
        if source.get("key_facts"):
            lines.append("要点：" + "；".join(str(x) for x in source["key_facts"][:8]))
        if source.get("confirmed_facts"):
            lines.append("已确认事实：" + "；".join(str(x) for x in source["confirmed_facts"][:6]))
        if source.get("companies"):
            lines.append("涉及公司：" + "、".join(str(x) for x in source["companies"]))
        if source.get("credibility_note"):
            lines.append(f"可靠性说明：{source['credibility_note']}")
        content = (source.get("content") or "").strip()[:MAX_SOURCE_CHARS]
        if content:
            lines.append("正文节选：")
            lines.append(content)
    return "\n".join(lines), urls


def _announcements_text(company_id: int) -> tuple[str, list[str]]:
    items = companies.list_announcements(company_id)
    if not items:
        return "（暂无已录入公告）", []
    lines: list[str] = []
    urls: list[str] = []
    for item in items[:8]:
        url = item.get("url") or ""
        if url:
            urls.append(url)
        lines.append(
            f"--- 公告《{item['title']}》 类型：{item['announcement_type']} 日期：{item['announced_at'] or '未知'} "
            f"链接：{url or '无'} ---"
        )
        if item.get("summary"):
            lines.append(f"摘要：{item['summary']}")
        if item.get("stage"):
            lines.append(f"阶段：{item['stage']}")
        if item.get("key_points"):
            lines.append("既有要点：" + "；".join(str(x) for x in item["key_points"][:6]))
        content = (item.get("content") or "").strip()[:MAX_SOURCE_CHARS]
        if content:
            lines.append("公告正文节选：")
            lines.append(content)
    return "\n".join(lines), urls


def _company_brief(company: dict) -> dict:
    return {
        "company_name": company["name"],
        "stock_code": company["stock_code"] or "未提供",
        "exchange": company["exchange"] or "未提供",
        "industry": company["industry"] or "未提供",
        "main_business": company["main_business"] or "未提供",
        "main_products": company["main_products"] or "未提供",
        "main_customers": company["main_customers"] or "未提供",
        "chain_position": company["chain_position"] or "未提供",
        "website": company["website"] or "未提供",
    }


# ---------- 公司研究卡片 ----------

def analyze_profile(company_id: int, *, client=None) -> dict:
    """调用 AI 整理公司研究卡片；AI 未返回的字段保持原有值（不会用空值覆盖）。"""
    company = companies.get_company(company_id)
    if company is None:
        raise CompanyError(f"公司不存在：#{company_id}")
    sources_text, _urls = _task_sources_text(company["task_id"])
    ann_text, _ann_urls = _announcements_text(company_id)
    variables = _company_brief(company)
    variables.update({"research_sources": sources_text, "announcements": ann_text})
    prompt = prompts.render_prompt("company_profile", variables)
    parsed, _raw, model = ai_json.call_json(
        purpose="company_profile",
        prompt_name="company_profile",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=4500,
        expect=dict,
        client=client,
    )
    if not isinstance(parsed, dict):
        raise AIOutputError("公司研究卡片结果必须是 JSON 对象")

    updates: dict = {}
    for field in ("main_business", "main_products", "main_customers", "chain_position", "business_analysis",
                  "hot_relation", "conclusion", "competitive_advantage", "financial_analysis", "website"):
        value = str(parsed.get(field) or "").strip()
        if value and value != companies.MISSING_TEXT:
            updates[field] = value

    segments: list[dict] = []
    raw_segments = parsed.get("business_segments")
    if isinstance(raw_segments, list):
        for item in raw_segments:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            category = str(item.get("category") or "").strip()
            if category not in companies.BUSINESS_CATEGORIES:
                category = "仅有概念关联的业务"
            segments.append(
                {"name": name, "category": category, "description": str(item.get("description") or "").strip()}
            )
    if segments:
        updates["business_segments"] = segments

    for field in ("risks", "verification_questions"):
        values = _str_list(parsed.get(field))
        if values:
            updates[field] = values

    sources_out: list[dict] = []
    raw_sources = parsed.get("research_sources")
    if isinstance(raw_sources, list):
        for item in raw_sources:
            if isinstance(item, str):
                item = {"title": item}
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            url = str(item.get("url") or "").strip()
            if url and not url.startswith(("http://", "https://")):
                url = ""
            sources_out.append({"title": title, "url": url, "note": str(item.get("note") or "").strip()})
    if sources_out:
        updates["research_sources"] = sources_out

    updates["profile_ai_at"] = db.now_str()
    companies.update_company(company_id, **updates)
    return {"company_id": company_id, "model": model, "updated_fields": sorted(updates.keys())}


# ---------- 财务数据提取 ----------

def extract_financials(company_id: int, *, client=None) -> dict:
    """从已有资料/公告中提取财务数据，替换该公司由 AI 整理的财务条目（人工录入的保留）。"""
    company = companies.get_company(company_id)
    if company is None:
        raise CompanyError(f"公司不存在：#{company_id}")
    sources_text, source_urls = _task_sources_text(company["task_id"])
    ann_text, ann_urls = _announcements_text(company_id)
    prompt = prompts.render_prompt(
        "company_financial_analysis",
        {
            "company_name": company["name"],
            "stock_code": company["stock_code"] or "未提供",
            "industry": company["industry"] or "未提供",
            "main_business": company["main_business"] or "未提供",
            "research_sources": sources_text,
            "announcements": ann_text,
        },
    )
    parsed, _raw, model = ai_json.call_json(
        purpose="company_financial_analysis",
        prompt_name="company_financial_analysis",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=4500,
        expect=dict,
        client=client,
    )
    if not isinstance(parsed, dict):
        raise AIOutputError("财务数据提取结果必须是 JSON 对象")

    allowed_urls = set(source_urls) | set(ann_urls)
    metrics: list[dict] = []
    raw_metrics = parsed.get("financials")
    if isinstance(raw_metrics, list):
        for item in raw_metrics:
            if not isinstance(item, dict):
                continue
            metric_name = str(item.get("metric_name") or "").strip()
            value = str(item.get("value") or "").strip()
            if not metric_name or not value:
                continue
            source_url = str(item.get("source_url") or "").strip()
            if source_url not in allowed_urls:
                source_url = ""
            metrics.append(
                {
                    "report_period": str(item.get("report_period") or "").strip(),
                    "metric_name": metric_name,
                    "value": value,
                    "unit": str(item.get("unit") or "").strip(),
                    "yoy": str(item.get("yoy") or "").strip(),
                    "qoq": str(item.get("qoq") or "").strip(),
                    "source_name": str(item.get("source_name") or "").strip(),
                    "source_url": source_url,
                    "note": str(item.get("note") or "").strip(),
                }
            )
    count = companies.replace_ai_financials(company_id, metrics)
    analysis = str(parsed.get("financial_analysis") or "").strip()
    companies.update_company(
        company_id,
        financial_analysis=analysis or companies.MISSING_TEXT,
        financial_ai_at=db.now_str(),
    )
    return {"company_id": company_id, "model": model, "saved_metrics": count, "metrics": metrics}


# ---------- 公告与合同分析 ----------

def normalize_announcement_analysis(data) -> dict:
    if not isinstance(data, dict):
        raise AIOutputError("公告分析结果必须是 JSON 对象")
    ann_type = str(data.get("announcement_type") or "").strip()
    if ann_type not in companies.ANNOUNCEMENT_TYPES:
        ann_type = ""
    stage = str(data.get("stage") or "").strip()
    if stage not in companies.CONTRACT_STAGES:
        stage = ""
    contract = data.get("contract_analysis")
    if not isinstance(contract, dict):
        contract = {}
    is_intent = contract.get("is_intent_only")
    if isinstance(is_intent, str):
        is_intent = is_intent.strip().lower() in ("true", "1", "yes", "是")
    clean_contract = {
        "counterparty": str(contract.get("counterparty") or "").strip(),
        "amount": str(contract.get("amount") or "").strip(),
        "duration": str(contract.get("duration") or "").strip(),
        "effective": str(contract.get("effective") or "").strip(),
        "conditions": str(contract.get("conditions") or "").strip(),
        "revenue_impact": str(contract.get("revenue_impact") or "").strip(),
        "recognized_revenue": str(contract.get("recognized_revenue") or "").strip(),
        "is_intent_only": bool(is_intent),
        "notes": str(contract.get("notes") or "").strip(),
    }
    return {
        "announcement_type": ann_type,
        "stage": stage,
        "contract_analysis": clean_contract,
        "key_points": _str_list(data.get("key_points")),
        "risks": _str_list(data.get("risks")),
        "verification_questions": _str_list(data.get("verification_questions")),
        "ai_analysis": str(data.get("ai_analysis") or "").strip(),
    }


def analyze_announcement(announcement_id: int, *, client=None) -> dict:
    """分析一条公告/重大事项，保存分析结果并回填公告类型与阶段（均做白名单校验）。"""
    item = companies.get_announcement(announcement_id)
    if item is None:
        raise CompanyError(f"公告不存在：#{announcement_id}")
    company = companies.get_company(item["company_id"])
    if company is None:
        raise CompanyError(f"公司不存在：#{item['company_id']}")
    content = (item.get("content") or item.get("summary") or "").strip()
    if not content:
        raise CompanyError("该公告还没有正文或摘要，请先补充公告内容。")
    prompt = prompts.render_prompt(
        "company_announcement_analysis",
        {
            "company_name": company["name"],
            "announcement_title": item["title"],
            "announcement_type": item["announcement_type"],
            "announced_at": item["announced_at"] or "未知",
            "announcement_url": item["url"] or "无",
            "summary": item["summary"] or "（无）",
            "announcement_content": content[:8000],
        },
    )
    parsed, _raw, model = ai_json.call_json(
        purpose="company_announcement_analysis",
        prompt_name="company_announcement_analysis",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=3500,
        expect=dict,
        client=client,
    )
    normalized = normalize_announcement_analysis(parsed)
    updates: dict = {
        "contract_analysis": normalized["contract_analysis"],
        "key_points": normalized["key_points"],
        "risks": normalized["risks"],
        "verification_questions": normalized["verification_questions"],
        "ai_analysis": normalized["ai_analysis"],
        "ai_analyzed": 1,
    }
    if normalized["announcement_type"]:
        updates["announcement_type"] = normalized["announcement_type"]
    if normalized["stage"]:
        updates["stage"] = normalized["stage"]
    companies.update_announcement(announcement_id, **updates)
    return {"announcement_id": announcement_id, "company_id": company["id"], "model": model, "data": normalized}


# ---------- 产业链分析 ----------

def industry_chain_analysis(task_id: int, *, client=None) -> dict:
    """围绕研究任务做产业链分析，并把资料中出现的公司关联到该任务。"""
    task = research.get_task(task_id)
    if task is None:
        raise CompanyError(f"研究任务不存在：#{task_id}")
    sources = research.list_sources(task_id)
    facts = research.list_facts(task_id)
    if not sources and not facts:
        raise CompanyError("该研究任务还没有资料，请先添加研究资料。")

    task_companies = companies.list_companies(task_id=task_id)
    all_profiles = {company["name"]: company for company in companies.list_companies()}
    # 允许出现的公司：本任务/全部公司卡片 + 资料中明确提到的公司名
    allowed_names: set[str] = set(all_profiles.keys())
    for company in task_companies:
        allowed_names.add(company["name"])
    digest_lines: list[str] = []
    for company in task_companies:
        digest_lines.append(f"--- 公司：{company['name']}（{company['stock_code'] or '代码未知'}）行业：{company['industry'] or '未知'} ---")
        if company.get("main_business"):
            digest_lines.append(f"主营业务：{company['main_business']}")
        if company.get("hot_relation"):
            digest_lines.append(f"与热点关系：{company['hot_relation']}")
        if company.get("business_analysis"):
            digest_lines.append(f"业务分析：{company['business_analysis'][:400]}")
        if company.get("conclusion"):
            digest_lines.append(f"研究结论：{company['conclusion'][:300]}")
    for entry in task.get("suggested_companies") or []:
        if isinstance(entry, dict) and entry.get("name"):
            allowed_names.add(str(entry["name"]))
            continue
        text = str(entry or "").strip()
        if text:
            allowed_names.add(text)
            # 「某电池厂（300001）」形式时同时接受括号前的公司名
            for sep in ("（", "(", "：", ":"):
                if sep in text:
                    allowed_names.add(text.split(sep, 1)[0].strip())
    for source in sources:
        for company_name in source.get("companies") or []:
            allowed_names.add(str(company_name))

    source_lines: list[str] = []
    for source in sources[:10]:
        source_lines.append(
            f"--- 资料《{source['title']}》 来源：{source['source_name'] or '未知'} 时间：{source['published_at'] or '未知'} ---"
        )
        if source.get("summary"):
            source_lines.append(f"摘要：{source['summary']}")
        if source.get("key_facts"):
            source_lines.append("要点：" + "；".join(str(x) for x in source["key_facts"][:8]))
        if source.get("companies"):
            source_lines.append("涉及公司：" + "、".join(str(x) for x in source["companies"]))
        if source.get("industries"):
            source_lines.append("涉及行业：" + "、".join(str(x) for x in source["industries"]))
        if source.get("evidence_gap") and source["evidence_gap"] != "暂无":
            source_lines.append(f"资料缺口：{source['evidence_gap']}")

    fact_lines: list[str] = []
    for fact in facts[:60]:
        fact_lines.append(f"- [{research.FACT_TYPES.get(fact['fact_type'], fact['fact_type'])}] {fact['content']}")

    news_lines: list[str] = []
    for news_id in (task.get("related_news_ids") or [])[:5]:
        try:
            from finance_workbench.models import news as news_repo

            item = news_repo.get_news_item(int(news_id))
        except (TypeError, ValueError):
            item = None
        if item:
            news_lines.append(f"- 《{item['title']}》来源：{item['source_name'] or '未知'}；摘要：{(item['summary'] or '')[:200]}")

    prompt = prompts.render_prompt(
        "industry_chain_analysis",
        {
            "task_title": task["title"],
            "research_theme": task["research_theme"] or "（未填写）",
            "user_note": task["user_note"] or "（无）",
            "sources_digest": "\n".join(source_lines) or "（无）",
            "facts_digest": "\n".join(fact_lines) or "（无）",
            "companies_digest": "\n".join(digest_lines) or "（暂无已研究公司）",
            "news_digest": "\n".join(news_lines) or "（无）",
        },
    )
    parsed, _raw, model = ai_json.call_json(
        purpose="industry_chain_analysis",
        prompt_name="industry_chain_analysis",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=4500,
        expect=dict,
        client=client,
    )
    if not isinstance(parsed, dict):
        raise AIOutputError("产业链分析结果必须是 JSON 对象")

    summary = str(parsed.get("industry_chain_summary") or "").strip()
    segments: list[dict] = []
    for item in parsed.get("chain_segments") or []:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            segments.append(
                {
                    "segment": str(item.get("segment") or "").strip(),
                    "name": str(item.get("name") or "").strip(),
                    "description": str(item.get("description") or "").strip(),
                }
            )
    links: list[dict] = []
    linked_names: set[str] = set()
    skipped: list[str] = []
    for item in parsed.get("companies") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        if name not in allowed_names:
            skipped.append(name)
            continue
        profile = all_profiles.get(name)
        if profile is None:
            existing_in_task = next((c for c in task_companies if c["name"] == name), None)
            if existing_in_task is not None:
                profile = existing_in_task
            else:
                new_id = companies.create_company(
                    name, task_id=task_id, stock_code=str(item.get("stock_code") or "").strip()
                )
                profile = companies.get_company(new_id)
                task_companies.append(profile)
            all_profiles[name] = profile
        link_id = companies.upsert_industry_link(
            task_id,
            profile["id"],
            why_related=str(item.get("why_related") or "").strip(),
            chain_segment=str(item.get("chain_segment") or "").strip(),
            evidence=str(item.get("evidence") or "").strip(),
            scale_importance=str(item.get("scale_importance") or "").strip(),
            uncertainties=_str_list(item.get("uncertainties")),
        )
        linked_names.add(name)
        links.append(
            {
                "link_id": link_id,
                "company_id": profile["id"],
                "name": name,
                "chain_segment": str(item.get("chain_segment") or "").strip(),
            }
        )
    drivers_raw = parsed.get("chain_drivers")
    drivers: dict = {}
    if isinstance(drivers_raw, dict):
        for key in ("key_technologies", "competition", "supply_demand", "policy", "trends"):
            value = str(drivers_raw.get(key) or "").strip()
            if value:
                drivers[key] = value
    research.update_task(
        task_id,
        industry_chain={
            "summary": summary,
            "segments": segments,
            "drivers": drivers,
            "open_questions": _str_list(parsed.get("open_questions")),
            "model": model,
            "at": db.now_str(),
        },
    )
    return {
        "task_id": task_id,
        "model": model,
        "summary": summary,
        "chain_segments": segments,
        "links": links,
        "skipped_companies": skipped,
        "open_questions": _str_list(parsed.get("open_questions")),
    }


class CompanyService:
    """上市公司研究服务入口。"""

    error_cls = CompanyError

    def __init__(self, client=None) -> None:
        self._client = client

    def create_company(self, name: str, **kwargs) -> int:
        return companies.create_company(name, **kwargs)

    def update_company(self, company_id: int, **fields) -> bool:
        return companies.update_company(company_id, **fields)

    def list_companies(self, **kwargs) -> list[dict]:
        return companies.list_companies(**kwargs)

    def get_company(self, company_id: int) -> dict | None:
        return companies.get_company(company_id)

    def delete_company(self, company_id: int) -> bool:
        return companies.delete_company(company_id)

    def create_financial(self, company_id: int, metric_name: str, value: str, **kwargs) -> int:
        return companies.create_financial(company_id, metric_name, value, **kwargs)

    def update_financial(self, financial_id: int, **fields) -> bool:
        return companies.update_financial(financial_id, **fields)

    def delete_financial(self, financial_id: int) -> bool:
        return companies.delete_financial(financial_id)

    def list_financials(self, company_id: int) -> list[dict]:
        return companies.list_financials(company_id)

    def create_announcement(self, company_id: int, title: str, **kwargs) -> int:
        return companies.create_announcement(company_id, title, **kwargs)

    def update_announcement(self, announcement_id: int, **fields) -> bool:
        return companies.update_announcement(announcement_id, **fields)

    def delete_announcement(self, announcement_id: int) -> bool:
        return companies.delete_announcement(announcement_id)

    def list_announcements(self, company_id: int) -> list[dict]:
        return companies.list_announcements(company_id)

    def list_industry_links(self, **kwargs) -> list[dict]:
        return companies.list_industry_links(**kwargs)

    def delete_industry_link(self, link_id: int) -> bool:
        return companies.delete_industry_link(link_id)

    def analyze_profile(self, company_id: int) -> dict:
        return analyze_profile(company_id, client=self._client)

    def extract_financials(self, company_id: int) -> dict:
        return extract_financials(company_id, client=self._client)

    def analyze_announcement(self, announcement_id: int) -> dict:
        return analyze_announcement(announcement_id, client=self._client)

    def industry_chain_analysis(self, task_id: int) -> dict:
        return industry_chain_analysis(task_id, client=self._client)


# ---------- 模型层便捷函数（供界面直接调用） ----------

def create_company(name: str, **kwargs) -> int:
    return companies.create_company(name, **kwargs)


def update_company(company_id: int, **fields) -> bool:
    return companies.update_company(company_id, **fields)


def delete_company(company_id: int) -> bool:
    return companies.delete_company(company_id)


def list_companies(**kwargs) -> list[dict]:
    return companies.list_companies(**kwargs)


def get_company(company_id: int) -> dict | None:
    return companies.get_company(company_id)


def create_financial(company_id: int, metric_name: str, value: str, **kwargs) -> int:
    return companies.create_financial(company_id, metric_name, value, **kwargs)


def delete_financial(financial_id: int) -> bool:
    return companies.delete_financial(financial_id)


def list_financials(company_id: int) -> list[dict]:
    return companies.list_financials(company_id)


def create_announcement(company_id: int, title: str, **kwargs) -> int:
    return companies.create_announcement(company_id, title, **kwargs)


def update_announcement(announcement_id: int, **fields) -> bool:
    return companies.update_announcement(announcement_id, **fields)


def delete_announcement(announcement_id: int) -> bool:
    return companies.delete_announcement(announcement_id)


def list_announcements(company_id: int) -> list[dict]:
    return companies.list_announcements(company_id)


def list_industry_links(**kwargs) -> list[dict]:
    return companies.list_industry_links(**kwargs)


def delete_industry_link(link_id: int) -> bool:
    return companies.delete_industry_link(link_id)
