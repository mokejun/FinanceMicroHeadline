"""智能选题中心服务：选题推荐生成、五维评分、重新评分、人工评分覆盖。

AI 只负责生成候选与建议评分，不会删除或覆盖用户的收藏与人工决定。
"""

from __future__ import annotations

import json
from typing import Callable

from finance_workbench import db
from finance_workbench.models import analyses, news, topics
from finance_workbench.services import ai_json, dedup, prompts
from finance_workbench.services.ai_json import AIOutputError, AIServiceError

RECOMMEND_DEFAULT = 5
PRIORITY_SLOTS = 3
BACKUP_SLOTS = 2
SYSTEM_PROMPT = "你是严谨的财经选题策划编辑，只使用给定素材，不编造公司与数据，只输出合法 JSON。"


class TopicCenterError(Exception):
    """选题流程的业务错误（如缺少素材）。"""


# ---------- 评分规整与等级 ----------

def normalize_score_payload(parsed) -> tuple[dict, dict]:
    if not isinstance(parsed, dict):
        raise AIOutputError("评分结果必须是 JSON 对象")
    scores: dict[str, float] = {}
    for key in topics.SCORE_KEYS:
        if key not in parsed:
            raise AIOutputError(f"评分结果缺少字段：{key}")
        try:
            number = float(parsed[key])
        except (TypeError, ValueError) as exc:
            raise AIOutputError(f"评分字段不是数字：{key}") from exc
        scores[key] = topics.clamp_score(number)
    reasons_raw = parsed.get("reasons")
    if not isinstance(reasons_raw, dict):
        raise AIOutputError("评分结果缺少 reasons 评分理由对象")
    reasons: dict[str, str] = {}
    missing: list[str] = []
    labels = dict(topics.SCORE_DIMENSIONS)
    for key in topics.SCORE_KEYS:
        reason = str(reasons_raw.get(key) or "").strip()
        if not reason:
            missing.append(labels[key])
        reasons[key] = reason
    if missing:
        raise AIOutputError("评分理由不完整，缺少：" + "、".join(missing))
    return scores, reasons


# ---------- 素材上下文 ----------

def _context_source_entries(item: dict) -> list[dict]:
    entries = []
    if item.get("source_url"):
        entries.append(
            {
                "title": item.get("title", ""),
                "url": item["source_url"],
                "source": item.get("source_name", ""),
                "published_at": item.get("published_at", ""),
            }
        )
    for link in item.get("related_links") or []:
        if isinstance(link, dict) and link.get("url"):
            entries.append(
                {
                    "title": link.get("title") or item.get("title", ""),
                    "url": link["url"],
                    "source": link.get("source", ""),
                    "published_at": link.get("published_at", ""),
                }
            )
    return entries


def build_news_context(limit: int = 12) -> list[dict]:
    """整理最近采集的新闻（优先已分析）为选题推荐上下文。"""
    rows = news.list_news(status="active", limit=150)
    rows.sort(key=lambda row: (row.get("is_analyzed", 0), row.get("fetched_at", "")), reverse=True)
    context: list[dict] = []
    for item in rows[:limit]:
        entry = {
            "id": item["id"],
            "title": item["title"],
            "category": item["category"],
            "source": item["source_name"],
            "published_at": item["published_at"],
            "url": item["source_url"],
            "summary": (item["summary"] or "")[:300],
            "content": (item["content"] or "")[:300],
            "risk_flag": item["risk_flag"],
            "companies": item.get("companies") or [],
            "keywords": (item.get("keywords") or [])[:8],
            "related_links": _context_source_entries(item)[1:],
            "analyzed": bool(item.get("is_analyzed")),
        }
        analysis = analyses.get_latest_analysis(item["id"]) if item.get("is_analyzed") else None
        if analysis:
            entry["analysis"] = {
                "summary": analysis["summary"][:200],
                "key_facts": (analysis["key_facts"] or [])[:5],
                "why_attention": analysis["why_attention"][:200],
                "industries": analysis["industries"][:6],
                "listed_companies": (analysis["listed_companies"] or [])[:6],
                "chain_impact": analysis["chain_impact"][:250],
                "short_term_value": analysis["short_term_value"][:80],
                "long_term_value": analysis["long_term_value"][:80],
                "uncertainties": (analysis["uncertainties"] or [])[:5],
                "writing_angles": (analysis["writing_angles"] or [])[:4],
                "evidence_gap": analysis["evidence_gap"][:120],
            }
        context.append(entry)
    return context


def _build_source_map(context: list[dict]) -> dict[str, dict]:
    source_map: dict[str, dict] = {}
    for entry in context:
        if entry.get("url"):
            source_map[entry["url"]] = {
                "title": entry.get("title", ""),
                "url": entry["url"],
                "source": entry.get("source", ""),
                "published_at": entry.get("published_at", ""),
            }
        for link in entry.get("related_links") or []:
            if isinstance(link, dict) and link.get("url"):
                source_map.setdefault(
                    link["url"],
                    {
                        "title": link.get("title") or entry.get("title", ""),
                        "url": link["url"],
                        "source": link.get("source", ""),
                        "published_at": link.get("published_at", ""),
                    },
                )
    return source_map


def _allowed_company_names(context: list[dict]) -> set[str]:
    names: set[str] = set()
    for entry in context:
        for company in entry.get("companies") or []:
            if company:
                names.add(str(company).lower())
        analysis = entry.get("analysis") or {}
        for company in analysis.get("listed_companies") or []:
            if isinstance(company, dict) and company.get("name"):
                names.add(str(company["name"]).lower())
    return names


def _filter_companies(raw, allowed_names: set[str], context_text: str) -> list[dict]:
    """只保留素材中确实出现过的公司，防止 AI 虚构上市公司。"""
    if not isinstance(raw, list):
        return []
    text_lower = context_text.lower()
    result: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for item in raw:
        if isinstance(item, str):
            name, code, angle = item.strip(), "", ""
        elif isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            code = str(item.get("code") or "").strip()
            angle = str(item.get("angle") or "").strip()
        else:
            continue
        if not name:
            continue
        grounded = (
            name.lower() in allowed_names
            or name.lower() in text_lower
            or (bool(code) and code.lower() in text_lower)
        )
        if not grounded:
            continue
        key = (name, code)
        if key in seen:
            continue
        seen.add(key)
        result.append({"name": name, "code": code, "angle": angle})
    return result


def _filter_sources(raw, source_map: dict[str, dict]) -> list[dict]:
    """只保留输入素材中存在的原文链接。"""
    if not isinstance(raw, list):
        return []
    result: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str):
            url, meta_item = item.strip(), {}
        elif isinstance(item, dict):
            url = str(item.get("url") or "").strip()
            meta_item = item
        else:
            continue
        if url not in source_map or url in seen:
            continue
        seen.add(url)
        meta = source_map[url]
        result.append(
            {
                "title": str(meta_item.get("title") or meta.get("title") or ""),
                "url": url,
                "source": str(meta_item.get("source") or meta.get("source") or ""),
                "published_at": str(meta_item.get("published_at") or meta.get("published_at") or ""),
            }
        )
    return result


def _as_str_list(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw.strip()] if raw.strip() else []
    if not isinstance(raw, list):
        return []
    return [str(item).strip() for item in raw if str(item).strip()]


# ---------- 选题生成 ----------

def generate_daily_topics(
    target_date: str | None = None,
    *,
    max_topics: int = RECOMMEND_DEFAULT,
    client=None,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> dict:
    """生成当日选题：AI 推荐候选 → 逐个五维评分 → 前 3 优先推荐 + 后 2 备选。"""
    target_date = target_date or db.today_str()
    context = build_news_context()
    if not context:
        raise TopicCenterError("暂无可用的热点新闻，请先在「新闻采集（原热点雷达）」采集或手动添加新闻。")

    prompt = prompts.render_prompt(
        "topic_recommendation",
        {"today": target_date, "news_context": json.dumps(context, ensure_ascii=False, indent=1)},
    )
    parsed, _raw, _model = ai_json.call_json(
        purpose="topic_generation",
        prompt_name="topic_recommendation",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=6000,
        expect=dict,
        client=client,
    )
    raw_topics = parsed.get("topics")
    if not isinstance(raw_topics, list) or not raw_topics:
        raise AIOutputError(
            "AI 未返回有效的选题列表（可能输出不完整或素材不足，未强行生成）。请重试；"
            "若素材为非财经内容，请先采集或添加财经新闻。"
        )

    allowed_ids = {int(entry["id"]) for entry in context}
    source_map = _build_source_map(context)
    allowed_names = _allowed_company_names(context)
    context_text = json.dumps(context, ensure_ascii=False)
    existing = topics.list_topics(date=target_date)
    existing_titles = {dedup.normalize_title(topic["title"]) for topic in existing}

    created: list[dict] = []
    errors: list[dict] = []
    skipped = 0
    for raw_topic in raw_topics:
        if len(created) >= max_topics:
            break
        if not isinstance(raw_topic, dict):
            skipped += 1
            continue
        title = str(raw_topic.get("title") or "").strip()
        if not title:
            skipped += 1
            continue
        norm_title = dedup.normalize_title(title)
        if norm_title in existing_titles:
            skipped += 1
            continue
        existing_titles.add(norm_title)

        news_id = raw_topic.get("news_id")
        try:
            news_id = int(news_id)
        except (TypeError, ValueError):
            news_id = None
        if news_id not in allowed_ids:
            news_id = None
        related_ids: list[int] = []
        for value in raw_topic.get("related_news_ids") or []:
            try:
                rid = int(value)
            except (TypeError, ValueError):
                continue
            if rid in allowed_ids and rid not in related_ids:
                related_ids.append(rid)
        if news_id is not None and news_id not in related_ids:
            related_ids.insert(0, news_id)
        if news_id is None and related_ids:
            news_id = related_ids[0]

        sources = _filter_sources(raw_topic.get("sources"), source_map)
        if not sources:
            for rid in related_ids:
                for entry in context:
                    if int(entry["id"]) == rid and entry.get("url"):
                        sources.append(dict(source_map[entry["url"]]))
                        break
                if sources:
                    break

        topic_id = topics.create_topic(
            title,
            news_id=news_id,
            related_news_ids=related_ids,
            reason=str(raw_topic.get("reason") or "").strip(),
            core_facts=_as_str_list(raw_topic.get("core_facts")),
            chain_direction=str(raw_topic.get("chain_direction") or "").strip(),
            related_companies=_filter_companies(
                raw_topic.get("related_companies"), allowed_names, context_text
            ),
            writing_angle=str(raw_topic.get("writing_angle") or "").strip(),
            verification_questions=_as_str_list(raw_topic.get("verification_questions")),
            sources=sources,
            total_score=0,
            recommendation_level=topics.level_for_score(0),
            recommend_bucket="",
            recommended_date=target_date,
            generated_date=target_date,
        )
        created.append({"topic_id": topic_id, "title": title, "total_score": 0.0, "bucket": "",
                        "recommendation_level": topics.level_for_score(0)})

    if not created:
        return {
            "date": target_date,
            "created": [],
            "priority": 0,
            "backup": 0,
            "skipped_duplicates": skipped,
            "errors": errors,
        }

    total_created = len(created)
    for index, entry in enumerate(created, start=1):
        if progress_callback:
            try:
                progress_callback(index - 1, total_created, entry["title"])
            except Exception:  # noqa: BLE001
                pass
        try:
            score = score_topic(entry["topic_id"], client=client)
            entry["total_score"] = score["total_score"]
            entry["recommendation_level"] = topics.level_for_score(score["total_score"])
        except (AIServiceError, AIOutputError) as exc:
            errors.append({"topic_id": entry["topic_id"], "title": entry["title"], "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            errors.append(
                {
                    "topic_id": entry["topic_id"],
                    "title": entry["title"],
                    "error": f"{exc.__class__.__name__}: {str(exc)[:150]}",
                }
            )

    scored = [
        entry
        for entry in created
        if not any(err.get("topic_id") == entry["topic_id"] for err in errors)
    ]
    scored.sort(key=lambda item: item["total_score"], reverse=True)
    priority_count = backup_count = 0
    for entry in scored:
        if entry["total_score"] < 60:
            # 60 分以下为「暂缓创作」，不进入优先推荐/备选分层
            bucket = ""
        elif priority_count < PRIORITY_SLOTS:
            bucket = "priority"
            priority_count += 1
        elif backup_count < BACKUP_SLOTS:
            bucket = "backup"
            backup_count += 1
        else:
            bucket = ""
        entry["bucket"] = bucket
        topics.update_topic(
            entry["topic_id"], recommend_bucket=bucket, recommended_date=target_date
        )
    if progress_callback:
        try:
            progress_callback(total_created, total_created, "完成")
        except Exception:  # noqa: BLE001
            pass
    return {
        "date": target_date,
        "created": created,
        "priority": priority_count,
        "backup": backup_count,
        "skipped_duplicates": skipped,
        "errors": errors,
    }


# ---------- 评分 ----------

def _topic_news_context(topic: dict) -> str:
    ids: list[int] = []
    if topic.get("news_id"):
        ids.append(int(topic["news_id"]))
    for rid in topic.get("related_news_ids") or []:
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            continue
        if rid not in ids:
            ids.append(rid)
    parts: list[str] = []
    for news_id in ids[:5]:
        item = news.get_news_item(news_id)
        if not item:
            continue
        block = f"- 新闻#{news_id}《{item['title']}》来源：{item['source_name'] or '未知'}；发布时间：{item['published_at'] or '未知'}；摘要：{(item['summary'] or '')[:300]}"
        if item["risk_flag"]:
            block += f"；风险标记：{item['risk_flag']}"
        analysis = analyses.get_latest_analysis(news_id) if item.get("is_analyzed") else None
        if analysis:
            block += f"；AI分析摘要：{analysis['summary'][:200]}；核心事实：{'；'.join(analysis['key_facts'][:4])[:300]}；不确定项：{'；'.join(analysis['uncertainties'][:3])[:200]}；资料缺口：{analysis['evidence_gap'][:120]}"
        parts.append(block)
    return "\n".join(parts) or "（无关联新闻背景）"


def score_topic(topic_id: int, *, client=None) -> dict:
    """按五维 20 分制给选题评分（AI），保存评分历史并更新总分与推荐等级。"""
    topic = topics.get_topic(topic_id)
    if topic is None:
        raise TopicCenterError(f"选题不存在：#{topic_id}")
    prompt = prompts.render_prompt(
        "topic_scoring",
        {
            "topic_title": topic["title"],
            "core_facts": "；".join(str(item) for item in topic["core_facts"]) or "（无）",
            "chain_direction": topic["chain_direction"] or "（无）",
            "related_companies": json.dumps(topic["related_companies"], ensure_ascii=False),
            "writing_angle": topic["writing_angle"] or "（无）",
            "verification_questions": "；".join(str(item) for item in topic["verification_questions"]) or "（无）",
            "sources": json.dumps(topic["sources"], ensure_ascii=False),
            "news_context": _topic_news_context(topic),
        },
    )
    parsed, _raw, model = ai_json.call_json(
        purpose="topic_scoring",
        prompt_name="topic_scoring",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=2000,
        expect=dict,
        client=client,
    )
    scores, reasons = normalize_score_payload(parsed)
    return topics.save_topic_score(topic_id, scores, reasons, model=model, is_manual=0)


def manual_override_score(topic_id: int, scores: dict, *, reason: str = "") -> dict:
    """人工修改评分（五维 0-20），保留原评分理由并记录为人工调整。"""
    if topics.get_topic(topic_id) is None:
        raise TopicCenterError(f"选题不存在：#{topic_id}")
    latest = topics.get_latest_score(topic_id)
    base_reasons = dict(latest["reasons"]) if latest else {}
    note = (reason or "").strip() or "人工调整评分"
    reasons = {key: note for key in topics.SCORE_KEYS}
    if latest and not (reason or "").strip():
        reasons = {key: base_reasons.get(key) or note for key in topics.SCORE_KEYS}
    return topics.save_topic_score(topic_id, scores, reasons, model="manual", is_manual=1)
