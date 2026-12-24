"""阶段四前端页面交互自动化测试（AppTest 驱动质量诊断中心、优化与版本对比、发布前审核与规则偏好页面）。"""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from finance_workbench.models import quality_repo, writing_studio_repo


def _page_app(module_name: str) -> AppTest:
    script = (
        f"from finance_workbench.ui.pages import {module_name}\n"
        f"{module_name}.render()\n"
    )
    return AppTest.from_string(script, default_timeout=25)


def test_diagnosis_center_full_run_and_subview_switching_ui(fcp_workspace):
    proj = writing_studio_repo.create_project(title="UI诊断测试", article_type="viewpoint_micro", industry="半导体")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        industry="半导体",
        title="存储芯片涨价背后的业绩兑现逻辑",
        content=(
            "近期主流存储晶圆现货报价延续温和回升态势。\n\n"
            "我认为决定模组企业盈利弹性的关键变量在于企业级客户认证进度与存货周转效率，同时仍需关注下游需求波动风险。"
        ),
    )

    at = _page_app("article_diagnosis")
    at.session_state["fcp_diag_article_id"] = art["id"]
    at.run()
    assert not at.exception

    # 点击一键完整质量诊断（无 API Key 环境下自动离线执行不报错）
    at.button(key=f"diag_full_run_{art['id']}").click().run()
    assert not at.exception

    reports = quality_repo.list_quality_reports(generated_article_id=art["id"])
    assert len(reports) == 1

    # 切换浏览各个专项诊断子视图均不报错
    for sub_opt in [
        "2. 事实核查",
        "3. 观点独立性",
        "4. 信息增量",
        "5. 产业链分析",
        "6. 标题与开头",
        "7. AI腔与黑名单",
        "8. 原创性风险",
        "9. 逻辑与可读性",
        "10. 共情诊断",
    ]:
        at.segmented_control(key=f"diag_subview_{art['id']}").set_value(sub_opt).run()
        assert not at.exception


def test_optimize_diff_and_pre_publish_review_ui_flow(fcp_workspace):
    proj = writing_studio_repo.create_project(title="UI优化与审核测试", article_type="news_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="news_micro",
        title="震惊！某公司签大单必将暴涨",
        content="随着科技的飞速发展，某公司传闻签大单必将暴涨。\n\n某公司传闻签大单必将暴涨。",
    )
    aid = art["id"]

    # 1. 在优化中心点击执行优化生成 v2
    at_opt = _page_app("quality_optimize_diff")
    at_opt.session_state["fcp_diag_article_id"] = aid
    at_opt.run()
    assert not at_opt.exception
    at_opt.button(key=f"opt_run_btn_{aid}").click().run()
    assert not at_opt.exception
    assert writing_studio_repo.get_generated_article(aid)["version_no"] == 2

    # 2. 切换到版本对比视图查看 v1 vs v2 逐段对比
    at_opt.segmented_control(key=f"optdiff_ws_{aid}").set_value("2. 修改前后逐段对比与版本合并").run()
    assert not at_opt.exception

    # 3. 在发布前审核中心执行『开始发布前审核』并人工标记为『暂缓发布』
    at_pre = _page_app("pre_publish_review")
    at_pre.session_state["fcp_diag_article_id"] = aid
    at_pre.run()
    assert not at_pre.exception
    at_pre.button(key=f"prepub_start_btn_{aid}").click().run()
    assert not at_pre.exception

    revs = quality_repo.list_pre_publish_reviews(aid)
    assert len(revs) == 1
    rev_id = revs[0]["id"]
    at_pre.button(key=f"prepub_dec_{rev_id}_on_hold").click().run()
    assert not at_pre.exception
    assert writing_studio_repo.get_generated_article(aid)["publish_status"] == "on_hold"


def test_quality_rules_and_preference_learning_ui(fcp_workspace):
    at = _page_app("quality_rules")
    at.run()
    assert not at.exception

    # 切换到个人质量偏好学习页面并测试开关
    at.segmented_control(key="qr_top_mode").set_value("2. 个人质量偏好学习页面").run()
    assert not at.exception
    at.toggle(key="qp_learn_toggle").set_value(False).run()
    assert not at.exception
    assert quality_repo.is_quality_learning_enabled() is False
