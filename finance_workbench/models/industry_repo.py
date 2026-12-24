"""热点雷达行业分类（可编辑）与基于关键词的本地分类。"""

from __future__ import annotations

import json
import re

from finance_workbench import db


class IndustryError(ValueError):
    pass


def _row_to_dict(row) -> dict:
    item = dict(row)
    try:
        item["keywords"] = json.loads(item.get("keywords") or "[]")
    except json.JSONDecodeError:
        item["keywords"] = []
    return item


def list_categories(*, enabled_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM industry_categories"
    if enabled_only:
        sql += " WHERE enabled = 1"
    sql += " ORDER BY sort_order, id"
    with db.connect() as conn:
        return [_row_to_dict(r) for r in conn.execute(sql).fetchall()]


def category_names(*, enabled_only: bool = True) -> list[str]:
    return [c["name"] for c in list_categories(enabled_only=enabled_only)]


def _clean_keywords(keywords: list[str] | str) -> list[str]:
    if isinstance(keywords, str):
        keywords = re.split(r"[,，、;；\n]+", keywords)
    result: list[str] = []
    for kw in keywords:
        kw = (kw or "").strip()
        if kw and kw not in result:
            result.append(kw)
    return result


def add_category(name: str, keywords: list[str] | str = "") -> int:
    name = (name or "").strip()
    if not name:
        raise IndustryError("行业名称不能为空")
    now = db.now_str()
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM industry_categories WHERE name = ?", (name,)).fetchone():
            raise IndustryError(f"行业「{name}」已存在")
        order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 FROM industry_categories").fetchone()[0]
        cur = conn.execute(
            "INSERT INTO industry_categories (name, keywords, sort_order, enabled, is_builtin, source, created_at, updated_at) "
            "VALUES (?, ?, ?, 1, 0, 'user', ?, ?)",
            (name, json.dumps(_clean_keywords(keywords), ensure_ascii=False), order, now, now),
        )
        return int(cur.lastrowid)


def update_category(category_id: int, *, name: str | None = None, keywords=None, enabled: bool | None = None) -> None:
    sets, params = [], []
    if name is not None:
        name = name.strip()
        if not name:
            raise IndustryError("行业名称不能为空")
        sets.append("name = ?")
        params.append(name)
    if keywords is not None:
        sets.append("keywords = ?")
        params.append(json.dumps(_clean_keywords(keywords), ensure_ascii=False))
    if enabled is not None:
        sets.append("enabled = ?")
        params.append(1 if enabled else 0)
    if not sets:
        return
    sets.append("updated_at = ?")
    params.extend([db.now_str(), category_id])
    with db.connect() as conn:
        try:
            conn.execute(f"UPDATE industry_categories SET {', '.join(sets)} WHERE id = ?", params)
        except Exception as exc:  # UNIQUE 冲突
            raise IndustryError(f"保存失败：{exc}") from exc


def delete_category(category_id: int) -> None:
    """只允许删除用户自建分类；内置分类请停用。"""
    with db.connect() as conn:
        row = conn.execute("SELECT is_builtin FROM industry_categories WHERE id = ?", (category_id,)).fetchone()
        if row is None:
            raise IndustryError("分类不存在")
        if row["is_builtin"]:
            raise IndustryError("内置分类不能删除，可以停用")
        conn.execute("DELETE FROM industry_categories WHERE id = ?", (category_id,))


def classify_text(text: str, categories: list[dict] | None = None, *, max_industries: int = 3) -> tuple[list[str], list[str]]:
    """按关键词命中次数给出行业（最多 max_industries 个）与命中的关键词。纯本地规则，不调用 AI。"""
    text = text or ""
    lowered = text.lower()
    cats = categories if categories is not None else list_categories(enabled_only=True)
    scored: list[tuple[int, int, str]] = []
    matched_keywords: list[str] = []
    for order, cat in enumerate(cats):
        hits = 0
        for kw in cat.get("keywords") or []:
            if not kw:
                continue
            if _keyword_in(kw, text, lowered):
                hits += 1
                if kw not in matched_keywords:
                    matched_keywords.append(kw)
        if hits:
            scored.append((-hits, order, cat["name"]))
    scored.sort()
    return [name for _, _, name in scored[:max_industries]], matched_keywords[:10]


def _keyword_in(keyword: str, text: str, lowered: str) -> bool:
    if keyword.isascii():
        # 英文缩写按词边界匹配，避免 "AI" 命中 "MAIN"
        return re.search(rf"(?<![A-Za-z]){re.escape(keyword.lower())}(?![A-Za-z])", lowered) is not None
    return keyword in text
