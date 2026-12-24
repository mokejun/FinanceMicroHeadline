"""资料研究服务：研究任务、资料收集与整理、研究汇总、ResearchService 入口。"""

from __future__ import annotations

import json

from finance_workbench import db
from finance_workbench.models import research, topics
from finance_workbench.services import ai_json, page_fetcher, prompts
from finance_workbench.services.ai_json import AIOutputError, AIServiceError

SYSTEM_PROMPT = "你是严谨的财经研究助理。只根据给定资料整理，不编造数据，严格区分事实、报道、传闻、推断和观点，只输出合法 JSON。"
MAX_SOURCE_AI_CHARS = 12000


class ResearchError(Exception):
    """资料研究业务错误（面向用户的中文说明）。"""


# ---------- 提示词变量 ----------

def _grade_label(grade: str) -> str:
    return research.SOURCE_GRADES.get(grade, grade or "未知")


def _method_label(method: str) -> str:
    return research.COLLECTION_METHODS.get(method, method or "未知")


# ---------- 资料整理（AI） ----------

def normalize_collection(data) -> dict:
    """校验并规整资料整理 AI 返回值。"""
    if not isinstance(data, dict):
        raise AIOutputError("资料整理结果必须是 JSON 对象")
    summary = str(data.get("summary") or "").strip()
    if not summary:
        raise AIOutputError("资料整理结果缺少 summary 字段")

    def _str_list(value) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return []
        result: list[str] = []
        for item in value:
            text = str(item).strip()
            if text:
                result.append(text)
        return result

    facts: list[dict] = []
    raw_facts = data.get("facts")
    if isinstance(raw_facts, list):
        for item in raw_facts:
            if not isinstance(item, dict):
                continue
            fact_type = str(item.get("fact_type") or "").strip()
            content = str(item.get("content") or "").strip()
            if fact_type in research.FACT_TYPES and content:
                facts.append({"fact_type": fact_type, "content": content, "note": str(item.get("note") or "").strip()})
    if not facts:
        # 兼容旧结构：按五个数组字段兜底归类
        for fact_type, field in (
            ("confirmed_fact", "confirmed_facts"),
            ("media_report", "media_reports"),
            ("unverified", "unverified_info"),
            ("inference", "reasonable_inferences"),
            ("opinion", "author_opinions"),
        ):
            for content in _str_list(data.get(field)):
                facts.append({"fact_type": fact_type, "content": content, "note": ""})
    if not facts:
        for content in _str_list(data.get("key_facts")):
            facts.append({"fact_type": "media_report", "content": content, "note": ""})

    return {
        "summary": summary,
        "key_facts": _str_list(data.get("key_facts")),
        "companies": _str_list(data.get("companies")),
        "industries": _str_list(data.get("industries")),
        "related_data": _str_list(data.get("related_data")),
        "credibility_note": str(data.get("credibility_note") or "").strip(),
        "evidence_gap": str(data.get("evidence_gap") or "").strip() or "暂无",
        "facts": facts,
    }


def _facts_to_arrays(facts: list[dict]) -> dict[str, list[str]]:
    """把统一的 facts 列表拆成五类数组（research_facts 表与资料表字段共用）。"""
    mapping = {
        "confirmed_fact": "confirmed_facts",
        "media_report": "media_reports",
        "unverified": "unverified_info",
        "inference": "reasonable_inferences",
        "opinion": "author_opinions",
    }
    arrays: dict[str, list[str]] = {field: [] for field in mapping.values()}
    for fact in facts:
        field = mapping.get(fact.get("fact_type"))
        if field and fact.get("content"):
            arrays[field].append(fact["content"])
    return arrays


def source_context_text(source: dict) -> str:
    """把一份资料拼成供 AI 整理的文本（截断正文，只作为数据）。"""
    content = (source.get("content") or "").strip()
    if not content:
        content = f"{source.get('summary') or ''}\n{source.get('credibility_note') or ''}".strip()
    content = content[:MAX_SOURCE_AI_CHARS]
    return "\n".join(
        [
            f"【资料】标题：{source.get('title') or '（无标题）'}",
            f"来源名称：{source.get('source_name') or '未知'}",
            f"来源等级：{_grade_label(source.get('source_grade') or 'C')}",
            f"原文链接：{source.get('url') or '无'}",
            f"发布时间：{source.get('published_at') or '未知'}",
            f"采集方式：{_method_label(source.get('collection_method') or 'paste')}",
            f"概要：{source.get('summary') or '（无）'}",
            "正文：",
            content or "（无正文）",
        ]
    )


def analyze_source(source_id: int, *, client=None) -> dict:
    """调用 AI 整理单份资料，保存结构化结果与 A-E 分类事实。"""
    source = research.get_source(source_id)
    if source is None:
        raise ResearchError(f"资料不存在：#{source_id}")
    prompt = prompts.render_prompt(
        "research_collection",
        {
            "source_title": source["title"],
            "source_name": source["source_name"] or "未知",
            "source_grade": _grade_label(source["source_grade"]),
            "source_url": source["url"] or "无",
            "published_at": source["published_at"] or "未知",
            "collection_method": _method_label(source["collection_method"]),
            "source_content": source_context_text(source),
        },
    )
    parsed, _raw, model = ai_json.call_json(
        purpose="research_collection",
        prompt_name="research_collection",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=4000,
        expect=dict,
        client=client,
    )
    normalized = normalize_collection(parsed)
    arrays = _facts_to_arrays(normalized["facts"])
    research.update_source(
        source_id,
        summary=normalized["summary"],
        key_facts=normalized["key_facts"],
        companies=normalized["companies"],
        industries=normalized["industries"],
        related_data=normalized["related_data"],
        credibility_note=normalized["credibility_note"] or source["credibility_note"],
        evidence_gap=normalized["evidence_gap"],
        ai_analyzed=1,
        ai_updated_at=db.now_str(),
        **arrays,
    )
    facts_payload = [
        {
            "fact_type": fact["fact_type"],
            "content": fact["content"],
            "source_name": source["source_name"],
            "source_grade": source["source_grade"],
            "source_url": source["url"],
            "note": fact.get("note", ""),
        }
        for fact in normalized["facts"]
    ]
    facts_count = research.replace_source_facts(source["task_id"], source_id, facts_payload)
    return {"source_id": source_id, "model": model, "facts_count": facts_count, "data": normalized}


def analyze_sources(task_id: int, *, client=None, progress_callback=None, only_unanalyzed: bool = False) -> dict:
    """批量整理某个任务下的资料。单份失败不影响其他。"""
    sources = research.list_sources(task_id)
    if only_unanalyzed:
        sources = [s for s in sources if not s.get("ai_analyzed")]
    summary = {"total": len(sources), "ok": 0, "failed": 0, "errors": []}
    for index, source in enumerate(sources, start=1):
        error_message = ""
        try:
            analyze_source(source["id"], client=client)
            summary["ok"] += 1
        except (AIServiceError, AIOutputError, ResearchError, ValueError) as exc:
            summary["failed"] += 1
            error_message = str(exc)
            summary["errors"].append({"source_id": source["id"], "title": source["title"], "error": error_message})
        except Exception as exc:  # noqa: BLE001
            summary["failed"] += 1
            error_message = f"{exc.__class__.__name__}: {str(exc)[:150]}"
            summary["errors"].append({"source_id": source["id"], "title": source["title"], "error": error_message})
        if progress_callback:
            try:
                progress_callback(index, len(sources), source["title"])
            except Exception:  # noqa: BLE001
                pass
    if summary["ok"] and summary["failed"] == 0:
        research.update_task(task_id, status="completed")
    elif summary["ok"]:
        research.update_task(task_id, status="in_progress")
    return summary


# ---------- 研究汇总 ----------

def normalize_analysis(data) -> dict:
    """校验并规整研究汇总 AI 返回值。"""
    if not isinstance(data, dict):
        raise AIOutputError("研究汇总结果必须是 JSON 对象")
    research_summary = str(data.get("research_summary") or "").strip()
    if not research_summary:
        raise AIOutputError("研究汇总结果缺少 research_summary 字段")

    raw_chain = data.get("industry_chain")
    chain: dict = {"upstream": [], "midstream": [], "downstream": [], "description": ""}
    if isinstance(raw_chain, dict):
        for key in ("upstream", "midstream", "downstream"):
            value = raw_chain.get(key)
            if isinstance(value, str):
                value = [value]
            if isinstance(value, list):
                chain[key] = [str(item).strip() for item in value if str(item).strip()]
        chain["description"] = str(raw_chain.get("description") or "").strip()

    def _str_list(value) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return []
        return [str(item).strip() for item in value if str(item).strip()]

    companies: list[dict] = []
    raw_companies = data.get("suggested_companies")
    if isinstance(raw_companies, list):
        seen: set[str] = set()
        for item in raw_companies:
            if isinstance(item, str):
                name, code, reason = item.strip(), "", ""
            elif isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                code = str(item.get("code") or "").strip()
                reason = str(item.get("reason") or "").strip()
            else:
                continue
            if name and name not in seen:
                seen.add(name)
                companies.append({"name": name, "code": code, "reason": reason})

    return {
        "research_summary": research_summary,
        "industry_chain": chain,
        "open_questions": _str_list(data.get("open_questions")),
        "research_risks": _str_list(data.get("research_risks")),
        "research_gaps": str(data.get("research_gaps") or "").strip(),
        "suggested_companies": companies,
    }


def _sources_digest(sources: list[dict], facts: list[dict]) -> str:
    lines: list[str] = []
    for source in sources[:12]:
        lines.append(
            f"--- 资料#{source['id']}《{source['title']}》 来源：{source['source_name'] or '未知'} "
            f"({_grade_label(source['source_grade'])}) 时间：{source['published_at'] or '未知'} ---"
        )
        lines.append(f"概要：{source.get('summary') or '（未整理）'}")
        for fact in source.get("key_facts") or []:
            lines.append(f"- 要点：{fact}")
        if source.get("companies"):
            lines.append(f"- 公司：{'、'.join(str(x) for x in source['companies'])}")
        if source.get("industries"):
            lines.append(f"- 行业：{'、'.join(str(x) for x in source['industries'])}")
        if source.get("related_data"):
            lines.append(f"- 数据：{'；'.join(str(x) for x in source['related_data'])}")
        if source.get("credibility_note"):
            lines.append(f"- 可靠性说明：{source['credibility_note']}")
        if source.get("evidence_gap") and source["evidence_gap"] != "暂无":
            lines.append(f"- 资料缺口：{source['evidence_gap']}")
    if facts:
        lines.append("")
        lines.append("【已归类事实】")
        for fact in facts[:80]:
            lines.append(f"- [{research.FACT_TYPES.get(fact['fact_type'], fact['fact_type'])}] {fact['content']}")
    return "\n".join(lines).strip()[:24000]


def analyze_task(task_id: int, *, client=None) -> dict:
    """汇总研究任务下全部资料，保存研究摘要、产业链梳理、待核实问题与建议公司。"""
    task = research.get_task(task_id)
    if task is None:
        raise ResearchError(f"研究任务不存在：#{task_id}")
    sources = research.list_sources(task_id)
    if not sources:
        raise ResearchError("该研究任务还没有资料，请先添加研究资料。")
    facts = research.list_facts(task_id)

    def _by_type(fact_type: str) -> str:
        items = [fact["content"] for fact in facts if fact["fact_type"] == fact_type]
        return "\n".join(f"- {item}" for item in items) if items else "（无）"

    topic = topics.get_topic(task["topic_id"]) if task.get("topic_id") else None
    topic_info = "（无关联选题）"
    if topic:
        topic_info = json.dumps(
            {
                "title": topic["title"],
                "core_facts": topic["core_facts"],
                "chain_direction": topic["chain_direction"],
                "verification_questions": topic["verification_questions"],
            },
            ensure_ascii=False,
        )

    prompt = prompts.render_prompt(
        "research_analysis",
        {
            "task_title": task["title"],
            "research_theme": task["research_theme"] or "（未填写）",
            "topic_info": topic_info,
            "user_note": task["user_note"] or "（无）",
            "sources_digest": _sources_digest(sources, facts),
            "confirmed_facts": _by_type("confirmed_fact"),
            "media_reports": _by_type("media_report"),
            "unverified_info": _by_type("unverified"),
            "reasonable_inferences": _by_type("inference"),
            "author_opinions": _by_type("opinion"),
        },
    )
    parsed, _raw, model = ai_json.call_json(
        purpose="research_analysis",
        prompt_name="research_analysis",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=4000,
        expect=dict,
        client=client,
    )
    normalized = normalize_analysis(parsed)
    research.update_task(
        task_id,
        research_summary=normalized["research_summary"],
        industry_chain=normalized["industry_chain"],
        open_questions=normalized["open_questions"],
        research_risks=normalized["research_risks"],
        research_gaps=normalized["research_gaps"],
        suggested_companies=normalized["suggested_companies"],
        analysis_updated_at=db.now_str(),
        status="completed",
    )
    return {"task_id": task_id, "model": model, "data": normalized}


# ---------- 研究任务流转 ----------

def create_task_from_topic(topic_id: int) -> int:
    """为智能选题创建（或返回已有的）研究任务，并带入选题信息与相关热点新闻。"""
    topic = topics.get_topic(topic_id)
    if topic is None:
        raise ResearchError(f"选题不存在：#{topic_id}")
    existing = research.find_task_by_topic(topic_id)
    if existing:
        return existing["id"]
    related_ids: list[int] = []
    if topic.get("news_id"):
        related_ids.append(int(topic["news_id"]))
    for rid in topic.get("related_news_ids") or []:
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            continue
        if rid not in related_ids:
            related_ids.append(rid)
    task_id = research.create_task(
        topic["title"],
        topic_id=topic_id,
        source_info="来自智能选题",
        related_news_ids=related_ids,
        research_theme=topic["chain_direction"] or topic["writing_angle"] or "",
        keywords=list(topic["core_facts"])[:5],
        user_note=topic["user_note"] or "",
    )
    # 将选题关联的热点新闻作为初始资料（仅保存链接，不改动新闻数据）
    from finance_workbench.models import news as news_repo

    for news_id in related_ids[:5]:
        item = news_repo.get_news_item(news_id)
        if item is None:
            continue
        research.create_source(
            task_id,
            item["title"],
            source_name=item["source_name"],
            source_grade="C",
            url=item["source_url"],
            published_at=item["published_at"],
            collection_method="news",
            news_id=item["id"],
            content=item["content"] or "",
            summary=item["summary"] or "",
        )
    return task_id


def add_link_source(task_id: int, url: str, *, title: str = "", source_name: str = "", fetch: bool = True) -> dict:
    """添加资料：仅保存链接或尝试抓取公开网页正文。"""
    if research.get_task(task_id) is None:
        raise ResearchError(f"研究任务不存在：#{task_id}")
    method = "link_fetch" if fetch else "link_only"
    content = ""
    summary = ""
    published_at = ""
    resolved_url = (url or "").strip()
    if not resolved_url.startswith(("http://", "https://")):
        raise ResearchError("链接需以 http:// 或 https:// 开头")
    if fetch:
        page = page_fetcher.fetch_public_page(resolved_url)
        content = page["text"]
        published_at = page.get("published_at") or ""
        resolved_url = page.get("url") or resolved_url
        summary = (page.get("title") or "")[:200]
        if not title:
            title = page.get("title") or resolved_url
    if not (title or "").strip():
        title = resolved_url
    grade = "A" if any(domain in resolved_url for domain in ("gov.cn", "sse.com.cn", "szse.cn", "bse.cn", "cninfo.com.cn", "csrc.gov.cn", "hkexnews.hk")) else "C"
    source_id = research.create_source(
        task_id,
        title,
        source_name=source_name or ("公开网页" if fetch else "链接来源"),
        source_grade=grade,
        url=resolved_url,
        published_at=published_at,
        collection_method=method,
        content=content,
        summary=summary,
    )
    return {"source_id": source_id, "task_id": task_id, "fetched": fetch, "content_chars": len(content)}


def add_paste_source(
    task_id: int,
    title: str,
    content: str,
    *,
    source_name: str = "",
    source_grade: str = "C",
    url: str = "",
    published_at: str = "",
) -> int:
    """手动粘贴资料正文。"""
    if research.get_task(task_id) is None:
        raise ResearchError(f"研究任务不存在：#{task_id}")
    if not (content or "").strip():
        raise ResearchError("资料正文不能为空")
    return research.create_source(
        task_id,
        title,
        source_name=source_name or "手动粘贴",
        source_grade=source_grade,
        url=url,
        published_at=published_at,
        collection_method="paste",
        content=content,
        summary=(content or "").strip().splitlines()[0][:200],
    )


def add_news_source(task_id: int, news_id: int) -> int:
    """把已采集的热点新闻导入为研究资料。"""
    from finance_workbench.models import news as news_repo

    if research.get_task(task_id) is None:
        raise ResearchError(f"研究任务不存在：#{task_id}")
    item = news_repo.get_news_item(news_id)
    if item is None:
        raise ResearchError(f"新闻不存在：#{news_id}")
    return research.create_source(
        task_id,
        item["title"],
        source_name=item["source_name"],
        source_grade="C",
        url=item["source_url"],
        published_at=item["published_at"],
        collection_method="news",
        news_id=item["id"],
        content=item["content"] or "",
        summary=item["summary"] or "",
    )


class ResearchService:
    """资料研究服务入口（供界面与其他服务调用）。"""

    error_cls = ResearchError

    def __init__(self, client=None) -> None:
        self._client = client

    def list_tasks(self, **kwargs) -> list[dict]:
        return research.list_tasks(**kwargs)

    def get_task(self, task_id: int) -> dict | None:
        return research.get_task(task_id)

    def create_task(self, title: str, **kwargs) -> int:
        return research.create_task(title, **kwargs)

    def create_task_from_topic(self, topic_id: int) -> int:
        return create_task_from_topic(topic_id)

    def update_task(self, task_id: int, **fields) -> bool:
        return research.update_task(task_id, **fields)

    def delete_task(self, task_id: int) -> bool:
        return research.delete_task(task_id)

    def list_sources(self, task_id: int, **kwargs) -> list[dict]:
        return research.list_sources(task_id, **kwargs)

    def add_link_source(self, task_id: int, url: str, **kwargs) -> dict:
        return add_link_source(task_id, url, **kwargs)

    def add_paste_source(self, task_id: int, title: str, content: str, **kwargs) -> int:
        return add_paste_source(task_id, title, content, **kwargs)

    def add_news_source(self, task_id: int, news_id: int) -> int:
        return add_news_source(task_id, news_id)

    def delete_source(self, source_id: int) -> bool:
        return research.delete_source(source_id)

    def analyze_source(self, source_id: int) -> dict:
        return analyze_source(source_id, client=self._client)

    def analyze_sources(self, task_id: int, **kwargs) -> dict:
        return analyze_sources(task_id, client=self._client, **kwargs)

    def analyze_task(self, task_id: int) -> dict:
        return analyze_task(task_id, client=self._client)

    def list_facts(self, task_id: int, **kwargs) -> list[dict]:
        return research.list_facts(task_id, **kwargs)
