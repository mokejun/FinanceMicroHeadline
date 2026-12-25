"""SQLite 数据访问层。

第二阶段只做增量变更：新增热点雷达与智能选题相关表，不修改第一阶段已有表结构。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from finance_workbench import config

NEWS_CATEGORIES = [
    "宏观经济",
    "产业政策",
    "人工智能",
    "半导体",
    "新能源",
    "汽车",
    "消费",
    "医药医疗",
    "金融证券",
    "房地产",
    "出海与国际贸易",
    "上市公司动态",
    "其他财经热点",
]

# 首次升级到第二阶段时自动写入的公开来源（用户可在界面中修改或删除）
DEFAULT_SOURCES = [
    {
        "name": "华尔街见闻",
        "url": "https://dedicated.wallstreetcn.com/rss.xml",
        "source_type": "rss",
        "site_category": "财经媒体",
    },
    {
        "name": "划水摸鱼",
        "url": "https://huashuimoyu.com/",
        "source_type": "html",
        "site_category": "热搜聚合",
    },
]

PHASE1_SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    tags TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hotspots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    source_url TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_articles_updated ON articles(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_hotspots_created ON hotspots(created_at DESC);
"""

PHASE2_SCHEMA = """
CREATE TABLE IF NOT EXISTS news_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'rss',
    site_category TEXT NOT NULL DEFAULT '财经媒体',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_fetched_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS news_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    sort_order INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS news_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL DEFAULT '',
    source_id INTEGER REFERENCES news_sources(id) ON DELETE SET NULL,
    source_url TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    fetched_at TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '其他财经热点',
    companies TEXT NOT NULL DEFAULT '[]',
    industries TEXT NOT NULL DEFAULT '[]',
    keywords TEXT NOT NULL DEFAULT '[]',
    related_links TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    duplicate_of INTEGER REFERENCES news_items(id) ON DELETE SET NULL,
    title_hash TEXT NOT NULL DEFAULT '',
    risk_flag TEXT NOT NULL DEFAULT '',
    is_analyzed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS news_keywords (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topic_analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    news_id INTEGER NOT NULL REFERENCES news_items(id) ON DELETE CASCADE,
    model TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT 'hotspot_analysis',
    summary TEXT NOT NULL DEFAULT '',
    key_facts TEXT NOT NULL DEFAULT '[]',
    why_attention TEXT NOT NULL DEFAULT '',
    industries TEXT NOT NULL DEFAULT '[]',
    listed_companies TEXT NOT NULL DEFAULT '[]',
    chain_impact TEXT NOT NULL DEFAULT '',
    short_term_value TEXT NOT NULL DEFAULT '',
    long_term_value TEXT NOT NULL DEFAULT '',
    uncertainties TEXT NOT NULL DEFAULT '[]',
    writing_angles TEXT NOT NULL DEFAULT '[]',
    confirmed_facts TEXT NOT NULL DEFAULT '[]',
    media_reports TEXT NOT NULL DEFAULT '[]',
    reasonable_inferences TEXT NOT NULL DEFAULT '[]',
    ai_opinions TEXT NOT NULL DEFAULT '[]',
    evidence_gap TEXT NOT NULL DEFAULT '',
    raw_response TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topic_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    news_id INTEGER REFERENCES news_items(id) ON DELETE SET NULL,
    related_news_ids TEXT NOT NULL DEFAULT '[]',
    reason TEXT NOT NULL DEFAULT '',
    core_facts TEXT NOT NULL DEFAULT '[]',
    chain_direction TEXT NOT NULL DEFAULT '',
    related_companies TEXT NOT NULL DEFAULT '[]',
    writing_angle TEXT NOT NULL DEFAULT '',
    verification_questions TEXT NOT NULL DEFAULT '[]',
    sources TEXT NOT NULL DEFAULT '[]',
    total_score REAL NOT NULL DEFAULT 0,
    recommendation_level TEXT NOT NULL DEFAULT '暂缓创作',
    recommend_bucket TEXT NOT NULL DEFAULT '',
    recommended_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    user_note TEXT NOT NULL DEFAULT '',
    score_is_manual INTEGER NOT NULL DEFAULT 0,
    sent_to_research_at TEXT NOT NULL DEFAULT '',
    generated_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS topic_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id INTEGER NOT NULL REFERENCES topic_candidates(id) ON DELETE CASCADE,
    hotspot_score REAL NOT NULL DEFAULT 0,
    relevance_score REAL NOT NULL DEFAULT 0,
    industry_value_score REAL NOT NULL DEFAULT 0,
    company_link_score REAL NOT NULL DEFAULT 0,
    reliability_score REAL NOT NULL DEFAULT 0,
    total_score REAL NOT NULL DEFAULT 0,
    reasons TEXT NOT NULL DEFAULT '{}',
    is_manual INTEGER NOT NULL DEFAULT 0,
    model TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_call_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    purpose TEXT NOT NULL,
    prompt_name TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    ok INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    prompt_chars INTEGER NOT NULL DEFAULT 0,
    response_chars INTEGER NOT NULL DEFAULT 0,
    response_excerpt TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_news_sources_enabled ON news_sources(enabled);
CREATE INDEX IF NOT EXISTS idx_news_fetched ON news_items(fetched_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_status ON news_items(status);
CREATE INDEX IF NOT EXISTS idx_news_category ON news_items(category);
CREATE INDEX IF NOT EXISTS idx_news_source ON news_items(source_id);
CREATE INDEX IF NOT EXISTS idx_news_analyzed ON news_items(is_analyzed);
CREATE INDEX IF NOT EXISTS idx_news_title_hash ON news_items(title_hash);
CREATE INDEX IF NOT EXISTS idx_analyses_news ON topic_analyses(news_id);
CREATE INDEX IF NOT EXISTS idx_topics_news ON topic_candidates(news_id);
CREATE INDEX IF NOT EXISTS idx_topics_date ON topic_candidates(recommended_date);
CREATE INDEX IF NOT EXISTS idx_topics_status ON topic_candidates(status);
CREATE INDEX IF NOT EXISTS idx_scores_topic ON topic_scores(topic_id);
CREATE INDEX IF NOT EXISTS idx_ai_logs_created ON ai_call_logs(created_at DESC);
"""

PHASE3_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id INTEGER REFERENCES topic_candidates(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    source_info TEXT NOT NULL DEFAULT '',
    related_news_ids TEXT NOT NULL DEFAULT '[]',
    research_theme TEXT NOT NULL DEFAULT '',
    keywords TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    user_note TEXT NOT NULL DEFAULT '',
    research_summary TEXT NOT NULL DEFAULT '',
    industry_chain TEXT NOT NULL DEFAULT '{}',
    open_questions TEXT NOT NULL DEFAULT '[]',
    research_risks TEXT NOT NULL DEFAULT '[]',
    research_gaps TEXT NOT NULL DEFAULT '',
    suggested_companies TEXT NOT NULL DEFAULT '[]',
    analysis_updated_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES research_tasks(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    source_grade TEXT NOT NULL DEFAULT 'C',
    url TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    collected_at TEXT NOT NULL,
    collection_method TEXT NOT NULL DEFAULT 'paste',
    news_id INTEGER REFERENCES news_items(id) ON DELETE SET NULL,
    content TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    key_facts TEXT NOT NULL DEFAULT '[]',
    companies TEXT NOT NULL DEFAULT '[]',
    industries TEXT NOT NULL DEFAULT '[]',
    related_data TEXT NOT NULL DEFAULT '[]',
    credibility_note TEXT NOT NULL DEFAULT '',
    confirmed_facts TEXT NOT NULL DEFAULT '[]',
    media_reports TEXT NOT NULL DEFAULT '[]',
    unverified_info TEXT NOT NULL DEFAULT '[]',
    reasonable_inferences TEXT NOT NULL DEFAULT '[]',
    author_opinions TEXT NOT NULL DEFAULT '[]',
    evidence_gap TEXT NOT NULL DEFAULT '',
    ai_analyzed INTEGER NOT NULL DEFAULT 0,
    ai_updated_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS research_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES research_tasks(id) ON DELETE CASCADE,
    source_id INTEGER REFERENCES research_sources(id) ON DELETE CASCADE,
    fact_type TEXT NOT NULL DEFAULT 'confirmed_fact',
    content TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    source_grade TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER REFERENCES research_tasks(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    stock_code TEXT NOT NULL DEFAULT '',
    exchange TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    main_business TEXT NOT NULL DEFAULT '',
    main_products TEXT NOT NULL DEFAULT '',
    main_customers TEXT NOT NULL DEFAULT '',
    chain_position TEXT NOT NULL DEFAULT '',
    website TEXT NOT NULL DEFAULT '',
    research_sources TEXT NOT NULL DEFAULT '[]',
    business_analysis TEXT NOT NULL DEFAULT '',
    business_segments TEXT NOT NULL DEFAULT '[]',
    hot_relation TEXT NOT NULL DEFAULT '',
    conclusion TEXT NOT NULL DEFAULT '',
    competitive_advantage TEXT NOT NULL DEFAULT '',
    risks TEXT NOT NULL DEFAULT '[]',
    verification_questions TEXT NOT NULL DEFAULT '[]',
    financial_analysis TEXT NOT NULL DEFAULT '',
    profile_ai_at TEXT NOT NULL DEFAULT '',
    financial_ai_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_financials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES company_profiles(id) ON DELETE CASCADE,
    report_period TEXT NOT NULL DEFAULT '',
    metric_name TEXT NOT NULL,
    value TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT '',
    yoy TEXT NOT NULL DEFAULT '',
    qoq TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    is_ai INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES company_profiles(id) ON DELETE CASCADE,
    announcement_type TEXT NOT NULL DEFAULT '其他',
    title TEXT NOT NULL,
    announced_at TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT '',
    contract_analysis TEXT NOT NULL DEFAULT '{}',
    key_points TEXT NOT NULL DEFAULT '[]',
    risks TEXT NOT NULL DEFAULT '[]',
    verification_questions TEXT NOT NULL DEFAULT '[]',
    ai_analysis TEXT NOT NULL DEFAULT '',
    ai_analyzed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_industry_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES research_tasks(id) ON DELETE CASCADE,
    company_id INTEGER NOT NULL REFERENCES company_profiles(id) ON DELETE CASCADE,
    why_related TEXT NOT NULL DEFAULT '',
    chain_segment TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL DEFAULT '',
    scale_importance TEXT NOT NULL DEFAULT '',
    uncertainties TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS writing_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER REFERENCES research_tasks(id) ON DELETE SET NULL,
    topic_id INTEGER REFERENCES topic_candidates(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    recommended_title TEXT NOT NULL DEFAULT '',
    title_options TEXT NOT NULL DEFAULT '[]',
    content TEXT NOT NULL DEFAULT '',
    core_viewpoint TEXT NOT NULL DEFAULT '',
    key_facts TEXT NOT NULL DEFAULT '[]',
    sources TEXT NOT NULL DEFAULT '[]',
    uncertainties TEXT NOT NULL DEFAULT '[]',
    interaction_question TEXT NOT NULL DEFAULT '',
    prep_answers TEXT NOT NULL DEFAULT '[]',
    version_style TEXT NOT NULL DEFAULT 'hotspot_view',
    target_length INTEGER NOT NULL DEFAULT 400,
    word_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS writing_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    draft_id INTEGER NOT NULL REFERENCES writing_drafts(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    core_viewpoint TEXT NOT NULL DEFAULT '',
    interaction_question TEXT NOT NULL DEFAULT '',
    change_type TEXT NOT NULL DEFAULT 'ai_generated',
    change_note TEXT NOT NULL DEFAULT '',
    snapshot TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_research_tasks_topic ON research_tasks(topic_id);
CREATE INDEX IF NOT EXISTS idx_research_tasks_status ON research_tasks(status);
CREATE INDEX IF NOT EXISTS idx_research_sources_task ON research_sources(task_id);
CREATE INDEX IF NOT EXISTS idx_research_facts_task ON research_facts(task_id);
CREATE INDEX IF NOT EXISTS idx_research_facts_source ON research_facts(source_id);
CREATE INDEX IF NOT EXISTS idx_companies_task ON company_profiles(task_id);
CREATE INDEX IF NOT EXISTS idx_financials_company ON company_financials(company_id);
CREATE INDEX IF NOT EXISTS idx_announcements_company ON company_announcements(company_id);
CREATE INDEX IF NOT EXISTS idx_industry_links_task ON company_industry_links(task_id);
CREATE INDEX IF NOT EXISTS idx_industry_links_company ON company_industry_links(company_id);
CREATE INDEX IF NOT EXISTS idx_writing_drafts_task ON writing_drafts(task_id);
CREATE INDEX IF NOT EXISTS idx_writing_versions_draft ON writing_versions(draft_id);
"""

# Finance Creator Pro 第一阶段新增核心数据表（13 张业务与 AI 基础设施表 + 路由与迁移记录表）
FCP_PHASE1_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    description TEXT NOT NULL DEFAULT '',
    applied_at TEXT NOT NULL
);

-- 1. hot_topics：财经热点标准表（严格区分事件发生时间、新闻发布时间、系统采集时间）
CREATE TABLE IF NOT EXISTS hot_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    news_item_id INTEGER REFERENCES news_items(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    event_time TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    collected_at TEXT NOT NULL,
    focus_sector TEXT NOT NULL DEFAULT '',
    industries TEXT NOT NULL DEFAULT '[]',
    industry_chains TEXT NOT NULL DEFAULT '[]',
    writing_angles TEXT NOT NULL DEFAULT '[]',
    importance_score REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 2. research_articles：爆款研究文章与本地文章素材索引表
CREATE TABLE IF NOT EXISTS research_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT '今日头条',
    source_url TEXT NOT NULL DEFAULT '',
    import_method TEXT NOT NULL DEFAULT 'paste',
    file_format TEXT NOT NULL DEFAULT 'txt',
    local_file_path TEXT NOT NULL DEFAULT '',
    raw_file_path TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    content_hash TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    collected_at TEXT NOT NULL,
    real_read_count INTEGER,
    real_like_count INTEGER,
    real_comment_count INTEGER,
    metrics_are_verified INTEGER NOT NULL DEFAULT 0,
    tags TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 3. article_analysis：爆款文章十维拆解分析表
CREATE TABLE IF NOT EXISTS article_analysis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id INTEGER NOT NULL REFERENCES research_articles(id) ON DELETE CASCADE,
    model_name TEXT NOT NULL DEFAULT '',
    title_attraction TEXT NOT NULL DEFAULT '',
    opening_design TEXT NOT NULL DEFAULT '',
    content_structure TEXT NOT NULL DEFAULT '',
    viewpoint_independence TEXT NOT NULL DEFAULT '',
    emotional_resonance TEXT NOT NULL DEFAULT '',
    industry_chain_depth TEXT NOT NULL DEFAULT '',
    information_increment TEXT NOT NULL DEFAULT '',
    ending_interaction TEXT NOT NULL DEFAULT '',
    expression_techniques TEXT NOT NULL DEFAULT '[]',
    improvements TEXT NOT NULL DEFAULT '[]',
    how_we_write_better TEXT NOT NULL DEFAULT '',
    overall_score REAL NOT NULL DEFAULT 0,
    raw_response TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 4. writing_projects：智能选题与创作项目表
CREATE TABLE IF NOT EXISTS writing_projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hot_topic_id INTEGER REFERENCES hot_topics(id) ON DELETE SET NULL,
    legacy_topic_id INTEGER REFERENCES topic_candidates(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    event_background TEXT NOT NULL DEFAULT '',
    topic_value TEXT NOT NULL DEFAULT '',
    reader_focus TEXT NOT NULL DEFAULT '',
    personal_viewpoint TEXT NOT NULL DEFAULT '',
    industry_chain_direction TEXT NOT NULL DEFAULT '',
    verifiable_data TEXT NOT NULL DEFAULT '[]',
    difficulty_level TEXT NOT NULL DEFAULT 'medium',
    competition_level TEXT NOT NULL DEFAULT 'medium',
    recommendation_reason TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL DEFAULT 0,
    score_basis TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'planned',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 5. writing_preferences：个人写作风格与账号定位偏好表
CREATE TABLE IF NOT EXISTS writing_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_name TEXT NOT NULL UNIQUE,
    account_positioning TEXT NOT NULL DEFAULT '',
    target_audience TEXT NOT NULL DEFAULT '',
    persona_tone TEXT NOT NULL DEFAULT '',
    writing_style TEXT NOT NULL DEFAULT '',
    preferred_sectors TEXT NOT NULL DEFAULT '[]',
    structure_template TEXT NOT NULL DEFAULT '',
    forbidden_phrases TEXT NOT NULL DEFAULT '[]',
    data_citation_rule TEXT NOT NULL DEFAULT '',
    ending_style TEXT NOT NULL DEFAULT '',
    custom_instructions TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 6. generated_articles：AI 写作中心生成文章表（五类微头条与深度文章）
CREATE TABLE IF NOT EXISTS generated_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES writing_projects(id) ON DELETE SET NULL,
    legacy_draft_id INTEGER REFERENCES writing_drafts(id) ON DELETE SET NULL,
    preference_id INTEGER REFERENCES writing_preferences(id) ON DELETE SET NULL,
    article_type TEXT NOT NULL DEFAULT 'viewpoint_micro',
    version_no INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL,
    title_candidates TEXT NOT NULL DEFAULT '[]',
    content TEXT NOT NULL DEFAULT '',
    core_viewpoint TEXT NOT NULL DEFAULT '',
    data_sources TEXT NOT NULL DEFAULT '[]',
    word_count INTEGER NOT NULL DEFAULT 0,
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    is_manual_edited INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 7. writing_examples：个人知识库优秀/不满意文章案例表
CREATE TABLE IF NOT EXISTS writing_examples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    preference_id INTEGER REFERENCES writing_preferences(id) ON DELETE SET NULL,
    example_type TEXT NOT NULL DEFAULT 'positive',
    article_type TEXT NOT NULL DEFAULT 'micro_headline',
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    source_info TEXT NOT NULL DEFAULT '',
    highlights_or_issues TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 8. revision_records：文章诊断报告与原稿/修改稿对照记录表（永不覆盖原稿）
CREATE TABLE IF NOT EXISTS revision_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER REFERENCES generated_articles(id) ON DELETE SET NULL,
    legacy_draft_id INTEGER REFERENCES writing_drafts(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    original_content TEXT NOT NULL DEFAULT '',
    revised_content TEXT NOT NULL DEFAULT '',
    diagnosis_report TEXT NOT NULL DEFAULT '{}',
    authenticity_check TEXT NOT NULL DEFAULT '',
    data_accuracy_check TEXT NOT NULL DEFAULT '',
    timeliness_check TEXT NOT NULL DEFAULT '',
    originality_risk TEXT NOT NULL DEFAULT '',
    user_feedback TEXT NOT NULL DEFAULT '',
    overall_score REAL NOT NULL DEFAULT 0,
    model_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'diagnosed',
    created_at TEXT NOT NULL
);

-- 9. publishing_metrics：发布后真实运营数据复盘表
CREATE TABLE IF NOT EXISTS publishing_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER REFERENCES generated_articles(id) ON DELETE SET NULL,
    legacy_article_id INTEGER REFERENCES articles(id) ON DELETE SET NULL,
    platform TEXT NOT NULL DEFAULT '今日头条',
    published_url TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    impressions INTEGER,
    reads INTEGER,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER,
    favorites INTEGER,
    followers_gained INTEGER,
    completion_rate REAL,
    review_notes TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 10. source_registry：公开信息源与研究渠道统一注册表
CREATE TABLE IF NOT EXISTS source_registry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    legacy_source_id INTEGER REFERENCES news_sources(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'rss',
    sector_focus TEXT NOT NULL DEFAULT '',
    access_method TEXT NOT NULL DEFAULT 'public_http',
    reliability_grade TEXT NOT NULL DEFAULT 'B',
    enabled INTEGER NOT NULL DEFAULT 1,
    fetch_interval_minutes INTEGER NOT NULL DEFAULT 60,
    last_fetched_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 11. ai_providers：多模型 AI 服务商配置表（严禁存储明文 API Key，仅存 secret_ref）
CREATE TABLE IF NOT EXISTS ai_providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    protocol TEXT NOT NULL DEFAULT 'openai_compatible',
    base_url TEXT NOT NULL,
    secret_ref TEXT NOT NULL,
    env_key_name TEXT NOT NULL DEFAULT '',
    extra_headers TEXT NOT NULL DEFAULT '{}',
    custom_config TEXT NOT NULL DEFAULT '{}',
    timeout_seconds REAL NOT NULL DEFAULT 60.0,
    max_retries INTEGER NOT NULL DEFAULT 2,
    enabled INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 12. ai_models：AI 模型与连接测试准入表（is_verified=1 方可视为可用）
CREATE TABLE IF NOT EXISTS ai_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id INTEGER NOT NULL REFERENCES ai_providers(id) ON DELETE CASCADE,
    model_name TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    context_window INTEGER NOT NULL DEFAULT 128000,
    max_output_tokens INTEGER NOT NULL DEFAULT 4096,
    input_price_per_1m REAL,
    output_price_per_1m REAL,
    currency TEXT NOT NULL DEFAULT 'USD',
    is_verified INTEGER NOT NULL DEFAULT 0,
    last_tested_at TEXT NOT NULL DEFAULT '',
    last_test_ok INTEGER NOT NULL DEFAULT 0,
    last_test_message TEXT NOT NULL DEFAULT '',
    last_latency_ms INTEGER NOT NULL DEFAULT 0,
    is_default INTEGER NOT NULL DEFAULT 0,
    is_fallback INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(provider_id, model_name)
);

-- 13. ai_usage_logs：AI 调用、Token 用量与可靠费用审计表（绝不含 API Key）
CREATE TABLE IF NOT EXISTS ai_usage_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id INTEGER REFERENCES ai_providers(id) ON DELETE SET NULL,
    model_id INTEGER REFERENCES ai_models(id) ON DELETE SET NULL,
    provider_name TEXT NOT NULL DEFAULT '',
    protocol TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    task_type TEXT NOT NULL DEFAULT 'general',
    prompt_name TEXT NOT NULL DEFAULT '',
    ok INTEGER NOT NULL DEFAULT 0,
    is_fallback_used INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    tokens_estimated INTEGER NOT NULL DEFAULT 0,
    estimated_cost REAL,
    currency TEXT NOT NULL DEFAULT 'USD',
    prompt_chars INTEGER NOT NULL DEFAULT 0,
    response_chars INTEGER NOT NULL DEFAULT 0,
    response_excerpt TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 任务级模型路由分配表
CREATE TABLE IF NOT EXISTS ai_task_routes (
    task_type TEXT PRIMARY KEY,
    model_id INTEGER REFERENCES ai_models(id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hot_topics_collected ON hot_topics(collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_hot_topics_sector ON hot_topics(focus_sector);
CREATE INDEX IF NOT EXISTS idx_research_articles_collected ON research_articles(collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_research_articles_hash ON research_articles(content_hash);
CREATE INDEX IF NOT EXISTS idx_article_analysis_article ON article_analysis(article_id);
CREATE INDEX IF NOT EXISTS idx_writing_projects_status ON writing_projects(status);
CREATE INDEX IF NOT EXISTS idx_generated_articles_project ON generated_articles(project_id);
CREATE INDEX IF NOT EXISTS idx_writing_preferences_active ON writing_preferences(is_active);
CREATE INDEX IF NOT EXISTS idx_writing_examples_pref ON writing_examples(preference_id);
CREATE INDEX IF NOT EXISTS idx_revision_records_article ON revision_records(generated_article_id);
CREATE INDEX IF NOT EXISTS idx_publishing_metrics_article ON publishing_metrics(generated_article_id);
CREATE INDEX IF NOT EXISTS idx_source_registry_enabled ON source_registry(enabled);
CREATE INDEX IF NOT EXISTS idx_ai_providers_enabled ON ai_providers(enabled);
CREATE INDEX IF NOT EXISTS idx_ai_models_provider ON ai_models(provider_id);
CREATE INDEX IF NOT EXISTS idx_ai_models_verified ON ai_models(is_verified);
CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_created ON ai_usage_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_task ON ai_usage_logs(task_type);
"""

FCP_CORE_TABLES = (
    "hot_topics",
    "research_articles",
    "article_analysis",
    "writing_projects",
    "generated_articles",
    "writing_preferences",
    "writing_examples",
    "revision_records",
    "publishing_metrics",
    "source_registry",
    "ai_providers",
    "ai_models",
    "ai_usage_logs",
)

RESERVED_AI_PROVIDERS = [
    {
        "name": "OpenAI 官方",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "secret_ref": "fcp_provider_openai",
        "env_key_name": "OPENAI_API_KEY",
        "enabled": 1,
        "notes": "预留 OpenAI 官方 Chat Completions 接口",
    },
    {
        "name": "Anthropic 官方",
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com",
        "secret_ref": "fcp_provider_anthropic",
        "env_key_name": "ANTHROPIC_API_KEY,ANTHROPIC_AUTH_TOKEN",
        "enabled": 1,
        "notes": "预留 Anthropic Messages API 官方接口",
    },
    {
        "name": "Google Gemini",
        "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "secret_ref": "fcp_provider_gemini",
        "env_key_name": "GEMINI_API_KEY,GOOGLE_API_KEY",
        "enabled": 1,
        "notes": "预留 Google Gemini Generative Language API",
    },
    {
        "name": "OpenAI 兼容接口",
        "protocol": "openai_compatible",
        "base_url": "https://api.deepseek.com/v1",
        "secret_ref": "fcp_provider_openai_compat",
        "env_key_name": "OPENAI_COMPAT_API_KEY,DEEPSEEK_API_KEY",
        "enabled": 1,
        "notes": "适用于 DeepSeek、硅基流动、通义千问、Ollama、vLLM 等兼容接口",
    },
    {
        "name": "自定义 API 服务",
        "protocol": "custom",
        "base_url": "http://localhost:8000/api/chat",
        "secret_ref": "fcp_provider_custom",
        "env_key_name": "CUSTOM_API_KEY",
        "enabled": 0,
        "notes": "支持自定义请求路径、认证头与响应 JSON 提取路径的私有服务",
    },
]

FCP_PHASE2_TABLES = (
    "industry_categories",
    "topic_analysis",
    "topic_article_relations",
    "research_tags",
    "user_feedback",
    "article_search_results",
    "source_fetch_logs",
)

FCP_PHASE2_SCHEMA = """
-- 热点雷达行业分类（可编辑）
CREATE TABLE IF NOT EXISTS industry_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    keywords TEXT NOT NULL DEFAULT '[]',
    sort_order INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    is_builtin INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0, 1)),
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 热点 AI 分析结果（多版本，不覆盖）
CREATE TABLE IF NOT EXISTS topic_analysis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hot_topic_id INTEGER NOT NULL REFERENCES hot_topics(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL DEFAULT 1,
    task_type TEXT NOT NULL DEFAULT 'hotspot_analysis',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'success', 'partial', 'failed')),
    error_message TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}',
    raw_response TEXT NOT NULL DEFAULT '',
    input_chars INTEGER NOT NULL DEFAULT 0,
    input_truncated INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'ai',
    started_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 热点与研究文章关联
CREATE TABLE IF NOT EXISTS topic_article_relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hot_topic_id INTEGER NOT NULL REFERENCES hot_topics(id) ON DELETE CASCADE,
    article_id INTEGER NOT NULL REFERENCES research_articles(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL DEFAULT 'related',
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (hot_topic_id, article_id)
);

-- 研究标签：行业 / 上市公司 / 关键词 / 主题，挂在热点或文章上
CREATE TABLE IF NOT EXISTS research_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('hot_topic', 'article')),
    entity_id INTEGER NOT NULL,
    tag_type TEXT NOT NULL CHECK (tag_type IN ('industry', 'company', 'keyword', 'theme')),
    tag_value TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (entity_type, entity_id, tag_type, tag_value)
);

-- 用户对 AI 分析结果的反馈
CREATE TABLE IF NOT EXISTS user_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL CHECK (target_type IN ('topic_analysis', 'article_analysis', 'generated_article', 'other')),
    target_id INTEGER NOT NULL DEFAULT 0,
    feedback_types TEXT NOT NULL DEFAULT '[]',
    comment TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章搜索结果（与正文获取分离，可无正文保存）
CREATE TABLE IF NOT EXISTS article_search_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_registry_id INTEGER REFERENCES source_registry(id) ON DELETE SET NULL,
    query TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL DEFAULT '',
    adapter_type TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    snippet TEXT NOT NULL DEFAULT '',
    site_name TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    searched_at TEXT NOT NULL,
    saved_article_id INTEGER REFERENCES research_articles(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'saved', 'ignored')),
    source TEXT NOT NULL DEFAULT 'search_api',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 信息源抓取/搜索日志
CREATE TABLE IF NOT EXISTS source_fetch_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_registry_id INTEGER REFERENCES source_registry(id) ON DELETE SET NULL,
    source_name TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT 'refresh' CHECK (action IN ('refresh', 'search', 'test', 'fetch_content')),
    query TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'failed', 'skipped')),
    items_found INTEGER NOT NULL DEFAULT 0,
    items_new INTEGER NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

# 对已有表的增列迁移（只加列，不删不改）：表名 -> [(列名, 列定义)]
FCP_PHASE2_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "hot_topics": [
        ("source_registry_id", "INTEGER REFERENCES source_registry(id) ON DELETE SET NULL"),
        ("source_category", "TEXT NOT NULL DEFAULT ''"),
        ("origin", "TEXT NOT NULL DEFAULT 'manual'"),
        ("keywords", "TEXT NOT NULL DEFAULT '[]'"),
        ("raw_content", "TEXT NOT NULL DEFAULT ''"),
        ("content_status", "TEXT NOT NULL DEFAULT 'not_fetched'"),
        ("fetch_error", "TEXT NOT NULL DEFAULT ''"),
        ("url_hash", "TEXT NOT NULL DEFAULT ''"),
        ("title_hash", "TEXT NOT NULL DEFAULT ''"),
        ("related_links", "TEXT NOT NULL DEFAULT '[]'"),
        ("is_favorite", "INTEGER NOT NULL DEFAULT 0"),
        ("is_read", "INTEGER NOT NULL DEFAULT 0"),
        ("is_user_added", "INTEGER NOT NULL DEFAULT 0"),
        ("is_analyzed", "INTEGER NOT NULL DEFAULT 0"),
        ("converted_topic_id", "INTEGER"),
        ("converted_at", "TEXT NOT NULL DEFAULT ''"),
        ("user_note", "TEXT NOT NULL DEFAULT ''"),
    ],
    "research_articles": [
        ("industry", "TEXT NOT NULL DEFAULT ''"),
        ("keywords", "TEXT NOT NULL DEFAULT '[]'"),
        ("is_favorite", "INTEGER NOT NULL DEFAULT 0"),
        ("content_status", "TEXT NOT NULL DEFAULT 'full'"),
        ("fetch_error", "TEXT NOT NULL DEFAULT ''"),
        ("search_result_id", "INTEGER"),
        ("last_analyzed_at", "TEXT NOT NULL DEFAULT ''"),
        ("analysis_count", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "article_analysis": [
        ("version_no", "INTEGER NOT NULL DEFAULT 1"),
        ("provider_name", "TEXT NOT NULL DEFAULT ''"),
        ("prompt_name", "TEXT NOT NULL DEFAULT ''"),
        ("prompt_version", "TEXT NOT NULL DEFAULT ''"),
        ("status", "TEXT NOT NULL DEFAULT 'success'"),
        ("error_message", "TEXT NOT NULL DEFAULT ''"),
        ("result_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("method_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("method_model_name", "TEXT NOT NULL DEFAULT ''"),
        ("originality_warnings", "TEXT NOT NULL DEFAULT '[]'"),
        ("input_chars", "INTEGER NOT NULL DEFAULT 0"),
        ("input_truncated", "INTEGER NOT NULL DEFAULT 0"),
        ("started_at", "TEXT NOT NULL DEFAULT ''"),
        ("finished_at", "TEXT NOT NULL DEFAULT ''"),
        ("updated_at", "TEXT NOT NULL DEFAULT ''"),
    ],
    "source_registry": [
        ("adapter_type", "TEXT NOT NULL DEFAULT ''"),
        ("source_category", "TEXT NOT NULL DEFAULT ''"),
        ("secret_ref", "TEXT NOT NULL DEFAULT ''"),
        ("config_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("default_industry", "TEXT NOT NULL DEFAULT ''"),
    ],
    "writing_examples": [
        ("article_id", "INTEGER REFERENCES research_articles(id) ON DELETE SET NULL"),
        ("source_url", "TEXT NOT NULL DEFAULT ''"),
        ("excellent_reason", "TEXT NOT NULL DEFAULT ''"),
        ("structure_notes", "TEXT NOT NULL DEFAULT ''"),
        ("expression_notes", "TEXT NOT NULL DEFAULT ''"),
        ("applicable_types", "TEXT NOT NULL DEFAULT '[]'"),
    ],
    "writing_preferences": [
        ("account_goals", "TEXT NOT NULL DEFAULT '[]'"),
        ("liked_styles", "TEXT NOT NULL DEFAULT ''"),
        ("disliked_styles", "TEXT NOT NULL DEFAULT ''"),
        ("common_structures", "TEXT NOT NULL DEFAULT ''"),
        ("title_preference", "TEXT NOT NULL DEFAULT ''"),
        ("opening_preference", "TEXT NOT NULL DEFAULT ''"),
    ],
}

FCP_PHASE2_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_hot_topics_published ON hot_topics(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_hot_topics_url_hash ON hot_topics(url_hash);
CREATE INDEX IF NOT EXISTS idx_hot_topics_title_hash ON hot_topics(title_hash);
CREATE INDEX IF NOT EXISTS idx_hot_topics_flags ON hot_topics(status, is_favorite, is_read);
CREATE INDEX IF NOT EXISTS idx_topic_analysis_topic ON topic_analysis(hot_topic_id, version_no DESC);
CREATE INDEX IF NOT EXISTS idx_topic_article_rel_article ON topic_article_relations(article_id);
CREATE INDEX IF NOT EXISTS idx_research_tags_entity ON research_tags(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_research_tags_value ON research_tags(tag_type, tag_value);
CREATE INDEX IF NOT EXISTS idx_user_feedback_target ON user_feedback(target_type, target_id);
CREATE INDEX IF NOT EXISTS idx_article_search_results_url ON article_search_results(url);
CREATE INDEX IF NOT EXISTS idx_article_search_results_searched ON article_search_results(searched_at DESC);
CREATE INDEX IF NOT EXISTS idx_source_fetch_logs_created ON source_fetch_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_research_articles_industry ON research_articles(industry);
CREATE INDEX IF NOT EXISTS idx_research_articles_favorite ON research_articles(is_favorite);
CREATE INDEX IF NOT EXISTS idx_article_analysis_version ON article_analysis(article_id, version_no DESC);
CREATE INDEX IF NOT EXISTS idx_industry_categories_order ON industry_categories(enabled, sort_order);
"""

DEFAULT_INDUSTRY_CATEGORIES: list[tuple[str, list[str]]] = [
    ("A股市场", ["A股", "沪指", "深成指", "创业板", "科创板", "北交所", "两市", "成交额", "涨停", "大盘", "沪深"]),
    ("半导体", ["半导体", "芯片", "晶圆", "光刻", "封测", "EDA", "集成电路", "制程", "刻蚀"]),
    ("AI与人工智能", ["人工智能", "AI", "大模型", "生成式", "智能体", "Agent", "AIGC", "多模态"]),
    ("AI算力", ["算力", "GPU", "数据中心", "智算", "服务器", "液冷", "英伟达", "昇腾", "AIDC"]),
    ("光通信与光模块", ["光模块", "光通信", "CPO", "硅光", "800G", "1.6T", "光芯片", "光纤"]),
    ("存储芯片", ["存储", "DRAM", "NAND", "HBM", "闪存", "内存", "SSD"]),
    ("机器人", ["机器人", "人形机器人", "具身智能", "减速器", "伺服", "灵巧手"]),
    ("商业航天", ["商业航天", "卫星", "火箭", "低轨", "星链", "航天", "低空经济"]),
    ("新能源", ["新能源", "光伏", "储能", "锂电", "风电", "氢能", "电池", "固态电池"]),
    ("医药与AI制药", ["医药", "创新药", "AI制药", "生物医药", "医疗器械", "集采", "CXO"]),
    ("汽车产业链", ["汽车", "新能源车", "智能驾驶", "自动驾驶", "整车", "零部件", "智驾"]),
    ("消费与宏观经济", ["消费", "CPI", "PPI", "GDP", "社零", "降息", "降准", "宏观", "社融", "出口"]),
    ("国家政策与产业政策", ["国务院", "发改委", "工信部", "政策", "规划", "指导意见", "实施意见", "印发", "证监会", "央行"]),
    ("上市公司公告", ["公告", "业绩预告", "年报", "季报", "回购", "增持", "减持", "中标", "定增", "分红"]),
    ("其他新兴产业", ["新兴产业", "量子", "脑机接口", "6G", "核聚变", "新材料"]),
]

# 搜索 API 信息源预置槽位：需要用户自行填写 API Key 并测试后才会启用
SEARCH_API_SOURCE_SLOTS = [
    {
        "name": "博查 Web Search API",
        "platform": "博查",
        "url": "https://api.bochaai.com/v1/web-search",
        "adapter_type": "bocha",
        "secret_ref": "fcp_search_bocha",
        "notes": "国内可用的网页搜索 API，需在博查开放平台申请 API Key（可能产生费用）",
    },
    {
        "name": "Tavily Search API",
        "platform": "Tavily",
        "url": "https://api.tavily.com/search",
        "adapter_type": "tavily",
        "secret_ref": "fcp_search_tavily",
        "notes": "支持 news 主题与天数过滤，需申请 API Key（有免费额度，超出收费）",
    },
    {
        "name": "Brave News Search API",
        "platform": "Brave",
        "url": "https://api.search.brave.com/res/v1/news/search",
        "adapter_type": "brave_news",
        "secret_ref": "fcp_search_brave",
        "notes": "新闻搜索接口，需申请 Subscription Token（可能产生费用）",
    },
]

FCP_PHASE3_TABLES = (
    "writing_sessions",
    "writing_materials",
    "writing_opinions",
    "article_outlines",
    "article_versions",
    "article_titles",
    "article_diagnostics",
    "fact_check_records",
    "writing_feedback",
    "writing_task_logs",
    "prompt_templates",
    "prompt_template_versions",
)

FCP_PHASE3_SCHEMA = """
-- 写作工作台会话状态（支持中途退出恢复、分步进度与中断标记）
CREATE TABLE IF NOT EXISTS writing_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES writing_projects(id) ON DELETE CASCADE,
    current_step TEXT NOT NULL DEFAULT 'setup',
    step_status TEXT NOT NULL DEFAULT 'idle' CHECK (step_status IN ('idle', 'running', 'done', 'failed', 'cancelled')),
    draft_buffer TEXT NOT NULL DEFAULT '',
    intermediate_json TEXT NOT NULL DEFAULT '{}',
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    last_error TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (project_id)
);

-- 创作项目素材表（严格区分事实素材 fact、观点启发素材 opinion、风格结构案例 style_case）
CREATE TABLE IF NOT EXISTS writing_materials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES writing_projects(id) ON DELETE CASCADE,
    material_role TEXT NOT NULL DEFAULT 'fact' CHECK (material_role IN ('fact', 'opinion', 'style_case')),
    source_type TEXT NOT NULL DEFAULT 'manual',
    ref_id INTEGER,
    title TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    reliability_grade TEXT NOT NULL DEFAULT 'B',
    summary TEXT NOT NULL DEFAULT '',
    content_excerpt TEXT NOT NULL DEFAULT '',
    full_content TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 观点引擎结果表（保存 7 项观点提炼 + 至少 5 个差异化观点方向 + 7 维加权评分与理由）
CREATE TABLE IF NOT EXISTS writing_opinions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES writing_projects(id) ON DELETE CASCADE,
    batch_no INTEGER NOT NULL DEFAULT 1,
    extraction_json TEXT NOT NULL DEFAULT '{}',
    direction_type TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    core_judgment TEXT NOT NULL DEFAULT '',
    fact_basis TEXT NOT NULL DEFAULT '',
    analysis_logic TEXT NOT NULL DEFAULT '',
    content_value TEXT NOT NULL DEFAULT '',
    to_verify TEXT NOT NULL DEFAULT '[]',
    scores_json TEXT NOT NULL DEFAULT '{}',
    weighted_score REAL NOT NULL DEFAULT 0,
    is_selected INTEGER NOT NULL DEFAULT 0 CHECK (is_selected IN (0, 1)),
    is_user_edited INTEGER NOT NULL DEFAULT 0 CHECK (is_user_edited IN (0, 1)),
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 文章大纲表（支持先生成大纲、用户修改确认后再生成正文）
CREATE TABLE IF NOT EXISTS article_outlines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES writing_projects(id) ON DELETE CASCADE,
    opinion_id INTEGER REFERENCES writing_opinions(id) ON DELETE SET NULL,
    version_no INTEGER NOT NULL DEFAULT 1,
    title_suggestion TEXT NOT NULL DEFAULT '',
    lead_idea TEXT NOT NULL DEFAULT '',
    target_length INTEGER NOT NULL DEFAULT 420,
    sections_json TEXT NOT NULL DEFAULT '[]',
    key_data_needed TEXT NOT NULL DEFAULT '[]',
    chain_points TEXT NOT NULL DEFAULT '[]',
    risk_points TEXT NOT NULL DEFAULT '[]',
    closing_idea TEXT NOT NULL DEFAULT '',
    is_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (is_confirmed IN (0, 1)),
    is_user_edited INTEGER NOT NULL DEFAULT 0 CHECK (is_user_edited IN (0, 1)),
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 生成文章多版本历史表（永不覆盖原稿与人工修改稿，记录修改前后内容）
CREATE TABLE IF NOT EXISTS article_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER NOT NULL REFERENCES generated_articles(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES writing_projects(id) ON DELETE SET NULL,
    version_no INTEGER NOT NULL DEFAULT 1,
    title TEXT NOT NULL DEFAULT '',
    lead_paragraph TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    core_viewpoint TEXT NOT NULL DEFAULT '',
    sections_json TEXT NOT NULL DEFAULT '[]',
    change_type TEXT NOT NULL DEFAULT 'ai_generated',
    optimization_action TEXT NOT NULL DEFAULT '',
    optimization_request TEXT NOT NULL DEFAULT '',
    before_content TEXT NOT NULL DEFAULT '',
    after_content TEXT NOT NULL DEFAULT '',
    change_note TEXT NOT NULL DEFAULT '',
    word_count INTEGER NOT NULL DEFAULT 0,
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 标题与开头备选表（>=5 类标题 + >=3 类切入开头 + 合规防标题党校验）
CREATE TABLE IF NOT EXISTS article_titles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES writing_projects(id) ON DELETE CASCADE,
    generated_article_id INTEGER REFERENCES generated_articles(id) ON DELETE CASCADE,
    item_kind TEXT NOT NULL DEFAULT 'title' CHECK (item_kind IN ('title', 'opening')),
    style_type TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    attraction_point TEXT NOT NULL DEFAULT '',
    applicable_style TEXT NOT NULL DEFAULT '',
    potential_issue TEXT NOT NULL DEFAULT '',
    compliance_warnings TEXT NOT NULL DEFAULT '[]',
    is_selected INTEGER NOT NULL DEFAULT 0 CHECK (is_selected IN (0, 1)),
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 文章质量诊断记录表（8 维加权评分 + 待核实事实分数封顶 + 反 AI 腔与原创检测）
CREATE TABLE IF NOT EXISTS article_diagnostics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER REFERENCES generated_articles(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES writing_projects(id) ON DELETE SET NULL,
    article_version_no INTEGER NOT NULL DEFAULT 1,
    title_snapshot TEXT NOT NULL DEFAULT '',
    content_snapshot TEXT NOT NULL DEFAULT '',
    overall_score REAL NOT NULL DEFAULT 0,
    dimension_scores_json TEXT NOT NULL DEFAULT '{}',
    fact_accuracy_capped INTEGER NOT NULL DEFAULT 0 CHECK (fact_accuracy_capped IN (0, 1)),
    strengths_json TEXT NOT NULL DEFAULT '[]',
    issues_json TEXT NOT NULL DEFAULT '[]',
    must_fix_json TEXT NOT NULL DEFAULT '[]',
    suggestions_json TEXT NOT NULL DEFAULT '[]',
    optional_directions_json TEXT NOT NULL DEFAULT '[]',
    ai_tone_hits_json TEXT NOT NULL DEFAULT '[]',
    originality_warnings_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 财经事实核查记录表（12 项核查 + 4 类状态标注 + 上市公司与投资合规校验）
CREATE TABLE IF NOT EXISTS fact_check_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER REFERENCES generated_articles(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES writing_projects(id) ON DELETE SET NULL,
    article_version_no INTEGER NOT NULL DEFAULT 1,
    title_snapshot TEXT NOT NULL DEFAULT '',
    content_snapshot TEXT NOT NULL DEFAULT '',
    realtime_available INTEGER NOT NULL DEFAULT 0 CHECK (realtime_available IN (0, 1)),
    realtime_notice TEXT NOT NULL DEFAULT '',
    overall_status TEXT NOT NULL DEFAULT 'pending',
    summary TEXT NOT NULL DEFAULT '',
    claims_json TEXT NOT NULL DEFAULT '[]',
    twelve_checks_json TEXT NOT NULL DEFAULT '[]',
    company_guard_warnings_json TEXT NOT NULL DEFAULT '[]',
    investment_compliance_warnings_json TEXT NOT NULL DEFAULT '[]',
    sourced_count INTEGER NOT NULL DEFAULT 0,
    need_verify_count INTEGER NOT NULL DEFAULT 0,
    unproven_count INTEGER NOT NULL DEFAULT 0,
    opinion_count INTEGER NOT NULL DEFAULT 0,
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 个人写作风格学习反馈表（10 类反馈入库，不未经同意覆盖全局偏好）
CREATE TABLE IF NOT EXISTS writing_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER REFERENCES generated_articles(id) ON DELETE CASCADE,
    project_id INTEGER REFERENCES writing_projects(id) ON DELETE SET NULL,
    article_type TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    feedback_tags_json TEXT NOT NULL DEFAULT '[]',
    is_satisfied INTEGER NOT NULL DEFAULT 0 CHECK (is_satisfied IN (0, 1)),
    comment TEXT NOT NULL DEFAULT '',
    learned_points_json TEXT NOT NULL DEFAULT '[]',
    applied_to_pref INTEGER NOT NULL DEFAULT 0 CHECK (applied_to_pref IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 写作分步任务追踪日志表（可追溯服务商、模型、Prompt版本、耗时、状态与失败原因）
CREATE TABLE IF NOT EXISTS writing_task_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES writing_projects(id) ON DELETE CASCADE,
    generated_article_id INTEGER REFERENCES generated_articles(id) ON DELETE SET NULL,
    step_name TEXT NOT NULL,
    task_type TEXT NOT NULL DEFAULT 'general',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'success', 'failed', 'cancelled')),
    retry_count INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    input_chars INTEGER NOT NULL DEFAULT 0,
    output_chars INTEGER NOT NULL DEFAULT 0,
    input_summary TEXT NOT NULL DEFAULT '',
    output_summary TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- 独立 Prompt 模板管理表
CREATE TABLE IF NOT EXISTS prompt_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    task_type TEXT NOT NULL DEFAULT 'general',
    current_version TEXT NOT NULL DEFAULT 'v1',
    version_no INTEGER NOT NULL DEFAULT 1,
    content TEXT NOT NULL,
    variables_json TEXT NOT NULL DEFAULT '[]',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    is_builtin INTEGER NOT NULL DEFAULT 1 CHECK (is_builtin IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Prompt 历史版本表（每次调整保留完整历史版本，支持一键回滚）
CREATE TABLE IF NOT EXISTS prompt_template_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    template_id INTEGER NOT NULL REFERENCES prompt_templates(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    version_no INTEGER NOT NULL DEFAULT 1,
    version_tag TEXT NOT NULL DEFAULT 'v1',
    content TEXT NOT NULL,
    change_note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'builtin',
    created_at TEXT NOT NULL
);
"""

FCP_PHASE3_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "writing_projects": [
        ("article_type", "TEXT NOT NULL DEFAULT 'viewpoint_micro'"),
        ("industry", "TEXT NOT NULL DEFAULT ''"),
        ("theme_input", "TEXT NOT NULL DEFAULT ''"),
        ("target_length", "INTEGER NOT NULL DEFAULT 420"),
        ("length_preset", "TEXT NOT NULL DEFAULT 'medium'"),
        ("style_notes", "TEXT NOT NULL DEFAULT ''"),
        ("related_article_ids", "TEXT NOT NULL DEFAULT '[]'"),
        ("selected_opinion_id", "INTEGER"),
        ("selected_outline_id", "INTEGER"),
        ("active_article_id", "INTEGER"),
        ("current_stage", "TEXT NOT NULL DEFAULT 'setup'"),
        ("stage_states", "TEXT NOT NULL DEFAULT '{}'"),
        ("notes", "TEXT NOT NULL DEFAULT ''"),
        ("is_archived", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "generated_articles": [
        ("industry", "TEXT NOT NULL DEFAULT ''"),
        ("hot_topic_id", "INTEGER REFERENCES hot_topics(id) ON DELETE SET NULL"),
        ("related_article_ids", "TEXT NOT NULL DEFAULT '[]'"),
        ("opinion_id", "INTEGER"),
        ("outline_id", "INTEGER"),
        ("variant_key", "TEXT NOT NULL DEFAULT 'main'"),
        ("variant_label", "TEXT NOT NULL DEFAULT ''"),
        ("lead_paragraph", "TEXT NOT NULL DEFAULT ''"),
        ("opening_candidates", "TEXT NOT NULL DEFAULT '[]'"),
        ("sections_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("comparison_dimensions", "TEXT NOT NULL DEFAULT '{}'"),
        ("material_snapshot", "TEXT NOT NULL DEFAULT '[]'"),
        ("prompt_name", "TEXT NOT NULL DEFAULT ''"),
        ("prompt_version", "TEXT NOT NULL DEFAULT ''"),
        ("is_favorite", "INTEGER NOT NULL DEFAULT 0"),
        ("publish_status", "TEXT NOT NULL DEFAULT 'draft'"),
        ("latest_version_no", "INTEGER NOT NULL DEFAULT 1"),
        ("latest_diagnosis_id", "INTEGER"),
        ("latest_fact_check_id", "INTEGER"),
        ("quality_score", "REAL"),
        ("fact_check_status", "TEXT NOT NULL DEFAULT ''"),
        ("notes", "TEXT NOT NULL DEFAULT ''"),
    ],
}

FCP_PHASE3_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_writing_projects_updated ON writing_projects(is_archived, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_writing_materials_project ON writing_materials(project_id, material_role, sort_order);
CREATE INDEX IF NOT EXISTS idx_writing_opinions_project ON writing_opinions(project_id, batch_no DESC, weighted_score DESC);
CREATE INDEX IF NOT EXISTS idx_article_outlines_project ON article_outlines(project_id, version_no DESC);
CREATE INDEX IF NOT EXISTS idx_article_versions_article ON article_versions(generated_article_id, version_no DESC);
CREATE INDEX IF NOT EXISTS idx_article_titles_article ON article_titles(generated_article_id, item_kind);
CREATE INDEX IF NOT EXISTS idx_article_titles_project ON article_titles(project_id, item_kind);
CREATE INDEX IF NOT EXISTS idx_article_diagnostics_article ON article_diagnostics(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_fact_check_records_article ON fact_check_records(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_writing_feedback_article ON writing_feedback(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_writing_task_logs_project ON writing_task_logs(project_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_generated_articles_filters ON generated_articles(publish_status, article_type, industry, is_favorite);
CREATE INDEX IF NOT EXISTS idx_prompt_template_versions_tpl ON prompt_template_versions(template_id, version_no DESC);
"""

# ==================== 第四阶段：质量诊断、原创性检测与发布前审核数据表 ====================

FCP_PHASE4_SCHEMA = """
CREATE TABLE IF NOT EXISTS article_quality_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER NOT NULL REFERENCES generated_articles(id) ON DELETE CASCADE,
    article_version_id INTEGER,
    article_version_no INTEGER NOT NULL DEFAULT 1,
    project_id INTEGER,
    article_type TEXT NOT NULL DEFAULT 'viewpoint_micro',
    report_scope TEXT NOT NULL DEFAULT 'full',
    title_snapshot TEXT NOT NULL DEFAULT '',
    content_snapshot TEXT NOT NULL DEFAULT '',
    overall_score REAL NOT NULL DEFAULT 0,
    confidence_score REAL NOT NULL DEFAULT 0.7,
    confidence_level TEXT NOT NULL DEFAULT 'medium',
    confidence_reason TEXT NOT NULL DEFAULT '',
    weights_json TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL DEFAULT '',
    top_issues_json TEXT NOT NULL DEFAULT '[]',
    strengths_json TEXT NOT NULL DEFAULT '[]',
    must_fix_json TEXT NOT NULL DEFAULT '[]',
    suggestions_json TEXT NOT NULL DEFAULT '[]',
    sub_reports_json TEXT NOT NULL DEFAULT '{}',
    fact_check_record_id INTEGER,
    originality_record_id INTEGER,
    logic_record_id INTEGER,
    expression_record_id INTEGER,
    rule_config_version INTEGER NOT NULL DEFAULT 1,
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'completed',
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_score_details (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL REFERENCES article_quality_reports(id) ON DELETE CASCADE,
    generated_article_id INTEGER NOT NULL,
    article_version_id INTEGER,
    dimension_key TEXT NOT NULL,
    dimension_label TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 0,
    max_score REAL NOT NULL DEFAULT 10,
    raw_score_100 REAL NOT NULL DEFAULT 0,
    basis TEXT NOT NULL DEFAULT '',
    issues_json TEXT NOT NULL DEFAULT '[]',
    suggestions_json TEXT NOT NULL DEFAULT '[]',
    status_tag TEXT NOT NULL DEFAULT '正常',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fact_check_record_id INTEGER NOT NULL REFERENCES fact_check_records(id) ON DELETE CASCADE,
    generated_article_id INTEGER,
    article_version_id INTEGER,
    claim_index INTEGER NOT NULL DEFAULT 1,
    paragraph_index INTEGER NOT NULL DEFAULT 1,
    statement TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '事实声明',
    status TEXT NOT NULL DEFAULT 'need_user_confirm',
    supporting_material TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    source_published_at TEXT NOT NULL DEFAULT '',
    conflict_detail TEXT NOT NULL DEFAULT '',
    modify_reason TEXT NOT NULL DEFAULT '',
    recommended_fix TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS originality_check_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER NOT NULL REFERENCES generated_articles(id) ON DELETE CASCADE,
    article_version_id INTEGER,
    article_version_no INTEGER NOT NULL DEFAULT 1,
    scope_mode TEXT NOT NULL DEFAULT 'local_only',
    scope_notice TEXT NOT NULL DEFAULT '',
    overall_risk_level TEXT NOT NULL DEFAULT 'low',
    compared_doc_count INTEGER NOT NULL DEFAULT 0,
    max_similarity_ratio REAL NOT NULL DEFAULT 0,
    over_reliance_doc_title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    confidence_score REAL NOT NULL DEFAULT 0.8,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS similarity_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    originality_record_id INTEGER NOT NULL REFERENCES originality_check_records(id) ON DELETE CASCADE,
    generated_article_id INTEGER NOT NULL,
    match_type TEXT NOT NULL DEFAULT 'exact_span',
    paragraph_index INTEGER NOT NULL DEFAULT 1,
    article_excerpt TEXT NOT NULL DEFAULT '',
    article_position TEXT NOT NULL DEFAULT '',
    ref_source_type TEXT NOT NULL DEFAULT '',
    ref_source_id INTEGER,
    ref_title TEXT NOT NULL DEFAULT '',
    ref_url TEXT NOT NULL DEFAULT '',
    ref_excerpt TEXT NOT NULL DEFAULT '',
    similarity_score REAL NOT NULL DEFAULT 0,
    risk_reason TEXT NOT NULL DEFAULT '',
    fix_suggestion TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS logic_check_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER NOT NULL REFERENCES generated_articles(id) ON DELETE CASCADE,
    article_version_id INTEGER,
    article_version_no INTEGER NOT NULL DEFAULT 1,
    logic_score REAL NOT NULL DEFAULT 0,
    readability_score REAL NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    issues_json TEXT NOT NULL DEFAULT '[]',
    finance_fallacies_json TEXT NOT NULL DEFAULT '[]',
    readability_metrics_json TEXT NOT NULL DEFAULT '{}',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    confidence_score REAL NOT NULL DEFAULT 0.8,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expression_check_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER NOT NULL REFERENCES generated_articles(id) ON DELETE CASCADE,
    article_version_id INTEGER,
    article_version_no INTEGER NOT NULL DEFAULT 1,
    naturalness_score REAL NOT NULL DEFAULT 0,
    style_risk_level TEXT NOT NULL DEFAULT 'low',
    disclaimer TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    ten_checks_json TEXT NOT NULL DEFAULT '{}',
    issues_json TEXT NOT NULL DEFAULT '[]',
    blacklist_hits_json TEXT NOT NULL DEFAULT '[]',
    replacements_json TEXT NOT NULL DEFAULT '[]',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    confidence_score REAL NOT NULL DEFAULT 0.8,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pre_publish_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER NOT NULL REFERENCES generated_articles(id) ON DELETE CASCADE,
    article_version_id INTEGER,
    article_version_no INTEGER NOT NULL DEFAULT 1,
    review_decision TEXT NOT NULL DEFAULT 'revise_before_publish',
    decision_reason TEXT NOT NULL DEFAULT '',
    major_blockers_json TEXT NOT NULL DEFAULT '[]',
    checklist_a_basic_json TEXT NOT NULL DEFAULT '{}',
    checklist_b_fact_json TEXT NOT NULL DEFAULT '{}',
    checklist_c_quality_json TEXT NOT NULL DEFAULT '{}',
    checklist_d_originality_json TEXT NOT NULL DEFAULT '{}',
    checklist_e_finance_risk_json TEXT NOT NULL DEFAULT '{}',
    manual_confirm_items_json TEXT NOT NULL DEFAULT '[]',
    quality_report_id INTEGER,
    fact_check_record_id INTEGER,
    originality_record_id INTEGER,
    user_final_status TEXT NOT NULL DEFAULT '',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    confidence_score REAL NOT NULL DEFAULT 0.8,
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS article_optimization_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER NOT NULL REFERENCES generated_articles(id) ON DELETE CASCADE,
    from_version_id INTEGER,
    to_version_id INTEGER,
    from_version_no INTEGER NOT NULL DEFAULT 1,
    to_version_no INTEGER NOT NULL DEFAULT 2,
    optimization_mode TEXT NOT NULL DEFAULT 'single_action',
    selected_actions_json TEXT NOT NULL DEFAULT '[]',
    selected_issues_json TEXT NOT NULL DEFAULT '[]',
    target_paragraph_index INTEGER,
    custom_requirement TEXT NOT NULL DEFAULT '',
    before_title TEXT NOT NULL DEFAULT '',
    after_title TEXT NOT NULL DEFAULT '',
    before_content TEXT NOT NULL DEFAULT '',
    after_content TEXT NOT NULL DEFAULT '',
    change_summary TEXT NOT NULL DEFAULT '',
    diff_summary_json TEXT NOT NULL DEFAULT '{}',
    provider_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    prompt_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'success',
    error_message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_rule_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_key TEXT NOT NULL UNIQUE,
    article_type TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    default_config_json TEXT NOT NULL DEFAULT '{}',
    is_enabled INTEGER NOT NULL DEFAULT 1,
    version_no INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_rule_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_key TEXT NOT NULL,
    version_no INTEGER NOT NULL DEFAULT 1,
    action_type TEXT NOT NULL DEFAULT 'update',
    before_json TEXT NOT NULL DEFAULT '{}',
    after_json TEXT NOT NULL DEFAULT '{}',
    change_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quality_feedback_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_article_id INTEGER,
    article_version_id INTEGER,
    report_id INTEGER,
    optimization_record_id INTEGER,
    feedback_type TEXT NOT NULL,
    target_module TEXT NOT NULL DEFAULT '',
    original_text TEXT NOT NULL DEFAULT '',
    revised_text TEXT NOT NULL DEFAULT '',
    valued_dimensions_json TEXT NOT NULL DEFAULT '[]',
    inaccurate_reason TEXT NOT NULL DEFAULT '',
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

FCP_PHASE4_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "generated_articles": [
        ("latest_quality_report_id", "INTEGER"),
        ("latest_pre_publish_id", "INTEGER"),
        ("source_origin", "TEXT NOT NULL DEFAULT 'studio'"),
        ("source_origin_id", "INTEGER"),
    ],
    "fact_check_records": [
        ("article_version_id", "INTEGER"),
        ("external_search_used", "INTEGER NOT NULL DEFAULT 0"),
        ("fifteen_checks_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("conflict_count", "INTEGER NOT NULL DEFAULT 0"),
        ("partial_count", "INTEGER NOT NULL DEFAULT 0"),
        ("outdated_count", "INTEGER NOT NULL DEFAULT 0"),
        ("confidence_score", "REAL NOT NULL DEFAULT 0.75"),
        ("error_message", "TEXT NOT NULL DEFAULT ''"),
    ],
}

FCP_PHASE4_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_quality_reports_article ON article_quality_reports(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_quality_score_details_report ON quality_score_details(report_id);
CREATE INDEX IF NOT EXISTS idx_fact_claims_record ON fact_claims(fact_check_record_id, claim_index ASC);
CREATE INDEX IF NOT EXISTS idx_originality_records_article ON originality_check_records(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_similarity_matches_record ON similarity_matches(originality_record_id, similarity_score DESC);
CREATE INDEX IF NOT EXISTS idx_logic_records_article ON logic_check_records(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_expression_records_article ON expression_check_records(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_pre_publish_article ON pre_publish_reviews(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_opt_records_article ON article_optimization_records(generated_article_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_quality_feedback_article ON quality_feedback_records(generated_article_id, id DESC);
"""

TOUTIAO_HOT_SCHEMA = """
CREATE TABLE IF NOT EXISTS toutiao_hot_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    rank INTEGER NOT NULL,
    cluster_id TEXT NOT NULL,
    title TEXT NOT NULL,
    hot_value INTEGER NOT NULL DEFAULT 0,
    categories TEXT NOT NULL DEFAULT '[]',
    label TEXT NOT NULL DEFAULT '',
    subfield TEXT NOT NULL DEFAULT '',
    kept INTEGER NOT NULL DEFAULT 0,
    drop_reason TEXT NOT NULL DEFAULT '',
    hot_topic_id INTEGER REFERENCES hot_topics(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_toutiao_hot_captured ON toutiao_hot_snapshots(captured_at DESC);
CREATE INDEX IF NOT EXISTS idx_toutiao_hot_cluster ON toutiao_hot_snapshots(cluster_id, captured_at DESC);
"""

TOUTIAO_VIRAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS toutiao_viral_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL UNIQUE,
    post_type TEXT NOT NULL DEFAULT 'micro',
    source_channel TEXT NOT NULL DEFAULT 'finance_feed',
    hot_cluster_id TEXT NOT NULL DEFAULT '',
    hot_topic_title TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    content_status TEXT NOT NULL DEFAULT 'missing',
    author TEXT NOT NULL DEFAULT '',
    author_verified TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    read_count INTEGER NOT NULL DEFAULT 0,
    digg_count INTEGER NOT NULL DEFAULT 0,
    repin_count INTEGER NOT NULL DEFAULT 0,
    comment_count INTEGER NOT NULL DEFAULT 0,
    share_count INTEGER NOT NULL DEFAULT 0,
    engagement_score REAL NOT NULL DEFAULT 0.0,
    engagement_rate REAL NOT NULL DEFAULT 0.0,
    subfield TEXT NOT NULL DEFAULT '',
    kept INTEGER NOT NULL DEFAULT 1,
    drop_reason TEXT NOT NULL DEFAULT '',
    analysis_json TEXT NOT NULL DEFAULT '',
    analyzed_at TEXT NOT NULL DEFAULT '',
    research_article_id INTEGER REFERENCES research_articles(id) ON DELETE SET NULL,
    first_captured_at TEXT NOT NULL,
    last_captured_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_toutiao_viral_kept_score ON toutiao_viral_posts(kept, engagement_score DESC);
CREATE INDEX IF NOT EXISTS idx_toutiao_viral_captured ON toutiao_viral_posts(last_captured_at DESC);

CREATE TABLE IF NOT EXISTS writing_evolution_playbooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_no INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    rules_json TEXT NOT NULL DEFAULT '[]',
    rhythm_guide TEXT NOT NULL DEFAULT '',
    measured_stats_json TEXT NOT NULL DEFAULT '{}',
    avoid_patterns_json TEXT NOT NULL DEFAULT '[]',
    source_post_ids TEXT NOT NULL DEFAULT '[]',
    sample_count INTEGER NOT NULL DEFAULT 0,
    model_name TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    user_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    activated_at TEXT NOT NULL DEFAULT '',
    track_mode TEXT NOT NULL DEFAULT 'mixed',
    article_rules_json TEXT NOT NULL DEFAULT '[]',
    article_rhythm_guide TEXT NOT NULL DEFAULT '',
    article_measured_stats_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_evolution_playbooks_status ON writing_evolution_playbooks(status, version_no DESC);
"""

# 进化卡按体裁分轨（微头条轨沿用 rules_json 等原字段；文章轨用 article_* 字段；旧卡 track_mode='mixed'）
VIRAL_PLAYBOOK_TRACK_COLUMNS: list[tuple[str, str]] = [
    ("track_mode", "TEXT NOT NULL DEFAULT 'mixed'"),
    ("article_rules_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("article_rhythm_guide", "TEXT NOT NULL DEFAULT ''"),
    ("article_measured_stats_json", "TEXT NOT NULL DEFAULT '{}'"),
]

SCHEMA = (
    PHASE1_SCHEMA
    + PHASE2_SCHEMA
    + PHASE3_SCHEMA
    + FCP_PHASE1_SCHEMA
    + FCP_PHASE2_SCHEMA
    + FCP_PHASE3_SCHEMA
    + FCP_PHASE4_SCHEMA
    + TOUTIAO_HOT_SCHEMA
    + TOUTIAO_VIRAL_SCHEMA
)


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


@contextmanager
def connect(db_path: Path | str | None = None, *, foreign_keys: bool = False) -> Iterator[sqlite3.Connection]:
    path = Path(db_path) if db_path else config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    if foreign_keys:
        conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _seed_defaults(conn: sqlite3.Connection) -> None:
    for order, name in enumerate(NEWS_CATEGORIES):
        conn.execute(
            "INSERT OR IGNORE INTO news_categories (name, sort_order) VALUES (?, ?)",
            (name, order),
        )
    seeded = conn.execute("SELECT value FROM app_meta WHERE key = 'phase2_sources_seeded'").fetchone()
    if seeded is None:
        now = now_str()
        for source in DEFAULT_SOURCES:
            conn.execute(
                "INSERT INTO news_sources (name, url, source_type, site_category, enabled, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 1, ?, ?)",
                (source["name"], source["url"], source["source_type"], source["site_category"], now, now),
            )
        conn.execute(
            "INSERT INTO app_meta (key, value) VALUES ('phase2_sources_seeded', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (now,),
        )

    fcp_seeded = conn.execute("SELECT value FROM app_meta WHERE key = 'fcp_phase1_seeded'").fetchone()
    if fcp_seeded is None:
        now = now_str()
        # 1. 预留五大类 AI 服务商配置槽位
        for item in RESERVED_AI_PROVIDERS:
            conn.execute(
                "INSERT OR IGNORE INTO ai_providers "
                "(name, protocol, base_url, secret_ref, env_key_name, enabled, notes, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item["name"],
                    item["protocol"],
                    item["base_url"],
                    item["secret_ref"],
                    item["env_key_name"],
                    item["enabled"],
                    item["notes"],
                    now,
                    now,
                ),
            )
        # 2. 如果旧版 settings 表中已存在自定义 API Base URL，自动同步一个兼容条目（不修改原 settings）
        legacy_url_row = conn.execute("SELECT value FROM settings WHERE key = 'api_base_url'").fetchone()
        legacy_model_row = conn.execute("SELECT value FROM settings WHERE key = 'api_model'").fetchone()
        legacy_url = str(legacy_url_row["value"]).strip() if legacy_url_row else ""
        legacy_model = str(legacy_model_row["value"]).strip() if legacy_model_row else ""
        if legacy_url:
            cur = conn.execute(
                "INSERT OR IGNORE INTO ai_providers "
                "(name, protocol, base_url, secret_ref, env_key_name, enabled, notes, created_at, updated_at) "
                "VALUES (?, 'anthropic', ?, 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_AUTH_TOKEN,ANTHROPIC_API_KEY', 1, "
                "'从原有系统设置自动同步（完成连接测试后即可设为可用默认模型）', ?, ?)",
                ("原有已配置服务（兼容迁移）", legacy_url, now, now),
            )
            prov_row = conn.execute(
                "SELECT id FROM ai_providers WHERE name = ?", ("原有已配置服务（兼容迁移）",)
            ).fetchone()
            if prov_row and legacy_model:
                conn.execute(
                    "INSERT OR IGNORE INTO ai_models "
                    "(provider_id, model_name, display_name, is_verified, enabled, created_at, updated_at) "
                    "VALUES (?, ?, ?, 0, 1, ?, ?)",
                    (int(prov_row["id"]), legacy_model, f"{legacy_model}（待测试验证）", now, now),
                )

        # 3. 同步现有 news_sources 到统一 source_registry（非破坏性）
        existing_sources = conn.execute("SELECT * FROM news_sources").fetchall()
        for src_row in existing_sources:
            already = conn.execute(
                "SELECT 1 FROM source_registry WHERE legacy_source_id = ?", (src_row["id"],)
            ).fetchone()
            if not already:
                conn.execute(
                    "INSERT INTO source_registry "
                    "(legacy_source_id, name, platform, url, source_type, sector_focus, enabled, "
                    "last_fetched_at, last_status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, '综合财经', ?, ?, ?, ?, ?)",
                    (
                        src_row["id"],
                        src_row["name"],
                        src_row["site_category"],
                        src_row["url"],
                        src_row["source_type"],
                        src_row["enabled"],
                        src_row["last_fetched_at"],
                        src_row["last_status"],
                        now,
                        now,
                    ),
                )

        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
            ("fcp_phase1_v1", "Initialize 13 Finance Creator Pro core tables and multi-provider AI architecture", now),
        )
        conn.execute(
            "INSERT INTO app_meta (key, value) VALUES ('fcp_phase1_seeded', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (now,),
        )


def backup_database(db_path: Path | str | None = None, reason: str = "migration") -> Path | None:
    """使用 SQLite 在线备份 API 备份数据库；数据库不存在或为空时返回 None。"""
    path = Path(db_path) if db_path else config.DB_PATH
    if not path.exists() or path.stat().st_size == 0:
        return None
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"{path.stem}_before_{reason}_{stamp}.db"
    counter = 1
    while dest.exists():
        dest = backup_dir / f"{path.stem}_before_{reason}_{stamp}_{counter}.db"
        counter += 1
    src = sqlite3.connect(path)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dest


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: list[tuple[str, str]]) -> list[str]:
    """只增不删：列不存在时 ALTER TABLE ADD COLUMN，返回新增的列名。"""
    existing = table_columns(conn, table)
    added = []
    for name, ddl in columns:
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            added.append(name)
    return added


def _needs_fcp_phase2_columns(conn: sqlite3.Connection) -> bool:
    for table, columns in FCP_PHASE2_COLUMNS.items():
        if not _table_exists(conn, table):
            continue
        existing = table_columns(conn, table)
        if any(name not in existing for name, _ in columns):
            return True
    return False


def _apply_fcp_phase2(conn: sqlite3.Connection) -> None:
    for table, columns in FCP_PHASE2_COLUMNS.items():
        _ensure_columns(conn, table, columns)
    conn.executescript(FCP_PHASE2_INDEXES)


def _seed_fcp_phase2(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT value FROM app_meta WHERE key = 'fcp_phase2_seeded'").fetchone() is not None:
        return
    now = now_str()
    for order, (name, keywords) in enumerate(DEFAULT_INDUSTRY_CATEGORIES):
        conn.execute(
            "INSERT OR IGNORE INTO industry_categories "
            "(name, keywords, sort_order, enabled, is_builtin, source, created_at, updated_at) "
            "VALUES (?, ?, ?, 1, 1, 'builtin', ?, ?)",
            (name, json.dumps(keywords, ensure_ascii=False), order, now, now),
        )
    # 已有来源补齐适配器类型与分类（只填空值，不覆盖用户配置）
    conn.execute("UPDATE source_registry SET adapter_type = source_type WHERE adapter_type = ''")
    conn.execute(
        "UPDATE source_registry SET source_category = '财经媒体公开资讯' WHERE source_category = ''"
    )
    for slot in SEARCH_API_SOURCE_SLOTS:
        exists = conn.execute(
            "SELECT 1 FROM source_registry WHERE adapter_type = ?", (slot["adapter_type"],)
        ).fetchone()
        if exists:
            continue
        conn.execute(
            "INSERT INTO source_registry (name, platform, url, source_type, sector_focus, access_method, "
            "reliability_grade, enabled, adapter_type, source_category, secret_ref, notes, last_status, "
            "created_at, updated_at) VALUES (?, ?, ?, 'search_api', '综合财经', 'api_key', 'B', 0, ?, "
            "'财经新闻搜索', ?, ?, '未配置 API Key', ?, ?)",
            (slot["name"], slot["platform"], slot["url"], slot["adapter_type"], slot["secret_ref"], slot["notes"], now, now),
        )
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
        ("fcp_phase2_v1", "Hotspot radar, article research center, knowledge base and research relations", now),
    )
    conn.execute(
        "INSERT INTO app_meta (key, value) VALUES ('fcp_phase2_seeded', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (now,),
    )


def _needs_fcp_phase3_columns(conn: sqlite3.Connection) -> bool:
    for table, columns in FCP_PHASE3_COLUMNS.items():
        if not _table_exists(conn, table):
            continue
        existing = table_columns(conn, table)
        if any(name not in existing for name, _ in columns):
            return True
    return False


def _apply_fcp_phase3(conn: sqlite3.Connection) -> None:
    for table, columns in FCP_PHASE3_COLUMNS.items():
        _ensure_columns(conn, table, columns)
    conn.executescript(FCP_PHASE3_INDEXES)


def _seed_fcp_phase3(conn: sqlite3.Connection) -> None:
    # 每次幂等同步新增的内置 Prompt 模板（已存在的模板绝不覆盖用户修改）
    from finance_workbench.models import prompts_repo

    prompts_repo.seed_builtin_prompts_conn(conn)
    if conn.execute("SELECT value FROM app_meta WHERE key = 'fcp_phase3_seeded'").fetchone() is not None:
        return
    now = now_str()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
        (
            "fcp_phase3_v1",
            "AI writing workbench, opinion engine, fact check, quality diagnosis, works center and prompt manager",
            now,
        ),
    )
    conn.execute(
        "INSERT INTO app_meta (key, value) VALUES ('fcp_phase3_seeded', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (now,),
    )


def _needs_fcp_phase4_columns(conn: sqlite3.Connection) -> bool:
    for table, columns in FCP_PHASE4_COLUMNS.items():
        if not _table_exists(conn, table):
            continue
        existing = table_columns(conn, table)
        if any(name not in existing for name, _ in columns):
            return True
    return False


def _apply_fcp_phase4(conn: sqlite3.Connection) -> None:
    for table, columns in FCP_PHASE4_COLUMNS.items():
        _ensure_columns(conn, table, columns)
    conn.executescript(FCP_PHASE4_INDEXES)


def _seed_fcp_phase4(conn: sqlite3.Connection) -> None:
    from finance_workbench.models import prompts_repo, quality_repo

    prompts_repo.seed_builtin_prompts_conn(conn)
    quality_repo.seed_default_quality_rules_conn(conn)
    if conn.execute("SELECT value FROM app_meta WHERE key = 'fcp_phase4_seeded'").fetchone() is not None:
        return
    now = now_str()
    conn.execute(
        "INSERT OR IGNORE INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
        (
            "fcp_phase4_v1",
            "Quality diagnosis engine, 15-item fact check, originality risk, pre-publish review and rule configs",
            now,
        ),
    )
    conn.execute(
        "INSERT INTO app_meta (key, value) VALUES ('fcp_phase4_seeded', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (now,),
    )


def init_db(db_path: Path | str | None = None) -> Path | None:
    """初始化/升级数据库。升级前自动备份旧库；返回本次备份文件路径（无需备份时返回 None）。"""
    path = Path(db_path) if db_path else config.DB_PATH
    backup_path: Path | None = None
    if path.exists() and path.stat().st_size > 0:
        conn = sqlite3.connect(path)
        try:
            needs_phase3 = not _table_exists(conn, "research_tasks")
            needs_fcp_phase1 = not _table_exists(conn, "ai_providers")
            needs_fcp_phase2 = not _table_exists(conn, "topic_analysis") or _needs_fcp_phase2_columns(conn)
            needs_fcp_phase3 = not _table_exists(conn, "writing_sessions") or _needs_fcp_phase3_columns(conn)
            needs_fcp_phase4 = not _table_exists(conn, "article_quality_reports") or _needs_fcp_phase4_columns(conn)
        finally:
            conn.close()
        if needs_phase3:
            backup_path = backup_database(path, reason="phase3")
        elif needs_fcp_phase1:
            backup_path = backup_database(path, reason="fcp_phase1")
        elif needs_fcp_phase2:
            backup_path = backup_database(path, reason="fcp_phase2")
        elif needs_fcp_phase3:
            backup_path = backup_database(path, reason="fcp_phase3")
        elif needs_fcp_phase4:
            backup_path = backup_database(path, reason="fcp_phase4")
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        _apply_fcp_phase2(conn)
        _apply_fcp_phase3(conn)
        _apply_fcp_phase4(conn)
        _ensure_columns(conn, "writing_evolution_playbooks", VIRAL_PLAYBOOK_TRACK_COLUMNS)
        _seed_defaults(conn)
        _seed_fcp_phase2(conn)
        _seed_fcp_phase3(conn)
        _seed_fcp_phase4(conn)
    return backup_path
