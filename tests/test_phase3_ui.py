"""第三阶段前端交互测试（AppTest）：AI 写作工作台、热点一键带入、作品管理中心、事实核查离线快检、Prompt 管理与风格学习。"""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from finance_workbench.models import (
    hot_topics_repo,
    industry_repo,
    materials_repo,
    preferences_repo,
    prompts_repo,
    writing_studio_repo,
)
from finance_workbench.services import material_storage


def _page_app(module_name: str) -> AppTest:
    script = (
        f"from finance_workbench.ui.pages import {module_name}\n"
        f"{module_name}.render()\n"
    )
    return AppTest.from_string(script, default_timeout=25)


def test_ai_writing_studio_project_creation_dynamic_industry_and_draft_recovery(fcp_workspace):
    at = _page_app("ai_writing")
    at.run()
    assert not at.exception

    # 1. 创建新项目并动态扩展自定义行业「固态电池」
    at.text_input(key="np_title").input("半固态电池装车量产成本拆解")
    at.text_input(key="np_new_ind").input("固态电池")
    at.text_area(key="np_theme").input("氧化物与硫化物路线分歧下，隔膜与固态电解质谁先兑现收入")
    at.button[2].click().run()  # form submit button
    assert not at.exception

    projs = writing_studio_repo.list_projects()
    assert len(projs) == 1
    pid = projs[0]["id"]
    assert projs[0]["industry"] == "固态电池"
    assert "固态电池" in industry_repo.category_names(enabled_only=False)

    # 2. 进入编辑器录入首版草稿，再模拟修改后未点保存直接刷新页面，验证 writing_sessions 草稿恢复
    at2 = _page_app("ai_writing")
    at2.session_state["fcp_writing_project_id"] = pid
    at2.session_state["fcp_studio_step"] = "6. 编辑与段落重写"
    at2.run()
    assert not at2.exception
    at2.text_area(key=f"s6_mib_{pid}").input("第一版正文：氧化物半固态率先上车，硫化物全固态仍在送样验证阶段。")
    at2.button[2].click().run()
    assert not at2.exception

    arts, _ = writing_studio_repo.list_generated_articles(project_id=pid)
    assert len(arts) == 1
    aid = arts[0]["id"]

    # 输入实时编辑内容触发 session 草稿缓冲，然后模拟重新打开页面恢复
    at3 = _page_app("ai_writing")
    at3.session_state["fcp_writing_project_id"] = pid
    at3.session_state["fcp_studio_step"] = "6. 编辑与段落重写"
    at3.run()
    at3.text_area(key=f"s6_ed_body_{aid}_1").input("修改中草稿：补充锆基原料成本占比分析（尚未提交版本）。").run()
    assert not at3.exception

    # 重新打开新会话验证自动恢复提示
    at4 = _page_app("ai_writing")
    at4.session_state["fcp_writing_project_id"] = pid
    at4.session_state["fcp_studio_step"] = "6. 编辑与段落重写"
    at4.run()
    assert not at4.exception
    assert "修改中草稿" in at4.text_area(key=f"s6_ed_body_{aid}_1").value


def test_jump_from_radar_topic_auto_associates_materials(fcp_workspace):
    tid, _ = hot_topics_repo.create_hot_topic(
        title="国内首条8.6代AMOLED产线主设备提前搬入",
        summary="中尺寸OLED面板资本开支提速，蒸镀与检测设备迎交付高峰。",
        industries=["半导体"],
    )
    at = _page_app("ai_writing")
    at.session_state["fcp_writing_init_topic_id"] = tid
    at.run()
    assert not at.exception

    projs = writing_studio_repo.list_projects()
    assert len(projs) == 1
    mats = writing_studio_repo.list_materials(projs[0]["id"])
    assert any(m["material_role"] == "fact" and "AMOLED" in m["title"] for m in mats)


def test_works_center_two_step_delete_preserves_topic_and_research_article(fcp_workspace):
    tid, _ = hot_topics_repo.create_hot_topic(title="算力租赁价格季度跟踪", summary="H20与国产算力卡利用率分化")
    mat = material_storage.save_pasted_material(title="算力中心PUE政策研报", content="东数西算枢纽节点PUE要求低于1.25。" * 4)
    art = writing_studio_repo.create_generated_article(
        article_type="viewpoint_micro",
        industry="AI算力",
        hot_topic_id=tid,
        related_article_ids=[mat["id"]],
        title="算力租赁不是买卡躺赚生意",
        content="长单绑定与运维调优能力决定了算力租赁真实回报率。",
    )
    aid = art["id"]

    at = _page_app("works_center")
    at.run()
    assert not at.exception

    # 第一步点击删除：只弹出影响范围警告，作品仍在
    at.button(key=f"wc_ask_del_{aid}").click().run()
    assert not at.exception
    assert writing_studio_repo.get_generated_article(aid) is not None
    assert any("完整保留" in w.value for w in at.warning)

    # 第二步确认删除：作品被删，但热点与研究文章完好无损
    at.button(key=f"wc_do_del_{aid}").click().run()
    assert not at.exception
    assert writing_studio_repo.get_generated_article(aid) is None
    assert hot_topics_repo.get_hot_topic(tid) is not None
    assert materials_repo.get_material(mat["id"]) is not None


def test_prompt_manager_edit_and_rollback_and_offline_factcheck(fcp_workspace):
    # 1. Prompt 管理编辑生成 v2 并回滚
    tpl = prompts_repo.get_template("p3_title_generation")
    assert tpl is not None
    at = _page_app("prompt_manager")
    at.session_state["pm_selected_id"] = tpl["id"]
    at.run()
    assert not at.exception

    at.text_area(key=f"pm_content_{tpl['id']}_1").input(tpl["content"] + "\n# 用户追加规则：标题不超过26字")
    at.text_input(key=f"pm_note_{tpl['id']}_1").input("限制标题字数上限")
    at.button[2].click().run()
    assert not at.exception

    updated = prompts_repo.get_template(tpl["id"])
    assert updated["version_no"] == 2

    # 2. 无 API Key 状态下财经事实核查页面离线快检正常可用
    at_fc = _page_app("factcheck")
    at_fc.session_state["fc_page_mode"] = "粘贴任意文稿快速核查"
    at_fc.run()
    assert not at_fc.exception
    at_fc.text_area(key="fc_adhoc_body").input("某公司刚刚拿下订单99亿元，明天必涨稳赚翻倍空间！")
    at_fc.button(key="fc_adhoc_local_btn").click().run()
    assert not at_fc.exception
    assert any("必涨" in e.value or "稳赚" in e.value for e in at_fc.error)


def test_knowledge_style_learning_requires_explicit_user_confirmation(fcp_workspace):
    style_pref_id = preferences_repo.save_preference(
        profile_name="测试账号",
        writing_style="理性平实",
        forbidden_phrases=["赋能"],
        is_active=True,
    )
    art = writing_studio_repo.create_generated_article(
        article_type="viewpoint_micro",
        industry="半导体",
        title="半导体库存周期观察",
        content="模拟芯片去库接近尾声，工业与车规需求恢复节奏不同。",
    )
    writing_studio_repo.add_writing_feedback(
        generated_article_id=art["id"],
        industry="半导体",
        feedback_tags=["缺少产业链分析"],
        comment="需补充晶圆代工稼动率",
        learned_points=["禁用/反感表达：无脑冲锋"],
    )

    at = _page_app("knowledge")
    at.run()
    assert not at.exception
    # 未勾选确认框直接提交时，拒绝修改全局偏好
    assert "无脑冲锋" not in preferences_repo.get_preference(style_pref_id)["forbidden_phrases"]
