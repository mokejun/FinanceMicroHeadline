"""爆款进化：采集今日头条财经高赞高藏高评微头条与文章，AI 提炼写法规律供人工审核后反哺一键出稿。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.services import toutiao_hot_service, toutiao_viral_service, viral_learning_service
from finance_workbench.ui.article_common import ARTICLE_STATE_KEY
from finance_workbench.ui.common import go_to

STATUS_BADGES = {
    "active": ":green-badge[正在生效]",
    "draft": ":orange-badge[待你审核]",
    "superseded": ":gray-badge[历史版本]",
    "rejected": ":gray-badge[已废弃]",
}

SORT_OPTIONS = {
    "score": "综合互动",
    "digg": "点赞最高",
    "repin": "收藏最高",
    "comment": "评论最多",
    "read": "阅读最高",
    "rate": "互动率最高",
}


@st.fragment(run_every="3s")
def _capture_status_banner() -> None:
    job = toutiao_viral_service.get_capture_job()
    if job.status != "running":
        if st.session_state.pop("vl_was_running", False):
            st.rerun()
        return
    st.session_state["vl_was_running"] = True
    st.info(
        f"{job.stage or '正在无痕采集头条高互动内容…'}（全程使用临时无痕浏览器、不登录你的账号，约需 25–45 秒，切换页面不会中断）",
        title="正在采集今日头条财经高赞内容",
        icon=":material/sync:",
    )


def _render_top_bar() -> None:
    ov = toutiao_viral_service.viral_overview(days=7)
    active_pb = viral_learning_service.get_active_playbook()
    all_pbs = viral_learning_service.list_playbooks(limit=10)
    draft_pbs = [p for p in all_pbs if p["status"] == "draft"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("近7天高互动样本", f"{ov['kept_total']} 篇", border=True, height="stretch")
    c2.metric("微头条 / 文章", f"{ov['micro_count']} / {ov['article_count']}", border=True, height="stretch")
    c3.metric("已获完整正文", f"{ov['full_count']} 篇", border=True, height="stretch")
    c4.metric(
        "当前写稿进化卡",
        f"v{active_pb['version_no']} 生效中" if active_pb else ("有草稿待审" if draft_pbs else "未启用"),
        border=True,
        height="stretch",
    )

    if active_pb:
        n_micro = len(viral_learning_service.track_content(active_pb, "micro")[0])
        n_article = len(viral_learning_service.track_content(active_pb, "article")[0])
        track_desc = (
            f"微头条写稿用 {n_micro} 条、文章写稿用 {n_article} 条技法规则"
            if active_pb.get("track_mode") == "split"
            else f"微头条与文章共用 {n_micro} 条技法规则（旧版混合卡）"
        )
        st.success(
            f"写稿已套用进化卡 **v{active_pb['version_no']}《{active_pb['title']}》**：{track_desc}。可在下方「AI 进化规则卡」随时调整或暂停。",
            icon=":material/auto_awesome:",
        )
    elif draft_pbs:
        st.warning(
            f"有 {len(draft_pbs)} 份新提炼的《高赞写法进化卡》待你审核，切到下方「AI 进化规则卡」点「采纳生效」后才会注入一键出稿。",
            icon=":material/rate_review:",
        )

    job = toutiao_viral_service.get_capture_job()
    if job.status == "done" and job.result and st.session_state.get("vl_ack_job") != job.started_at:
        r = job.result
        backfill_note = f"，顺带为 {r.hot_topics_backfilled} 条热榜话题补齐了事件原文" if r.hot_topics_backfilled else ""
        st.toast(f"采集完成：入围财经高互动 {r.kept} 篇（新增 {r.inserted}、更新 {r.updated}）{backfill_note}")
        st.session_state["vl_ack_job"] = job.started_at
    elif job.status == "failed" and job.error:
        st.error(job.error, title="无痕采集未成功")

    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="bottom"):
            scope_choice = st.segmented_control(
                "采集范围",
                ["both", "channel_only"],
                default="both",
                format_func=lambda k: "财经频道 + 在榜热点讨论" if k == "both" else "仅财经频道推荐流",
                key="vl_scope",
            )
            if st.button(
                "抓取头条高赞内容",
                type="primary",
                icon=":material/travel_explore:",
                disabled=(job.status == "running"),
                key="vl_btn_capture",
            ):
                toutiao_viral_service.start_capture_job(scope=scope_choice or "both")
                st.session_state["vl_was_running"] = True
                st.rerun()

            if st.button(
                "AI 提炼新一期进化卡",
                icon=":material/psychology:",
                disabled=(ov["full_count"] < 2),
                key="vl_btn_distill",
            ):
                with st.spinner("AI 正在拆解高互动样本的开头、节奏与互动触发点，生成待审核进化卡（约 25–50 秒）…"):
                    try:
                        pb = viral_learning_service.distill_playbook_draft(days=14, sample_limit=10)
                    except Exception as exc:  # noqa: BLE001
                        st.error(str(exc), title="提炼进化卡失败")
                    else:
                        st.session_state["vl_last_distilled"] = pb.get("version_no")
                        st.rerun()

        last_cap = ov["last_captured_at"][:16] if ov["last_captured_at"] else "尚未抓取"
        st.caption(
            f"上次抓取：{last_cap}（应用开着时每 4 小时自动抓一次；满 2 篇完整正文样本即可让 AI 提炼进化卡）。"
            "所有阅读、点赞、收藏、评论数均为头条公开返回原值；微头条在推荐流接口里的收藏字段固定返回 0。"
        )


def _render_posts_tab() -> None:
    with st.container(horizontal=True, vertical_alignment="bottom"):
        sort_by = st.segmented_control(
            "排序依据",
            list(SORT_OPTIONS),
            default="score",
            format_func=lambda k: SORT_OPTIONS[k],
            key="vl_sort",
        )
        ptype = st.segmented_control(
            "体裁",
            ["", "micro", "article"],
            default="",
            format_func=lambda k: {"": "全部", "micro": "微头条", "article": "图文文章"}[k],
            key="vl_ptype",
        )
        days = st.segmented_control(
            "时间范围",
            [3, 7, 30],
            default=7,
            format_func=lambda d: f"近 {d} 天",
            key="vl_days",
        )
        subfields = ["全部", *[name for name, _ in toutiao_hot_service.SUBFIELDS], "其他财经"]
        sub = st.selectbox("子领域", subfields, key="vl_sub")

    posts = toutiao_viral_service.list_viral_posts(
        days=int(days or 7),
        post_type=ptype or "",
        subfield="" if sub == "全部" else sub,
        sort_by=sort_by or "score",
        kept_only=True,
        limit=60,
    )
    if not posts:
        st.info("当前筛选条件下还没有样本。点上方「抓取头条高赞内容」即可无痕采集最新财经爆款。", icon=":material/inbox:")
    else:
        rows = [
            {
                "类型": "微头条" if p["post_type"] == "micro" else "文章",
                "作者": p["author"] or "未知",
                "标题 / 首句": p["title"],
                "阅读": int(p["read_count"]),
                "点赞": int(p["digg_count"]),
                "收藏": int(p["repin_count"]),
                "评论": int(p["comment_count"]),
                "互动率": float(p["engagement_rate"]),
                "子领域": p["subfield"] or "其他财经",
                "来源": f"热榜·{p['hot_topic_title'][:10]}" if p["source_channel"] == "hot_topic" and p["hot_topic_title"] else "财经推荐流",
                "链接": p["url"],
            }
            for p in posts
        ]
        st.dataframe(
            rows,
            hide_index=True,
            alt="今日头条财经高互动文章与微头条排行榜",
            column_config={
                "阅读": st.column_config.NumberColumn(format="localized"),
                "点赞": st.column_config.NumberColumn(format="localized"),
                "收藏": st.column_config.NumberColumn(format="localized"),
                "评论": st.column_config.NumberColumn(format="localized"),
                "互动率": st.column_config.NumberColumn(format="%.2f%%"),
                "链接": st.column_config.LinkColumn("原文", display_text="打开"),
            },
        )

        st.subheader("正文与 AI 亮点拆解（前 15 篇）")
        for idx, p in enumerate(posts[:15], 1):
            kind = "微头条" if p["post_type"] == "micro" else "文章"
            an = p.get("analysis") or {}
            takeaway = f"｜AI 提炼：{an['one_takeaway']}" if an.get("one_takeaway") else ""
            header = (
                f"{idx}. [{kind}] {p['author'] or '未知'}：{p['title'][:38]}　"
                f"（读 {p['read_count']:,} · 赞 {p['digg_count']:,} · 藏 {p['repin_count']:,} · 评 {p['comment_count']:,}{takeaway}）"
            )
            with st.expander(header):
                meta_parts = [
                    f"作者：{p['author'] or '未知'}" + (f"（{p['author_verified']}）" if p.get("author_verified") else ""),
                    f"子领域：{p['subfield'] or '其他财经'}",
                    f"互动率：{p['engagement_rate']:.2f}%",
                ]
                if p.get("published_at"):
                    meta_parts.append(f"发布/推荐时间：{p['published_at'][:16]}")
                if p.get("hot_topic_title"):
                    meta_parts.append(f"所属热榜话题：{p['hot_topic_title']}")
                st.caption(" · ".join(meta_parts))

                if an:
                    with st.container(border=True):
                        st.markdown("**AI 单篇爆款拆解**")
                        if an.get("hook_method"):
                            st.markdown(f"- **开头钩子**：{an['hook_method']}")
                        if an.get("rhythm_feature"):
                            st.markdown(f"- **分段节奏**：{an['rhythm_feature']}")
                        if an.get("wallet_or_value"):
                            st.markdown(f"- **账本/收藏价值**：{an['wallet_or_value']}")
                        if an.get("comment_trigger"):
                            st.markdown(f"- **评论触发点**：{an['comment_trigger']}")

                if p.get("content"):
                    st.markdown(p["content"])
                else:
                    st.caption("（该篇仅抓到标题与公开互动指标，尚未抓到正文）")

                with st.container(horizontal=True):
                    if p.get("url"):
                        st.link_button("打开头条原文", p["url"], icon=":material/open_in_new:")
                    if p.get("research_article_id"):
                        if st.button("查看资料库记录", key=f"vl_go_lib_{p['id']}", icon=":material/menu_book:"):
                            go_to("article_detail", **{ARTICLE_STATE_KEY: int(p["research_article_id"])})
                    elif st.button("存入研究资料库", key=f"vl_save_lib_{p['id']}", icon=":material/bookmark_add:"):
                        art_id = toutiao_viral_service.save_post_to_research_library(int(p["id"]))
                        st.toast(f"已存入研究资料库（#{art_id}），包含已核实平台公开指标")
                        st.rerun()

    dropped = toutiao_viral_service.list_viral_posts(days=int(days or 7), kept_only=False, limit=30)
    if dropped:
        with st.expander(f"查看被自动过滤的内容（{len(dropped)} 条：八卦/标题党/非财经/低互动）"):
            for d in dropped:
                st.markdown(
                    f"- :gray-badge[{d['drop_reason'] or '已过滤'}] **{d['author'] or '未知'}**：{d['title']}（读 {d['read_count']:,} · 赞 {d['digg_count']:,}）"
                )


def _render_track_fields(
    pid: int, kind: str, rhythm: str, rules: list[dict], stats: dict, label: str
) -> tuple[str, list[dict]]:
    """渲染进化卡某一体裁轨的节奏指南与可勾选规则，返回 (节奏指南, 编辑后的规则)。须在 st.form 内调用。"""
    if stats.get("sample_count"):
        st.caption(
            f"{label}样本实测（{stats['sample_count']} 篇）：首段中位 {stats.get('median_first_para_chars', 0)} 字｜"
            f"单段中位 {stats.get('median_para_chars', 0)} 字｜"
            f"≤38 字短段占比 {stats.get('short_para_share', 0)}%｜"
            f"含设问句占比 {stats.get('question_post_share', 0)}%｜"
            f"均赞 {stats.get('avg_digg', 0):,} · 均藏 {stats.get('avg_repin', 0):,} · 均评 {stats.get('avg_comment', 0):,}"
        )
    elif not rules:
        st.caption(f"本期没有足够的{label}完整样本（至少 2 篇），这一栏为空，写{label}时不会注入进化卡。")

    new_rhythm = st.text_area(
        f"{label}：段落与呼吸节奏要求",
        value=rhythm,
        height=80,
        key=f"vl_pb_rhy_{kind}_{pid}",
    )
    st.markdown(f"**{label}可勾选/微调的技法规则（取消勾选则不注入写稿）**")
    edited: list[dict] = []
    for r_idx, r in enumerate(rules):
        col_chk, col_txt = st.columns([1, 5], vertical_alignment="center")
        enabled = col_chk.checkbox(
            r.get("category") or "技法",
            value=bool(r.get("enabled", True)),
            key=f"vl_pb_rchk_{kind}_{pid}_{r_idx}",
        )
        rule_val = col_txt.text_input(
            f"{label}规则 {r_idx + 1}",
            value=r.get("rule") or "",
            label_visibility="collapsed",
            key=f"vl_pb_rtxt_{kind}_{pid}_{r_idx}",
        )
        sub_parts = []
        if r.get("how_to_apply"):
            sub_parts.append(f"做法：{r['how_to_apply']}")
        if r.get("anti_example"):
            sub_parts.append(f"避开：{r['anti_example']}")
        if sub_parts:
            st.caption("　｜　".join(sub_parts))
        edited.append({**r, "rule": rule_val.strip(), "enabled": enabled})
    return new_rhythm, edited


def _render_playbook_editor(pb: dict) -> None:
    pid = int(pb["id"])
    status = pb["status"]
    badge = STATUS_BADGES.get(status, status)
    stats = pb.get("measured_stats") or {}

    with st.container(border=True):
        st.markdown(f"### 进化卡 v{pb['version_no']}：{pb['title']}　{badge}")
        meta_line = f"生成时间：{pb['created_at'][:16]} · 基于 {pb['sample_count']} 篇高互动样本 · 提炼模型：{pb.get('model_name') or 'AI'}"
        if pb.get("activated_at") and status == "active":
            meta_line += f" · 采纳于 {pb['activated_at'][:16]}"
        st.caption(meta_line)

        if pb.get("summary"):
            st.markdown(f"**本期规律总结**：{pb['summary']}")

        is_split = pb.get("track_mode") == "split"
        if not is_split:
            st.info(
                "这是旧版进化卡：微头条和文章共用同一套规则，样本也是混合统计的。建议点上方「AI 提炼新一期进化卡」，新卡会把微头条和文章分开提炼。",
                icon=":material/info:",
            )

        with st.form(f"vl_pb_form_{pid}"):
            new_title = st.text_input("卡片名称", value=pb["title"], key=f"vl_pb_title_{pid}")

            if is_split:
                tab_micro, tab_article = st.tabs(["微头条写法", "文章写法"])
                with tab_micro:
                    new_rhythm, edited_rules = _render_track_fields(
                        pid, "micro", pb.get("rhythm_guide") or "", pb.get("rules") or [], stats, "微头条"
                    )
                with tab_article:
                    new_art_rhythm, edited_art_rules = _render_track_fields(
                        pid,
                        "article",
                        pb.get("article_rhythm_guide") or "",
                        pb.get("article_rules") or [],
                        pb.get("article_measured_stats") or {},
                        "文章",
                    )
            else:
                new_rhythm, edited_rules = _render_track_fields(
                    pid, "micro", pb.get("rhythm_guide") or "", pb.get("rules") or [], stats, "微头条与文章"
                )
                new_art_rhythm, edited_art_rules = pb.get("article_rhythm_guide") or "", pb.get("article_rules") or []

            avoid_default = "\n".join(pb.get("avoid_patterns") or [])
            avoid_text = st.text_area(
                "反面警戒（从爆款里看到但绝不学的坏毛病，每行一条）",
                value=avoid_default,
                height=76,
                key=f"vl_pb_avoid_{pid}",
            )
            notes_val = st.text_input(
                "你的补充叮嘱（可选，会一并传给写稿和主编润色模型）",
                value=pb.get("user_notes") or "",
                key=f"vl_pb_notes_{pid}",
            )

            with st.container(horizontal=True):
                adopt_clicked = st.form_submit_button(
                    "保存并采纳生效（微头条与文章写稿都会用）" if status != "active" else "保存修改（保持生效）",
                    type="primary",
                )
                save_only_clicked = st.form_submit_button("仅保存修改")

        if adopt_clicked or save_only_clicked:
            clean_rules = [r for r in edited_rules if r.get("rule")]
            clean_art_rules = [r for r in edited_art_rules if r.get("rule")]
            avoid_list = [ln.strip() for ln in avoid_text.splitlines() if ln.strip()]
            try:
                viral_learning_service.update_playbook(
                    pid,
                    title=new_title,
                    rhythm_guide=new_rhythm,
                    rules=clean_rules,
                    avoid_patterns=avoid_list,
                    user_notes=notes_val,
                    article_rhythm_guide=new_art_rhythm,
                    article_rules=clean_art_rules,
                )
                if adopt_clicked:
                    viral_learning_service.activate_playbook(pid)
                    st.toast(f"进化卡 v{pb['version_no']} 已采纳生效：微头条写稿用微头条写法，文章写稿用文章写法")
                else:
                    st.toast("已保存进化卡修改")
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.rerun()

        with st.container(horizontal=True):
            if status == "active":
                if st.button("暂停生效（退回基础写作策略）", key=f"vl_pb_pause_{pid}"):
                    viral_learning_service.deactivate_playbook(pid)
                    st.rerun()
            elif status == "draft":
                if st.button("废弃此草稿", key=f"vl_pb_rej_{pid}"):
                    viral_learning_service.reject_playbook(pid)
                    st.rerun()

        if status == "active":
            with st.expander("查看实际注入写稿的提示词片段"):
                st.caption("微头条写稿（一键出稿、AI 写作工作台的微头条体裁）：")
                st.code(
                    viral_learning_service.format_playbook_prompt_block(pb, content_kind="micro")
                    or "（该体裁没有启用的规则，不注入）",
                    language="markdown",
                )
                if is_split:
                    st.caption("文章写稿（深度文章等非微头条体裁）：")
                    st.code(
                        viral_learning_service.format_playbook_prompt_block(pb, content_kind="article")
                        or "（该体裁没有启用的规则，不注入）",
                        language="markdown",
                    )


def _render_playbooks_tab() -> None:
    if ver := st.session_state.pop("vl_last_distilled", None):
        st.success(f"已生成第 v{ver} 期候选《写法进化卡》，请审阅下方规则并点击「保存并采纳生效」。")

    pbs = viral_learning_service.list_playbooks(limit=20)
    if not pbs:
        st.info(
            "还没有生成过进化规则卡。先点上方「抓取头条高赞内容」，再点「AI 提炼新一期进化卡」，AI 会把近期高赞微头条和文章的写法浓缩成规则供你审核。",
            icon=":material/psychology:",
        )
        return

    drafts = [p for p in pbs if p["status"] == "draft"]
    active = [p for p in pbs if p["status"] == "active"]
    history = [p for p in pbs if p["status"] in ("superseded", "rejected")]

    for pb in drafts:
        _render_playbook_editor(pb)
    for pb in active:
        _render_playbook_editor(pb)

    if history:
        st.subheader("历史进化卡版本")
        for pb in history:
            badge = STATUS_BADGES.get(pb["status"], pb["status"])
            with st.expander(f"v{pb['version_no']}：{pb['title']}（{pb['created_at'][:16]}）") :
                st.markdown(f"状态：{badge} · 样本数：{pb['sample_count']} 篇")
                if pb.get("summary"):
                    st.write(pb["summary"])
                split = pb.get("track_mode") == "split"
                for label, rules in (
                    ("微头条" if split else "通用", pb.get("rules") or []),
                    ("文章", (pb.get("article_rules") or []) if split else []),
                ):
                    for r in rules:
                        prefix = "✓" if r.get("enabled", True) else "—"
                        st.markdown(f"- {prefix} （{label}）[{r.get('category', '技法')}] {r.get('rule', '')}")
                if st.button("切回此版本生效", key=f"vl_pb_restore_{pb['id']}"):
                    viral_learning_service.activate_playbook(int(pb["id"]))
                    st.rerun()


def render() -> None:
    st.title("爆款进化")
    st.caption("每天看清今日头条上谁写的财经文章和微头条阅读、点赞、收藏、评论高，提炼真实有效的写法规律，经你审核后让 AI 持续进化。")

    _capture_status_banner()
    _render_top_bar()

    tab_posts, tab_evo = st.tabs(["同行高赞榜", "AI 进化规则卡"])
    with tab_posts:
        _render_posts_tab()
    with tab_evo:
        _render_playbooks_tab()
