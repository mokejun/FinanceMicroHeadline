"""一键出稿最后一步：换一个模型当主编，复核初稿并去模板化润色；润色稿过不了本地校验就不采用。"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from finance_workbench.models import ai_provider_repo, writing_studio_repo
from finance_workbench.services import ai_json, fact_check_service, opinion_checks, prompts

logger = logging.getLogger(__name__)

PROMPT_NAME = "p5_editor_review"
PURPOSE = "editor_review"
MAX_TOKENS = 8000
MAX_LENGTH_DRIFT = 0.25

HARSH_WORDS = (
    "扯淡", "耍流氓", "绞杀", "酷刑", "废纸", "割韭菜", "智商税", "慢性自杀",
    "傻子", "愚蠢", "无耻", "骗局", "垃圾", "狗屁", "放屁", "找死",
)
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
# “上百亿”“几十万”“七成”“三倍”这类中文数量词同样是事实，不能凭空加
_CN_QTY_RE = re.compile(r"(?:[上数几近逾超]|[一二两三四五六七八九])[十百千万亿]+|[一二两三四五六七八九十]成|[一二两三四五六七八九十几]倍")
_LATIN_RE = re.compile(r"[A-Za-z][A-Za-z\-]+")


@dataclass
class EditorReview:
    ran: bool = False
    model_name: str = ""
    score_7: int | None = None
    verdict: str = ""
    problems: list[str] = field(default_factory=list)
    change_summary: str = ""
    applied: bool = False
    version_no: int | None = None
    rejected_reason: str = ""
    error: str = ""
    tried_models: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class _PinnedClient:
    """把调用固定到某一个模型上，同时照常写入用量日志。"""

    is_managed = True

    def __init__(self, manager, model_rec: dict) -> None:
        self._manager = manager
        self._model_rec = model_rec
        self.model = str(model_rec["model_name"])
        self.base_url = str(model_rec.get("base_url") or "")
        self.provider_name = str(model_rec.get("provider_name") or "")

    def complete(self, prompt: str, *, system: str | None = None, max_tokens: int = 1024) -> str:
        res = self._manager.complete_with_model(
            self._model_rec, prompt, system=system, max_tokens=max_tokens, purpose=PURPOSE, prompt_name=PROMPT_NAME
        )
        return res.text


def candidate_models() -> list[dict]:
    """已分配的主编模型优先；它失败（如额度用完）时，依次换同一服务商下其他可用模型。"""
    routed = ai_provider_repo.get_task_routes().get(PURPOSE)
    if not routed:
        return []
    others = [
        m
        for m in ai_provider_repo.list_models(provider_id=int(routed["provider_id"]), available_only=True)
        if int(m["id"]) != int(routed["id"])
    ]
    return [routed, *others]


def _numbers(text: str) -> set[str]:
    text = fact_check_service._normalize_number_units(text or "")
    return set(_NUM_RE.findall(text)) | set(_CN_QTY_RE.findall(text))


def polish_rejection(
    before_title: str, before_content: str, after_title: str, after_content: str, materials: str
) -> str:
    """润色稿不可采用的原因；可以采用时返回空字符串。"""
    if len(after_content.strip()) < 20:
        return "润色稿为空或过短"
    base_len = max(len(before_content), 1)
    if abs(len(after_content) - base_len) / base_len > MAX_LENGTH_DRIFT:
        return f"篇幅变化过大（{len(before_content)} → {len(after_content)} 字）"
    known_nums = _numbers(before_title + "\n" + before_content + "\n" + materials)
    new_nums = sorted(_numbers(after_title + "\n" + after_content) - known_nums)
    if new_nums:
        return "出现原稿和素材里都没有的数字：" + "、".join(new_nums[:5])
    known_latin = {w.lower() for w in _LATIN_RE.findall(before_title + before_content + materials)}
    new_latin = sorted({w for w in _LATIN_RE.findall(after_title + after_content) if w.lower() not in known_latin})
    if new_latin:
        return "夹杂英文：" + "、".join(new_latin[:5])
    harsh = [w for w in HARSH_WORDS if w in after_title + after_content and w not in before_title + before_content]
    if harsh:
        return "用词过激：" + "、".join(harsh[:5])
    return opinion_checks.fix_regression(
        before_content, after_content, before_title=before_title, after_title=after_title
    )


def review_and_polish(article_id: int, *, client=None) -> EditorReview:
    """复核并润色；润色被采用时追加一个新版本。传入 client 时只用它（测试用）。"""
    review = EditorReview()
    art = writing_studio_repo.get_generated_article(article_id)
    if not art:
        review.error = "找不到文章"
        return review

    if client is not None:
        clients = [client]
    else:
        from finance_workbench.services.ai_provider_manager import AIProviderManager

        manager = AIProviderManager()
        clients = [_PinnedClient(manager, m) for m in candidate_models()]
    if not clients:
        review.error = "未分配「主编复核润色模型」，已跳过（可在 AI 模型管理 → 任务路由里指定）"
        return review

    _, materials = fact_check_service.build_reference_materials_for_fact_check(
        art.get("project_id"), art["content"], hot_topic_id=art.get("hot_topic_id"), query_title=art["title"]
    )
    from finance_workbench.services import viral_learning_service

    evo_block = viral_learning_service.format_playbook_prompt_block(
        for_editor=True,
        content_kind=viral_learning_service.content_kind_for_article_type(str(art.get("article_type") or "viewpoint_micro")),
    )
    prompt = prompts.render_prompt(
        PROMPT_NAME,
        {
            "evolution_playbook_block": evo_block,
            "fact_materials_block": materials[:4000] or "（无外部素材，只能使用原稿里已有的事实）",
            "article_title": art["title"],
            "article_content": art["content"],
        },
    )

    parsed: dict | None = None
    used = None
    errors: list[str] = []
    for c in clients:
        name = str(getattr(c, "model", "") or "")
        review.tried_models.append(name)
        try:
            meta = ai_json.call_json_with_meta(
                purpose=PURPOSE, prompt_name=PROMPT_NAME, prompt=prompt, max_tokens=MAX_TOKENS, client=c
            )
        except Exception as exc:  # noqa: BLE001 - 换下一个模型
            logger.warning("editor review via %s failed: %s", name, exc)
            errors.append(f"{name}：{str(exc)[:120]}")
            continue
        parsed, used = meta["parsed"], meta
        review.model_name = str(meta.get("model") or name)
        break
    if parsed is None:
        review.error = "主编复核调用失败：" + "；".join(errors)
        return review

    review.ran = True
    try:
        review.score_7 = max(0, min(7, int(parsed.get("score_7"))))
    except (TypeError, ValueError):
        review.score_7 = None
    review.verdict = str(parsed.get("verdict") or "").strip()
    review.problems = [str(p).strip() for p in parsed.get("problems") or [] if str(p).strip()][:6]
    review.change_summary = str(parsed.get("change_summary") or "").strip()

    new_title = str(parsed.get("polished_title") or "").strip() or art["title"]
    new_content = str(parsed.get("polished_content") or "").strip()
    reason = polish_rejection(art["title"], art["content"], new_title, new_content, materials)
    if reason:
        review.rejected_reason = reason
        return review

    updated = writing_studio_repo.append_article_version(
        article_id,
        title=new_title,
        content=new_content,
        change_type="editor_polish",
        change_note=f"主编润色（{review.model_name}）：{review.change_summary or '去模板化润色'}",
        provider_name=str((used or {}).get("provider") or ""),
        model_name=review.model_name,
        prompt_name=PROMPT_NAME,
        prompt_version=prompts.prompt_version(PROMPT_NAME),
    )
    review.applied = True
    review.version_no = int(updated.get("version_no") or 0) or None
    return review
