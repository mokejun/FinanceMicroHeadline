"""质量诊断、核查、优化与发布前审核共用：五类来源文章统一选择器。

支持从以下全部 5 个入口选择或导入待检文章：
1. AI写作工作台生成的文章（generated_articles）
2. 作品管理中心草稿/待发布作品（generated_articles）
3. 已发布的历史文章（generated_articles 已发布 + 原有 articles 表）
4. 第二阶段手动导入的研究文章（research_articles -> 自动无损建档）
5. 临时粘贴外部/手写文稿（直接建档保留 v1 原稿）
"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import (
    articles as legacy_articles_repo,
    materials_repo,
    quality_repo,
    writing_studio_repo,
)
from finance_workbench.services import quality_diagnosis_engine
from finance_workbench.ui.common import set_flash

SESSION_ACTIVE_ARTICLE_KEY = "fcp_diag_article_id"


def select_target_article(page_prefix: str) -> dict | None:
    """渲染五合一文章来源选择器，返回选中的 generated_articles 标准字典。"""
    # 兼容从 factcheck 旧 session key 跳转过来的作品 ID
    if page_prefix == "fc" and st.session_state.get("fcp_factcheck_article_id"):
        st.session_state[SESSION_ACTIVE_ARTICLE_KEY] = st.session_state.pop("fcp_factcheck_article_id")

    src_mode = st.segmented_control(
        "选择待检文章来源",
        options=[
            "作品库与AI工作台文章",
            "已发布历史文章",
            "研究库手动导入文章",
            "粘贴新文稿建档",
        ],
        default="作品库与AI工作台文章",
        key=f"{page_prefix}_src_mode",
    ) or "作品库与AI工作台文章"

    if src_mode == "粘贴新文稿建档":
        with st.container(border=True):
            st.subheader("粘贴或录入待检财经文稿（自动保存初始原稿 v1）")
            c1, c2, c3 = st.columns([2.2, 1.2, 1.2])
            p_title = c1.text_input("文章标题", placeholder="输入文章标题", key=f"{page_prefix}_paste_title")
            p_type = c2.selectbox(
                "文章体裁类型",
                list(writing_studio_repo.ARTICLE_TYPES.keys()),
                format_func=writing_studio_repo.ARTICLE_TYPES.get,
                key=f"{page_prefix}_paste_type",
            )
            p_ind = c3.text_input("所属行业（可选）", placeholder="如：半导体 / AI算力", key=f"{page_prefix}_paste_ind")
            p_body = st.text_area("文章正文", height=200, placeholder="粘贴完整正文...", key=f"{page_prefix}_paste_body")
            p_ref = st.text_area(
                "关联可靠事实来源摘要（可选；若留空则事实准确性将客观封顶限分）",
                height=90,
                placeholder="可粘贴公告原文、财报数据或权威新闻出处链接与发布时间...",
                key=f"{page_prefix}_paste_ref",
            )
            if st.button("建档保存原稿并载入当前中心", type="primary", key=f"{page_prefix}_paste_create_btn"):
                if not p_body.strip():
                    st.error("请先输入文章正文。")
                else:
                    art = quality_diagnosis_engine.create_standalone_article_for_diagnosis(
                        title=p_title,
                        content=p_body,
                        article_type=p_type,
                        industry=p_ind.strip(),
                    )
                    if p_ref.strip() and art.get("project_id"):
                        writing_studio_repo.add_material(
                            project_id=int(art["project_id"]),
                            source_type="manual",
                            material_role="fact",
                            title="用户附带事实核对基准",
                            full_content=p_ref.strip(),
                            source_name="人工录入来源",
                        )
                    st.session_state[SESSION_ACTIVE_ARTICLE_KEY] = int(art["id"])
                    st.session_state[f"{page_prefix}_src_mode"] = "作品库与AI工作台文章"
                    set_flash("success", f"已建档《{art['title']}》（#{art['id']} · 原稿 v1 已妥善保护）。")
                    st.rerun()
        return None

    if src_mode == "研究库手动导入文章":
        mats = materials_repo.list_materials()[:80]
        if not mats:
            st.info("第二阶段「文章研究资料库」暂无已导入文章。可前往「文章导入」添加或切换到「粘贴新文稿建档」。")
            return None
        mat_map = {int(m["id"]): m for m in mats}
        c1, c2, c3 = st.columns([2.8, 1.3, 1.2], vertical_alignment="bottom")
        m_id = c1.selectbox(
            f"选择已导入的研究文章（共 {len(mats)} 篇）",
            list(mat_map.keys()),
            format_func=lambda mid: f"#{mid} 《{mat_map[mid]['title'][:38]}》 · {mat_map[mid].get('platform') or '外部导入'}",
            key=f"{page_prefix}_pick_mat",
        )
        m_type = c2.selectbox(
            "按何种体裁标准评估",
            list(writing_studio_repo.ARTICLE_TYPES.keys()),
            format_func=writing_studio_repo.ARTICLE_TYPES.get,
            key=f"{page_prefix}_mat_atype",
        )
        if c3.button("载入诊断副本", type="primary", key=f"{page_prefix}_load_mat_btn", width="stretch"):
            try:
                bridged = quality_repo.ensure_diagnosable_from_research_article(int(m_id), article_type=m_type)
            except Exception as exc:  # noqa: BLE001
                st.error(str(exc))
            else:
                st.session_state[SESSION_ACTIVE_ARTICLE_KEY] = int(bridged["id"])
                st.session_state[f"{page_prefix}_src_mode"] = "作品库与AI工作台文章"
                set_flash("success", f"已载入导入文章《{bridged['title'][:28]}》（原研究库文章完好保留）。")
                st.rerun()
        return None

    if src_mode == "已发布历史文章":
        pub_works, _ = writing_studio_repo.list_generated_articles(publish_status="published", limit=80)
        leg_rows = legacy_articles_repo.list_articles()
        options: list[tuple[str, int, str]] = []
        for pw in pub_works:
            options.append(("gen", int(pw["id"]), f"[作品库已发布] #{pw['id']} 《{pw['title'][:36]}》 · v{pw['version_no']}"))
        for lg in leg_rows:
            st_lbl = "已发布" if lg.get("status") == "published" else "历史草稿"
            options.append(("leg", int(lg["id"]), f"[内容管理·{st_lbl}] #{lg['id']} 《{lg['title'][:36]}》"))
        if not options:
            st.info("暂无已发布历史文章记录。可在作品管理中心或内容管理中查看，或切换到「作品库与AI工作台文章」。")
            return None
        c1, c2 = st.columns([3.6, 1.2], vertical_alignment="bottom")
        sel_idx = c1.selectbox(
            f"选择历史文章（共 {len(options)} 篇）",
            list(range(len(options))),
            format_func=lambda i: options[i][2],
            key=f"{page_prefix}_pick_hist",
        )
        if c2.button("载入该历史文章", type="primary", key=f"{page_prefix}_load_hist_btn", width="stretch"):
            kind, oid, _ = options[sel_idx]
            if kind == "gen":
                st.session_state[SESSION_ACTIVE_ARTICLE_KEY] = oid
            else:
                bridged = quality_repo.ensure_diagnosable_from_legacy_article(oid)
                st.session_state[SESSION_ACTIVE_ARTICLE_KEY] = int(bridged["id"])
            st.session_state[f"{page_prefix}_src_mode"] = "作品库与AI工作台文章"
            st.rerun()
        return None

    # 默认：作品库与 AI 工作台全部文章
    items, total = writing_studio_repo.list_generated_articles(limit=120)
    if not items:
        st.info("当前作品库暂无文章。请切换到上方「粘贴新文稿建档」、「研究库手动导入文章」或前往「AI 写作工作台」生成。")
        return None

    art_map = {int(a["id"]): a for a in items}
    opts = list(art_map.keys())
    cur_aid = st.session_state.get(SESSION_ACTIVE_ARTICLE_KEY)
    idx = opts.index(int(cur_aid)) if cur_aid and int(cur_aid) in opts else 0

    c_sel, c_type = st.columns([3.6, 1.4], vertical_alignment="bottom")
    picked_id = c_sel.selectbox(
        f"当前操作作品（共 {total} 篇）",
        opts,
        index=idx,
        format_func=lambda aid: (
            f"#{aid} 《{art_map[aid]['title'][:36]}》 · {art_map[aid]['article_type_label']} "
            f"· v{art_map[aid]['version_no']} · [{writing_studio_repo.PUBLISH_STATUSES.get(art_map[aid].get('publish_status', 'draft'), '草稿')}] "
            f"· 评分:{art_map[aid].get('quality_score') if art_map[aid].get('quality_score') is not None else '未诊'}"
        ),
        key=f"{page_prefix}_active_article_sel",
    )
    st.session_state[SESSION_ACTIVE_ARTICLE_KEY] = int(picked_id)
    art = writing_studio_repo.get_generated_article(int(picked_id))
    if art is None:
        return None

    type_keys = list(writing_studio_repo.ARTICLE_TYPES.keys())
    cur_t = art.get("article_type") or "viewpoint_micro"
    new_t = c_type.selectbox(
        "评价适用体裁",
        type_keys,
        index=type_keys.index(cur_t) if cur_t in type_keys else 0,
        format_func=writing_studio_repo.ARTICLE_TYPES.get,
        key=f"{page_prefix}_atype_{picked_id}",
    )
    if new_t != cur_t:
        from finance_workbench import db

        with db.connect() as conn:
            conn.execute(
                "UPDATE generated_articles SET article_type = ?, updated_at = ? WHERE id = ?",
                (new_t, db.now_str(), int(picked_id)),
            )
        art = writing_studio_repo.get_generated_article(int(picked_id))
    return art
