"""公开 RSS / 网页热榜适配器：复用原新闻采集模块的解析与访问限制处理（遇 401/403 停止，不绕过）。"""

from __future__ import annotations

from datetime import datetime

from finance_workbench.services import news_collector
from finance_workbench.services.source_adapters.base import (
    SourceAdapter,
    SourceAdapterError,
    SourceItem,
    filter_items_by_query,
)


def _to_items(drafts: list[dict], source_name: str) -> list[SourceItem]:
    return [
        SourceItem(
            title=d.get("title", ""),
            url=d.get("source_url", ""),
            summary=d.get("summary", ""),
            published_at=d.get("published_at", ""),
            source_name=source_name,
        )
        for d in drafts
        if d.get("title")
    ]


class RSSAdapter(SourceAdapter):
    adapter_type = "rss"
    label = "RSS / Atom 订阅"

    def _fetch(self, limit: int) -> list[dict]:
        return news_collector.fetch_rss(self.source["url"], limit=limit, source_name=self.name)

    def fetch_latest(self, *, limit: int = 30) -> list[SourceItem]:
        try:
            drafts = self._fetch(limit)
        except news_collector.CollectionError as exc:
            raise SourceAdapterError(str(exc)) from exc
        return _to_items(drafts, self.name)

    def search(self, query: str, *, days: int | None = None, limit: int = 10) -> list[SourceItem]:
        return filter_items_by_query(self.fetch_latest(limit=60), query)[:limit]


class HTMLHotlistAdapter(RSSAdapter):
    adapter_type = "html"
    label = "公开网页热榜"

    def _fetch(self, limit: int) -> list[dict]:
        return news_collector.fetch_html_hotlist(self.source["url"], limit=limit, source_name=self.name)


class SinaFinanceRollAdapter(RSSAdapter):
    """新浪财经滚动新闻的公开 JSON 列表（无需登录）。"""

    adapter_type = "sina_finance_roll"
    label = "新浪财经滚动新闻（公开 JSON）"

    def _fetch(self, limit: int) -> list[dict]:
        resp = news_collector._http_get(self.source["url"], news_collector.DEFAULT_TIMEOUT)
        try:
            rows = resp.json()["result"]["data"]
        except (ValueError, KeyError, TypeError) as exc:
            raise news_collector.CollectionError("新浪财经接口返回格式无法识别") from exc
        drafts = []
        for row in rows[:limit]:
            ctime = row.get("ctime") or row.get("intime")
            try:
                published = datetime.fromtimestamp(int(ctime)).strftime("%Y-%m-%d %H:%M:%S") if ctime else ""
            except (TypeError, ValueError, OSError):
                published = ""
            drafts.append(
                {
                    "title": (row.get("title") or "").strip(),
                    "source_url": row.get("url") or row.get("wapurl") or "",
                    "summary": (row.get("intro") or row.get("summary") or "").strip(),
                    "published_at": published,
                }
            )
        return drafts
