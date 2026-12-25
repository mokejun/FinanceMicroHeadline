"""财经热点雷达业务层：订阅刷新、关键词搜索、手动添加、正文获取、原新闻导入、转为选题。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from finance_workbench import db
from finance_workbench.logging_utils import get_logger
from finance_workbench.models import hot_topics_repo, industry_repo, sources_repo
from finance_workbench.services import content_fetch_service, finance_filter
from finance_workbench.services.source_adapters import SourceAdapterError, SourceItem, build_adapter

logger = get_logger(__name__)


@dataclass
class RadarRunResult:
    found: int = 0
    new: int = 0
    merged: int = 0
    filtered: int = 0
    topic_ids: list[int] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    used_web_search: bool = False


def _within_days(published_at: str, days: int | None) -> bool:
    if not days:
        return True
    normalized = hot_topics_repo.normalize_time(published_at)
    if not normalized:
        return True  # 发布时间未知的条目保留，界面会标注"发布时间未知"
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    return normalized >= cutoff


def _ingest(items: list[SourceItem], source: dict, result: RadarRunResult, *, origin: str, categories: list[dict]) -> int:
    new_count = 0
    for item in items:
        if not finance_filter.is_finance_relevant(item.title, item.summary, categories):
            result.filtered += 1
            continue
        text = f"{item.title}\n{item.summary}"
        industries, keywords = industry_repo.classify_text(text, categories)
        if not industries and source.get("default_industry"):
            industries = [source["default_industry"]]
        try:
            topic_id, created = hot_topics_repo.create_hot_topic(
                title=item.title,
                summary=item.summary,
                source_name=item.site_name or item.source_name or source.get("name", ""),
                source_url=item.url,
                published_at=item.published_at,
                industries=industries,
                keywords=keywords,
                origin=origin,
                source_category=source.get("source_category", ""),
                source_registry_id=source.get("id"),
            )
        except hot_topics_repo.HotTopicError:
            continue
        result.found += 1
        if created:
            result.new += 1
            new_count += 1
            result.topic_ids.append(topic_id)
        else:
            result.merged += 1
    return new_count


def refresh_feeds(*, source_ids: list[int] | None = None, limit: int = 30, adapter_factory=build_adapter) -> RadarRunResult:
    """刷新已启用的公开订阅源（RSS / 网页热榜），把新条目写入热点雷达。"""
    result = RadarRunResult()
    sources = sources_repo.list_sources(enabled_only=True, adapter_types=sources_repo.FEED_ADAPTERS)
    if source_ids:
        sources = [s for s in sources if s["id"] in source_ids]
    if not sources:
        result.notices.append("没有已启用的公开订阅源，请到「信息源配置」添加或启用")
        return result
    categories = industry_repo.list_categories(enabled_only=True)
    for source in sources:
        try:
            items = adapter_factory(source).fetch_latest(limit=limit)
        except SourceAdapterError as exc:
            result.errors.append((source["name"], exc.message))
            sources_repo.record_status(source["id"], f"失败：{exc.message}")
            sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="refresh", status="failed", error_message=exc.message)
            continue
        new_count = _ingest(items, source, result, origin=source["adapter_type"], categories=categories)
        status_text = f"成功：获取 {len(items)} 条，新增 {new_count} 条"
        if result.filtered:
            status_text += f"（累计过滤非财经 {result.filtered} 条）"
        sources_repo.record_status(source["id"], status_text, fetched=True)
        sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="refresh", status="ok", items_found=len(items), items_new=new_count)
    return result


def archive_non_finance_topics() -> int:
    """把已入库但与财经无关的采集条目归档隐藏（不删除；用户手动添加的不处理）。"""
    categories = industry_repo.list_categories(enabled_only=True)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, title, summary FROM hot_topics WHERE status != 'archived' AND COALESCE(is_user_added, 0) = 0"
        ).fetchall()
    ids = [r["id"] for r in rows if not finance_filter.is_finance_relevant(r["title"], r["summary"] or "", categories)]
    return hot_topics_repo.archive_topics(ids) if ids else 0


def search_hotspots(
    query: str,
    *,
    industry: str = "",
    days: int | None = None,
    source_ids: list[int] | None = None,
    limit: int = 10,
    adapter_factory=build_adapter,
) -> RadarRunResult:
    """按关键词 / 行业 / 时间搜索热点。

    - 已配置 Key 的搜索 API：真实联网搜索；
    - 公开订阅源：只在其最新条目中做本地关键词匹配（会明确提示不是全网搜索）。
    """
    result = RadarRunResult()
    query = (query or "").strip()
    categories = industry_repo.list_categories(enabled_only=True)
    if not query and industry:
        cat = next((c for c in categories if c["name"] == industry), None)
        query = " ".join((cat or {}).get("keywords", [])[:3]) or industry
    if not query:
        result.notices.append("请输入搜索关键词或选择行业")
        return result

    sources = sources_repo.list_sources(enabled_only=True)
    if source_ids:
        sources = [s for s in sources if s["id"] in source_ids]
    search_sources = [s for s in sources if s["adapter_type"] in sources_repo.SEARCH_ADAPTERS]
    feed_sources = [s for s in sources if s["adapter_type"] in sources_repo.FEED_ADAPTERS]

    for source in search_sources:
        adapter = adapter_factory(source)
        ok, reason = adapter.is_configured()
        if not ok:
            result.errors.append((source["name"], reason))
            continue
        web_query = f"{query} {industry}".strip() if industry and industry not in query else query
        try:
            items = adapter.search(web_query, days=days, limit=limit)
        except SourceAdapterError as exc:
            result.errors.append((source["name"], exc.message))
            sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="search", query=web_query, status="failed", error_message=exc.message)
            continue
        result.used_web_search = True
        new_count = _ingest(items, source, result, origin="search_api", categories=categories)
        sources_repo.record_status(source["id"], f"搜索成功：{len(items)} 条", fetched=True)
        sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="search", query=web_query, status="ok", items_found=len(items), items_new=new_count)

    if not result.used_web_search:
        result.notices.append(
            "当前没有可用的搜索 API（未启用或未配置 Key），本次只在已启用的公开订阅源最新条目中做关键词匹配，不是全网搜索。"
        )
    for source in feed_sources:
        try:
            items = adapter_factory(source).search(query, days=days, limit=limit)
        except SourceAdapterError as exc:
            result.errors.append((source["name"], exc.message))
            sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="search", query=query, status="failed", error_message=exc.message)
            continue
        items = [i for i in items if _within_days(i.published_at, days)]
        if industry:
            items = [i for i in items if industry in industry_repo.classify_text(f"{i.title}\n{i.summary}", categories)[0]]
        new_count = _ingest(items, source, result, origin=source["adapter_type"], categories=categories)
        sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="search", query=query, status="ok", items_found=len(items), items_new=new_count)
    if result.found == 0 and not result.errors:
        result.notices.append("没有找到匹配的热点")
    return result


def add_manual_hotspot(
    *,
    title: str,
    url: str = "",
    summary: str = "",
    content: str = "",
    published_at: str = "",
    event_time: str = "",
    source_name: str = "",
    industries: list[str] | None = None,
    keywords: list[str] | None = None,
    note: str = "",
    fetch_content: bool = False,
    fetcher=None,
) -> tuple[int, bool, str]:
    """手动添加热点。返回 (id, 是否新建, 正文获取提示)。"""
    categories = industry_repo.list_categories(enabled_only=True)
    auto_industries, auto_keywords = industry_repo.classify_text(f"{title}\n{summary}\n{content[:3000]}", categories)
    topic_id, created = hot_topics_repo.create_hot_topic(
        title=title,
        summary=summary,
        source_name=source_name or "用户手动导入",
        source_url=url,
        published_at=published_at,
        event_time=event_time,
        industries=industries or auto_industries,
        keywords=keywords or auto_keywords,
        raw_content=content,
        content_status="manual" if content.strip() else "not_fetched",
        origin="manual",
        source_category="用户手动导入",
        is_user_added=True,
        user_note=note,
    )
    message = ""
    if created and fetch_content and url and not content.strip():
        res = fetch_topic_content(topic_id, fetcher=fetcher)
        message = "已获取原文正文" if res.ok else f"原文正文未获取：{res.error}"
    return topic_id, created, message


def fetch_topic_content(topic_id: int, *, fetcher=None) -> content_fetch_service.BodyFetchResult:
    topic = hot_topics_repo.get_hot_topic(topic_id)
    if topic is None:
        raise hot_topics_repo.HotTopicError("热点不存在")
    if not topic["source_url"]:
        return content_fetch_service.BodyFetchResult(ok=False, url="", error="该热点没有原文链接")
    res = content_fetch_service.fetch_body(topic["source_url"], fetcher=fetcher)
    if res.ok:
        hot_topics_repo.set_content(topic_id, raw_content=res.text, content_status="fetched")
        if not topic["published_at"] and res.published_at:
            hot_topics_repo.update_topic(topic_id, published_at=res.published_at)
    else:
        hot_topics_repo.set_content(topic_id, raw_content="", content_status="unavailable", fetch_error=res.error)
    sources_repo.log_fetch(
        source_id=topic.get("source_registry_id"),
        source_name=topic["source_name"],
        action="fetch_content",
        query=topic["source_url"],
        status="ok" if res.ok else "failed",
        error_message=res.error,
    )
    return res


def save_manual_content(topic_id: int, content: str) -> None:
    content = (content or "").strip()
    if not content:
        raise hot_topics_repo.HotTopicError("正文不能为空")
    hot_topics_repo.set_content(topic_id, raw_content=content, content_status="manual")


def import_legacy_news(*, limit: int = 300) -> tuple[int, int]:
    """把原「新闻采集」库中的新闻导入热点雷达（不修改原表）。返回 (新增, 已存在跳过)。"""
    categories = industry_repo.list_categories(enabled_only=True)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT n.* FROM news_items n WHERE n.status != 'duplicate' "
            "AND NOT EXISTS (SELECT 1 FROM hot_topics h WHERE h.news_item_id = n.id) "
            "ORDER BY n.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    new, skipped = 0, 0
    for row in rows:
        item = dict(row)
        industries, keywords = industry_repo.classify_text(f"{item.get('title', '')}\n{item.get('summary', '')}", categories)
        _, created = hot_topics_repo.create_hot_topic(
            title=item.get("title", ""),
            summary=item.get("summary", ""),
            source_name=item.get("source_name", ""),
            source_url=item.get("source_url", ""),
            published_at=item.get("published_at", ""),
            event_time=item.get("event_time", ""),
            industries=industries,
            keywords=keywords,
            raw_content=item.get("content", "") or "",
            content_status="fetched" if item.get("content") else "not_fetched",
            origin="legacy_news",
            source_category="财经媒体公开资讯",
            news_item_id=item["id"],
        )
        if created:
            new += 1
        else:
            skipped += 1
    return new, skipped


def convert_to_writing_topic(topic_id: int) -> int:
    """把热点转为「智能选题」中的选题（写入原 topic_candidates，供原有选题/写作流程使用）。"""
    from finance_workbench.models import topics

    topic = hot_topics_repo.get_hot_topic(topic_id)
    if topic is None:
        raise hot_topics_repo.HotTopicError("热点不存在")
    if topic.get("converted_topic_id"):
        return int(topic["converted_topic_id"])
    latest = next((a for a in hot_topics_repo.list_analyses(topic_id) if a["status"] in ("success", "partial")), None)
    result = (latest or {}).get("result") or {}
    angles = result.get("writing_angles") or []
    facts = [f.get("fact", "") for f in (result.get("fact_check") or {}).get("sourced_facts", []) if isinstance(f, dict)]
    verify = (result.get("fact_check") or {}).get("unverified", []) + (result.get("fact_check") or {}).get("need_search", [])
    legacy_id = topics.create_topic(
        topic["title"],
        news_id=topic.get("news_item_id"),
        reason=((result.get("financial_value") or {}).get("why_important") or topic["summary"])[:500],
        core_facts=[f for f in facts if f][:5],
        chain_direction="、".join((result.get("financial_value") or {}).get("chain_segments", [])[:5]),
        writing_angle=(angles[0].get("core_view", "") if angles and isinstance(angles[0], dict) else ""),
        verification_questions=[str(v) for v in verify][:8],
        sources=[{"title": topic["title"], "url": topic["source_url"], "source_name": topic["source_name"]}] if topic["source_url"] else [],
        user_note=f"来自财经热点雷达 #{topic_id}",
        generated_date=db.today_str(),
    )
    hot_topics_repo.set_converted(topic_id, int(legacy_id))
    return int(legacy_id)
