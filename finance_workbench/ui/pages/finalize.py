"""定稿发布：改稿、看 AI 改了哪里、复制全文、手动标记发布状态（系统不会自动发布到任何平台）。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import quick_draft_service, version_diff_service

_STATUS_ACTIONS = [("pending_publish", "标记待发布"), ("published", "标记已发布"), ("on_hold", "暂缓发布")]


def _pick_article() -> dict | None:
    rows, _ = writing_studio_repo.list_generated_articles(limit=30)
    if not rows:
        st.info("还没有稿件。先到「今日选题」挑一个热点，点「一键出稿」。")
        return None
    ids = [r["id"] for r in rows]
    by_id = {r["id"]: r for r in rows}
    current = st.session_state.get("fp_article_id")
    if current and current not in ids:
        extra = writing_studio_repo.get_generated_article(int(current))
        if extra:
            ids.insert(0, extra["id"])
            by_id[extra["id"]] = extra
    chosen = st.selectbox(
        "稿件",
        ids,
        index=ids.index(current) if current in ids else 0,
        format_func=lambda i: f"{by_id[i]['title']}（{writing_studio_repo.PUBLISH_STATUSES.get(by_id[i].get('publish_status') or 'draft', '草稿箱')}）",
    )
    st.session_state["fp_article_id"] = chosen
    return writing_studio_repo.get_generated_article(int(chosen))


def _render_diff(art: dict) -> None:
    versions = writing_studio_repo.list_article_versions(int(art["id"]))
    nos = sorted(int(v["version_no"]) for v in versions)
    if len(nos) < 2:
        st.caption("只有一个版本，暂无修改记录。")
        return
    c1, c2 = st.columns(2)
    left = c1.selectbox("对比旧版本", nos, index=0, key=f"fp_left_{art['id']}")
    right = c2.selectbox("对比新版本", nos, index=len(nos) - 1, key=f"fp_right_{art['id']}")
    if left == right:
        return
    cmp = version_diff_service.compare_article_versions(int(art["id"]), left, right)
    c = cmp["counts"]
    st.caption(f"修改 {c['modified']} 段 · 新增 {c['added']} 段 · 删除 {c['deleted']} 段 · 字数变化 {cmp['word_delta']:+d}")
    if cmp["title_changed"]:
        st.markdown(f"标题：~~{cmp['left_title']}~~ → **{cmp['right_title']}**")
    for blk in cmp["paragraph_blocks"]:
        if blk["status"] == "unchanged":
            continue
        with st.container(border=True):
            st.caption(blk["status_label"])
            l, r = st.columns(2)
            l.markdown(f":red[{blk.get('left_text') or '（无）'}]")
            r.markdown(f":green[{blk.get('right_text') or '（无）'}]")
    if st.button(f"恢复到 v{left}", key=f"fp_restore_{art['id']}"):
        version_diff_service.restore_to_version(int(art["id"]), int(left), reason="定稿页恢复旧版本")
        st.rerun()


def render() -> None:
    st.title("定稿发布")
    art = _pick_article()
    if art is None:
        return

    confirm = quick_draft_service.build_confirm_items(writing_studio_repo.get_latest_fact_check(int(art["id"])))
    if confirm:
        with st.container(border=True):
            st.markdown("**发布前请确认（AI 找不到可靠出处）**")
            for item in confirm:
                st.markdown(f"- {item}")

    edit_tab, copy_tab, diff_tab = st.tabs(["改稿", "复制全文", "修改对照"])
    with edit_tab:
        with st.form(f"fp_edit_{art['id']}_{art.get('version_no')}"):
            title = st.text_input("标题", value=art["title"])
            content = st.text_area("正文", value=art["content"], height=420)
            saved = st.form_submit_button("保存为新版本", type="primary")
        if saved:
            if title.strip() == art["title"] and content.strip() == art["content"].strip():
                st.info("内容没有变化。")
            else:
                writing_studio_repo.append_article_version(
                    int(art["id"]), title=title, content=content, change_type="user_edit",
                    change_note="定稿页人工修改", mark_manual=True,
                )
                st.toast("已保存为新版本，旧版本仍可在「修改对照」里恢复。")
                st.rerun()
        st.caption(f"当前 v{art.get('version_no') or 1} · {writing_studio_repo.count_words(art['content'])} 字")

    with copy_tab:
        st.caption("点代码框右上角的复制按钮，粘贴到头条号后台。")
        st.code(f"{art['title']}\n\n{art['content']}", language=None, wrap_lines=True)

    with diff_tab:
        _render_diff(art)

    st.divider()
    st.caption("发布需要你在头条后台手动完成，系统只记录状态。")
    cols = st.columns(len(_STATUS_ACTIONS))
    for col, (key, label) in zip(cols, _STATUS_ACTIONS):
        if col.button(label, key=f"fp_status_{key}", width="stretch", type="primary" if key == "published" else "secondary"):
            writing_studio_repo.set_article_publish_status(int(art["id"]), key)
            st.toast(f"已{label}")
            st.rerun()
