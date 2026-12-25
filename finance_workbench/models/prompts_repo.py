"""独立 Prompt 管理仓储层：支持版本控制、启停切换、历史回溯与内置文件同步。"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from finance_workbench import config, db


class PromptRepoError(ValueError):
    """Prompt 模板管理业务异常。"""


# 阶段四 13 个标准诊断与优化 Prompt 常量映射（供业务代码与文档统一引用）
PROMPT_CONSTANTS: dict[str, str] = {
    "QUALITY_SCORE_PROMPT": "p4_quality_score",
    "FACT_CHECK_PROMPT": "p4_fact_check",
    "OPINION_CHECK_PROMPT": "p4_opinion_check",
    "INFORMATION_GAIN_PROMPT": "p4_information_gain",
    "INDUSTRY_CHAIN_CHECK_PROMPT": "p4_industry_chain_check",
    "TITLE_REVIEW_PROMPT": "p4_title_review",
    "OPENING_REVIEW_PROMPT": "p4_opening_review",
    "AI_STYLE_CHECK_PROMPT": "p4_ai_style_check",
    "ORIGINALITY_RISK_PROMPT": "p4_originality_risk",
    "LOGIC_CHECK_PROMPT": "p4_logic_check",
    "EMPATHY_CHECK_PROMPT": "p4_empathy_check",
    "PRE_PUBLISH_REVIEW_PROMPT": "p4_pre_publish_review",
    "ARTICLE_OPTIMIZATION_PROMPT": "p4_article_optimization",
}

# (title, purpose 说明, 适用模型任务路由键)
BUILTIN_PROMPT_SPECS: dict[str, tuple[str, str, str]] = {
    # 第四阶段：质量诊断、原创性检查与发布前审核（13套独立Prompt）
    "p4_quality_score": ("阶段四：9维综合质量评分", "按五体裁动态权重执行100分制9维内部辅助评分与依据建议输出", "article_quality_check"),
    "p4_fact_check": ("阶段四：15项财经事实核查", "提取全部事实声明并按7类状态、15项范围及来源冲突进行核查", "fact_check_assist"),
    "p4_opinion_check": ("阶段四：观点独立性诊断", "执行7项观点检查与去新闻背景残留度测试，补充3个理性新方向", "article_quality_check"),
    "p4_information_gain": ("阶段四：信息增量诊断", "执行9项增量检查并识别只堆砌财经术语不解释实质的伪深度", "article_quality_check"),
    "p4_industry_chain_check": ("阶段四：产业链分析专项诊断", "执行10项上下游与瓶颈检查，甄别行业增长与上市公司主营关联", "article_quality_check"),
    "p4_title_review": ("阶段四：标题质量诊断与5备选", "执行10项标题检查、当前标题打分与5个合规优化标题生成", "title_optimization"),
    "p4_opening_review": ("阶段四：开头吸引力诊断与3备选", "执行6项首段切入检查并生成事件/观点/反差共情3类替代开头", "title_optimization"),
    "p4_ai_style_check": ("阶段四：AI腔与模板化表达检查", "执行10项模板化风格排查，结合个人黑名单给出自然替代表达", "expression_optimization"),
    "p4_originality_risk": ("阶段四：原创性与相似风险分析", "结合本地5类资料库比对结果排查换词改写、结构照搬与单篇依赖", "originality_risk_analysis"),
    "p4_logic_check": ("阶段四：逻辑严密性与可读性诊断", "排查逻辑跳步与6大常见财经谬误并提供问题段落重写示范", "logic_analysis"),
    "p4_empathy_check": ("阶段四：共情与读者价值诊断", "检查生活切入点、反煽情鸡汤与反焦虑表达，给出共鸣优化建议", "article_quality_check"),
    "p4_pre_publish_review": ("阶段四：发布前A-E终审评估", "汇总基础/事实/质量/原创/财经合规五维清单给出三级审核建议", "article_quality_check"),
    "p4_article_optimization": ("阶段四：15项定向质量修复优化", "按全自动/仅事实/仅观点/勾选问题/指定段落执行改稿并留存新版本", "expression_optimization"),
    "p5_editor_review": ("一键出稿：主编复核与润色", "按头条优质观点标准犀利复核初稿，并在不改事实的前提下去模板化润色", "editor_review"),
    "p5_viral_evolution": ("爆款进化：高互动样本规律提炼", "分析近期头条财经高赞高藏高评微头条与文章，提炼可复用写法进化卡供人工审核采纳", "writing_method_summary"),
    # 第三阶段：AI 写作中心提示词
    "p3_hotspot_understanding": ("热点理解", "梳理财经热点事件脉络、表层叙事、易忽略细节与待核实边界", "opinion_analysis"),
    "p3_material_synthesis": ("素材整合", "区分事实素材、观点启发素材与参考案例结构技巧，汇总可用弹药", "opinion_analysis"),
    "p3_opinion_extraction": ("观点提炼与多角度生成", "完成 7 项深度提炼并生成至少 5 个差异化独立观点方向", "opinion_analysis"),
    "p3_opinion_scoring": ("观点质量评价", "按 7 维权重（独立性/事实/增量/逻辑/共鸣/产业/讨论）对候选观点评分", "opinion_analysis"),
    "p3_article_outline": ("文章结构与大纲生成", "根据已确认观点、体裁策略与目标字数生成可编辑大纲", "deep_article_writing"),
    "p3_micro_headline_write": ("微头条分体裁与多版本生成", "按四大微头条策略生成单版本或 A/B/C 三风格对比版本", "micro_headline_writing"),
    "p3_deep_article_write": ("财经深度文章生成", "按确认大纲生成深度长文、续写或局部章节重写", "deep_article_writing"),
    "p3_title_generation": ("五类标题生成与防夸大", "生成观点/悬念/信息差/产业分析/情绪共鸣五类标题并说明利弊", "title_optimization"),
    "p3_opening_generation": ("三类切入开头优化", "生成事件切入、观点切入、反差或共情切入三类紧凑开头", "title_optimization"),
    "p3_article_optimizer": ("14项AI文章单项优化器", "执行观点强化、信息增量、产业链、降AI腔等 14 类单项改稿并保留原稿", "micro_headline_writing"),
    "p3_fact_check": ("12项财经事实与合规核查", "对照关联素材执行 12 项核查与四类事实状态标注，拦截公司编造与荐股", "fact_check_assist"),
    "p3_article_diagnosis": ("8维文章质量诊断", "执行 8 维加权诊断（含无来源事实分封顶）并输出必改与建议清单", "article_quality_check"),
    # 兼容纳入第一、二阶段已有提示词，便于统一查看与调优
    "hot_topic_interpretation": ("热点雷达：新闻解读", "热点雷达第一步事件拆解与四类事实核查", "news_interpretation"),
    "hot_topic_value_angles": ("热点雷达：价值与写作角度", "热点雷达第二步财经价值、创作价值与三类写作角度", "hotspot_analysis"),
    "article_structure_analysis": ("爆款拆解：A–G 结构分析", "爆款文章研究中心第一步结构拆解", "article_structure_analysis"),
    "article_writing_method": ("爆款拆解：写作方法总结", "爆款文章研究中心第二步原创方法与方向提炼", "writing_method_summary"),
    "micro_headline_writing": ("经典微头条草稿生成", "原有研究任务驱动微头条生成模板", "micro_headline_writing"),
    "micro_headline_rewrite": ("经典微头条改写预览", "原有微头条润色/扩写/精简预览模板", "micro_headline_writing"),
    "hotspot_analysis": ("经典新闻快讯分析", "原有新闻采集快讯分析模板", "hotspot_analysis"),
    "topic_recommendation": ("智能选题推荐", "基于热点生成候选选题", "hotspot_analysis"),
    "topic_scoring": ("智能选题评分", "候选选题多维评分", "hotspot_analysis"),
    "research_collection": ("资料研究：要点提取", "研究任务资料要点提取", "viral_article_analysis"),
    "research_analysis": ("资料研究：综合汇总", "研究任务产业链与事实综合汇总", "viral_article_analysis"),
    "company_profile": ("上市公司：业务画像", "整理上市公司主营业务与竞争要素", "deep_article_writing"),
    "company_financial_analysis": ("上市公司：财务整理", "整理上市公司公开财务指标", "deep_article_writing"),
    "company_announcement_analysis": ("上市公司：公告解读", "解读重大合同、中标与公告事项", "deep_article_writing"),
    "industry_chain_analysis": ("产业链专题梳理", "梳理行业上下游传导环节", "deep_article_writing"),
}

_VAR_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_]{2,64}$")


def extract_variables(content: str) -> list[str]:
    seen: list[str] = []
    for match in _VAR_PATTERN.finditer(content or ""):
        var = match.group(1)
        if var not in seen:
            seen.append(var)
    return seen


def extract_header_version(content: str) -> str:
    first = (content or "").lstrip().split("\n", 1)[0]
    marker = "prompt_version:"
    if first.startswith("<!--") and marker in first:
        ver = first.split(marker, 1)[1].replace("-->", "").strip()
        if ver:
            return ver
    return "v1"


def _hydrate(row: Any) -> dict:
    item = dict(row)
    try:
        vars_parsed = json.loads(item.get("variables_json") or "[]")
        item["variables"] = vars_parsed if isinstance(vars_parsed, list) else []
    except (TypeError, ValueError):
        item["variables"] = []
    item["is_enabled"] = bool(item.get("is_enabled", 1))
    item["is_builtin"] = bool(item.get("is_builtin", 0))
    return item


def seed_builtin_prompts_conn(conn: sqlite3.Connection) -> int:
    """将 prompts/*.md 中尚未入库的内置模板注册进数据库（绝不覆盖已有模板）。"""
    prompts_dir = Path(config.PROMPTS_DIR)
    if not prompts_dir.exists():
        return 0
    existing = {
        str(r["name"])
        for r in conn.execute("SELECT name FROM prompt_templates").fetchall()
    }
    now = db.now_str()
    added = 0
    # 优先按 BUILTIN_PROMPT_SPECS 顺序注册，再扫描目录其余 .md
    md_files: list[Path] = []
    seen_stems: set[str] = set()
    for stem in BUILTIN_PROMPT_SPECS:
        candidate = prompts_dir / f"{stem}.md"
        if candidate.is_file():
            md_files.append(candidate)
            seen_stems.add(stem)
    for candidate in sorted(prompts_dir.glob("*.md")):
        if candidate.stem not in seen_stems:
            md_files.append(candidate)

    for md_path in md_files:
        name = md_path.stem
        if name in existing:
            continue
        try:
            content = md_path.read_text(encoding="utf-8")
        except OSError:
            continue
        title, purpose, task_type = BUILTIN_PROMPT_SPECS.get(
            name, (name, "系统内置提示词模板", "general")
        )
        ver_tag = extract_header_version(content)
        variables = extract_variables(content)
        cur = conn.execute(
            "INSERT INTO prompt_templates "
            "(name, title, purpose, task_type, current_version, version_no, content, variables_json, "
            "is_enabled, is_builtin, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, ?, 1, 1, ?, ?)",
            (
                name,
                title,
                purpose,
                task_type,
                ver_tag,
                content,
                json.dumps(variables, ensure_ascii=False),
                now,
                now,
            ),
        )
        tpl_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO prompt_template_versions "
            "(template_id, name, version_no, version_tag, content, change_note, source, created_at) "
            "VALUES (?, ?, 1, ?, ?, '初始化内置模板', 'builtin', ?)",
            (tpl_id, name, ver_tag, content, now),
        )
        added += 1
    return added


def list_templates(
    *,
    task_type: str = "",
    enabled_only: bool = False,
    keyword: str = "",
    phase3_only: bool = False,
    phase4_only: bool = False,
) -> list[dict]:
    sql = "SELECT * FROM prompt_templates WHERE 1=1"
    params: list[Any] = []
    if task_type:
        sql += " AND task_type = ?"
        params.append(task_type)
    if enabled_only:
        sql += " AND is_enabled = 1"
    if phase3_only:
        sql += " AND name LIKE 'p3_%'"
    if phase4_only:
        sql += " AND name LIKE 'p4_%'"
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (name LIKE ? OR title LIKE ? OR purpose LIKE ? OR content LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY CASE WHEN name LIKE 'p4_%' THEN 0 WHEN name LIKE 'p3_%' THEN 1 ELSE 2 END, id ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate(r) for r in rows]


def get_template(name_or_id: str | int) -> dict | None:
    with db.connect() as conn:
        if isinstance(name_or_id, int) or str(name_or_id).isdigit():
            row = conn.execute("SELECT * FROM prompt_templates WHERE id = ?", (int(name_or_id),)).fetchone()
        else:
            clean = str(name_or_id).removesuffix(".md").strip()
            row = conn.execute("SELECT * FROM prompt_templates WHERE name = ?", (clean,)).fetchone()
        return _hydrate(row) if row else None


def get_active_db_template(name: str) -> dict | None:
    """供 prompts.load_prompt 调用：若数据库存在且模板已启用则返回模板，否则返回 None。"""
    clean = (name or "").removesuffix(".md").strip()
    if not clean:
        return None
    try:
        path = Path(config.DB_PATH)
        if not path.exists() or path.stat().st_size == 0:
            return None
        with db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM prompt_templates WHERE name = ?", (clean,)
            ).fetchone()
            if row is None:
                return None
            return _hydrate(row)
    except sqlite3.Error:
        return None


def create_template(
    *,
    name: str,
    title: str,
    purpose: str = "",
    task_type: str = "general",
    content: str,
    version_tag: str = "",
    is_enabled: bool = True,
) -> dict:
    clean_name = (name or "").removesuffix(".md").strip()
    if not _NAME_PATTERN.match(clean_name):
        raise PromptRepoError("Prompt 标识名只能包含字母、数字和下划线（2–64 个字符）")
    clean_title = (title or "").strip()
    if not clean_title:
        raise PromptRepoError("Prompt 名称不能为空")
    clean_content = (content or "").strip()
    if not clean_content:
        raise PromptRepoError("Prompt 内容不能为空")
    tag = (version_tag or "").strip() or extract_header_version(clean_content) or "v1"
    variables = extract_variables(clean_content)
    now = db.now_str()
    with db.connect() as conn:
        dup = conn.execute("SELECT id FROM prompt_templates WHERE name = ?", (clean_name,)).fetchone()
        if dup:
            raise PromptRepoError(f"Prompt 标识「{clean_name}」已存在")
        cur = conn.execute(
            "INSERT INTO prompt_templates "
            "(name, title, purpose, task_type, current_version, version_no, content, variables_json, "
            "is_enabled, is_builtin, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, 0, ?, ?)",
            (
                clean_name,
                clean_title,
                (purpose or "").strip(),
                (task_type or "general").strip(),
                tag,
                clean_content,
                json.dumps(variables, ensure_ascii=False),
                1 if is_enabled else 0,
                now,
                now,
            ),
        )
        tpl_id = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO prompt_template_versions "
            "(template_id, name, version_no, version_tag, content, change_note, source, created_at) "
            "VALUES (?, ?, 1, ?, ?, '新建自定义 Prompt', 'user', ?)",
            (tpl_id, clean_name, tag, clean_content, now),
        )
    return get_template(tpl_id)  # type: ignore[return-value]


def update_template(
    name_or_id: str | int,
    *,
    content: str | None = None,
    title: str | None = None,
    purpose: str | None = None,
    task_type: str | None = None,
    version_tag: str = "",
    is_enabled: bool | None = None,
    change_note: str = "",
    source: str = "user",
) -> dict:
    """更新 Prompt 模板；若正文有修改则自动生成新历史版本，保留全部旧版本可回溯。"""
    existing = get_template(name_or_id)
    if existing is None:
        raise PromptRepoError(f"Prompt 模板不存在：{name_or_id}")

    new_title = existing["title"] if title is None else title.strip()
    if not new_title:
        raise PromptRepoError("Prompt 名称不能为空")
    new_purpose = existing["purpose"] if purpose is None else purpose.strip()
    new_task = existing["task_type"] if task_type is None else (task_type.strip() or "general")
    new_enabled = existing["is_enabled"] if is_enabled is None else bool(is_enabled)
    new_content = existing["content"] if content is None else content.strip()
    if not new_content:
        raise PromptRepoError("Prompt 内容不能为空")

    content_changed = new_content != existing["content"]
    next_ver_no = int(existing["version_no"]) + (1 if content_changed else 0)
    if content_changed:
        new_ver_tag = (version_tag or "").strip() or f"{existing['name']}-v{next_ver_no}"
    else:
        new_ver_tag = (version_tag or "").strip() or existing["current_version"]

    variables = extract_variables(new_content)
    now = db.now_str()
    with db.connect() as conn:
        conn.execute(
            "UPDATE prompt_templates SET title = ?, purpose = ?, task_type = ?, current_version = ?, "
            "version_no = ?, content = ?, variables_json = ?, is_enabled = ?, updated_at = ? WHERE id = ?",
            (
                new_title,
                new_purpose,
                new_task,
                new_ver_tag,
                next_ver_no,
                new_content,
                json.dumps(variables, ensure_ascii=False),
                1 if new_enabled else 0,
                now,
                existing["id"],
            ),
        )
        if content_changed:
            conn.execute(
                "INSERT INTO prompt_template_versions "
                "(template_id, name, version_no, version_tag, content, change_note, source, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    existing["id"],
                    existing["name"],
                    next_ver_no,
                    new_ver_tag,
                    new_content,
                    (change_note or "手动调整 Prompt").strip(),
                    source,
                    now,
                ),
            )
    return get_template(existing["id"])  # type: ignore[return-value]


def list_versions(name_or_id: str | int) -> list[dict]:
    tpl = get_template(name_or_id)
    if tpl is None:
        return []
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM prompt_template_versions WHERE template_id = ? ORDER BY version_no DESC, id DESC",
            (tpl["id"],),
        ).fetchall()
        return [dict(r) for r in rows]


def rollback_to_version(name_or_id: str | int, version_id: int) -> dict:
    tpl = get_template(name_or_id)
    if tpl is None:
        raise PromptRepoError(f"Prompt 模板不存在：{name_or_id}")
    with db.connect() as conn:
        ver = conn.execute(
            "SELECT * FROM prompt_template_versions WHERE id = ? AND template_id = ?",
            (int(version_id), tpl["id"]),
        ).fetchone()
    if ver is None:
        raise PromptRepoError(f"历史版本不存在：#{version_id}")
    return update_template(
        tpl["id"],
        content=str(ver["content"]),
        version_tag=f"{ver['version_tag']}-rollback-v{int(tpl['version_no']) + 1}",
        change_note=f"回滚至历史版本 #{ver['version_no']}（{ver['version_tag']}）",
        source="rollback",
    )


def reset_to_builtin_file(name_or_id: str | int) -> dict:
    tpl = get_template(name_or_id)
    if tpl is None:
        raise PromptRepoError(f"Prompt 模板不存在：{name_or_id}")
    md_path = Path(config.PROMPTS_DIR) / f"{tpl['name']}.md"
    if not md_path.is_file():
        raise PromptRepoError(f"内置提示词文件不存在：{md_path.name}")
    raw = md_path.read_text(encoding="utf-8")
    return update_template(
        tpl["id"],
        content=raw,
        version_tag=f"{extract_header_version(raw)}-reset-v{int(tpl['version_no']) + 1}",
        change_note="恢复为磁盘内置默认模板",
        source="builtin_reset",
    )
