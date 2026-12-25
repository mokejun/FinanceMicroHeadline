"""一键出稿：选好热点和角度后一次跑完写稿、核查、自动修复，只给出成稿和待确认事项。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import hot_topics_repo, writing_studio_repo
from finance_workbench.services import quick_draft_jobs, quick_draft_service, today_service
from finance_workbench.ui.common import go_to

_AI_PICK = "让 AI 生成观点并自动选最好的"
_CUSTOM = "我自己写一个观点"


def _pick_topic() -> dict | None:
    topics = today_service.ranked_topics(limit=20)
    if not topics:
        st.info("还没有可用的财经热点，请先到「今日选题」刷新。")
        return None
    ids = [t["id"] for t in topics]
    current = st.session_state.get("qd_topic_id")
    if current and current not in ids:
        extra = hot_topics_repo.get_hot_topic(int(current))
        if extra:
            topics.insert(0, extra)
            ids.insert(0, extra["id"])
    by_id = {t["id"]: t for t in topics}
    chosen = st.selectbox(
        "热点",
        ids,
        index=ids.index(current) if current in ids else 0,
        format_func=lambda i: by_id[i]["title"],
    )
    st.session_state["qd_topic_id"] = chosen
    return by_id[chosen]


def _show_editor_review(rev: dict) -> None:
    if not rev:
        return
    if not rev.get("ran"):
        if rev.get("error"):
            st.caption(f"主编复核：{rev['error']}")
        return
    score = f"{rev['score_7']}/7 分" if rev.get("score_7") is not None else "未打分"
    if rev.get("applied"):
        status = "润色稿已采用（上面就是润色后的版本，原稿保留在历史版本里）"
    else:
        status = f"润色稿没有采用（{rev.get('rejected_reason')}），上面仍是原稿"
    with st.expander(f"主编复核（{rev.get('model_name')}）：{score}｜{status}", expanded=not rev.get("applied")):
        if rev.get("verdict"):
            st.markdown(f"**总评**：{rev['verdict']}")
        for p in rev.get("problems") or []:
            st.markdown(f"- {p}")
        if rev.get("applied") and rev.get("change_summary"):
            st.caption(f"润色改动：{rev['change_summary']}")
        if not rev.get("applied"):
            st.caption("复核意见仍可参考，到定稿页按这些问题手动改。")


def _show_result(res: quick_draft_service.QuickDraftResult) -> None:
    art = writing_studio_repo.get_generated_article(res.article_id) if res.article_id else None
    if art is None:
        return
    model_tag = f"｜写稿模型：{art['model_name']}" if art.get("model_name") else ""
    evo_tag = f"｜进化卡：{res.applied_playbook}" if res.applied_playbook else ""
    st.success(
        f"出稿完成：初稿 v{res.draft_version_no}"
        + (f"，修改后定稿 v{res.final_version_no}" if res.final_version_no != res.draft_version_no else "")
        + model_tag
        + evo_tag
    )
    for w in res.warnings:
        if w.startswith(("自动修复", "原文正文未获取", "AI 写稿", "写稿主模型", "观点生成失败")):
            st.warning(w)
    if res.confirm_items:
        with st.container(border=True):
            st.markdown("**发布前请你确认这几处（AI 找不到可靠出处）**")
            for item in res.confirm_items:
                st.markdown(f"- {item}")
    else:
        st.caption("事实核查没有发现需要你额外确认的句子。数字和公司信息仍建议发布前自己扫一眼。")

    st.subheader(art["title"])
    st.write(art["content"])

    if res.opinion_report:
        failed = [x for x in res.opinion_report if x.startswith("✗")]
        with st.expander(
            "观点自检：" + ("基本条件都满足" if not failed else f"{len(failed)} 项没达标，建议在定稿页手动改"),
            expanded=bool(failed),
        ):
            for line in res.opinion_report:
                st.markdown(f"- {line}")
            st.caption(
                "按头条观点类内容的基本条件做规则检查（个人表达、开头亮观点、观点浓度、行文自然）。"
                "观点浓度是按句子粗估的；论点是否鲜明、能否被反驳，还要你自己读一遍判断。"
            )

    _show_editor_review(res.editor_review)

    if st.button("去定稿发布", type="primary"):
        go_to("finalize", fp_article_id=int(res.article_id))

    with st.expander("本次做了什么"):
        if res.change_notes:
            st.markdown("**自动修复内容**")
            for n in res.change_notes:
                st.markdown(f"- {n}")
        st.dataframe(quick_draft_service.summarize_steps(res), hide_index=True, width="stretch")
        for w in res.warnings:
            st.caption(f"提示：{w}")


def render() -> None:
    st.title("一键出稿")

    topic = _pick_topic()
    if topic is None:
        return
    if topic.get("summary"):
        st.caption(topic["summary"][:200])
    if today_service.is_roundup_topic(topic["title"], topic.get("summary", "")):
        st.info("这条属于「汇总早报」（拼了多条不相关的简讯）。更建议选单事件新闻；若继续出稿，系统只会挑其中最重要的一件事展开，不会把多条简讯硬拼在一起。")

    angles = today_service.latest_angles(int(topic["id"]))
    angle_options = [_AI_PICK, *[a.get("core_view") or a.get("title", "") for a in angles[:3]], _CUSTOM]
    preset = st.session_state.get("qd_angle") or ""
    if preset and preset not in angle_options:
        angle_options.insert(1, preset)
    choice = st.radio("写作角度", angle_options, index=angle_options.index(preset) if preset in angle_options else 0)
    angle = ""
    if choice == _CUSTOM:
        angle = st.text_area("你的核心观点", placeholder="例如：降准对中小银行的利好被高估了，真正受益的是……")
    elif choice != _AI_PICK:
        angle = choice

    c1, c2, c3 = st.columns(3)
    with c1:
        article_type = st.selectbox(
            "体裁",
            list(quick_draft_service.QUICK_ARTICLE_TYPES),
            format_func=lambda k: writing_studio_repo.ARTICLE_TYPES[k],
        )
    with c2:
        length = st.selectbox(
            "篇幅",
            ["short", "medium", "long"],
            index=1,
            format_func=lambda k: writing_studio_repo.LENGTH_PRESETS_MICRO[k][0],
        )
    with c3:
        auto_fix = st.toggle("自动修复问题", value=True, help="关闭后只出初稿和核查结果；开启时初稿仍保留为版本 1")

    running = quick_draft_jobs.running_job()
    if st.button(
        "开始出稿",
        type="primary",
        disabled=running is not None or (choice == _CUSTOM and not angle.strip()),
        help="已有稿件在生成中，请等它完成" if running else None,
    ):
        quick_draft_jobs.start_job(
            int(topic["id"]), angle=angle, article_type=article_type, length_preset=length, auto_fix=auto_fix
        )
        st.rerun()

    st.divider()
    _render_job_panel()


@st.fragment(run_every="2s")
def _running_panel() -> None:
    job = quick_draft_jobs.running_job()
    if job is None:
        st.rerun()
        return
    with st.container(border=True):
        st.markdown(f"**正在出稿：{job.topic_title}**")
        st.write(f"当前步骤：{job.current_step}…（已用 {job.elapsed_seconds} 秒，通常 2–4 分钟）")
        if job.finished_steps:
            st.caption("已完成：" + " → ".join(job.finished_steps))
        st.caption("后台运行中，可以切到其他页面或关掉浏览器，回来这里就能看到结果。")


def _render_job_panel() -> None:
    if quick_draft_jobs.running_job() is not None:
        _running_panel()
        return
    job = quick_draft_jobs.latest_job()
    if job is None:
        return
    if job.status == "failed":
        st.error(f"「{job.topic_title}」出稿失败：{job.error}")
        return
    if job.result is not None and job.result.ok:
        st.caption(f"最近一次出稿：{job.topic_title}（用时 {job.elapsed_seconds} 秒）")
        _show_result(job.result)
