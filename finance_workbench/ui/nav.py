"""左侧导航栏构建（分组）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.ui import pages

MAIN_SECTION = "每日创作"
ADVANCED_SECTION = "高级工具"

# (key, 标题, 渲染函数, 是否默认页, 分组)
_PAGE_SPECS = [
    ("today", "今日选题", pages.today.render, True, MAIN_SECTION),
    ("quick_draft", "一键出稿", pages.quick_draft.render, False, MAIN_SECTION),
    ("finalize", "定稿发布", pages.finalize.render, False, MAIN_SECTION),
    ("viral_learning", "爆款进化", pages.viral_learning.render, False, MAIN_SECTION),
    ("ai_models", "AI 模型管理", pages.ai_models.render, False, "设置"),
    ("source_config", "信息源配置", pages.source_config.render, False, "设置"),
    ("settings", "系统设置", pages.settings.render, False, "设置"),
    ("home", "工作台首页", pages.home.render, False, ADVANCED_SECTION),
    ("radar", "财经热点雷达", pages.radar.render, False, ADVANCED_SECTION),
    ("radar_detail", "热点详情与AI分析", pages.radar_detail.render, False, ADVANCED_SECTION),
    ("ai_writing", "AI 写作工作台", pages.ai_writing.render, False, ADVANCED_SECTION),
    ("works_center", "作品管理中心", pages.works_center.render, False, ADVANCED_SECTION),
    ("article_diagnosis", "文章质量诊断中心", pages.article_diagnosis.render, False, ADVANCED_SECTION),
    ("factcheck", "财经事实核查中心", pages.factcheck.render, False, ADVANCED_SECTION),
    ("quality_optimize_diff", "文章优化与版本对比", pages.quality_optimize_diff.render, False, ADVANCED_SECTION),
    ("pre_publish_review", "发布前审核中心", pages.pre_publish_review.render, False, ADVANCED_SECTION),
    ("quality_rules", "诊断规则与质量偏好", pages.quality_rules.render, False, ADVANCED_SECTION),
    ("article_center", "爆款文章研究中心", pages.article_center.render, False, ADVANCED_SECTION),
    ("article_import", "文章导入", pages.article_import.render, False, ADVANCED_SECTION),
    ("article_detail", "文章分析详情", pages.article_detail.render, False, ADVANCED_SECTION),
    ("article_library", "文章研究资料库", pages.article_library.render, False, ADVANCED_SECTION),
    ("relations", "研究关联", pages.relations.render, False, ADVANCED_SECTION),
    ("knowledge", "个人写作知识库", pages.knowledge.render, False, ADVANCED_SECTION),
    ("prompt_manager", "Prompt 管理", pages.prompt_manager.render, False, ADVANCED_SECTION),
    ("hotspots", "新闻采集（原热点雷达）", pages.hotspots.render, False, ADVANCED_SECTION),
    ("topics", "智能选题", pages.topics.render, False, ADVANCED_SECTION),
    ("research", "资料研究", pages.research.render, False, ADVANCED_SECTION),
    ("company", "上市公司研究", pages.company.render, False, ADVANCED_SECTION),
    ("writing", "微头条创作", pages.writing.render, False, ADVANCED_SECTION),
    ("content", "内容管理", pages.content.render, False, ADVANCED_SECTION),
    ("review", "运营复盘（规划中）", pages.review.render, False, "规划中"),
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
