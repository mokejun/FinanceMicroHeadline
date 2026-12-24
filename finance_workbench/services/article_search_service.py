"""文章自动搜索：只负责"找到文章并保存搜索结果"，正文获取由 content_fetch_service 单独完成。

没有可用的搜索 API 时明确告知，不生成任何模拟结果；也不获取或虚构阅读量、点赞量、转发量。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

from finance_workbench.models import industry_repo, materials_repo, search_results_repo, sources_repo
from finance_workbench.services import material_storage
from finance_workbench.services.source_adapters import SourceAdapterError, build_adapter

# 平台筛选按链接域名判断（无法从搜索结果可靠识别的平台不做猜测）
PLATFORM_DOMAINS = {
    "今日头条": ("toutiao.com",),
    "微信公众号": ("mp.weixin.qq.com",),
    "雪球": ("xueqiu.com",),
    "东方财富": ("eastmoney.com",),
    "新浪财经": ("sina.com.cn", "sina.cn"),
    "百家号": ("baijiahao.baidu.com",),
    "澎湃新闻": ("thepaper.cn",),
    "第一财经": ("yicai.com",),
    "财联社": ("cls.cn",),
}


@dataclass
class ArticleSearchResult:
    result_ids: list[int] = field(default_factory=list)
    new: int = 0
    existing: int = 0
    filtered_out: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)


def _platform_ok(url: str, platform: str) -> bool:
    domains = PLATFORM_DOMAINS.get(platform)
    if not domains:
        return True
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in domains)


def search_articles(
    *,
    keyword: str = "",
    industry: str = "",
    topic: str = "",
    days: int | None = None,
    platform: str = "",
    source_ids: list[int] | None = None,
    limit: int = 10,
    adapter_factory=build_adapter,
) -> ArticleSearchResult:
    res = ArticleSearchResult()
    terms = [t for t in (keyword.strip(), topic.strip()) if t]
    if industry and not terms:
        cat = next((c for c in industry_repo.list_categories() if c["name"] == industry), None)
        terms.append(" ".join((cat or {}).get("keywords", [])[:2]) or industry)
    if platform and platform in PLATFORM_DOMAINS:
        terms.append(platform)
    query = " ".join(terms).strip()
    if not query:
        res.notices.append("请输入关键词、主题或选择行业")
        return res

    sources = sources_repo.list_sources(enabled_only=True, adapter_types=sources_repo.SEARCH_ADAPTERS)
    if source_ids:
        sources = [s for s in sources if s["id"] in source_ids]
    if not sources:
        res.notices.append(
            "当前没有已启用且配置了 Key 的搜索 API，无法自动搜索文章。可以到「信息源配置」配置搜索 API，"
            "或在「文章导入」中手动粘贴、上传或填写链接。"
        )
        return res

    for source in sources:
        adapter = adapter_factory(source)
        ok, reason = adapter.is_configured()
        if not ok:
            res.errors.append((source["name"], reason))
            continue
        try:
            items = adapter.search(query, days=days, limit=limit)
        except SourceAdapterError as exc:
            res.errors.append((source["name"], exc.message))
            sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="search", query=query, status="failed", error_message=exc.message)
            continue
        kept = 0
        for item in items:
            if platform and not _platform_ok(item.url, platform):
                res.filtered_out += 1
                continue
            rid, created = search_results_repo.upsert_result(
                query=query, industry=industry, source_registry_id=source["id"], source_name=source["name"],
                adapter_type=source["adapter_type"], title=item.title, url=item.url, snippet=item.summary,
                site_name=item.site_name, published_at=item.published_at,
            )
            res.result_ids.append(rid)
            kept += 1
            if created:
                res.new += 1
            else:
                res.existing += 1
        sources_repo.log_fetch(source_id=source["id"], source_name=source["name"], action="search", query=query, status="ok", items_found=len(items), items_new=kept)
    if platform and platform in PLATFORM_DOMAINS and res.filtered_out:
        res.notices.append(f"已按链接域名过滤掉 {res.filtered_out} 条非「{platform}」的结果")
    return res


def save_result_to_library(result_id: int, *, fetch_body: bool = True, industry: str = "", fetcher=None) -> tuple[dict, str]:
    """把搜索结果存入研究资料库；fetch_body=False 时只保存标题、链接和摘要。"""
    item = search_results_repo.get_result(result_id)
    if item is None:
        raise material_storage.MaterialStorageError("搜索结果不存在")
    existing = materials_repo.find_by_url(item["url"])
    if existing:
        search_results_repo.set_status(result_id, "saved", saved_article_id=existing["id"])
        return existing, "该链接已在研究资料库中"
    platform = next((p for p in PLATFORM_DOMAINS if _platform_ok(item["url"], p)), "") or item["site_name"] or "网页"
    article, message = material_storage.save_link_article(
        url=item["url"],
        title=item["title"],
        platform=platform,
        published_at=item["published_at"],
        industry=industry or item["industry"],
        notes=f"来自搜索：{item['query']}（{item['source_name']}）",
        fetch=fetch_body,
        fetcher=fetcher,
        search_result_id=result_id,
        summary=item["snippet"],
    )
    search_results_repo.set_status(result_id, "saved", saved_article_id=article["id"])
    return article, message
