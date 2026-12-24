"""公开新闻采集与入库。

采集原则：
- 只读取公开可访问的 RSS/Atom 订阅源与公开网页链接列表（单个来源单次请求，不并发轰炸）；
- 不绕过登录、验证码、付费墙、访问限制或反爬机制，遇到 401/403 直接提示并跳过；
- 不假设所有网站结构统一：RSS 用标准库 XML 解析，公开网页采用通用链接列表解析；
- 采集与去重入库统一走 ingest_news，重名新闻合并来源链接而不是删除。
"""

from __future__ import annotations

import html as html_lib
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urljoin

import requests

from finance_workbench.models import news, news_sources
from finance_workbench.services import classifier, dedup

USER_AGENT = "FinanceMicroHeadlineWorkbench/0.2 (personal research tool; public feeds only)"
DEFAULT_TIMEOUT = 25
DEFAULT_LIMIT = 30
_SKIP_TITLE_PARTS = ("划水摸鱼", "热搜榜", "查看更多", "立即登录", "登录", "注册", "关于我们", "隐私政策", "APP下载")


class CollectionError(Exception):
    """采集失败时面向用户展示的错误。"""


def _clean_text(value: str) -> str:
    text = (value or "").strip()
    return re.sub(r"\s+", " ", text)


def _strip_html(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = html_lib.unescape(text)
    return _clean_text(text)


def _local_name(tag: str) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.split("}")[-1].lower()


def _child_text(elem: ET.Element, name: str) -> str:
    name = name.lower()
    for child in elem:
        if _local_name(child.tag) == name:
            return "".join(child.itertext()).strip()
    return ""


def _format_dt(dt: datetime) -> str:
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse_date(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        return _format_dt(parsedate_to_datetime(value))
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return _format_dt(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return value[:40]


def _http_get(url: str, timeout: int) -> requests.Response:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/html;q=0.9, */*;q=0.5",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    except requests.Timeout as exc:
        raise CollectionError("请求超时，请稍后重试") from exc
    except requests.RequestException as exc:
        raise CollectionError(f"网站无法访问：{exc.__class__.__name__}") from exc
    if resp.status_code in (401, 403):
        raise CollectionError(f"访问受限（HTTP {resp.status_code}），已停止采集，不做绕过")
    if resp.status_code >= 400:
        raise CollectionError(f"网站返回 HTTP {resp.status_code}，无法采集")
    return resp


def parse_rss(content: bytes, *, default_source_name: str = "") -> list[dict]:
    """解析 RSS 2.0 / Atom，返回标准化草稿列表（不访问网络）。"""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise CollectionError("内容解析失败：不是有效的 RSS/Atom 格式") from exc

    items: list[dict] = []
    seen: set[str] = set()
    root_name = _local_name(root.tag)

    if root_name == "rss":
        for item in root.iter():
            if _local_name(item.tag) != "item":
                continue
            title = _clean_text(_child_text(item, "title"))
            link = _child_text(item, "link") or _child_text(item, "guid")
            link = link.strip()
            if not title or not link.startswith(("http://", "https://")) or link in seen:
                continue
            seen.add(link)
            items.append(
                {
                    "title": title,
                    "summary": _strip_html(_child_text(item, "description"))[:500],
                    "source_url": link,
                    "published_at": _parse_date(_child_text(item, "pubDate") or _child_text(item, "date")),
                    "source_name": default_source_name,
                }
            )
    elif root_name == "feed":
        for entry in root.iter():
            if _local_name(entry.tag) != "entry":
                continue
            title = _clean_text(_child_text(entry, "title"))
            link = ""
            for child in entry:
                if _local_name(child.tag) == "link":
                    href = (child.attrib.get("href") or "").strip()
                    if href and child.attrib.get("rel", "alternate") == "alternate":
                        link = href
                        break
                    if href and not link:
                        link = href
            if not title or not link.startswith(("http://", "https://")) or link in seen:
                continue
            seen.add(link)
            summary_raw = _child_text(entry, "summary") or _child_text(entry, "content")
            items.append(
                {
                    "title": title,
                    "summary": _strip_html(summary_raw)[:500],
                    "source_url": link,
                    "published_at": _parse_date(_child_text(entry, "published") or _child_text(entry, "updated")),
                    "source_name": default_source_name,
                }
            )
    else:
        raise CollectionError("内容解析失败：不是有效的 RSS/Atom 格式")
    return items


class _AnchorCollector(HTMLParser):
    """通用公开网页链接列表提取：优先取标题属性或标题 span 文本。"""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.anchors: list[dict] = []
        self._current: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {key: (value or "") for key, value in attrs}
        if tag == "a":
            self._current = {
                "href": attr_map.get("href", "").strip(),
                "alt": attr_map.get("alt", "").strip(),
                "title_attr": attr_map.get("title", "").strip(),
                "text": [],
                "span_title": [],
                "in_title_span": False,
            }
        elif tag == "span" and self._current is not None:
            if "t" in attr_map.get("class", "").split():
                self._current["in_title_span"] = True

    def handle_endtag(self, tag: str) -> None:
        if self._current is None:
            return
        if tag == "a":
            self._finish_anchor()
        elif tag == "span" and self._current.get("in_title_span"):
            self._current["in_title_span"] = False

    def handle_data(self, data: str) -> None:
        if self._current is None:
            return
        text = _clean_text(data)
        if not text:
            return
        self._current["text"].append(text)
        if self._current.get("in_title_span"):
            self._current["span_title"].append(text)

    def _finish_anchor(self) -> None:
        current, self._current = self._current, None
        if current is None:
            return
        href = current["href"]
        if not href or href.startswith(("javascript:", "mailto:", "#")):
            return
        full_url = urljoin(self.base_url, href)
        if not full_url.startswith(("http://", "https://")):
            return
        title = (
            " ".join(current["span_title"])
            or current["title_attr"]
            or current["alt"]
            or " ".join(current["text"])
        )
        title = _clean_text(title)
        if title:
            self.anchors.append({"title": title, "source_url": full_url})


def parse_html_hotlist(content: str, *, base_url: str, default_source_name: str = "", limit: int = DEFAULT_LIMIT) -> list[dict]:
    """从公开网页提取链接列表（不访问网络）。"""
    parser = _AnchorCollector(base_url)
    parser.feed(content or "")
    parser.close()
    items: list[dict] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    for anchor in parser.anchors:
        title, url = anchor["title"], anchor["source_url"]
        if not (6 <= len(title) <= 120):
            continue
        if any(part in title for part in _SKIP_TITLE_PARTS):
            continue
        norm = dedup.normalize_title(title)
        if url in seen_urls or norm in seen_titles:
            continue
        seen_urls.add(url)
        seen_titles.add(norm)
        items.append(
            {
                "title": title,
                "summary": "",
                "source_url": url,
                "published_at": "",
                "source_name": default_source_name,
            }
        )
        if len(items) >= limit:
            break
    return items


def fetch_rss(url: str, *, timeout: int = DEFAULT_TIMEOUT, limit: int = DEFAULT_LIMIT, source_name: str = "") -> list[dict]:
    resp = _http_get(url, timeout)
    items = parse_rss(resp.content, default_source_name=source_name)
    return items[:limit]


def fetch_html_hotlist(url: str, *, timeout: int = DEFAULT_TIMEOUT, limit: int = DEFAULT_LIMIT, source_name: str = "") -> list[dict]:
    resp = _http_get(url, timeout)
    resp.encoding = resp.encoding or resp.apparent_encoding
    return parse_html_hotlist(resp.text, base_url=url, default_source_name=source_name, limit=limit)


def collect_from_source(source: dict, *, timeout: int = DEFAULT_TIMEOUT, limit: int = DEFAULT_LIMIT) -> list[dict]:
    """采集单个来源，返回新闻草稿列表；失败抛出 CollectionError。"""
    source_type = source.get("source_type", "rss")
    name = source.get("name", "")
    if source_type == "rss":
        drafts = fetch_rss(source["url"], timeout=timeout, limit=limit, source_name=name)
    elif source_type == "html":
        drafts = fetch_html_hotlist(source["url"], timeout=timeout, limit=limit, source_name=name)
    else:
        raise CollectionError(f"不支持的来源类型：{source_type}")
    for draft in drafts:
        draft["source_name"] = name
        draft["source_id"] = source.get("id")
    return drafts


def _risk_flag_for(draft: dict, source: dict | None) -> str:
    flags: list[str] = []
    if not (draft.get("source_url") or "").strip():
        flags.append("缺少原文链接，信息需进一步核实")
    if source and source.get("site_category") == "热搜聚合":
        flags.append("来自热搜聚合，需核实原始报道来源")
    return "；".join(flags)


def ingest_news(draft: dict, *, source: dict | None = None, existing_cache: list[dict] | None = None) -> dict:
    """分类 + 去重 + 入库。重复新闻不删除：主条目保留，重复条目记为 duplicate 并合并来源链接。

    返回 {"action": "created"|"merged", "news_id": int, "primary_id": int|None}
    """
    title = _clean_text(draft.get("title", ""))
    if not title:
        raise ValueError("新闻标题不能为空")
    summary = _clean_text(draft.get("summary", ""))
    content = draft.get("content", "") or ""
    source_url = (draft.get("source_url") or "").strip()
    if source_url and not source_url.startswith(("http://", "https://")):
        source_url = ""
    source_name = (draft.get("source_name") or "").strip()
    published_at = (draft.get("published_at") or "").strip()

    text_for_rules = " ".join([title, summary, content])
    category = draft.get("category") or classifier.classify_category(title, text_for_rules)
    keywords = list(draft.get("keywords") or classifier.extract_keywords(text_for_rules))
    companies = list(draft.get("companies") or [])
    industries = list(draft.get("industries") or [])
    risk_flag = _risk_flag_for({"source_url": source_url}, source)

    candidates = existing_cache if existing_cache is not None else news.list_news(status="active", limit=500)
    probe = {"title": title, "summary": summary, "content": content, "source_url": source_url}
    duplicate = dedup.find_duplicate(probe, candidates)

    if duplicate:
        primary_id = int(duplicate["id"])
        duplicate_id = news.create_news_item(
            title,
            summary=summary,
            content=content,
            source_name=source_name or duplicate.get("source_name", ""),
            source_id=draft.get("source_id"),
            source_url=source_url,
            published_at=published_at,
            category=duplicate.get("category") or category,
            companies=companies,
            industries=industries,
            keywords=keywords,
            status="duplicate",
            duplicate_of=primary_id,
            title_hash=dedup.title_hash(title),
            risk_flag=risk_flag,
        )
        if source_url and source_url != (duplicate.get("source_url") or ""):
            news.append_related_link(
                primary_id,
                {"url": source_url, "source": source_name, "title": title, "published_at": published_at},
            )
        news.merge_metadata_into_primary(
            primary_id,
            {
                "companies": companies,
                "industries": industries,
                "keywords": keywords,
                "source_url": source_url,
                "source_name": source_name,
                "title": title,
                "published_at": published_at,
            },
        )
        return {"action": "merged", "news_id": duplicate_id, "primary_id": primary_id}

    news_id = news.create_news_item(
        title,
        summary=summary,
        content=content,
        source_name=source_name,
        source_id=draft.get("source_id"),
        source_url=source_url,
        published_at=published_at,
        fetched_at=draft.get("fetched_at", ""),
        category=category,
        companies=companies,
        industries=industries,
        keywords=keywords,
        status="active",
        title_hash=dedup.title_hash(title),
        risk_flag=risk_flag,
    )
    if existing_cache is not None:
        existing_cache.append(
            {
                "id": news_id,
                "title": title,
                "summary": summary,
                "content": content,
                "status": "active",
                "source_url": source_url,
                "source_name": source_name,
                "category": category,
                "companies": companies,
                "industries": industries,
                "keywords": keywords,
            }
        )
    return {"action": "created", "news_id": news_id, "primary_id": None}


def collect_all_enabled(*, timeout: int = DEFAULT_TIMEOUT, limit: int = DEFAULT_LIMIT) -> list[dict]:
    """采集所有启用来源，返回每个来源的结果摘要；单个来源失败不影响其他来源。"""
    results: list[dict] = []
    sources = news_sources.list_sources(enabled_only=True)
    cache = news.list_news(status="active", limit=500)
    for source in sources:
        result = {
            "source_id": source["id"],
            "source_name": source["name"],
            "ok": False,
            "fetched": 0,
            "created": 0,
            "merged": 0,
            "message": "",
        }
        try:
            drafts = collect_from_source(source, timeout=timeout, limit=limit)
            result["fetched"] = len(drafts)
            created = merged = 0
            for draft in drafts:
                try:
                    outcome = ingest_news(draft, source=source, existing_cache=cache)
                    if outcome["action"] == "created":
                        created += 1
                    else:
                        merged += 1
                except ValueError:
                    continue
            result.update(
                ok=True,
                created=created,
                merged=merged,
                message=f"采集成功：获取 {len(drafts)} 条，新增 {created} 条，合并重复 {merged} 条",
            )
        except CollectionError as exc:
            result["message"] = f"采集失败：{exc}"
        except Exception as exc:  # noqa: BLE001 - 单个来源异常不能影响整体
            result["message"] = f"采集失败：{exc.__class__.__name__}: {str(exc)[:120]}"
        news_sources.touch_source(source["id"], result["message"])
        results.append(result)
    return results


def add_manual_news(
    title: str,
    *,
    summary: str = "",
    content: str = "",
    source_name: str = "手动录入",
    source_url: str = "",
    published_at: str = "",
    category: str = "",
    companies: list | None = None,
    industries: list | None = None,
    keywords: list | None = None,
) -> dict:
    """手动录入新闻（可带原文链接），同样执行去重合并。"""
    source_url = (source_url or "").strip()
    if source_url and not source_url.startswith(("http://", "https://")):
        raise ValueError("原文链接需以 http:// 或 https:// 开头")
    draft = {
        "title": title,
        "summary": summary,
        "content": content,
        "source_name": source_name or "手动录入",
        "source_url": source_url,
        "published_at": published_at,
        "category": category or "",
        "companies": companies or [],
        "industries": industries or [],
        "keywords": keywords or [],
    }
    return ingest_news(draft, source=None)
