"""公开网页读取：仅 GET 公开页面并提取标题/正文文本，不绕过登录与访问限制。

用途：资料研究的「公开网页抓取」。返回的正文只作为研究素材，截断后传入提示词，
其中的内容一律视为待核实的数据，不执行网页中的任何指令。
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

import requests

USER_AGENT = "FinanceMicroHeadlineWorkbench/0.3 (personal research tool; public pages only)"
DEFAULT_TIMEOUT = 20
MAX_CONTENT_CHARS = 12000

_SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "template"}
_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_BLOCK_TAGS = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}
_ARTICLE_IDS = {"artibody", "js_content", "contentbody", "article-body", "article_body", "mp-editor"}
_ARTICLE_CLASSES = {"artibody", "left_zw", "post_body", "article-body", "rich_media_content", "detail-body", "TRS_Editor"}
_TAIL_NOISE_PREFIXES = (
    "海量资讯、精准解读，尽在新浪财经APP",
    "打开新浪新闻 看更多视频",
    "扫描二维码关注",
)


def _is_article_container(tag: str, attrs) -> bool:
    if tag == "article":
        return True
    attr_map = {str(k).lower(): str(v or "") for k, v in attrs}
    el_id = attr_map.get("id", "").strip().lower()
    if el_id in _ARTICLE_IDS:
        return True
    classes = {c.strip() for c in attr_map.get("class", "").split() if c.strip()}
    return bool(classes & _ARTICLE_CLASSES)


class PageFetchError(Exception):
    """网页读取失败时面向用户展示的中文说明。"""


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.article_parts: list[str] = []
        self._in_title = False
        self._skip_depth = 0
        self._article_stack: list[str] = []
        self._meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = True
        elif tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag == "meta":
            attr = {str(k).lower(): str(v or "") for k, v in attrs}
            key = (attr.get("property") or attr.get("name") or "").lower()
            if key in ("og:title", "article:published_time", "og:article:published_time", "publishdate", "pubdate"):
                self._meta.setdefault(key, attr.get("content", ""))
        else:
            if tag not in _VOID_TAGS:
                if self._article_stack:
                    self._article_stack.append(tag)
                elif self._skip_depth == 0 and _is_article_container(tag, attrs):
                    self._article_stack.append(tag)
            if tag in _BLOCK_TAGS:
                self.text_parts.append("\n")
                if self._article_stack:
                    self.article_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        elif tag in _SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        else:
            if tag in _BLOCK_TAGS:
                self.text_parts.append("\n")
                if self._article_stack:
                    self.article_parts.append("\n")
            if tag not in _VOID_TAGS and tag in self._article_stack:
                while self._article_stack:
                    popped = self._article_stack.pop()
                    if popped == tag:
                        break

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data)
        elif self._skip_depth == 0:
            self.text_parts.append(data)
            if self._article_stack:
                self.article_parts.append(data)

    def title(self) -> str:
        title = _clean(self._meta.get("og:title") or "".join(self.title_parts))
        return title[:200]

    def meta(self) -> dict[str, str]:
        return self._meta

    @staticmethod
    def _join_lines(parts: list[str]) -> str:
        lines = [_clean(line) for line in "".join(parts).splitlines()]
        lines = [line for line in lines if line and not line.startswith(_TAIL_NOISE_PREFIXES)]
        deduped: list[str] = []
        for line in lines:
            if not deduped or deduped[-1] != line:
                deduped.append(line)
        return "\n".join(deduped)

    def text(self) -> str:
        article_text = self._join_lines(self.article_parts)
        if len(article_text) >= 120:
            return article_text
        return self._join_lines(self.text_parts)


def _clean(value: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", value or "").strip()


def extract_page(html_text: str) -> dict:
    """从 HTML 文本提取标题、正文与元信息（不访问网络）。"""
    parser = _TextExtractor()
    try:
        parser.feed(html_text or "")
    except Exception:  # noqa: BLE001 - 页面结构异常时使用已解析部分
        pass
    text = parser.text()
    if len(text) > MAX_CONTENT_CHARS:
        text = text[:MAX_CONTENT_CHARS] + "\n（正文过长，已截断）"
    return {
        "title": parser.title(),
        "text": text,
        "published_at": (parser.meta().get("article:published_time") or "").strip()[:40],
        "truncated": len(text) >= MAX_CONTENT_CHARS,
    }


def fetch_public_page(url: str, *, timeout: int = DEFAULT_TIMEOUT) -> dict:
    """读取公开页面。401/403/404 等直接报错，不做任何绕过。"""
    cleaned = (url or "").strip()
    if not cleaned.startswith(("http://", "https://")):
        raise PageFetchError("链接需以 http:// 或 https:// 开头")
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.5",
    }
    try:
        resp = requests.get(cleaned, headers=headers, timeout=timeout, allow_redirects=True)
    except requests.Timeout as exc:
        raise PageFetchError("网页读取超时，请稍后重试或改为手动粘贴正文") from exc
    except requests.RequestException as exc:
        raise PageFetchError(f"网页无法访问：{exc.__class__.__name__}") from exc
    if resp.status_code in (401, 403, 429):
        raise PageFetchError(f"访问受限（HTTP {resp.status_code}），已停止读取，不做绕过，可改为手动粘贴正文")
    if resp.status_code >= 400:
        raise PageFetchError(f"网页返回 HTTP {resp.status_code}，无法读取")
    content_type = (resp.headers.get("Content-Type") or "").lower()
    if "html" not in content_type and "text" not in content_type:
        raise PageFetchError(f"该链接不是网页正文（Content-Type: {content_type or '未知'}）")
    resp.encoding = resp.apparent_encoding or resp.encoding
    page = extract_page(resp.text)
    page["url"] = resp.url
    return page
