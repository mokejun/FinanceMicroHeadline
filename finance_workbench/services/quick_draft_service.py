"""一键出稿：把热点 → 素材 → 观点 → 正文 → 事实核查 → AI 腔/逻辑检查 → 自动修复 → 主编复核润色串成一次调用。

每一步都调用既有服务并写入原有表（项目、素材、观点、作品、版本、核查记录），
因此生成的稿件在「高级工具」里的写作工作台、质量诊断等页面中都能继续打开。
原始 AI 初稿永远保留为版本 1，自动修复只会追加新版本。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from finance_workbench.logging_utils import get_logger
from finance_workbench.models import hot_topics_repo, writing_studio_repo
from finance_workbench.services import (
    article_generator,
    article_optimizer_service,
    editor_review_service,
    fact_check_service,
    logic_empathy_checks,
    material_integrator,
    opinion_checks,
    opinion_engine,
    quality_diagnosis_engine,
    radar_service,
    title_style_checks,
    today_service,
    toutiao_hot_service,
    viral_learning_service,
)
from finance_workbench.services.ai_provider_manager import AIProviderManager

logger = get_logger(__name__)

QUICK_ARTICLE_TYPES = writing_studio_repo.MICRO_ARTICLE_TYPES
CONFIRM_STATUSES = ("need_user_confirm", "possibly_outdated", "missing_source", "source_conflict")
MAX_CONFIRM_ITEMS = 5
WALLET_ANGLE_NOTE = (
    "这条话题正在今日头条热榜上，读者面很广：开头就讲清楚这件事和普通读者的钱包、工作或生活成本有什么关系，"
    "再亮出你的判断；少用行业术语，不要写成研报。不要用“对普通人来说”这类套话收尾。"
)

STEP_LABELS: dict[str, str] = {
    "project": "创建写作项目",
    "content": "获取热点原文",
    "materials": "整理素材",
    "opinion": "确定核心观点",
    "draft": "AI 写初稿",
    "checks": "事实核查与表达检查",
    "optimize": "自动修复",
    "editor": "主编复核润色",
    "final_check": "复核定稿",
}


class QuickDraftError(RuntimeError):
    pass


@dataclass
class QuickDraftResult:
    project_id: int | None = None
    article_id: int | None = None
    draft_version_no: int | None = None
    final_version_no: int | None = None
    confirm_items: list[str] = field(default_factory=list)
    change_notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    opinion_report: list[str] = field(default_factory=list)
    editor_review: dict[str, Any] = field(default_factory=dict)
    applied_playbook: str = ""
    steps: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.article_id is not None


def _issues_for_optimizer(fact_rec: dict | None, style_rec: dict | None, logic_rec: dict | None) -> list[dict]:
    issues: list[dict] = []
    for cl in (fact_rec or {}).get("fact_claims") or []:
        if not isinstance(cl, dict) or (cl.get("status_v4") or cl.get("status")) not in CONFIRM_STATUSES:
            continue
        issues.append(
            {
                "paragraph_index": cl.get("paragraph_index", 1),
                "category_label": "事实严谨性",
                "issue": f"「{str(cl.get('statement', ''))[:60]}」缺少可靠来源",
                "action": cl.get("recommended_fix") or "改为审慎表述或注明待核实，不得编造数字和来源",
            }
        )
    for rep in (style_rec or {}).get("replacements") or []:
        if isinstance(rep, dict) and rep.get("original_span"):
            issues.append(
                {
                    "paragraph_index": rep.get("paragraph_index", 1),
                    "category_label": "AI 腔",
                    "issue": f"套话「{rep['original_span']}」",
                    "action": f"改为更自然的说法，如「{rep.get('natural_replacement') or '直接陈述'}」",
                }
            )
    for it in (logic_rec or {}).get("issues") or []:
        if isinstance(it, dict):
            issues.append(
                {
                    "paragraph_index": it.get("paragraph_index", 1),
                    "category_label": it.get("issue_category", "逻辑"),
                    "issue": it.get("reason", ""),
                    "action": it.get("suggestion", ""),
                }
            )
    return issues[:12]


def build_confirm_items(fact_rec: dict | None, *, limit: int = MAX_CONFIRM_ITEMS) -> list[str]:
    """从最终版本的事实核查中挑出需要作者本人确认的句子。"""
    items: list[str] = []
    for cl in (fact_rec or {}).get("fact_claims") or []:
        if not isinstance(cl, dict) or (cl.get("status_v4") or cl.get("status")) not in CONFIRM_STATUSES:
            continue
        stmt = str(cl.get("statement", "")).strip()
        if not stmt:
            continue
        reason = str(cl.get("modify_reason") or cl.get("conflict_detail") or "当前素材中找不到出处").strip()
        items.append(f"第{cl.get('paragraph_index', '?')}段「{stmt[:70]}」—— {reason[:60]}")
        if len(items) >= limit:
            break
    return items


def run_quick_draft(
    hot_topic_id: int,
    *,
    angle: str = "",
    article_type: str = "viewpoint_micro",
    length_preset: str = "medium",
    auto_fix: bool = True,
    editor_review: bool = True,
    progress: Callable[[str, str], None] | None = None,
    client=None,
) -> QuickDraftResult:
    """一键出稿。``angle`` 为空时由观点引擎生成候选观点并自动选最高分。"""
    if article_type not in QUICK_ARTICLE_TYPES:
        raise QuickDraftError("一键出稿目前只支持微头条体裁，深度文章请到「高级工具 → AI 写作工作台」。")
    topic = hot_topics_repo.get_hot_topic(hot_topic_id)
    if topic is None:
        raise QuickDraftError(f"热点不存在：#{hot_topic_id}")
    if not quality_diagnosis_engine.has_usable_ai_provider(client):
        raise QuickDraftError("没有可用的 AI 模型。请先到「模型与设置」配置并验证至少一个模型。")

    result = QuickDraftResult()

    def step(key: str, status: str, note: str = "") -> None:
        result.steps.append((key, status, note))
        if progress:
            progress(STEP_LABELS.get(key, key), status)

    step("project", "running")
    proj = writing_studio_repo.create_project(
        title=topic["title"],
        article_type=article_type,
        industry=(topic.get("industries") or [""])[0],
        hot_topic_id=int(hot_topic_id),
        length_preset=length_preset,
        notes=f"一键出稿｜写作角度：{angle}" if angle else "一键出稿",
    )
    result.project_id = int(proj["id"])
    step("project", "done")

    title_only = topic.get("origin") == toutiao_hot_service.ORIGIN and topic.get("content_status") not in ("fetched", "manual")
    if title_only:
        step("content", "skipped", "头条热榜只有标题")
        result.warnings.append(
            "原文正文未获取：这是头条热榜话题，热榜只给标题、没有原文，本稿只基于标题写作。"
            "发布前务必自己核对事实；也可以先到「高级工具 → 热点雷达」给这条热点补上原文再出稿。"
        )
    elif topic.get("source_url") and topic.get("content_status") not in ("fetched", "manual"):
        step("content", "running")
        try:
            res = radar_service.fetch_topic_content(int(hot_topic_id))
            step("content", "done" if res.ok else "skipped", "" if res.ok else res.error)
            if not res.ok:
                result.warnings.append(f"原文正文未获取（{res.error}），本稿只基于标题和摘要写作。")
        except Exception as exc:  # noqa: BLE001
            step("content", "skipped", str(exc))
            result.warnings.append(f"原文正文未获取（{exc}），本稿只基于标题和摘要写作。")

    step("materials", "running")
    try:
        material_integrator.add_hot_topic_materials(result.project_id, int(hot_topic_id))
        material_integrator.auto_associate_materials(result.project_id)
        step("materials", "done")
    except Exception as exc:  # noqa: BLE001
        logger.warning("quick draft materials failed: %s", exc)
        step("materials", "failed", str(exc))
        result.warnings.append(f"素材整理不完整：{exc}")

    roundup = today_service.is_roundup_topic(topic["title"], topic.get("summary", ""))
    roundup_note = (
        "注意：原始热点是一条含多条无关简讯的汇总早报，全文只准围绕当前选定的单一具体事件写透，"
        "早报中的其他无关简讯（含汇总标题里的其他事项）一律只字不提，更不要在结尾硬挂无关简讯免责。"
        if roundup
        else ""
    )
    if toutiao_hot_service.heat_for_topic(topic, toutiao_hot_service.current_heat()):
        roundup_note = (roundup_note + "\n" + WALLET_ANGLE_NOTE).strip()
    if active_pb := viral_learning_service.get_active_playbook_for("micro"):
        result.applied_playbook = f"v{active_pb['version_no']}《{active_pb['title']}》"

    step("opinion", "running")
    if angle.strip():
        writing_studio_repo.update_project(result.project_id, personal_viewpoint=angle.strip())
        step("opinion", "done", "使用所选写作角度")
    else:
        try:
            ops = opinion_engine.generate_opinions_for_project(
                result.project_id, user_notes=roundup_note, client=client
            )
            if ops["opinions"]:
                top_op = ops["opinions"][0]
                writing_studio_repo.select_opinion(result.project_id, int(top_op["id"]))
                if roundup and (top_op.get("title") or "").strip():
                    writing_studio_repo.update_project(result.project_id, title=top_op["title"].strip())
            result.warnings.extend(ops.get("warnings") or [])
            step("opinion", "done")
        except Exception as exc:  # noqa: BLE001
            logger.warning("quick draft opinion failed: %s", exc)
            step("opinion", "failed", str(exc))
            result.warnings.append(f"观点生成失败，已改为围绕单一核心事件直接写作：{exc}")

    expected_writer = ""
    if client is None:
        primary, _, _ = AIProviderManager().resolve_models_for_task("micro_headline_writing")
        expected_writer = (primary or {}).get("model_name") or ""

    step("draft", "running")
    try:
        gen = article_generator.generate_micro_headlines(
            result.project_id,
            single_variant="A",
            extra_instructions=roundup_note,
            allow_theme_fallback=True,
            client=client,
        )
    except Exception as exc:  # noqa: BLE001
        step("draft", "failed", str(exc))
        raise QuickDraftError(f"AI 写稿失败：{exc}") from exc
    art = gen["articles"][0]
    result.article_id = int(art["id"])
    result.draft_version_no = int(art.get("version_no") or 1)
    result.final_version_no = result.draft_version_no
    actual_writer = art.get("model_name") or ""
    if expected_writer and actual_writer and expected_writer != actual_writer:
        result.warnings.append(
            f"写稿主模型（{expected_writer}）触发限额或连接异常，本次已自动回退由 {actual_writer} 生成。"
        )
    step("draft", "done", actual_writer)

    fact_rec = style_rec = logic_rec = None
    step("checks", "running")
    try:
        fact_rec = fact_check_service.run_comprehensive_fact_check(result.article_id, client=client)
    except Exception as exc:  # noqa: BLE001
        result.warnings.append(f"事实核查未完成：{exc}")
    current = writing_studio_repo.get_generated_article(result.article_id) or art
    # 观点稿按 AI 腔/逻辑检查改写会越改越长、立场越改越虚，只修缺出处的句子和观点自检没过的项
    check_opinion = article_type == "viewpoint_micro"
    if not check_opinion:
        try:
            style_rec = title_style_checks.run_ai_style_expression_check(current, client=client, persist=True)
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"AI 腔检查未完成：{exc}")
        try:
            logic_rec = logic_empathy_checks.run_logic_and_readability_check(current, client=client, persist=True)
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"逻辑检查未完成：{exc}")
    step("checks", "done")

    final_fact = fact_rec
    manual_confirm: list[str] = []
    issues = _issues_for_optimizer(fact_rec, style_rec, logic_rec)
    fix_kwargs: dict[str, Any] = {"mode": "auto_fix_all"}
    if check_opinion:
        draft_report = opinion_checks.check_opinion_quality(current.get("title", ""), current.get("content", ""))
        issues = (draft_report.issues + issues)[:12]
        fix_kwargs = {"mode": "selected_issues", "actions": ["add_fact_support"]}
    if auto_fix and issues:
        step("optimize", "running")
        before = writing_studio_repo.get_generated_article(result.article_id) or art
        try:
            opt = article_optimizer_service.run_targeted_optimization(
                result.article_id,
                **fix_kwargs,
                selected_issues=issues,
                custom_instruction=roundup_note,
                client=client,
            )
            after = opt.get("article") or {}
            changed = (after.get("content") or "").strip() != (before.get("content") or "").strip() or (
                after.get("title") or ""
            ) != (before.get("title") or "")
            regression = ""
            if changed and check_opinion:
                regression = opinion_checks.fix_regression(
                    before.get("content", ""),
                    after.get("content", ""),
                    before_title=before.get("title", ""),
                    after_title=after.get("title", ""),
                )
            if regression:
                draft_ver = next(
                    v
                    for v in writing_studio_repo.list_article_versions(result.article_id)
                    if int(v["version_no"]) == result.draft_version_no
                )
                restored = writing_studio_repo.restore_article_version(result.article_id, int(draft_ver["id"]))
                result.final_version_no = int(restored.get("version_no") or result.final_version_no)
                step("optimize", "failed", regression)
                result.warnings.append(
                    f"自动修复把稿子改差了（{regression}），已恢复为 AI 初稿；修复版保留在历史版本里，可在定稿页对照。"
                )
            elif changed:
                result.final_version_no = int(opt.get("to_version_no") or result.final_version_no)
                result.change_notes = [str(x) for x in opt.get("change_notes") or []]
                manual_confirm = [str(x) for x in opt.get("manual_confirm") or []]
                step("optimize", "done")
            else:
                reason = opt.get("error_message") or "模型没有给出修改"
                step("optimize", "failed", reason)
                result.warnings.append(f"自动修复没有生效（{reason}），下面是 AI 初稿，可在定稿页手动修改。")
        except Exception as exc:  # noqa: BLE001
            logger.warning("quick draft optimize failed: %s", exc)
            step("optimize", "failed", str(exc))
            result.warnings.append(f"自动修复失败，保留 AI 初稿：{exc}")

    if editor_review:
        step("editor", "running")
        try:
            rev = editor_review_service.review_and_polish(result.article_id, client=client)
        except Exception as exc:  # noqa: BLE001
            logger.warning("editor review failed: %s", exc)
            rev = editor_review_service.EditorReview(error=f"主编复核失败：{exc}")
        result.editor_review = rev.as_dict()
        if rev.applied:
            result.final_version_no = rev.version_no or result.final_version_no
            step("editor", "done", f"{rev.model_name} 润色已采用")
        elif rev.ran:
            step("editor", "done", f"{rev.model_name} 只给了复核意见，润色未采用：{rev.rejected_reason}")
        else:
            step("editor", "skipped" if "未分配" in rev.error else "failed", rev.error)

    if result.final_version_no != result.draft_version_no:
        step("final_check", "running")
        try:
            final_fact = fact_check_service.run_comprehensive_fact_check(result.article_id, client=client)
            step("final_check", "done")
        except Exception as exc:  # noqa: BLE001
            step("final_check", "failed", str(exc))
            result.warnings.append(f"定稿复核未完成，待确认事项来自初稿：{exc}")

    if check_opinion:
        final_art = writing_studio_repo.get_generated_article(result.article_id) or art
        result.opinion_report = opinion_checks.report_lines(
            opinion_checks.check_opinion_quality(final_art.get("title", ""), final_art.get("content", ""))
        )

    result.confirm_items = build_confirm_items(final_fact)
    for item in manual_confirm:
        if len(result.confirm_items) >= MAX_CONFIRM_ITEMS:
            break
        if item not in result.confirm_items:
            result.confirm_items.append(item)
    writing_studio_repo.mark_project_stage(result.project_id, "diagnosis", "done", "一键出稿完成")
    return result


def summarize_steps(result: QuickDraftResult) -> list[dict[str, Any]]:
    return [
        {"步骤": STEP_LABELS.get(k, k), "状态": {"done": "完成", "failed": "失败", "skipped": "跳过", "running": "进行中"}.get(s, s), "说明": n}
        for k, s, n in result.steps
        if s != "running"
    ]
