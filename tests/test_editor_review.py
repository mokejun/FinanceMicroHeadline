"""一键出稿最后一步：主编复核润色与润色稿本地校验。"""

from __future__ import annotations

import json

import pytest

from finance_workbench.models import hot_topics_repo, writing_studio_repo
from finance_workbench.services import editor_review_service, quick_draft_service
from finance_workbench.services.ai_provider_manager import AIProviderManagerError

pytestmark = pytest.mark.usefixtures("fcp_workspace")

DRAFT = "央行宣布降准，市场第一反应是利好银行。\n\n但对中小银行来说，负债端压力缓解比放贷能力更重要。"
GOOD_POLISH = "我认为降准真正松口气的是中小银行。\n\n市场第一反应是利好银行，但负债端压力缓解，比放贷能力更重要。"
EDITOR_MARK = "资深主编"


def _review_json(content: str, title: str = "降准之后，中小银行先松口气") -> str:
    return json.dumps(
        {
            "score_7": 4,
            "verdict": "观点有了，论据太薄",
            "problems": ["开头像新闻导语", "只有一个论据"],
            "polished_title": title,
            "polished_content": content,
            "change_summary": "首句亮观点",
        },
        ensure_ascii=False,
    )


class _Client:
    model = "fake-writer"
    provider_name = "模拟"

    def __init__(self, polish: str = GOOD_POLISH):
        self.polish = polish
        self.calls = 0
        self.editor_prompts: list[str] = []

    def complete(self, prompt, *, system=None, max_tokens=4096):
        self.calls += 1
        if EDITOR_MARK in prompt:
            self.editor_prompts.append(prompt)
            return _review_json(self.polish)
        if self.calls == 1:
            variant = {"variant_key": "A", "title": "降准落地后，真正松口气的是谁", "content": DRAFT, "core_viewpoint": "降准对中小银行负债端更有意义"}
            return json.dumps({"variants": [variant]}, ensure_ascii=False)
        return "{}"


def _make_article(**kw) -> int:
    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准0.5个百分点", published_at="2026-12-25 08:00:00")
    res = quick_draft_service.run_quick_draft(
        topic_id, angle="降准对中小银行负债端更有意义", auto_fix=False, editor_review=False, client=kw.get("client") or _Client()
    )
    return int(res.article_id)


def test_polish_rejection_catches_new_numbers_english_and_harsh_words():
    ok = editor_review_service.polish_rejection("t", DRAFT, "t", GOOD_POLISH, "")
    assert ok == ""
    nums = editor_review_service.polish_rejection("t", DRAFT, "t", GOOD_POLISH.replace("中小银行。", "中小银行，增速骤降至6%。"), "")
    assert "数字" in nums
    assert "上百亿" in editor_review_service.polish_rejection("t", DRAFT, "t", GOOD_POLISH.replace("中小银行。", "中小银行，规模上百亿。"), "")
    assert "七成" in editor_review_service.polish_rejection("t", DRAFT, "t", GOOD_POLISH.replace("中小银行。", "中小银行，七成受益。"), "")
    assert editor_review_service.polish_rejection("t", DRAFT, "t", GOOD_POLISH + "这是KPI。", "").startswith("夹杂英文")
    assert "过激" in editor_review_service.polish_rejection("t", DRAFT, "t", GOOD_POLISH.replace("更重要", "简直扯淡"), "")
    # 素材里有的数字可以用
    assert editor_review_service.polish_rejection("t", DRAFT, "t", GOOD_POLISH.replace("降准", "降准0.5个百分点", 1), "降准0.5个百分点") == ""


def test_review_applies_good_polish_as_new_version():
    aid = _make_article()
    before = writing_studio_repo.get_generated_article(aid)
    rev = editor_review_service.review_and_polish(aid, client=_Client())
    assert rev.ran and rev.applied and rev.score_7 == 4
    after = writing_studio_repo.get_generated_article(aid)
    assert after["content"] == GOOD_POLISH
    assert int(after["version_no"]) == rev.version_no == int(before["version_no"]) + 1


def test_review_rejects_polish_that_adds_numbers_but_keeps_comments():
    aid = _make_article()
    before = writing_studio_repo.get_generated_article(aid)
    rev = editor_review_service.review_and_polish(aid, client=_Client(GOOD_POLISH.replace("中小银行。", "中小银行，规模上百亿。")))
    assert rev.ran and not rev.applied
    assert rev.problems == ["开头像新闻导语", "只有一个论据"]
    assert rev.rejected_reason.startswith("出现原稿和素材里都没有的数字")
    assert writing_studio_repo.get_generated_article(aid)["version_no"] == before["version_no"]


def test_review_skips_when_no_editor_model_assigned():
    aid = _make_article()
    rev = editor_review_service.review_and_polish(aid)
    assert not rev.ran and "未分配" in rev.error


def test_review_falls_back_to_next_model_when_first_fails(monkeypatch):
    aid = _make_article()

    class _Pinned:
        def __init__(self, manager, model_rec):
            self.model = model_rec["model_name"]

        def complete(self, prompt, *, system=None, max_tokens=1024):
            if self.model == "quota-out":
                raise AIProviderManagerError("429 RESOURCE_EXHAUSTED")
            return _review_json(GOOD_POLISH)

    monkeypatch.setattr(editor_review_service, "candidate_models", lambda: [{"model_name": "quota-out"}, {"model_name": "backup"}])
    monkeypatch.setattr(editor_review_service, "_PinnedClient", _Pinned)
    rev = editor_review_service.review_and_polish(aid)
    assert rev.tried_models == ["quota-out", "backup"]
    assert rev.applied and rev.model_name == "backup"


def test_quick_draft_runs_editor_step_last():
    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准0.5个百分点", published_at="2026-12-25 08:00:00")
    client = _Client()
    res = quick_draft_service.run_quick_draft(topic_id, angle="降准对中小银行负债端更有意义", client=client)
    assert client.editor_prompts and res.editor_review.get("applied")
    assert writing_studio_repo.get_generated_article(res.article_id)["content"] == GOOD_POLISH
    keys = [k for k, s, _ in res.steps if s != "running"]
    assert keys.index("editor") < keys.index("final_check")
