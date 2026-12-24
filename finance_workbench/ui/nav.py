"""左侧导航栏构建（分组）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.ui import pages

# (key, 标题, 渲染函数, 是否默认页, 分组)
_PAGE_SPECS = [
    ("home", "工作台首页", pages.home.render, True, "工作台"),
    ("radar", "财经热点雷达", pages.radar.render, False, "热点与选题"),
    ("radar_detail", "热点详情与AI分析", pages.radar_detail.render, False, "热点与选题"),
    ("hotspots", "新闻采集（原热点雷达）", pages.hotspots.render, False, "热点与选题"),
    ("topics", "智能选题", pages.topics.render, False, "热点与选题"),
    ("article_center", "爆款文章研究中心", pages.article_center.render, False, "爆款文章研究"),
    ("article_import", "文章导入", pages.article_import.render, False, "爆款文章研究"),
    ("article_detail", "文章分析详情", pages.article_detail.render, False, "爆款文章研究"),
    ("article_library", "文章研究资料库", pages.article_library.render, False, "爆款文章研究"),
    ("relations", "研究关联", pages.relations.render, False, "爆款文章研究"),
    ("ai_writing", "AI 写作工作台", pages.ai_writing.render, False, "AI 智能写作"),
    ("works_center", "作品管理中心", pages.works_center.render, False, "AI 智能写作"),
    ("article_diagnosis", "文章质量诊断中心", pages.article_diagnosis.render, False, "质量诊断与审核"),
    ("factcheck", "财经事实核查中心", pages.factcheck.render, False, "质量诊断与审核"),
    ("quality_optimize_diff", "文章优化与版本对比", pages.quality_optimize_diff.render, False, "质量诊断与审核"),
    ("pre_publish_review", "发布前审核中心", pages.pre_publish_review.render, False, "质量诊断与审核"),
    ("quality_rules", "诊断规则与质量偏好", pages.quality_rules.render, False, "质量诊断与审核"),
    ("research", "资料研究", pages.research.render, False, "研究与创作"),
    ("company", "上市公司研究", pages.company.render, False, "研究与创作"),
    ("writing", "微头条创作", pages.writing.render, False, "研究与创作"),
    ("content", "内容管理", pages.content.render, False, "研究与创作"),
    ("knowledge", "个人写作知识库", pages.knowledge.render, False, "知识库"),
    ("review", "运营复盘（规划中）", pages.review.render, False, "规划中"),
    ("prompt_manager", "Prompt 管理", pages.prompt_manager.render, False, "系统"),
    ("source_config", "信息源配置", pages.source_config.render, False, "系统"),
    ("ai_models", "AI 模型管理", pages.ai_models.render, False, "系统"),
    ("settings", "系统设置", pages.settings.render, False, "系统"),
]

_PAGES: dict[str, st.Page] = {}


def build_navigation() -> dict[str, list[st.Page]]:
    _PAGES.clear()
    sections: dict[str, list[st.Page]] = {}
    for key, title, render_fn, is_default, section in _PAGE_SPECS:
        page = st.Page(render_fn, title=title, url_path=key, default=is_default)
        _PAGES[key] = page
        sections.setdefault(section, []).append(page)
    return sections


def get_page(key: str) -> st.Page:
    return _PAGES[key]
