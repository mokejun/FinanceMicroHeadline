import json

import pytest

from finance_workbench import config, db
from finance_workbench.models import research, writing
from finance_workbench.services import research_service, writing_service


class FakeClient:
    def __init__(self, responses, *, model="fake-model", base_url="https://fake.local"):
        self.responses = responses
        self.calls = []
        self.model = model
        self.base_url = base_url

    def complete(self, prompt, *, system=None, max_tokens=1024):
        self.calls.append({"prompt": prompt, "system": system, "max_tokens": max_tokens})
        item = self.responses.pop(0) if isinstance(self.responses, list) else self.responses
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "writing.db")
    db.init_db()


def _task_with_source():
    task_id = research.create_task("储能研究", research_theme="储能")
    research.update_task(task_id, research_summary="储能行业保持增长。")
    research_service.add_paste_source(
        task_id, "资料一", "某储能公司2025年营收10.5亿元。", source_name="年报", source_grade="A", url="https://example.com/annual"
    )
    return task_id


WRITE_JSON = {
    "recommended_title": "储能大单落地，我最关注的不是金额",
    "title_options": [
        {"style": "A", "title": "储能大单落地：金额之外更该看什么"},
        {"style": "B", "title": "这笔储能大单，我认为关键是履约"},
        {"style": "C", "title": "从电芯到系统：储能产业链的新信号"},
    ],
    "core_viewpoint": "关注储能订单的履约节奏，而非公告金额。",
    "content": "某储能公司公告签订框架协议。\n\n据公司公告，金额未披露。\n\n我认为更值得追踪的是正式合同何时落地。\n\n你怎么看？",
    "key_facts": ["签订框架协议", "金额未披露"],
    "sources": [{"title": "资料一", "url": "https://example.com/annual", "source": "年报"}],
    "uncertainties": ["正式合同尚未签订"],
    "interaction_question": "你认为这份框架协议何时能转化为正式合同？",
}


def test_generate_draft_and_version_history():
    task_id = _task_with_source()
    client = FakeClient([json.dumps(WRITE_JSON, ensure_ascii=False)])
    result = writing_service.generate_draft(task_id, version_style="industry_chain", client=client)
    draft_id = result["draft_id"]
    draft = writing.get_draft(draft_id)
    assert draft["title"] == WRITE_JSON["recommended_title"]
    assert draft["status"] == "draft"
    assert draft["version_style"] == "industry_chain"
    assert len(draft["title_options"]) == 3
    assert draft["word_count"] == writing.count_chars(WRITE_JSON["content"])
    assert draft["version_count"] == 1
    versions = writing.list_versions(draft_id)
    assert versions[0]["change_type"] == "ai_generated"
    assert versions[0]["snapshot"]["version_style"] == "industry_chain"
    assert "产业链分析型" in client.calls[0]["prompt"]
    assert "某储能公司2025年营收10.5亿元" in client.calls[0]["prompt"]


def test_generate_draft_validation_and_failure_does_not_persist():
    task_id = research.create_task("空任务")
    with pytest.raises(writing_service.WritingError):
        writing_service.generate_draft(task_id, client=FakeClient(["{}"]))
    with pytest.raises(writing_service.WritingError):
        writing_service.generate_draft(task_id, version_style="bad")
    with pytest.raises(writing_service.WritingError):
        writing_service.generate_draft(99999, client=FakeClient(["{}"]))

    task_id2 = _task_with_source()
    with pytest.raises(writing_service.AIOutputError):
        writing_service.generate_draft(task_id2, client=FakeClient(["抱歉无法生成"]))
    assert writing.list_drafts() == []
    with pytest.raises(writing_service.AIOutputError):
        writing_service.normalize_written({"recommended_title": "只有标题"})


def test_preview_rewrite_requires_confirm_and_appends_version():
    task_id = _task_with_source()
    client = FakeClient([json.dumps(WRITE_JSON, ensure_ascii=False)])
    draft_id = writing_service.generate_draft(task_id, client=client)["draft_id"]

    before = writing.get_draft(draft_id)
    rewrite_json = {
        "title": "储能大单落地，我最关注的不是金额",
        "content": "改写后的正文内容，更口语化。",
        "core_viewpoint": "改写后的观点",
        "interaction_question": "你怎么看？",
        "uncertainties": ["仍需核实金额"],
        "change_note": "润色了表达，事实未改",
    }
    client2 = FakeClient([json.dumps(rewrite_json, ensure_ascii=False)])
    preview = writing_service.preview_rewrite(draft_id, "polish", client=client2)
    assert preview["content"] == "改写后的正文内容，更口语化。"
    assert preview["action_label"] == "AI 润色"
    assert "润色了表达" in preview["change_note"]
    # 预览阶段不写入草稿
    unchanged = writing.get_draft(draft_id)
    assert unchanged["content"] == before["content"]
    assert unchanged["version_count"] == 1

    applied = writing_service.apply_rewrite(draft_id, preview)
    assert applied["version_no"] == 2
    after = writing.get_draft(draft_id)
    assert after["content"] == "改写后的正文内容，更口语化。"
    assert after["core_viewpoint"] == "改写后的观点"
    assert after["uncertainties"] == ["仍需核实金额"]
    assert after["version_count"] == 2
    latest = writing.list_versions(draft_id)[0]
    assert latest["change_type"] == "ai_polish"
    assert "润色了表达" in latest["change_note"]

    # 必须填写修改要求
    with pytest.raises(writing_service.WritingError):
        writing_service.preview_rewrite(draft_id, "adjust_viewpoint", client=FakeClient(["{}"]))
    preview2 = writing_service.preview_rewrite(
        draft_id, "adjust_style", instructions="更口语", client=FakeClient([json.dumps(rewrite_json, ensure_ascii=False)])
    )
    assert preview2["action_label"] == "AI 调整风格"
    with pytest.raises(writing_service.WritingError):
        writing_service.preview_rewrite(draft_id, "bad_action", client=FakeClient(["{}"]))


def test_user_edit_and_restore_version():
    task_id = _task_with_source()
    client = FakeClient([json.dumps(WRITE_JSON, ensure_ascii=False)])
    draft_id = writing_service.generate_draft(task_id, client=client)["draft_id"]

    # 内容无变化不追加版本
    same = writing_service.save_user_edit(
        draft_id,
        title=WRITE_JSON["recommended_title"],
        content=WRITE_JSON["content"],
        core_viewpoint=WRITE_JSON["core_viewpoint"],
        interaction_question=WRITE_JSON["interaction_question"],
    )
    assert same["changed"] is False
    assert writing.get_draft(draft_id)["version_count"] == 1

    edited = writing_service.save_user_edit(
        draft_id,
        title="人工修改标题",
        content="人工修改后的正文",
        core_viewpoint="人工观点",
        interaction_question="人工问题",
        change_note="手动润色",
    )
    assert edited["changed"] is True and edited["version_no"] == 2
    assert writing.get_draft(draft_id)["title"] == "人工修改标题"
    v2 = writing.list_versions(draft_id)[0]
    assert v2["change_type"] == "user_edit" and v2["change_note"] == "手动润色"
    assert v2["snapshot"]["version_style"] == "hotspot_view"

    v1 = [v for v in writing.list_versions(draft_id) if v["version_no"] == 1][0]
    restored = writing_service.restore_version(draft_id, v1["id"])
    assert restored["restored_from"] == 1 and restored["version_no"] == 3
    draft = writing.get_draft(draft_id)
    assert draft["content"] == WRITE_JSON["content"]
    assert draft["title"] == WRITE_JSON["recommended_title"]
    assert draft["version_count"] == 3
    history = writing.list_versions(draft_id)
    assert [v["version_no"] for v in history] == [3, 2, 1]  # 旧版本永不删除
    assert history[0]["change_type"] == "restore"

    with pytest.raises(writing_service.WritingError):
        writing_service.restore_version(draft_id, 99999)


def test_blank_draft_and_changes_request_action():
    draft_id = writing_service.WritingService().create_blank_draft("空白草稿")
    draft = writing.get_draft(draft_id)
    assert draft["version_count"] == 1
    assert writing.list_versions(draft_id)[0]["change_type"] == "manual_new"
    with pytest.raises(writing_service.WritingError):
        writing_service.preview_rewrite(draft_id, "polish", client=FakeClient(["{}"]))  # 空正文
    assert writing_service.preview_rewrite  # exists


def test_source_urls_filtered_and_title_style_in_prompt():
    task_id = _task_with_source()
    payload = dict(WRITE_JSON)
    payload["sources"] = [
        {"title": "真资料", "url": "https://example.com/annual", "source": "年报"},
        {"title": "编造链接", "url": "https://fake.example.com/x", "source": "未知"},
    ]
    client = FakeClient([json.dumps(payload, ensure_ascii=False)])
    draft_id = writing_service.generate_draft(task_id, title_style="C", client=client)["draft_id"]
    sources = writing.get_draft(draft_id)["sources"]
    assert sources[0]["url"] == "https://example.com/annual"
    assert sources[1]["url"] == ""
    assert "产业研究型" in client.calls[0]["prompt"]
