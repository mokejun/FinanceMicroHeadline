"""文章研究中心页面共用组件。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import industry_repo, materials_repo

ARTICLE_STATE_KEY = "fcp_article_id"
PLATFORMS = ["今日头条", "微信公众号", "雪球", "东方财富", "新浪财经", "百家号", "财联社", "第一财经", "澎湃新闻", "其他"]


def industry_options(include_empty: str = "未分类") -> list[str]:
    return [include_empty, *industry_repo.category_names()]


def parse_keywords(text: str) -> list[str]:
    return [k.strip() for k in (text or "").replace("，", ",").replace("、", ",").split(",") if k.strip()]


def article_badges(article: dict) -> str:
    badges = []
    if article.get("content_status") == "missing":
        badges.append(":orange-badge[未获取正文]")
    else:
        badges.append(f":gray-badge[{article.get('word_count', 0)} 字]")
    if article.get("analysis_count"):
        badges.append(f":green-badge[已拆解 {article['analysis_count']} 次]")
    if article.get("is_favorite"):
        badges.append(":violet-badge[已收藏]")
    if article.get("industry"):
        badges.append(f":blue-badge[{article['industry']}]")
    return " ".join(badges)


def pick_article(label: str = "选择文章") -> dict | None:
    rows, total = materials_repo.list_articles(limit=300)
    if not total:
        st.info("研究资料库里还没有文章。请先到「文章导入」或「爆款文章研究中心」添加。", icon=":material/inbox:")
        return None
    current = st.session_state.get(ARTICLE_STATE_KEY)
    ids = [r["id"] for r in rows]
    if current and current not in ids:
        extra = materials_repo.get_material(current)
        if extra:
            rows.insert(0, extra)
            ids.insert(0, current)
    labels = {r["id"]: f"#{r['id']} {r['title'][:50]}" for r in rows}
    index = ids.index(current) if current in ids else 0
    picked = st.selectbox(label, ids, index=index, format_func=labels.get, key=f"fcp_article_pick_{current}")
    st.session_state[ARTICLE_STATE_KEY] = picked
    return materials_repo.get_material(picked)
