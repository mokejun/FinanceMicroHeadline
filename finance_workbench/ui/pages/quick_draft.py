"""一键出稿：选好热点和角度后一次跑完写稿、核查、自动修复，只给出成稿和待确认事项。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import hot_topics_repo, writing_studio_repo
from finance_workbench.services import quick_draft_service, today_service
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


def _show_result(res: quick_draft_service.QuickDraftResult) -> None:
    art = writing_studio_repo.get_generated_article(res.article_id) if res.article_id else None
    if art is None:
        return
    st.success(
        f"出稿完成：初稿 v{res.draft_version_no}"
        + (f"，自动修复后 v{res.final_version_no}" if res.final_version_no != res.draft_version_no else "")
    )
    for w in res.warnings:
        if w.startswith(("自动修复", "原文正文未获取", "AI 写稿")):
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

    if st.button("开始出稿", type="primary", disabled=(choice == _CUSTOM and not angle.strip())):
        with st.status("正在出稿，大约需要 1–3 分钟…", expanded=True) as status:
            def progress(label: str, state: str) -> None:
                if state == "running":
                    status.update(label=f"{label}…")
                    st.write(f"{label}…")

            try:
                res = quick_draft_service.run_quick_draft(
                    int(topic["id"]),
                    angle=angle,
                    article_type=article_type,
                    length_preset=length,
                    auto_fix=auto_fix,
                    progress=progress,
                )
                status.update(label="出稿完成", state="complete", expanded=False)
                st.session_state["qd_last_result"] = res
                st.session_state["qd_last_topic"] = int(topic["id"])
            except quick_draft_service.QuickDraftError as exc:
                status.update(label="出稿失败", state="error")
                st.error(str(exc))

    res = st.session_state.get("qd_last_result")
    if res is not None and res.ok and st.session_state.get("qd_last_topic") == int(topic["id"]):
        _show_result(res)
