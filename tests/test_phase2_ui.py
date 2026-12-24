"""第二阶段页面交互测试（Streamlit AppTest，隔离数据库）。"""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from finance_workbench import config
from finance_workbench.models import hot_topics_repo, sources_repo

pytestmark = pytest.mark.usefixtures("fcp_workspace")


def _page(module: str, state: dict | None = None) -> AppTest:
    at = AppTest.from_string(
        f"from finance_workbench.ui.pages import {module}\n{module}.render()\n", default_timeout=30
    )
    for k, v in (state or {}).items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def _all_text(at: AppTest) -> str:
    parts = []
    for kind in ("markdown", "caption", "info", "success", "warning", "error", "title", "subheader"):
        parts.extend(str(e.value) for e in getattr(at, kind))
    return "\n".join(parts)


def _button(at: AppTest, label: str, index: int = 0):
    return [b for b in at.button if b.label == label][index]


# ---------- 财经热点雷达 ----------


def test_radar_empty_state_and_no_search_api_notice():
    at = _page("radar")
    text = _all_text(at)
    assert "没有符合条件的热点" in text
    assert "不是全网搜索" in text


def test_radar_manual_add_then_list_favorite_and_filter():
    at = _page("radar")
    at.text_input(key="radar_m_title").input("工信部发布人形机器人创新指导意见")
    at.text_input(key="radar_m_url").input("https://example.gov.cn/robot")
    at.text_input(key="radar_m_pub").input(hot_topics_repo.normalize_time("2026-12-23 09:30")[:16])
    at.checkbox(key="radar_m_fetch").uncheck()
    [b for b in at.button if b.label == "添加到热点雷达"][0].click().run()
    assert not at.exception
    assert any("已添加热点" in s.value for s in at.success)

    at = _page("radar")
    text = _all_text(at)
    assert "工信部发布人形机器人创新指导意见" in text
    assert "发布 2026-12-23 09:30" in text
    assert "机器人" in text  # 自动归类
    assert "查看原文" in text
    _button(at, "收藏").click().run()
    assert hot_topics_repo.list_hot_topics(favorite_only=True)[1] == 1

    # 关键词筛选无结果时显示空状态
    at = _page("radar")
    at.text_input(key="radar_f_kw").input("不存在的关键词xyz").run()
    assert "没有符合条件的热点" in _all_text(at)


def test_radar_manual_add_rejects_invalid_input():
    at = _page("radar")
    at.text_input(key="radar_m_title").input("某热点")
    at.text_input(key="radar_m_url").input("ftp://bad")
    [b for b in at.button if b.label == "添加到热点雷达"][0].click().run()
    assert any("http" in e.value for e in at.error)
    assert hot_topics_repo.list_hot_topics()[1] == 0


def test_radar_batch_mark_read_and_delete_confirmation():
    ids = [hot_topics_repo.create_hot_topic(title=f"手动热点第{i}条内容不同{i * 7}", is_user_added=True)[0] for i in range(3)]
    at = _page("radar")
    for tid in ids[:2]:
        at.checkbox(key=f"radar_sel_{tid}").check()
    at.run()
    _button(at, "标记已读").click().run()
    assert hot_topics_repo.radar_stats()["unread"] == 1

    at = _page("radar")
    at.checkbox(key=f"radar_sel_{ids[0]}").check()
    at.run()
    _button(at, "删除").click().run()
    assert any("确认删除" in w.value for w in at.warning)
    assert hot_topics_repo.get_hot_topic(ids[0]) is not None  # 未确认前不删除
    _button(at, "确认删除").click().run()
    assert hot_topics_repo.get_hot_topic(ids[0]) is None


def test_radar_detail_shows_analysis_versions_and_fact_check():
    tid, _ = hot_topics_repo.create_hot_topic(title="光模块出口数据创新高", source_url="https://n.com/1", published_at="2026-12-22 10:00")
    aid = hot_topics_repo.start_analysis(tid, task_type="hotspot_analysis", prompt_name="p", prompt_version="v1", input_chars=10, input_truncated=False)
    hot_topics_repo.finish_analysis(
        aid, status="success", model_name="m1", provider_name="服务商A",
        result={
            "event": {"what_happened": "出口创新高", "when": "2026-12", "involved_companies": [], "involved_industries": [], "involved_policies": [], "confirmed_info": [], "unconfirmed_info": []},
            "fact_check": {"sourced_facts": [{"fact": "海关数据显示增长", "source": "原文第1段"}], "ai_inferences": ["需求旺盛"], "unverified": ["某公司受益"], "need_search": ["分月数据"]},
            "financial_value": {"why_important": "x", "market_impact": "", "chain_segments": [], "possible_affected_companies": [{"name": "某公司", "relation": "", "basis": "资料未提及，属于 AI 推测，需核实", "in_source": False}], "time_horizon": "", "risks": []},
            "creation_value": {"micro_headline_fit": {"level": "高", "reason": ""}, "deep_article_fit": {"level": "中", "reason": ""}},
            "writing_angles": [{"angle_type": "产业链研究型", "title": "拆解", "core_view": "上游受益", "why_worth_writing": "", "structure": ["上游"], "facts_needed": [], "data_needed": []}],
            "quality_notes": {"guard_notes": ["AI 对「某公司」给出了受益判断，但资料中没有来源"]},
        },
    )
    at = _page("radar_detail", {"fcp_radar_topic_id": tid})
    text = _all_text(at)
    assert "光模块出口数据创新高" in text and "发布 2026-12-22 10:00" in text
    assert "海关数据显示增长" in text and "出处：原文第1段" in text
    assert "推测，需核实" in text
    assert "没有来源" in text
    assert "v1" in text and "m1" in text
    assert hot_topics_repo.get_hot_topic(tid)["is_read"] in (0, 1)


def test_radar_detail_without_ai_key_disables_analysis_button():
    tid, _ = hot_topics_repo.create_hot_topic(title="无 Key 情况下的热点")
    at = _page("radar_detail", {"fcp_radar_topic_id": tid})
    assert any("尚未配置可用的 AI 模型" in w.value for w in at.warning)
    assert _button(at, "开始 AI 深度分析").disabled


def test_source_config_page_lists_search_slots_without_keys():
    at = _page("source_config")
    text = _all_text(at)
    assert "博查 Web Search API" in text and "未配置 Key" in text
    slot = sources_repo.list_sources(adapter_types=("tavily",))[0]
    enable = [b for b in at.button if b.key == f"sc_enable_{slot['id']}"][0]
    assert enable.disabled  # 未配置 Key 不能启用


# ---------- 爆款文章研究中心 ----------

from finance_workbench.models import feedback_repo, materials_repo, preferences_repo, relations_repo  # noqa: E402
from finance_workbench.services import material_storage  # noqa: E402

BODY = "存储芯片涨价背后是 AI 服务器需求。" * 30


def test_article_import_paste_and_validation():
    at = _page("article_import")
    at.text_input(key="fcp_imp_p_title").input("UI 粘贴导入的文章")
    at.text_area(key="fcp_imp_p_content").input(BODY)
    at.text_input(key="fcp_imp_p_kw").input("HBM，DRAM")
    at.selectbox(key="fcp_imp_p_industry").select("存储芯片")
    [b for b in at.button if b.label == "保存"][0].click().run()
    assert not at.exception
    rows, total = materials_repo.list_articles()
    assert total == 1 and rows[0]["industry"] == "存储芯片" and rows[0]["keywords"] == ["HBM", "DRAM"]
    assert any("已保存到研究资料库" in s.value for s in at.success)

    at = _page("article_import")
    at.text_input(key="fcp_imp_p_title").input("缺正文")
    [b for b in at.button if b.label == "保存"][0].click().run()
    assert any("正文" in e.value for e in at.error)
    assert materials_repo.list_articles()[1] == 1


def test_article_center_without_search_api_is_honest():
    at = _page("article_center")
    text = _all_text(at)
    assert "自动搜索不可用" in text and "不会生成模拟结果" in text
    search_btn = [b for b in at.button if b.label == "搜索"][0]
    assert search_btn.disabled


def test_article_detail_shows_missing_body_and_disables_analysis():
    art, _ = material_storage.save_link_article(url="https://x.com/a", title="只有链接的文章", fetch=False)
    at = _page("article_detail", {"fcp_article_id": art["id"]})
    text = _all_text(at)
    assert "还没有正文" in text and "系统没有获取，也不做估算" in text
    assert [b for b in at.button if b.key == "ad_analyze"][0].disabled


def test_article_detail_renders_versions_method_and_originality_warning():
    art = material_storage.save_pasted_material(title="被拆解的文章", content=BODY)
    aid = materials_repo.start_article_analysis(art["id"], prompt_name="p", prompt_version="v1", input_chars=10, input_truncated=False)
    materials_repo.finish_article_analysis(
        aid, status="success", model_name="m-struct", method_model_name="m-method", provider_name="P",
        result={"summary": "讲存储周期", "title": {"type": "反常识型"}, "structure": {"section_outline": ["现象", "原因"]}},
        method={"learnable_points": [{"point": "数据开头", "how_to_apply": "先给数字"}], "original_directions": [{"title": "资本开支拐点", "core_view": "看设备", "why_different": "新角度"}], "better_structure": ["数据", "产业链"]},
        originality_warnings=["原创建议中有与原文相同的片段「存储芯片涨价背后」"],
    )
    at = _page("article_detail", {"fcp_article_id": art["id"]})
    text = _all_text(at)
    assert "数据开头" in text and "资本开支拐点" in text and "原文相同的片段" in text
    assert "m-struct" in text and "m-method" in text and "反常识型" in text
    [b for b in at.button if b.key == "ad_example"][0].click().run()
    assert preferences_repo.list_writing_examples(example_type="positive")[0]["article_id"] == art["id"]


def test_article_library_filter_favorite_and_delete_confirmation():
    a = material_storage.save_pasted_material(title="资料库文章甲", content=BODY, industry="存储芯片")
    material_storage.save_pasted_material(title="资料库文章乙", content="机器人" * 50, industry="机器人")
    at = _page("article_library")
    assert "资料库文章甲" in _all_text(at) and "资料库文章乙" in _all_text(at)
    at.selectbox(key="al_industry").select("机器人").run()
    assert "资料库文章甲" not in _all_text(at)

    at = _page("article_library")
    [b for b in at.button if b.key == f"al_fav_{a['id']}"][0].click().run()
    assert materials_repo.get_material(a["id"])["is_favorite"]
    at = _page("article_library")
    [b for b in at.button if b.key == f"al_del_{a['id']}"][0].click().run()
    assert materials_repo.get_material(a["id"]) is not None
    [b for b in at.button if b.key == f"al_del_ok_{a['id']}"][0].click().run()
    assert materials_repo.get_material(a["id"]) is None


# ---------- 个人写作知识库 / 研究关联 ----------


def test_knowledge_page_saves_goals_and_feedback_tab():
    at = _page("knowledge")
    at.multiselect(key="fcp_pf_goals_new").select("产业链研究").select("避免 AI 腔")
    at.text_input(key="fcp_pf_openpref_new").input("反常识数据开头")
    at.button(key="fcp_pf_submit").click().run()
    assert not at.exception
    pref = preferences_repo.get_active_preference()
    assert pref["account_goals"] == ["产业链研究", "避免 AI 腔"] and pref["opening_preference"] == "反常识数据开头"

    feedback_repo.add_feedback("topic_analysis", 3, ["分析太浅"], "要更多数据")
    at = _page("knowledge")
    assert "分析太浅 × 1" in _all_text(at) and "要更多数据" in _all_text(at)


def test_relations_page_link_suggestion_and_tags():
    tid, _ = hot_topics_repo.create_hot_topic(title="HBM 供不应求", industries=["存储芯片"], keywords=["HBM"])
    art = material_storage.save_pasted_material(title="HBM 深度研究", content=BODY, industry="存储芯片", keywords=["HBM"])
    at = _page("relations", {"fcp_relation_topic_id": tid})
    assert "可能相关的文章" in _all_text(at)
    [b for b in at.button if b.key == f"rel_suggest_{art['id']}"][0].click().run()
    assert relations_repo.articles_for_topic(tid)[0]["id"] == art["id"]
    at = _page("relations", {"fcp_relation_topic_id": tid})
    form_inputs = [t for t in at.text_input if t.label == "内容"]
    form_inputs[0].input("某存储公司")
    [b for b in at.button if b.label == "添加标签"][0].click().run()
    assert relations_repo.list_tags("hot_topic", tid)[0]["tag_value"] == "某存储公司"


def test_settings_backup_and_two_step_restore():
    from finance_workbench.services import backup_service

    hot_topics_repo.create_hot_topic(title="备份测试热点")
    at = _page("settings")
    at.button(key="fmh_bk_create").click().run()
    assert len(backup_service.list_backups()) == 1
    hot_topics_repo.create_hot_topic(title="备份之后新增")
    at = _page("settings")
    at.button(key="fmh_bk_prepare").click().run()
    assert any("即将用" in w.value for w in at.warning)
    assert hot_topics_repo.list_hot_topics()[1] == 2  # 只准备，未覆盖
    at.button(key="fmh_bk_confirm").click().run()
    assert not at.exception
    assert hot_topics_repo.list_hot_topics()[1] == 1
    assert len(backup_service.list_backups()) == 2  # 恢复前自动备份了当前库
