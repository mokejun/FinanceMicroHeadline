"""热点与研究文章关联（topic_article_relations）+ 研究标签（research_tags）。"""

from __future__ import annotations

from finance_workbench import db
from finance_workbench.models import hot_topics_repo, materials_repo
from finance_workbench.services import dedup

TAG_TYPES = {"industry": "行业", "company": "上市公司", "keyword": "关键词", "theme": "研究主题"}
RELATION_TYPES = {"related": "相关文章", "reference": "参考写法", "background": "背景资料", "counter": "反方观点"}


class RelationError(ValueError):
    pass


def link_topic_article(topic_id: int, article_id: int, *, relation_type: str = "related", note: str = "") -> int:
    if relation_type not in RELATION_TYPES:
        raise RelationError("未知的关联类型")
    if hot_topics_repo.get_hot_topic(topic_id) is None:
        raise RelationError("热点不存在")
    if materials_repo.get_material(article_id) is None:
        raise RelationError("文章不存在")
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO topic_article_relations (hot_topic_id, article_id, relation_type, note, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(hot_topic_id, article_id) DO UPDATE SET "
            "relation_type = excluded.relation_type, note = excluded.note, updated_at = excluded.updated_at",
            (topic_id, article_id, relation_type, note.strip(), now, now),
        )
        return int(conn.execute(
            "SELECT id FROM topic_article_relations WHERE hot_topic_id = ? AND article_id = ?", (topic_id, article_id)
        ).fetchone()[0])


def unlink(relation_id: int) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM topic_article_relations WHERE id = ?", (relation_id,))


def articles_for_topic(topic_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT r.id AS relation_id, r.relation_type, r.note AS relation_note, r.created_at AS linked_at, a.* "
            "FROM topic_article_relations r JOIN research_articles a ON a.id = r.article_id "
            "WHERE r.hot_topic_id = ? ORDER BY r.id DESC",
            (topic_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def topics_for_article(article_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT r.id AS relation_id, r.relation_type, r.note AS relation_note, h.id, h.title, h.published_at, h.source_name "
            "FROM topic_article_relations r JOIN hot_topics h ON h.id = r.hot_topic_id "
            "WHERE r.article_id = ? ORDER BY r.id DESC",
            (article_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add_tag(entity_type: str, entity_id: int, tag_type: str, value: str, *, note: str = "", source: str = "user") -> int:
    value = (value or "").strip()
    if not value:
        raise RelationError("标签内容不能为空")
    if tag_type not in TAG_TYPES:
        raise RelationError("未知的标签类型")
    if entity_type not in ("hot_topic", "article"):
        raise RelationError("未知的标签对象")
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO research_tags (entity_type, entity_id, tag_type, tag_value, note, source, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(entity_type, entity_id, tag_type, tag_value) DO UPDATE SET "
            "note = excluded.note, updated_at = excluded.updated_at",
            (entity_type, int(entity_id), tag_type, value, note.strip(), source, now, now),
        )
        return int(conn.execute(
            "SELECT id FROM research_tags WHERE entity_type = ? AND entity_id = ? AND tag_type = ? AND tag_value = ?",
            (entity_type, int(entity_id), tag_type, value),
        ).fetchone()[0])


def remove_tag(tag_id: int) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM research_tags WHERE id = ?", (tag_id,))


def list_tags(entity_type: str, entity_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM research_tags WHERE entity_type = ? AND entity_id = ? ORDER BY tag_type, id",
            (entity_type, int(entity_id)),
        ).fetchall()
    return [dict(r) for r in rows]


def entities_by_tag(tag_type: str, value: str) -> dict[str, list[dict]]:
    """按标签反查：同一行业/公司/关键词下的所有热点与文章。"""
    with db.connect() as conn:
        topics = conn.execute(
            "SELECT h.id, h.title, h.published_at FROM research_tags t JOIN hot_topics h ON h.id = t.entity_id "
            "WHERE t.entity_type = 'hot_topic' AND t.tag_type = ? AND t.tag_value = ? ORDER BY h.id DESC",
            (tag_type, value),
        ).fetchall()
        articles = conn.execute(
            "SELECT a.id, a.title, a.platform FROM research_tags t JOIN research_articles a ON a.id = t.entity_id "
            "WHERE t.entity_type = 'article' AND t.tag_type = ? AND t.tag_value = ? ORDER BY a.id DESC",
            (tag_type, value),
        ).fetchall()
    return {"topics": [dict(r) for r in topics], "articles": [dict(r) for r in articles]}


def tag_cloud(limit: int = 60) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT tag_type, tag_value, COUNT(*) AS cnt FROM research_tags GROUP BY tag_type, tag_value "
            "ORDER BY cnt DESC, tag_value LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def suggest_articles_for_topic(topic_id: int, *, limit: int = 8) -> list[tuple[dict, float, list[str]]]:
    """本地规则推荐相关文章（行业一致、关键词重合、标题相似），不调用 AI。返回 (文章, 得分, 理由)。"""
    topic = hot_topics_repo.get_hot_topic(topic_id)
    if topic is None:
        return []
    linked = {a["id"] for a in articles_for_topic(topic_id)}
    topic_kws = set(topic["keywords"]) | {t["tag_value"] for t in list_tags("hot_topic", topic_id) if t["tag_type"] in ("keyword", "company")}
    topic_inds = set(topic["industries"]) | {t["tag_value"] for t in list_tags("hot_topic", topic_id) if t["tag_type"] == "industry"}
    candidates, _ = materials_repo.list_articles(limit=500)
    scored = []
    for art in candidates:
        if art["id"] in linked:
            continue
        score, reasons = 0.0, []
        if art.get("industry") and art["industry"] in topic_inds:
            score += 2
            reasons.append(f"同属「{art['industry']}」")
        overlap = topic_kws & set(art.get("keywords") or [])
        text = f"{art['title']} {art.get('summary', '')}"
        overlap |= {k for k in topic_kws if k and k in text}
        if overlap:
            score += len(overlap)
            reasons.append("关键词：" + "、".join(sorted(overlap)[:4]))
        sim = dedup.title_similarity(topic["title"], art["title"])
        if sim >= 0.3:
            score += sim * 2
            reasons.append(f"标题相似度 {sim:.0%}")
        if score > 0:
            scored.append((art, round(score, 2), reasons))
    scored.sort(key=lambda x: -x[1])
    return scored[:limit]


def research_collection_markdown(topic_id: int) -> str:
    """导出某个热点的研究资料集合：热点、最新分析摘要、标签、关联文章与备注。"""
    topic = hot_topics_repo.get_hot_topic(topic_id)
    if topic is None:
        raise RelationError("热点不存在")
    lines = [f"# 研究集合：{topic['title']}", ""]
    lines.append(f"- 来源：{topic['source_name']}　发布时间：{topic['published_at'] or '未知'}　链接：{topic['source_url'] or '无'}")
    lines.append(f"- 行业：{'、'.join(topic['industries']) or '未分类'}　关键词：{'、'.join(topic['keywords']) or '无'}")
    if topic["user_note"]:
        lines.append(f"- 备注：{topic['user_note']}")
    tags = list_tags("hot_topic", topic_id)
    if tags:
        lines += ["", "## 研究标签"]
        for t in tags:
            lines.append(f"- {TAG_TYPES[t['tag_type']]}：{t['tag_value']}" + (f"（{t['note']}）" if t["note"] else ""))
    latest = next((a for a in hot_topics_repo.list_analyses(topic_id) if a["status"] in ("success", "partial")), None)
    if latest:
        r = latest["result"]
        lines += ["", f"## AI 分析摘要（v{latest['version_no']}）", f"- 事件：{r.get('event', {}).get('what_happened', '')}"]
        for f in r.get("fact_check", {}).get("sourced_facts", []):
            lines.append(f"- 事实：{f['fact']}（出处：{f['source']}）")
        for u in r.get("fact_check", {}).get("unverified", []):
            lines.append(f"- 待核实：{u}")
        for a in r.get("writing_angles", []):
            lines.append(f"- 角度[{a['angle_type']}]：{a['title']} —— {a['core_view']}")
    arts = articles_for_topic(topic_id)
    lines += ["", f"## 关联文章（{len(arts)} 篇）"]
    for a in arts:
        lines.append(f"- [{RELATION_TYPES.get(a['relation_type'], a['relation_type'])}] {a['title']}（{a['platform']}）{a['source_url']}"
                     + (f" —— {a['relation_note']}" if a["relation_note"] else ""))
    return "\n".join(lines) + "\n"
