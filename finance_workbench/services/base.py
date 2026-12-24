"""服务层公共接口，为后续的搜索、选题、研究、写作功能预留扩展点。"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class AIService(Protocol):
    """大模型服务接口。"""

    def complete(self, prompt: str, *, system: str | None = None, max_tokens: int = 1024) -> str: ...


@runtime_checkable
class SearchProvider(Protocol):
    """热点/资料搜索数据源接口（后续接入自动搜索时实现）。"""

    def search(self, query: str, limit: int = 10) -> list[dict]: ...
