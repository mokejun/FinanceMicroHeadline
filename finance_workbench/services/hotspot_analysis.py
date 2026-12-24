"""AI 热点分析服务：结合提示词对单条新闻生成结构化分析并入库。"""

from __future__ import annotations

from finance_workbench import db
from finance_workbench.models import analyses, news
from finance_workbench.services import ai_json, prompts
from finance_workbench.services.ai_json import AIOutputError, AIServiceError

PROMPT_NAME = "hotspot_analysis"
SYSTEM_PROMPT = "你是严谨的财经研究助理。严格区分已确认事实、媒体报道、合理推测和 AI 观点，只输出合法 JSON。"

_STR_LIST_FIELDS = (
    "key_facts",
    "industries",
    "uncertainties",
    "writing_angles",
    "confirmed_facts",
    "media_reports",
    "reasonable_inferences",
    "ai_opinions",
)


def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    result: list[str] = []
    for item in value:
        if isinstance(item, dict):
            text = "；".join(str(v) for v in item.values() if v)
        else:
            text = str(item)
        text = text.strip()
        if text:
            result.append(text)
    return result


def _as_company_list(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    result: list[dict] = []
    seen: set[str] = set()
    for item in value:
        if isinstance(item, str):
            name, code, angle = item.strip(), "", ""
        elif isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            code = str(item.get("code") or "").strip()
            angle = str(item.get("angle") or "").strip()
        else:
            continue
        if not name or name in seen:
            continue
        seen.add(name)
        result.append({"name": name, "code": code, "angle": angle})
    return result


def normalize_analysis(data) -> dict:
    """校验并规整 AI 返回的热点分析结构。"""
    if not isinstance(data, dict):
        raise AIOutputError("热点分析结果必须是 JSON 对象")
    summary = str(data.get("summary") or "").strip()
    if not summary:
        raise AIOutputError("热点分析结果缺少 summary 字段")
    normalized: dict = {
        "summary": summary,
        "key_facts": _as_str_list(data.get("key_facts")),
        "why_attention": str(data.get("why_attention") or "").strip(),
        "industries": _as_str_list(data.get("industries")),
        "listed_companies": _as_company_list(data.get("listed_companies")),
        "chain_impact": str(data.get("chain_impact") or "").strip(),
        "short_term_value": str(data.get("short_term_value") or "").strip(),
        "long_term_value": str(data.get("long_term_value") or "").strip(),
        "uncertainties": _as_str_list(data.get("uncertainties")),
        "writing_angles": _as_str_list(data.get("writing_angles")),
        "confirmed_facts": _as_str_list(data.get("confirmed_facts")),
        "media_reports": _as_str_list(data.get("media_reports")),
        "reasonable_inferences": _as_str_list(data.get("reasonable_inferences")),
        "ai_opinions": _as_str_list(data.get("ai_opinions")),
        "evidence_gap": str(data.get("evidence_gap") or "").strip(),
    }
    if not normalized["key_facts"]:
        normalized["key_facts"] = [summary]
    if not normalized["evidence_gap"]:
        normalized["evidence_gap"] = "无" if (normalized["confirmed_facts"] or normalized["media_reports"]) else "资料不足，需要进一步核实"
    return normalized


def analyze_news(news_id: int, *, client=None) -> dict:
    """分析一条新闻，保存分析结果并更新新闻的分析状态与关联字段。"""
    item = news.get_news_item(news_id)
    if item is None:
        raise ValueError(f"新闻不存在：#{news_id}")
    prompt = prompts.render_prompt(
        PROMPT_NAME,
        {
            "news_title": item["title"],
            "source_name": item["source_name"] or "未知来源",
            "published_at": item["published_at"] or "未知",
            "source_url": item["source_url"] or "无",
            "risk_flag": item["risk_flag"] or "无",
            "today": db.today_str(),
            "news_summary": item["summary"] or "（无摘要）",
            "news_content": (item["content"] or "（无正文）")[:4000],
        },
    )
    parsed, raw, model = ai_json.call_json(
        purpose="hotspot_analysis",
        prompt_name=PROMPT_NAME,
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=2500,
        expect=dict,
        client=client,
    )
    normalized = normalize_analysis(parsed)
    analysis_id = analyses.save_analysis(
        news_id, normalized, model=model, prompt_name=PROMPT_NAME, raw_response=raw
    )

    companies = [company["name"] for company in normalized["listed_companies"] if company.get("name")]
    industries = [industry for industry in normalized["industries"] if industry]
    merged_keywords = list(dict.fromkeys(list(item["keywords"]) + industries))[:12]
    risk_flag = item["risk_flag"]
    gap = normalized["evidence_gap"]
    if "资料不足" in gap and "资料不足" not in (risk_flag or ""):
        risk_flag = (f"{risk_flag}；" if risk_flag else "") + "AI 分析提示：资料不足，需进一步核实"
    news.mark_analyzed(
        news_id,
        companies=companies or None,
        industries=industries or None,
        keywords=merged_keywords,
        risk_flag=risk_flag,
    )
    return {
        "analysis_id": analysis_id,
        "news_id": news_id,
        "model": model,
        "data": normalized,
    }


def analyze_pending(*, limit: int | None = None, client=None, progress_callback=None) -> dict:
    """批量分析待分析新闻。单条失败不影响其他条目，返回汇总结果。"""
    news_ids = news.list_news_ids_for_analysis(limit=limit)
    summary = {"total": len(news_ids), "ok": 0, "failed": 0, "errors": []}
    for index, news_id in enumerate(news_ids, start=1):
        error_message = ""
        try:
            analyze_news(news_id, client=client)
            summary["ok"] += 1
        except (AIServiceError, AIOutputError, ValueError) as exc:
            summary["failed"] += 1
            error_message = str(exc)
            summary["errors"].append({"news_id": news_id, "error": error_message})
        except Exception as exc:  # noqa: BLE001 - 防止单条异常中断批量
            summary["failed"] += 1
            error_message = f"{exc.__class__.__name__}: {str(exc)[:150]}"
            summary["errors"].append({"news_id": news_id, "error": error_message})
        if progress_callback:
            try:
                progress_callback(index, len(news_ids), news_id, error_message)
            except Exception:  # noqa: BLE001
                pass
    return summary
