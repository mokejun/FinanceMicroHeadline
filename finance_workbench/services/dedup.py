"""新闻去重：标题/内容相似度识别与多来源合并辅助。

纯函数，不访问数据库、不访问网络，便于测试。
"""

from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher

_PUNCT_RE = re.compile(r"[\W_]+", re.UNICODE)


def normalize_text(text: str) -> str:
    return _PUNCT_RE.sub("", (text or "").lower())


def normalize_title(title: str) -> str:
    return normalize_text(title)


def title_hash(title: str) -> str:
    return hashlib.sha1(normalize_title(title).encode("utf-8")).hexdigest()[:16]


def _ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def title_similarity(a: str, b: str) -> float:
    """标题相似度：完全一致为 1.0，兼顾包含关系（同一事件不同标题写法）。"""
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = _ratio(na, nb)
    shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
    if len(shorter) >= 6 and shorter in longer:
        ratio = max(ratio, 0.86)
    return ratio


def _bigrams(text: str) -> set[str]:
    norm = normalize_text(text)[:1500]
    if len(norm) < 2:
        return set()
    return {norm[i : i + 2] for i in range(len(norm) - 1)}


def content_similarity(a: str, b: str) -> float:
    """正文/摘要相似度：基于字符二元组的 Jaccard 系数。"""
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


def _body_text(item: dict) -> str:
    return " ".join(part for part in (item.get("summary") or "", item.get("content") or "") if part)


def is_duplicate(draft: dict, existing: dict, *, title_threshold: float = 0.85, content_threshold: float = 0.55) -> bool:
    """判断两条新闻是否重复：标题高度相似，或正文/摘要高度相似。"""
    if title_similarity(draft.get("title", ""), existing.get("title", "")) >= title_threshold:
        return True
    if draft.get("source_url") and (draft.get("source_url") or "").strip() == (existing.get("source_url") or "").strip():
        return True
    body_a, body_b = _body_text(draft), _body_text(existing)
    # 过短的摘要不足以判定“同一事件”，避免把不同短讯误合并
    if len(normalize_text(body_a)) >= 30 and len(normalize_text(body_b)) >= 30:
        if content_similarity(body_a, body_b) >= content_threshold:
            return True
    return False


def find_duplicate(draft: dict, candidates: list[dict]) -> dict | None:
    """在候选新闻中寻找与 draft 重复的条目，返回最相似的一条（优先标题完全一致）。"""
    best: dict | None = None
    best_score = 0.0
    for candidate in candidates:
        if candidate.get("status") == "duplicate":
            continue
        if is_duplicate(draft, candidate):
            score = title_similarity(draft.get("title", ""), candidate.get("title", ""))
            score += content_similarity(_body_text(draft), _body_text(candidate))
            if score > best_score:
                best, best_score = candidate, score
    return best
