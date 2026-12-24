"""正文获取：与"搜索"完全分离的独立模块。

只读取公开可访问页面；遇到登录、反爬、权限限制或脚本动态渲染导致正文过短时，
明确返回失败原因，绝不假装已读取。
"""

from __future__ import annotations

from dataclasses import dataclass

from finance_workbench.services import page_fetcher
from finance_workbench.services.content_safety import sanitize_text

MIN_BODY_CHARS = 200


@dataclass
class BodyFetchResult:
    ok: bool
    url: str
    title: str = ""
    text: str = ""
    published_at: str = ""
    truncated: bool = False
    error: str = ""


def fetch_body(url: str, *, fetcher=None) -> BodyFetchResult:
    fetch = fetcher or page_fetcher.fetch_public_page
    try:
        page = fetch(url)
    except page_fetcher.PageFetchError as exc:
        return BodyFetchResult(ok=False, url=url, error=str(exc))
    except Exception as exc:  # noqa: BLE001 - 任何异常都如实记录为获取失败
        return BodyFetchResult(ok=False, url=url, error=f"正文获取失败：{exc.__class__.__name__}")
    text = sanitize_text(page.get("text", ""))
    if len(text) < MIN_BODY_CHARS:
        return BodyFetchResult(
            ok=False,
            url=url,
            title=page.get("title", ""),
            error=(
                f"页面只读取到 {len(text)} 个字符，正文可能需要登录、由脚本动态加载或受访问限制，"
                "无法可靠获取，请手动粘贴正文"
            ),
        )
    return BodyFetchResult(
        ok=True,
        url=page.get("url") or url,
        title=page.get("title", ""),
        text=text,
        published_at=page.get("published_at", ""),
        truncated=bool(page.get("truncated")),
    )
