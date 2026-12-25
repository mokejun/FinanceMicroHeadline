"""创作素材整合服务（模块四）。

负责自动或手动从热点雷达、爆款研究中心、资料研究、上市公司公开研究卡片与个人知识库
调取并管理项目素材，严格执行三类角色隔离：
- `fact`：事实素材（用于支撑正文事实与数据，附来源、发布时间与可靠性等级）
- `opinion`：观点素材（用于启发分析视角与研究问题，不可直接当成客观事实照搬）
- `style_case`：写作案例（仅用于学习结构、节奏与表达技巧，严禁复制原句或内容）
"""

from __future__ import annotations

import json
import time

from finance_workbench.models import (
    companies,
    hot_topics_repo,
    materials_repo,
    preferences_repo,
    relations_repo,
    research,
    writing_studio_repo,
)
from finance_workbench.services import ai_json, content_safety, prompts, writing_strategies

SYSTEM_PROMPT = (
    "你是严谨的财经内容研究助理。严格区分事实素材、观点启发素材与写作技巧案例，"
    "绝不编造未在素材中出现的事实与数据，只输出合法 JSON。"
)


class MaterialIntegrationError(RuntimeError):
    """素材整合异常。"""


def add_hot_topic_materials(project_id: int, hot_topic_id: int) -> list[dict]:
    """将指定财经热点原文及最新热点 AI 分析拆分添加为事实素材与观点素材。"""
    topic = hot_topics_repo.get_hot_topic(hot_topic_id)
    if topic is None:
        raise MaterialIntegrationError(f"热点不存在：#{hot_topic_id}")
    added: list[dict] = []

    body_parts = [p for p in (topic.get("summary") or "", topic.get("raw_content") or "") if p.strip()]
    full_body = "\n\n".join(body_parts).strip() or topic["title"]
    excerpt = full_body[:500]
    pub_label = topic.get("published_at") or "发布时间未知"

    added.append(
        writing_studio_repo.add_material(
            project_id,
            material_role="fact",
            source_type="hot_topic",
            ref_id=int(hot_topic_id),
            title=f"热点原文：{topic['title']}",
            source_name=topic.get("source_name") or "财经热点雷达",
            source_url=topic.get("source_url") or "",
            published_at=pub_label,
            reliability_grade="A" if topic.get("source_url") else "B",
            summary=topic.get("summary") or topic["title"],
            content_excerpt=excerpt,
            full_content=full_body,
            tags=list(topic.get("industries") or []) + list(topic.get("keywords") or []),
        )
    )

    analyses = hot_topics_repo.list_analyses(hot_topic_id)
    if analyses:
        latest = analyses[0]
        res = latest.get("result") or {}
        fc = res.get("fact_check") or {}
        sourced = fc.get("sourced_facts") or []
        unverified = fc.get("unverified") or []
        need_search = fc.get("need_search") or []

        if sourced:
            fact_lines = [
                f"- {item.get('fact', item)}（出处：{item.get('source', '原文')}）"
                if isinstance(item, dict)
                else f"- {item}"
                for item in sourced
            ]
            if unverified or need_search:
                fact_lines.append("【注意未核实边界】：" + "；".join([*unverified[:5], *need_search[:5]]))
            fact_text = "\n".join(fact_lines)
            added.append(
                writing_studio_repo.add_material(
                    project_id,
                    material_role="fact",
                    source_type="topic_analysis_facts",
                    ref_id=int(latest["id"]),
                    title=f"热点已核对事实清单：{topic['title'][:32]}",
                    source_name=f"热点AI事实梳理（v{latest['version_no']}）",
                    source_url=topic.get("source_url") or "",
                    published_at=pub_label,
                    reliability_grade="B",
                    summary=f"含 {len(sourced)} 条有出处事实与 {len(unverified)} 条待核实边界",
                    content_excerpt=fact_text[:500],
                    full_content=fact_text,
                    tags=list(topic.get("industries") or []),
                )
            )

        fin_val = res.get("financial_value") or {}
        angles = res.get("writing_angles") or []
        op_lines: list[str] = []
        if fin_val.get("why_important"):
            op_lines.append(f"重要性：{fin_val['why_important']}")
        if fin_val.get("chain_segments"):
            op_lines.append(f"涉及产业链环节：{'、'.join(str(x) for x in fin_val['chain_segments'])}")
        if fin_val.get("risks"):
            op_lines.append(f"潜在风险：{'；'.join(str(x) for x in fin_val['risks'])}")
        for ang in angles[:4]:
            if isinstance(ang, dict):
                op_lines.append(
                    f"参考切入（{ang.get('angle_type', '')}）：{ang.get('core_view', '')}｜需补数据：{'、'.join(ang.get('data_needed') or [])}"
                )
        if op_lines:
            op_text = "\n".join(op_lines)
            added.append(
                writing_studio_repo.add_material(
                    project_id,
                    material_role="opinion",
                    source_type="topic_analysis_opinion",
                    ref_id=int(latest["id"]),
                    title=f"热点分析视角启发：{topic['title'][:32]}",
                    source_name=f"热点AI分析（{latest.get('model_name') or 'AI'}）",
                    published_at=latest.get("created_at", "")[:16],
                    reliability_grade="B",
                    summary="热点财经价值、产业链环节与切入视角启发（仅供分析参考）",
                    content_excerpt=op_text[:500],
                    full_content=op_text,
                    tags=list(topic.get("industries") or []),
                )
            )
    return added


def add_research_article_materials(
    project_id: int,
    article_id: int,
    *,
    article_role: str = "opinion",
) -> list[dict]:
    """关联爆款研究资料库中的文章及其 AI 拆解方法论。"""
    art = materials_repo.get_material(article_id)
    if art is None:
        raise MaterialIntegrationError(f"研究文章不存在：#{article_id}")
    if article_role not in writing_studio_repo.MATERIAL_ROLES:
        article_role = "opinion"

    added: list[dict] = []
    body = (art.get("content") or art.get("summary") or "").strip()
    added.append(
        writing_studio_repo.add_material(
            project_id,
            material_role=article_role,
            source_type="research_article",
            ref_id=int(article_id),
            title=f"研究文章：《{art['title']}》",
            source_name=f"{art.get('platform') or '外部平台'}·{art.get('author') or '作者未注明'}",
            source_url=art.get("source_url") or "",
            published_at=art.get("published_at") or "未知",
            reliability_grade="B" if art.get("content_status") == "full" else "C",
            summary=art.get("summary") or body[:180],
            content_excerpt=body[:500] or "（该文章仅保存了标题与链接，尚未获取正文）",
            full_content=body[:6000],
            tags=[t for t in [art.get("industry", ""), *(art.get("keywords") or [])] if t],
        )
    )

    analyses = materials_repo.list_article_analyses(article_id)
    if analyses:
        latest = analyses[0]
        method = latest.get("method") or {}
        res = latest.get("result") or {}
        method_lines: list[str] = []
        for item in (method.get("learnable_points") or [])[:4]:
            if isinstance(item, dict):
                method_lines.append(f"可借鉴技巧：{item.get('point', '')} → {item.get('how_to_apply', '')}")
        for item in (method.get("do_not_copy") or method.get("avoid_copying") or [])[:3]:
            method_lines.append(f"切勿模仿：{item}")
        for item in (method.get("info_we_can_add") or method.get("info_to_supplement") or [])[:3]:
            method_lines.append(f"可补充的信息增量：{item}")
        chain_angle = method.get("industry_chain_addition") or method.get("industry_chain_angle")
        if chain_angle:
            method_lines.append(f"产业链深化方向：{chain_angle}")
        if res.get("summary"):
            method_lines.insert(0, f"原文主旨概括：{res['summary']}")
        if method_lines:
            mtext = "\n".join(method_lines)
            added.append(
                writing_studio_repo.add_material(
                    project_id,
                    material_role="style_case",
                    source_type="article_analysis_method",
                    ref_id=int(latest["id"]),
                    title=f"爆款拆解方法论：《{art['title'][:28]}》",
                    source_name="爆款文章研究中心",
                    published_at=latest.get("created_at", "")[:16],
                    reliability_grade="B",
                    summary="仅提炼结构编排与可补充的信息增量，严禁仿写原句",
                    content_excerpt=mtext[:500],
                    full_content=mtext,
                    tags=[art.get("industry", "")] if art.get("industry") else [],
                )
            )
    return added


def add_company_material(project_id: int, company_id: int) -> dict:
    """将本地上市公司公开研究卡片（主营、财务、公告）作为事实素材加入项目。"""
    comp = companies.get_company(company_id)
    if comp is None:
        raise MaterialIntegrationError(f"上市公司研究卡片不存在：#{company_id}")
    fins = companies.list_financials(company_id)[:8]
    anns = companies.list_announcements(company_id)[:5]

    lines = [
        f"公司名称：{comp['name']}（股票代码：{comp.get('stock_code') or '未录入'} · {comp.get('exchange') or '交易所未注明'}）",
        f"所属行业：{comp.get('industry') or '未注明'}｜产业链位置：{comp.get('chain_position') or '未注明'}",
    ]
    if comp.get("main_business"):
        lines.append(f"主营业务：{comp['main_business']}")
    if comp.get("main_products"):
        lines.append(f"核心产品：{comp['main_products']}")
    if fins:
        lines.append("已录入公开财务数据：")
        for f in fins:
            src_note = f"（来源：{f['source_name'] or '人工录入'}）"
            lines.append(
                f"  - [{f.get('report_period') or '报告期未注明'}] {f['metric_name']}：{f['value']}{f.get('unit', '')}"
                + (f"，同比 {f['yoy']}" if f.get("yoy") else "")
                + src_note
            )
    if anns:
        lines.append("近期录入公告与重大事项：")
        for a in anns:
            lines.append(
                f"  - [{a.get('announced_at') or '日期未知'}·{a.get('announcement_type')}] {a['title']}"
                + (f"（阶段：{a['stage']}）" if a.get("stage") else "")
            )
    full_text = "\n".join(lines)
    return writing_studio_repo.add_material(
        project_id,
        material_role="fact",
        source_type="company_profile",
        ref_id=int(company_id),
        title=f"上市公司公开资料：{comp['name']}",
        source_name="本地上市公司研究库",
        source_url=comp.get("website") or "",
        published_at=comp.get("updated_at", "")[:10],
        reliability_grade="A" if fins or anns else "B",
        summary=f"{comp['name']}（{comp.get('stock_code') or '无代码'}）主营、财务与公告摘录",
        content_excerpt=full_text[:500],
        full_content=full_text,
        tags=[t for t in (comp.get("name", ""), comp.get("industry", "")) if t],
    )


def add_example_case_material(project_id: int, example_id: int) -> dict:
    """将个人写作知识库中的优秀案例加入项目（强制标记为 style_case，只提取结构与技巧）。"""
    examples = preferences_repo.list_writing_examples()
    ex = next((e for e in examples if int(e["id"]) == int(example_id)), None)
    if ex is None:
        raise MaterialIntegrationError(f"写作案例不存在：#{example_id}")
    notes_lines = [
        f"案例标题：《{ex['title']}》",
        "【使用约束】仅可借鉴其切入结构、论证节奏与表达方法，严禁复制其段落、原句或案例故事。",
    ]
    for label, key in (
        ("优秀原因", "excellent_reason"),
        ("结构要点", "structure_notes"),
        ("表达亮点", "expression_notes"),
        ("核心点评", "highlights_or_issues"),
    ):
        if (ex.get(key) or "").strip():
            notes_lines.append(f"{label}：{ex[key].strip()}")
    if not any(ex.get(k) for k in ("excellent_reason", "structure_notes", "expression_notes", "highlights_or_issues")):
        # 若用户只填了正文而没填点评，只截取极短片段供判断节奏，不整篇注入
        notes_lines.append(f"行文节奏片段参考（禁抄原句）：{(ex.get('content') or '')[:220]}")
    text = "\n".join(notes_lines)
    return writing_studio_repo.add_material(
        project_id,
        material_role="style_case",
        source_type="writing_example",
        ref_id=int(example_id),
        title=f"个人优秀案例：《{ex['title']}》",
        source_name="个人写作知识库",
        source_url=ex.get("source_url") or "",
        published_at=ex.get("created_at", "")[:10],
        reliability_grade="A",
        summary="个人知识库正面案例写法提炼（禁抄内容）",
        content_excerpt=text[:400],
        full_content=text,
        tags=list(ex.get("tags") or []),
    )


def auto_associate_materials(project_id: int) -> dict:
    """根据创作项目的关联热点、已选研究文章、主题关键词与行业，自动发现并整合多维素材。"""
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        raise MaterialIntegrationError(f"创作项目不存在：#{project_id}")

    counts = {"fact": 0, "opinion": 0, "style_case": 0}

    def _Bump(items: list[dict]) -> None:
        for it in items:
            role = it.get("material_role", "fact")
            counts[role] = counts.get(role, 0) + 1

    # 1. 显式关联的热点 + 该热点已关联的研究文章
    linked_art_ids = set(proj.get("related_article_ids") or [])
    if proj.get("hot_topic_id"):
        _Bump(add_hot_topic_materials(project_id, int(proj["hot_topic_id"])))
        for rel_art in relations_repo.articles_for_topic(int(proj["hot_topic_id"])):
            linked_art_ids.add(int(rel_art["id"]))
        for sug_art, _score, _reasons in relations_repo.suggest_articles_for_topic(int(proj["hot_topic_id"]), limit=2):
            linked_art_ids.add(int(sug_art["id"]))

    # 2. 若未指定热点，按主题与行业匹配最相关的前 2 条热点作为候选事实线索
    else:
        topics, _ = hot_topics_repo.list_hot_topics(
            limit=20,
            industry=proj.get("industry") or "",
        )
        scored_topics = sorted(
            topics,
            key=lambda t: writing_strategies.score_relevance(
                f"{proj['title']} {proj.get('theme_input', '')}",
                f"{t['title']} {t.get('summary', '')}",
                industry=proj.get("industry") or "",
            ),
            reverse=True,
        )
        for t in scored_topics[:2]:
            if writing_strategies.score_relevance(proj["title"], f"{t['title']} {t.get('summary', '')}", industry=proj.get("industry") or "") >= 12.0:
                _Bump(add_hot_topic_materials(project_id, int(t["id"])))

    # 3. 关联的研究资料库文章（若尚未选，按主题相关性最多补充 2 篇）
    if not linked_art_ids:
        arts, _ = materials_repo.list_articles(limit=25, industry=proj.get("industry") or "")
        scored_arts = sorted(
            arts,
            key=lambda a: writing_strategies.score_relevance(
                proj["title"], f"{a['title']} {a.get('summary', '')}", industry=proj.get("industry") or ""
            ),
            reverse=True,
        )
        for a in scored_arts[:2]:
            if writing_strategies.score_relevance(proj["title"], f"{a['title']} {a.get('summary', '')}", industry=proj.get("industry") or "") >= 12.0:
                linked_art_ids.add(int(a["id"]))

    for aid in sorted(linked_art_ids):
        if materials_repo.get_material(aid) is not None:
            _Bump(add_research_article_materials(project_id, aid, article_role="opinion"))

    if linked_art_ids != set(proj.get("related_article_ids") or []):
        writing_studio_repo.update_project(project_id, related_article_ids=sorted(linked_art_ids))

    # 4. 匹配本地上市公司研究卡片（按名称命中或同行业）
    query_blob = f"{proj['title']} {proj.get('theme_input', '')}"
    for comp in companies.list_companies()[:30]:
        if comp["name"] in query_blob or (
            proj.get("industry") and comp.get("industry") and comp["industry"] == proj["industry"]
        ):
            _Bump([add_company_material(project_id, int(comp["id"]))])

    # 5. 匹配资料研究任务（产业链研究资料）
    for task in research.list_tasks()[:15]:
        if writing_strategies.score_relevance(
            query_blob, f"{task['title']} {task.get('research_theme', '')} {task.get('research_summary', '')}",
            industry=proj.get("industry") or "",
        ) >= 18.0:
            summary_parts = [p for p in (task.get("research_summary") or "", json.dumps(task.get("industry_chain") or {}, ensure_ascii=False) if task.get("industry_chain") else "") if p]
            if summary_parts:
                mat = writing_studio_repo.add_material(
                    project_id,
                    material_role="fact",
                    source_type="research_task",
                    ref_id=int(task["id"]),
                    title=f"专题产业链研究：{task['title']}",
                    source_name="本地资料研究库",
                    published_at=task.get("updated_at", "")[:10],
                    reliability_grade="B",
                    summary=(task.get("research_summary") or task["title"])[:200],
                    content_excerpt="\n".join(summary_parts)[:500],
                    full_content="\n\n".join(summary_parts)[:5000],
                )
                _Bump([mat])

    # 6. 匹配最契合的 1—2 篇个人优秀文章案例（style_case）
    positives = preferences_repo.list_writing_examples(example_type="positive")
    ranked_cases = sorted(
        positives,
        key=lambda ex: writing_strategies.score_relevance(
            query_blob,
            f"{ex.get('title', '')} {ex.get('excellent_reason', '')} {' '.join(ex.get('applicable_types') or [])}",
            industry=proj.get("industry") or "",
            article_type=proj.get("article_type") or "",
        ),
        reverse=True,
    )
    for ex in ranked_cases[:2]:
        _Bump([add_example_case_material(project_id, int(ex["id"]))])

    writing_studio_repo.mark_project_stage(
        project_id, "materials", "done", f"已关联事实 {counts['fact']} 条、观点 {counts['opinion']} 条、案例 {counts['style_case']} 条"
    )
    return {
        "counts": counts,
        "total_enabled": len(writing_studio_repo.list_materials(project_id, enabled_only=True)),
    }


def build_materials_prompt_block(
    project_id: int,
    *,
    max_total_chars: int = 9000,
    include_style_cases: bool = True,
) -> tuple[str, list[str]]:
    """构建带外部数据安全边界、严格区分事实/观点/案例三类的 Prompt 素材块。

    返回 (wrapped_prompt_block, injection_warnings)。
    """
    enabled = writing_studio_repo.list_materials(project_id, enabled_only=True)
    if not enabled:
        proj = writing_studio_repo.get_project(project_id)
        fallback = f"（当前未关联外部素材，仅基于用户输入的主题「{proj['title'] if proj else ''}」进行分析；未知具体数据严禁编造，必须标为待核实。）"
        return fallback, []

    facts = [m for m in enabled if m["material_role"] == "fact"]
    opinions = [m for m in enabled if m["material_role"] == "opinion"]
    cases = [m for m in enabled if m["material_role"] == "style_case"] if include_style_cases else []

    per_item_budget = max(450, min(2000, max_total_chars // max(1, len(facts) + len(opinions) + len(cases))))
    sections: list[str] = []
    all_flags: list[str] = []

    def _format_group(header: str, items: list[dict]) -> None:
        if not items:
            return
        sections.append(header)
        for idx, m in enumerate(items, 1):
            raw = m.get("full_content") or m.get("content_excerpt") or m.get("summary") or ""
            prep = content_safety.prepare_external_text(raw, max_chars=per_item_budget)
            all_flags.extend(prep.injection_flags)
            meta = (
                f"[{idx}] 《{m['title']}》｜来源：{m.get('source_name') or '未注明'}"
                f"｜发布时间：{m.get('published_at') or '未知'}｜可靠度：{m.get('reliability_grade') or 'B'}"
            )
            if m.get("source_url"):
                meta += f"｜链接：{m['source_url']}"
            sections.append(f"{meta}\n{prep.text}")

    _format_group("=== 一、事实素材（可用于支撑文章事实与数据，引用须忠于原意） ===", facts)
    _format_group("=== 二、观点与研究启发素材（仅供启发分析切口，不可直接当成既定事实照搬） ===", opinions)
    _format_group("=== 三、写作案例方法参考（仅学习结构节奏与表达方法，严禁复制原句或内容） ===", cases)

    combined = "\n\n".join(sections)
    fitted, _ = content_safety.fit_long_text(combined, max_total_chars)
    wrapped = content_safety.wrap_untrusted(fitted)
    if all_flags:
        wrapped = content_safety.injection_notice(all_flags) + "\n" + wrapped
    return wrapped, all_flags


def synthesize_materials_with_ai(project_id: int, *, client=None) -> dict:
    """可选的 AI 素材预整合：调用 p3_material_synthesis 梳理事实弹药与未证实边界并存入会话中间结果。"""
    proj = writing_studio_repo.get_project(project_id)
    if proj is None:
        raise MaterialIntegrationError(f"创作项目不存在：#{project_id}")
    if writing_studio_repo.is_cancel_requested(project_id):
        writing_studio_repo.update_session(project_id, cancel_requested=False)

    mat_block, _ = build_materials_prompt_block(project_id)
    pname = "p3_material_synthesis"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "theme_title": proj["title"],
            "article_type_label": proj["article_type_label"],
            "materials_block": mat_block,
        },
    )
    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        step_name="material_synthesis",
        task_type="opinion_analysis",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"整合《{proj['title'][:30]}》素材",
    )
    started = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="material_synthesis",
            prompt_name=pname,
            prompt=rendered,
            system=SYSTEM_PROMPT,
            max_tokens=2200,
            expect=dict,
            client=client,
        )
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - started) * 1000)
        writing_studio_repo.finish_task_log(
            log_id, status="failed", latency_ms=latency, error_message=str(exc)
        )
        writing_studio_repo.update_session(project_id, step_status="failed", last_error=str(exc))
        raise MaterialIntegrationError(str(exc)) from exc

    latency = int((time.perf_counter() - started) * 1000)
    parsed = meta["parsed"]
    synthesis = {
        "fact_points": parsed.get("fact_points") if isinstance(parsed.get("fact_points"), list) else [],
        "chain_facts": parsed.get("chain_facts") if isinstance(parsed.get("chain_facts"), list) else [],
        "opinion_inspirations": parsed.get("opinion_inspirations") if isinstance(parsed.get("opinion_inspirations"), list) else [],
        "style_takeaways": parsed.get("style_takeaways") if isinstance(parsed.get("style_takeaways"), list) else [],
        "unverified_boundaries": parsed.get("unverified_boundaries") if isinstance(parsed.get("unverified_boundaries"), list) else [],
        "model": meta["model"],
        "provider": meta["provider"],
        "prompt_version": pver,
    }
    writing_studio_repo.finish_task_log(
        log_id,
        status="success",
        provider_name=meta["provider"],
        model_name=meta["model"],
        retry_count=max(0, int(meta["attempts"]) - 1),
        latency_ms=latency,
        output_chars=len(meta["raw"]),
        output_summary=f"梳理事实点 {len(synthesis['fact_points'])} 条",
    )
    writing_studio_repo.update_session(
        project_id,
        current_step="materials",
        step_status="done",
        intermediate_patch={"material_synthesis": synthesis},
        last_error="",
    )
    return synthesis
