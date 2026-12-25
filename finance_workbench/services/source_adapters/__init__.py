"""信息源适配器注册表。"""

from __future__ import annotations

from finance_workbench.services.source_adapters.base import (
    SourceAdapter,
    SourceAdapterError,
    SourceItem,
    filter_items_by_query,
)
from finance_workbench.services.source_adapters.feed_adapters import (
    HTMLHotlistAdapter,
    RSSAdapter,
    SinaFinanceRollAdapter,
)
from finance_workbench.services.source_adapters.search_api_adapters import (
    BochaSearchAdapter,
    BraveNewsSearchAdapter,
    TavilySearchAdapter,
)

ADAPTER_REGISTRY: dict[str, type[SourceAdapter]] = {
    "rss": RSSAdapter,
    "html": HTMLHotlistAdapter,
    "sina_finance_roll": SinaFinanceRollAdapter,
    "bocha": BochaSearchAdapter,
    "tavily": TavilySearchAdapter,
    "brave_news": BraveNewsSearchAdapter,
}


def build_adapter(source: dict, **kwargs) -> SourceAdapter:
    adapter_type = source.get("adapter_type") or source.get("source_type") or ""
    cls = ADAPTER_REGISTRY.get(adapter_type)
    if cls is None:
        raise SourceAdapterError(f"未知的信息源适配器类型：{adapter_type or '空'}")
    return cls(source, **kwargs)


__all__ = [
    "ADAPTER_REGISTRY",
    "SourceAdapter",
    "SourceAdapterError",
    "SourceItem",
    "build_adapter",
    "filter_items_by_query",
]
