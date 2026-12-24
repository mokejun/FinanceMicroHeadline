"""信息源适配器基础接口。

新增信息源时实现一个 SourceAdapter 子类并在 __init__.ADAPTER_REGISTRY 注册即可，
业务层（radar_service / article_search_service）只依赖本接口。
"""

from __future__ import annotations

from dataclasses import dataclass, field


class SourceAdapterError(Exception):
    def __init__(self, message: str, *, retriable: bool = False):
        super().__init__(message)
        self.message = message
        self.retriable = retriable


@dataclass
class SourceItem:
    title: str
    url: str
    summary: str = ""
    published_at: str = ""
    source_name: str = ""
    site_name: str = ""
    extra: dict = field(default_factory=dict)


class SourceAdapter:
    adapter_type = ""
    label = ""
    requires_key = False
    # True：调用的是真实联网搜索服务；False：只在该来源最新条目中做本地关键词过滤
    supports_web_search = False

    def __init__(self, source: dict, *, session=None, secret_resolver=None):
        self.source = source
        self.session = session
        self._secret_resolver = secret_resolver

    @property
    def name(self) -> str:
        return self.source.get("name", "") or self.label

    def fetch_latest(self, *, limit: int = 30) -> list[SourceItem]:
        raise SourceAdapterError(f"{self.label} 不支持拉取最新条目，请使用关键词搜索")

    def search(self, query: str, *, days: int | None = None, limit: int = 10) -> list[SourceItem]:
        raise NotImplementedError

    def is_configured(self) -> tuple[bool, str]:
        return True, ""


def filter_items_by_query(items: list[SourceItem], query: str) -> list[SourceItem]:
    """本地关键词过滤：所有空格分隔的词都需出现在标题或摘要中。"""
    terms = [t.lower() for t in (query or "").split() if t.strip()]
    if not terms:
        return items
    result = []
    for item in items:
        haystack = f"{item.title} {item.summary}".lower()
        if all(t in haystack for t in terms):
            result.append(item)
    return result
