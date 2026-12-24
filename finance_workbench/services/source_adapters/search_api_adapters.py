"""第三方搜索 API 适配器（需用户自行申请 API Key）。

API Key 通过 secret_store 读取（Keychain / 0600 文件），只在后端请求头中使用，
不写入数据库、日志和前端。未配置 Key 时明确报错，不返回任何伪造结果。
"""

from __future__ import annotations

import requests

from finance_workbench.services import secret_store
from finance_workbench.services.source_adapters.base import SourceAdapter, SourceAdapterError, SourceItem

DEFAULT_TIMEOUT = 20


class SearchAPIAdapter(SourceAdapter):
    requires_key = True
    supports_web_search = True

    def _api_key(self) -> str:
        ref = self.source.get("secret_ref", "")
        if self._secret_resolver is not None:
            key = self._secret_resolver(ref)
        else:
            key, _ = secret_store.resolve_provider_secret(ref)
        if not key:
            raise SourceAdapterError(f"{self.label} 未配置 API Key，请到「信息源配置」页面填写")
        return key

    def is_configured(self) -> tuple[bool, str]:
        try:
            self._api_key()
        except SourceAdapterError as exc:
            return False, exc.message
        return True, ""

    def _http(self):
        return self.session or requests

    def _handle(self, resp) -> dict:
        status = getattr(resp, "status_code", 0)
        if status in (401, 403):
            raise SourceAdapterError(f"{self.label} 拒绝访问（HTTP {status}）：API Key 无效或无权限")
        if status == 429:
            raise SourceAdapterError(f"{self.label} 额度用尽或请求过于频繁（HTTP 429）", retriable=True)
        if status >= 400:
            raise SourceAdapterError(f"{self.label} 返回 HTTP {status}", retriable=status >= 500)
        try:
            return resp.json()
        except ValueError as exc:
            raise SourceAdapterError(f"{self.label} 返回内容不是 JSON") from exc

    def _request(self, method: str, url: str, **kwargs) -> dict:
        try:
            resp = getattr(self._http(), method)(url, timeout=DEFAULT_TIMEOUT, **kwargs)
        except requests.Timeout as exc:
            raise SourceAdapterError(f"{self.label} 请求超时", retriable=True) from exc
        except requests.RequestException as exc:
            raise SourceAdapterError(f"{self.label} 网络错误：{exc.__class__.__name__}", retriable=True) from exc
        return self._handle(resp)


class BochaSearchAdapter(SearchAPIAdapter):
    adapter_type = "bocha"
    label = "博查 Web Search API"

    @staticmethod
    def _freshness(days: int | None) -> str:
        if not days:
            return "noLimit"
        if days <= 1:
            return "oneDay"
        if days <= 7:
            return "oneWeek"
        if days <= 31:
            return "oneMonth"
        return "oneYear"

    def search(self, query: str, *, days: int | None = None, limit: int = 10) -> list[SourceItem]:
        key = self._api_key()
        data = self._request(
            "post",
            self.source.get("url") or "https://api.bochaai.com/v1/web-search",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"query": query, "freshness": self._freshness(days), "summary": True, "count": min(limit, 50)},
        )
        if isinstance(data, dict) and data.get("code") not in (None, 200):
            raise SourceAdapterError(f"{self.label} 返回错误：{data.get('msg') or data.get('code')}")
        pages = (((data or {}).get("data") or {}).get("webPages") or {}).get("value") or []
        items = []
        for page in pages:
            if not page.get("name") or not page.get("url"):
                continue
            items.append(
                SourceItem(
                    title=page["name"],
                    url=page["url"],
                    summary=page.get("summary") or page.get("snippet") or "",
                    published_at=page.get("datePublished") or "",
                    source_name=self.name,
                    site_name=page.get("siteName") or "",
                )
            )
        return items[:limit]


class TavilySearchAdapter(SearchAPIAdapter):
    adapter_type = "tavily"
    label = "Tavily Search API"

    def search(self, query: str, *, days: int | None = None, limit: int = 10) -> list[SourceItem]:
        key = self._api_key()
        payload = {"query": query, "topic": "news", "max_results": min(limit, 20)}
        if days:
            payload["days"] = days
        data = self._request(
            "post",
            self.source.get("url") or "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
        )
        items = []
        for res in (data or {}).get("results") or []:
            if not res.get("title") or not res.get("url"):
                continue
            items.append(
                SourceItem(
                    title=res["title"],
                    url=res["url"],
                    summary=res.get("content") or "",
                    published_at=res.get("published_date") or "",
                    source_name=self.name,
                )
            )
        return items[:limit]


class BraveNewsSearchAdapter(SearchAPIAdapter):
    adapter_type = "brave_news"
    label = "Brave News Search API"

    @staticmethod
    def _freshness(days: int | None) -> str | None:
        if not days:
            return None
        if days <= 1:
            return "pd"
        if days <= 7:
            return "pw"
        if days <= 31:
            return "pm"
        return "py"

    def search(self, query: str, *, days: int | None = None, limit: int = 10) -> list[SourceItem]:
        key = self._api_key()
        params = {"q": query, "count": min(limit, 20)}
        fresh = self._freshness(days)
        if fresh:
            params["freshness"] = fresh
        data = self._request(
            "get",
            self.source.get("url") or "https://api.search.brave.com/res/v1/news/search",
            headers={"X-Subscription-Token": key, "Accept": "application/json"},
            params=params,
        )
        items = []
        for res in (data or {}).get("results") or []:
            if not res.get("title") or not res.get("url"):
                continue
            items.append(
                SourceItem(
                    title=res["title"],
                    url=res["url"],
                    summary=res.get("description") or "",
                    published_at=res.get("page_age") or "",
                    source_name=self.name,
                    site_name=((res.get("meta_url") or {}).get("hostname")) or "",
                )
            )
        return items[:limit]
