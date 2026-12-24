"""第二阶段：个人写作知识库（账号定位、优秀案例、偏好、反馈）与热点-文章研究关联。"""

from __future__ import annotations

import pytest

from finance_workbench.models import feedback_repo, hot_topics_repo, preferences_repo, relations_repo
from finance_workbench.services import material_storage, preference_service

pytestmark = pytest.mark.usefixtures("fcp_workspace")


def _pref() -> int:
    pid = preferences_repo.save_preference(profile_name="主账号", account_positioning="财经产业链研究", is_active=True)
    preferences_repo.update_preference_extras(
        pid,
        account_goals=["产业链研究", "避免 AI 腔"],
        liked_styles="短句、数据先行",
        disliked_styles="空洞口号",
        common_structures="现象-数据-产业链-风险",
        title_preference="具体数字",
        opening_preference="用一个反常识数据开头",
    )
    return pid


def test_account_positioning_and_style_preferences_persist():
    pid = _pref()
    pref = preferences_repo.get_preference(pid)
    assert pref["account_goals"] == ["产业链研究", "避免 AI 腔"]
    assert pref["opening_preference"] == "用一个反常识数据开头"
    # 原有保存接口不会清空新增字段
    preferences_repo.save_preference(profile_name="主账号", account_positioning="改了定位", is_active=True)
    pref = preferences_repo.get_preference(pid)
    assert pref["account_positioning"] == "改了定位" and pref["liked_styles"] == "短句、数据先行"
    with pytest.raises(ValueError):
        preferences_repo.update_preference_extras(pid, unknown_field="x")


def test_excellent_case_with_reason_structure_and_types():
    art = material_storage.save_pasted_material(title="好文章", content="正文" * 50)
    eid = preferences_repo.add_writing_example(
        title="好文章", content="正文", article_id=art["id"], source_url="https://a.com/x",
        excellent_reason="数据扎实", structure_notes="三段式", expression_notes="短句",
        applicable_types=["产业链深度文章"],
    )
    ex = next(e for e in preferences_repo.list_writing_examples(example_type="positive") if e["id"] == eid)
    assert ex["excellent_reason"] == "数据扎实" and ex["applicable_types"] == ["产业链深度文章"] and ex["article_id"] == art["id"]
    with pytest.raises(ValueError):
        preferences_repo.add_writing_example(title="x", content="", source_url="ftp://bad")


def test_feedback_types_validation_and_summary():
    fid = feedback_repo.add_feedback("topic_analysis", 1, ["分析太浅", "需要更多数据"], "多给点出货量数据")
    feedback_repo.add_feedback("article_analysis", 2, ["分析太浅"])
    assert feedback_repo.feedback_summary()["分析太浅"] == 2
    assert feedback_repo.list_feedback(target_type="topic_analysis")[0]["id"] == fid
    with pytest.raises(feedback_repo.FeedbackError):
        feedback_repo.add_feedback("topic_analysis", 1, ["胡乱类型"])
    with pytest.raises(feedback_repo.FeedbackError):
        feedback_repo.add_feedback("topic_analysis", 1, [], "  ")


def test_preference_block_injects_goals_cases_and_feedback():
    _pref()
    preferences_repo.add_writing_example(title="范文A", content="x", excellent_reason="开头抓人")
    feedback_repo.add_feedback("topic_analysis", 1, ["需要更多产业链分析"], "要拆到设备环节")
    block = preference_service.build_preference_prompt_block()
    assert "账号目标：产业链研究、避免 AI 腔" in block
    assert "开头偏好：用一个反常识数据开头" in block
    assert "开头抓人" in block
    assert "需要更多产业链分析" in block and "要拆到设备环节" in block


def test_topic_article_relations_tags_and_collection_export():
    tid, _ = hot_topics_repo.create_hot_topic(
        title="HBM 供不应求推动存储涨价", industries=["存储芯片"], keywords=["HBM"], source_url="https://n.com/1"
    )
    a1 = material_storage.save_pasted_material(title="存储周期深度", content="HBM 需求" * 40, industry="存储芯片", keywords=["HBM"])
    a2 = material_storage.save_pasted_material(title="机器人减速器", content="减速器" * 40, industry="机器人")
    suggestions = relations_repo.suggest_articles_for_topic(tid)
    assert suggestions and suggestions[0][0]["id"] == a1["id"]
    assert all(s[0]["id"] != a2["id"] for s in suggestions)

    rid = relations_repo.link_topic_article(tid, a1["id"], relation_type="background", note="背景资料")
    relations_repo.link_topic_article(tid, a1["id"], relation_type="reference", note="改为参考写法")
    linked = relations_repo.articles_for_topic(tid)
    assert len(linked) == 1 and linked[0]["relation_type"] == "reference" and linked[0]["relation_id"] == rid
    assert relations_repo.topics_for_article(a1["id"])[0]["id"] == tid
    assert relations_repo.suggest_articles_for_topic(tid) == [] or all(
        s[0]["id"] != a1["id"] for s in relations_repo.suggest_articles_for_topic(tid)
    )

    relations_repo.add_tag("hot_topic", tid, "company", "某存储公司", note="待核实")
    relations_repo.add_tag("article", a1["id"], "company", "某存储公司")
    relations_repo.add_tag("hot_topic", tid, "industry", "存储芯片")
    found = relations_repo.entities_by_tag("company", "某存储公司")
    assert [t["id"] for t in found["topics"]] == [tid] and [a["id"] for a in found["articles"]] == [a1["id"]]
    assert any(c["tag_value"] == "某存储公司" and c["cnt"] == 2 for c in relations_repo.tag_cloud())
    with pytest.raises(relations_repo.RelationError):
        relations_repo.add_tag("hot_topic", tid, "company", " ")

    md = relations_repo.research_collection_markdown(tid)
    assert "存储周期深度" in md and "上市公司：某存储公司（待核实）" in md and "参考写法" in md

    relations_repo.unlink(rid)
    assert relations_repo.articles_for_topic(tid) == []


def test_deleting_user_topic_cascades_relations():
    tid, _, _ = __import__("finance_workbench.services.radar_service", fromlist=["x"]).add_manual_hotspot(title="手动热点用于级联测试")
    art = material_storage.save_pasted_material(title="文章X", content="内容" * 30)
    relations_repo.link_topic_article(tid, art["id"])
    relations_repo.add_tag("hot_topic", tid, "keyword", "测试")
    hot_topics_repo.delete_user_added([tid])
    assert relations_repo.topics_for_article(art["id"]) == []
    assert relations_repo.list_tags("hot_topic", tid) == []
