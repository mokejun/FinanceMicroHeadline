"""微头条创作服务：草稿生成、AI 修改预览、人工编辑、历史版本与恢复。"""

from __future__ import annotations

import json

from finance_workbench import db
from finance_workbench.models import research, writing
from finance_workbench.services import ai_json, preference_service, prompts
from finance_workbench.services.ai_json import AIOutputError

SYSTEM_PROMPT = "你是严谨的财经微头条创作者。只使用给定资料中的事实，不编造数据或公司，不输出买卖建议，只输出合法 JSON。"
MAX_CONTEXT_CHARS = 6000

REWRITE_ACTIONS = {
    "polish": "AI 润色",
    "expand": "AI 扩写",
    "shorten": "AI 精简",
    "adjust_viewpoint": "AI 调整观点",
    "adjust_style": "AI 调整风格",
    "regenerate": "AI 重新生成",
}
_CHANGE_TYPE_FOR_ACTION = {action: f"ai_{action}" for action in REWRITE_ACTIONS}

TITLE_STYLE_LABELS = writing.TITLE_STYLES


class WritingError(Exception):
    """微头条创作业务错误（面向用户的中文说明）。"""


def _text_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _context_digest(task_id: int | None) -> tuple[str, list[str]]:
    """从研究任务汇总资料摘要，返回 (文本, 可作为来源的链接列表)。"""
    if not task_id:
        return "（未关联研究任务）", []
    task = research.get_task(task_id)
    if task is None:
        return "（研究任务不存在）", []
    sources = research.list_sources(task_id)
    urls: list[str] = []
    lines = [
        f"任务标题：{task['title']}",
        f"研究主题：{task['research_theme'] or '未填写'}",
        f"研究摘要：{task.get('research_summary') or '（尚未进行 AI 研究汇总）'}",
    ]
    chain = task.get("industry_chain") or {}
    if isinstance(chain, dict) and chain:
        chain_text = chain.get("summary") or chain.get("description") or ""
        if chain_text:
            lines.append(f"产业链梳理：{chain_text[:800]}")
    for source in sources[:8]:
        if source.get("url"):
            urls.append(source["url"])
        lines.append(f"--- 资料《{source['title']}》 来源：{source['source_name'] or '未知'} ---")
        if source.get("summary"):
            lines.append(f"摘要：{source['summary']}")
        if source.get("key_facts"):
            lines.append("要点：" + "；".join(str(x) for x in source["key_facts"][:6]))
        if source.get("related_data"):
            lines.append("数据：" + "；".join(str(x) for x in source["related_data"][:6]))
        content = (source.get("content") or "").strip()[:600]
        if content and not source.get("summary"):
            lines.append(f"正文节选：{content}")
    return "\n".join(lines)[:24000], urls


def _facts_by_type(task_id: int | None) -> dict[str, list[str]]:
    mapping = {
        "confirmed_fact": "confirmed_facts",
        "media_report": "media_reports",
        "unverified": "unverified_info",
        "inference": "reasonable_inferences",
        "opinion": "author_opinions",
    }
    result: dict[str, list[str]] = {field: [] for field in mapping.values()}
    if not task_id:
        return result
    for fact in research.list_facts(task_id):
        field = mapping.get(fact.get("fact_type"))
        if field:
            result[field].append(fact["content"])
    return result


def _sources_block(key_facts: list[str], sources: list[dict]) -> str:
    lines = ["关键事实："]
    for fact in key_facts or ["（无）"]:
        lines.append(f"- {fact}")
    lines.append("参考资料：")
    if sources:
        for source in sources:
            lines.append(f"- {source.get('title', '')} {source.get('url', '')} {source.get('source', '')}")
    else:
        lines.append("- （无）")
    return "\n".join(lines)


def _prep_answers(value) -> list[dict]:
    """写作前先回答的 5 个问题：规整为 [{"question": ..., "answer": ...}]。"""
    if not isinstance(value, list):
        return []
    result: list[dict] = []
    for item in value:
        if isinstance(item, dict):
            question = str(item.get("question") or "").strip()
            answer = str(item.get("answer") or "").strip()
            if question or answer:
                result.append({"question": question, "answer": answer})
        elif isinstance(item, str) and item.strip():
            result.append({"question": "", "answer": item.strip()})
    return result


def normalize_written(data) -> dict:
    """校验并规整 AI 生成/改写的微头条结果。"""
    if not isinstance(data, dict):
        raise AIOutputError("微头条生成结果必须是 JSON 对象")
    content = str(data.get("content") or "").strip()
    if not content:
        raise AIOutputError("微头条生成结果缺少正文 content 字段")
    title = str(data.get("title") or data.get("recommended_title") or "").strip()
    recommended_title = str(data.get("recommended_title") or title).strip()
    title_options: list[dict] = []
    raw_options = data.get("title_options")
    if isinstance(raw_options, list):
        for item in raw_options:
            if isinstance(item, dict):
                style = str(item.get("style") or "").strip().upper()
                option_title = str(item.get("title") or "").strip()
            else:
                style, option_title = "", str(item).strip()
            if option_title and style in TITLE_STYLE_LABELS:
                title_options.append({"style": style, "title": option_title})
    if not title and title_options:
        title = recommended_title or title_options[0]["title"]
    if not recommended_title:
        recommended_title = title
    sources: list[dict] = []
    raw_sources = data.get("sources")
    if isinstance(raw_sources, list):
        for item in raw_sources:
            if isinstance(item, str):
                item = {"title": item}
            if not isinstance(item, dict):
                continue
            source_title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            if not source_title and not url:
                continue
            if url and not url.startswith(("http://", "https://")):
                url = ""
            sources.append({"title": source_title, "url": url, "source": str(item.get("source") or "").strip()})
    return {
        "recommended_title": recommended_title,
        "title": title or recommended_title,
        "title_options": title_options,
        "content": content,
        "core_viewpoint": str(data.get("core_viewpoint") or "").strip(),
        "key_facts": _text_list(data.get("key_facts")),
        "sources": sources,
        "uncertainties": _text_list(data.get("uncertainties")),
        "interaction_question": str(data.get("interaction_question") or "").strip(),
        "prep_answers": _prep_answers(data.get("prep_answers")),
    }


def generate_draft(
    task_id: int,
    *,
    version_style: str = "hotspot_view",
    target_length: int = writing.DEFAULT_LENGTH,
    title_style: str = "A",
    extra_instructions: str = "",
    client=None,
) -> dict:
    """根据研究任务生成微头条草稿并保存为新草稿（版本 1）。"""
    if version_style not in writing.STYLE_VERSIONS:
        raise WritingError(f"无效的创作角度：{version_style}")
    if title_style not in TITLE_STYLE_LABELS:
        raise WritingError(f"无效的标题风格：{title_style}")
    task = research.get_task(task_id)
    if task is None:
        raise WritingError(f"研究任务不存在：#{task_id}")
    sources = research.list_sources(task_id)
    if not sources and not task.get("research_summary"):
        raise WritingError("该研究任务还没有资料或研究摘要，请先在「资料研究」补充资料并完成整理。")
    context, allowed_urls = _context_digest(task_id)
    facts = _facts_by_type(task_id)

    def _lines(items: list[str]) -> str:
        return "\n".join(f"- {item}" for item in items[:20]) if items else "（无）"

    variables = {
        "version_style": version_style,
        "version_style_label": writing.STYLE_VERSIONS[version_style],
        "target_length": int(target_length),
        "title_style": title_style,
        "title_style_label": TITLE_STYLE_LABELS[title_style],
        "task_title": task["title"],
        "research_theme": task["research_theme"] or "（未填写）",
        "research_summary": task.get("research_summary") or "（无）",
        "industry_chain": json.dumps(task.get("industry_chain") or {}, ensure_ascii=False),
        "open_questions": _lines(task.get("open_questions") or []),
        "research_risks": _lines(task.get("research_risks") or []),
        "sources_digest": context,
        "confirmed_facts": _lines(facts["confirmed_facts"]),
        "media_reports": _lines(facts["media_reports"]),
        "unverified_info": _lines(facts["unverified_info"]),
        "reasonable_inferences": _lines(facts["reasonable_inferences"]),
        "author_opinions": _lines(facts["author_opinions"]),
    }
    pref_block = preference_service.build_preference_prompt_block()
    merged_extra = "\n\n".join(part for part in [extra_instructions.strip(), pref_block] if part)
    variables["extra_instructions"] = merged_extra or "（无）"
    prompt = prompts.render_prompt("micro_headline_writing", variables)
    parsed, _raw, model = ai_json.call_json(
        purpose="micro_headline_writing",
        prompt_name="micro_headline_writing",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=5000,
        expect=dict,
        client=client,
    )
    normalized = normalize_written(parsed)
    for source in normalized["sources"]:
        if source["url"] and source["url"] not in allowed_urls:
            source["url"] = ""
    draft_id = writing.create_draft(
        task_id=task_id,
        topic_id=task.get("topic_id"),
        title=normalized["title"],
        recommended_title=normalized["recommended_title"],
        title_options=normalized["title_options"],
        content=normalized["content"],
        core_viewpoint=normalized["core_viewpoint"],
        key_facts=normalized["key_facts"],
        sources=normalized["sources"],
        uncertainties=normalized["uncertainties"],
        interaction_question=normalized["interaction_question"],
        prep_answers=normalized["prep_answers"],
        version_style=version_style,
        target_length=int(target_length),
        initial_change_type="ai_generated",
        initial_change_note=f"AI 生成（{writing.STYLE_VERSIONS[version_style]}，模型 {model}）",
    )
    return {"draft_id": draft_id, "model": model, "draft": writing.get_draft(draft_id)}


def save_user_edit(
    draft_id: int,
    *,
    title: str,
    content: str,
    core_viewpoint: str = "",
    interaction_question: str = "",
    change_type: str = "user_edit",
    change_note: str = "",
) -> dict:
    """人工编辑保存：更新草稿主表并追加一个新版本。内容无变化时不追加。"""
    draft = writing.get_draft(draft_id)
    if draft is None:
        raise WritingError(f"草稿不存在：#{draft_id}")
    if (
        draft["title"] == (title or "").strip()
        and draft["content"] == (content or "")
        and draft["core_viewpoint"] == (core_viewpoint or "").strip()
        and draft["interaction_question"] == (interaction_question or "").strip()
    ):
        return {"draft_id": draft_id, "version_no": draft["latest_version_no"], "changed": False}
    writing.update_draft(
        draft_id,
        title=title,
        content=content,
        core_viewpoint=core_viewpoint,
        interaction_question=interaction_question,
    )
    updated = writing.get_draft(draft_id)
    version = writing.add_version(
        draft_id,
        title=updated["title"],
        content=updated["content"],
        core_viewpoint=updated["core_viewpoint"],
        interaction_question=updated["interaction_question"],
        change_type=change_type,
        change_note=change_note,
        snapshot=writing._snapshot_from_draft(updated),
    )
    return {"draft_id": draft_id, "version_no": version["version_no"], "changed": True}


def preview_rewrite(
    draft_id: int,
    action: str,
    *,
    instructions: str = "",
    target_length: int | None = None,
    client=None,
) -> dict:
    """生成 AI 修改预览（不写入草稿与版本）。用户确认后才调用 apply_rewrite。"""
    if action not in REWRITE_ACTIONS:
        raise WritingError(f"无效的 AI 修改动作：{action}")
    draft = writing.get_draft(draft_id)
    if draft is None:
        raise WritingError(f"草稿不存在：#{draft_id}")
    if not (draft["content"] or "").strip():
        raise WritingError("草稿正文为空，无法进行 AI 修改。")
    if action in ("adjust_viewpoint", "adjust_style") and not instructions.strip():
        raise WritingError(f"「{REWRITE_ACTIONS[action]}」需要填写修改要求。")
    length = int(target_length or draft.get("target_length") or writing.DEFAULT_LENGTH)
    context, _urls = _context_digest(draft.get("task_id"))
    prompt = prompts.render_prompt(
        "micro_headline_rewrite",
        {
            "action": action,
            "action_label": REWRITE_ACTIONS[action],
            "instructions": instructions.strip() or "（无特别要求）",
            "target_length": length,
            "version_style": draft["version_style"],
            "version_style_label": writing.STYLE_VERSIONS.get(draft["version_style"], draft["version_style"]),
            "title": draft["title"],
            "core_viewpoint": draft["core_viewpoint"] or "（无）",
            "content": draft["content"],
            "key_facts": _sources_block(draft["key_facts"], draft["sources"]),
            "uncertainties": "\n".join(f"- {item}" for item in draft["uncertainties"]) or "（无）",
            "sources_digest": context,
            "interaction_question": draft["interaction_question"] or "（无）",
        },
    )
    parsed, _raw, model = ai_json.call_json(
        purpose="micro_headline_rewrite",
        prompt_name="micro_headline_rewrite",
        prompt=prompt,
        system=SYSTEM_PROMPT,
        max_tokens=5000,
        expect=dict,
        client=client,
    )
    normalized = normalize_written({**parsed, "recommended_title": parsed.get("title") or draft["title"]})
    preview = {
        "draft_id": draft_id,
        "action": action,
        "action_label": REWRITE_ACTIONS[action],
        "model": model,
        "instructions": instructions.strip(),
        "title": normalized["title"] or draft["title"],
        "content": normalized["content"],
        "core_viewpoint": normalized["core_viewpoint"] or draft["core_viewpoint"],
        "interaction_question": normalized["interaction_question"] or draft["interaction_question"],
        "uncertainties": normalized["uncertainties"] or draft["uncertainties"],
        "change_note": str(parsed.get("change_note") or "").strip(),
        "word_count": writing.count_chars(normalized["content"]),
    }
    return preview


def apply_rewrite(draft_id: int, preview: dict) -> dict:
    """用户确认后应用 AI 修改预览：更新草稿并追加版本。"""
    draft = writing.get_draft(draft_id)
    if draft is None:
        raise WritingError(f"草稿不存在：#{draft_id}")
    action = preview.get("action")
    if action not in REWRITE_ACTIONS:
        raise WritingError("预览数据无效，请重新生成。")
    content = str(preview.get("content") or "").strip()
    if not content:
        raise WritingError("预览内容为空，无法应用。")
    title = str(preview.get("title") or draft["title"]).strip()
    writing.update_draft(
        draft_id,
        title=title,
        content=content,
        core_viewpoint=str(preview.get("core_viewpoint") or draft["core_viewpoint"]),
        interaction_question=str(preview.get("interaction_question") or draft["interaction_question"]),
        uncertainties=preview.get("uncertainties") or draft["uncertainties"],
    )
    updated = writing.get_draft(draft_id)
    note = str(preview.get("change_note") or "").strip() or f"AI {REWRITE_ACTIONS[action]}"
    if preview.get("instructions"):
        note = f"{note}（要求：{preview['instructions'][:80]}）"
    version = writing.add_version(
        draft_id,
        title=updated["title"],
        content=updated["content"],
        core_viewpoint=updated["core_viewpoint"],
        interaction_question=updated["interaction_question"],
        change_type=_CHANGE_TYPE_FOR_ACTION[action],
        change_note=note,
        snapshot=writing._snapshot_from_draft(updated),
    )
    return {"draft_id": draft_id, "version_no": version["version_no"], "version": version}


def restore_version(draft_id: int, version_id: int) -> dict:
    """恢复到指定历史版本：把该版本内容写回草稿并追加一条新版本（历史不删除）。"""
    draft = writing.get_draft(draft_id)
    if draft is None:
        raise WritingError(f"草稿不存在：#{draft_id}")
    version = writing.get_version(version_id)
    if version is None or version["draft_id"] != draft_id:
        raise WritingError(f"版本不存在：#{version_id}")
    snapshot = version.get("snapshot") or {}
    fields: dict = {
        "title": version["title"],
        "content": version["content"],
        "core_viewpoint": version["core_viewpoint"],
        "interaction_question": version["interaction_question"],
    }
    for key in ("recommended_title", "title_options", "key_facts", "sources", "uncertainties", "prep_answers", "target_length"):
        if key in snapshot and snapshot[key] not in (None, ""):
            fields[key] = snapshot[key]
    if snapshot.get("version_style") in writing.STYLE_VERSIONS:
        fields["version_style"] = snapshot["version_style"]
    writing.update_draft(draft_id, **fields)
    updated = writing.get_draft(draft_id)
    new_version = writing.add_version(
        draft_id,
        title=updated["title"],
        content=updated["content"],
        core_viewpoint=updated["core_viewpoint"],
        interaction_question=updated["interaction_question"],
        change_type="restore",
        change_note=f"恢复到版本 v{version['version_no']}",
        snapshot=writing._snapshot_from_draft(updated),
    )
    return {"draft_id": draft_id, "restored_from": version["version_no"], "version_no": new_version["version_no"]}


class WritingService:
    """微头条创作服务入口。"""

    error_cls = WritingError

    def __init__(self, client=None) -> None:
        self._client = client

    def list_drafts(self, **kwargs) -> list[dict]:
        return writing.list_drafts(**kwargs)

    def get_draft(self, draft_id: int) -> dict | None:
        return writing.get_draft(draft_id)

    def delete_draft(self, draft_id: int) -> bool:
        return writing.delete_draft(draft_id)

    def create_blank_draft(self, title: str, **kwargs) -> int:
        return writing.create_draft(
            title=title,
            initial_change_type="manual_new",
            initial_change_note=kwargs.pop("initial_change_note", "新建空白草稿"),
            **kwargs,
        )

    def generate_draft(self, task_id: int, **kwargs) -> dict:
        return generate_draft(task_id, client=self._client, **kwargs)

    def save_user_edit(self, draft_id: int, **kwargs) -> dict:
        return save_user_edit(draft_id, **kwargs)

    def preview_rewrite(self, draft_id: int, action: str, **kwargs) -> dict:
        return preview_rewrite(draft_id, action, client=self._client, **kwargs)

    def apply_rewrite(self, draft_id: int, preview: dict) -> dict:
        return apply_rewrite(draft_id, preview)

    def restore_version(self, draft_id: int, version_id: int) -> dict:
        return restore_version(draft_id, version_id)

    def list_versions(self, draft_id: int) -> list[dict]:
        return writing.list_versions(draft_id)

    def update_draft(self, draft_id: int, **fields) -> bool:
        return writing.update_draft(draft_id, **fields)
