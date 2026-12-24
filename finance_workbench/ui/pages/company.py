"""上市公司研究（第三阶段）：公司研究卡片、财务数据、公告与重大事项、产业链关联。"""

from __future__ import annotations

import streamlit as st

from finance_workbench.models import companies, research
from finance_workbench.services import company_service
from finance_workbench.services.ai_json import AIOutputError, AIServiceError
from finance_workbench.services.company_service import CompanyError
from finance_workbench.ui.common import set_flash, show_flash

_MISSING = companies.MISSING_TEXT


def _select_company(company_id: int) -> None:
    st.session_state["fmh_company_id"] = company_id


def _text_or_missing(value: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else _MISSING


def _run_company_action(action_label: str, func) -> None:
    with st.spinner(f"正在{action_label}..."):
        try:
            func()
        except (AIServiceError, AIOutputError, CompanyError, ValueError) as exc:
            st.error(str(exc))
        except Exception as exc:  # noqa: BLE001
            st.error(f"{action_label}失败：{exc.__class__.__name__}: {str(exc)[:150]}")
        else:
            set_flash("success", f"{action_label}完成。")
            st.rerun()


def _render_create_form() -> None:
    with st.expander("新建公司研究卡片", expanded=False):
        tasks = research.list_tasks()
        task_labels = {0: "不关联研究任务"} | {task["id"]: f"#{task['id']} {task['title']}" for task in tasks}
        with st.form("company_new_form"):
            col1, col2, col3 = st.columns(3)
            name = col1.text_input("公司名称（必填）", key="company_new_name")
            stock_code = col2.text_input("股票代码（可选）", key="company_new_code")
            exchange = col3.selectbox("交易所", ["未知"] + [e for e in companies.EXCHANGES if e != "未知"], key="company_new_exchange")
            col4, col5, col6 = st.columns(3)
            industry = col4.text_input("所属行业", key="company_new_industry")
            website = col5.text_input("公司官网（可选）", key="company_new_website", placeholder="https://")
            task_id = col6.selectbox("关联研究任务", list(task_labels), format_func=lambda key: task_labels[key], key="company_new_task")
            main_business = st.text_input("主营业务（可选）", key="company_new_main_business")
            submitted = st.form_submit_button("创建公司卡片", type="primary", key="company_new_submit")
        if submitted:
            try:
                company_id = company_service.create_company(
                    name,
                    task_id=task_id or None,
                    stock_code=stock_code,
                    exchange="" if exchange == "未知" else exchange,
                    industry=industry,
                    main_business=main_business,
                    website=website,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state["fmh_company_id"] = company_id
                set_flash("success", f"公司卡片 #{company_id} 已创建。")
                st.rerun()


def _render_profile_tab(company: dict) -> None:
    company_id = company["id"]
    st.caption("资料不足的字段会显示「暂无可靠资料」，不编造信息。AI 整理只基于关联研究任务的资料与已录入公告。")
    if st.button("AI 整理公司研究卡片", type="primary", key=f"company_ai_profile_{company_id}"):
        _run_company_action("AI 整理公司研究卡片", lambda: company_service.analyze_profile(company_id))
    if company.get("profile_ai_at"):
        st.caption(f"上次 AI 整理：{company['profile_ai_at']}")

    with st.form(f"company_edit_{company_id}"):
        col1, col2, col3 = st.columns(3)
        name = col1.text_input("公司名称", value=company["name"], key=f"company_edit_name_{company_id}")
        stock_code = col2.text_input("股票代码", value=company["stock_code"], key=f"company_edit_code_{company_id}")
        exchange_options = list(companies.EXCHANGES)
        current_exchange = company["exchange"] if company["exchange"] in exchange_options else "未知"
        exchange = col3.selectbox(
            "交易所", exchange_options, index=exchange_options.index(current_exchange), key=f"company_edit_exchange_{company_id}"
        )
        col4, col5, col6 = st.columns(3)
        industry = col4.text_input("所属行业", value=company["industry"], key=f"company_edit_industry_{company_id}")
        website = col5.text_input("公司官网", value=company["website"], key=f"company_edit_website_{company_id}")
        chain_position = col6.text_input("产业链位置", value=company["chain_position"], key=f"company_edit_chain_{company_id}")
        main_business = st.text_area("主营业务", value=company["main_business"], height=70, key=f"company_edit_main_business_{company_id}")
        col7, col8 = st.columns(2)
        main_products = col7.text_input("主要产品", value=company["main_products"], key=f"company_edit_products_{company_id}")
        main_customers = col8.text_input("主要客户", value=company["main_customers"], key=f"company_edit_customers_{company_id}")
        hot_relation = st.text_area("与热点/产业链的关系", value=company["hot_relation"], height=70, key=f"company_edit_hot_{company_id}")
        conclusion = st.text_area("研究结论", value=company["conclusion"], height=70, key=f"company_edit_conclusion_{company_id}")
        saved = st.form_submit_button("保存基础信息", key=f"company_edit_save_{company_id}")
    if saved:
        try:
            company_service.update_company(
                company_id,
                name=name,
                stock_code=stock_code,
                exchange="" if exchange == "未知" else exchange,
                industry=industry,
                website=website,
                chain_position=chain_position,
                main_business=main_business,
                main_products=main_products,
                main_customers=main_customers,
                hot_relation=hot_relation,
                conclusion=conclusion,
            )
        except ValueError as exc:
            st.error(str(exc))
        else:
            set_flash("success", f"公司 #{company_id} 基础信息已保存。")
            st.rerun()

    st.markdown("**研究要点**")
    if company.get("business_analysis"):
        st.markdown(f"- 业务与商业模式分析：{company['business_analysis']}")
    if company.get("competitive_advantage"):
        st.markdown(f"- 竞争优势：{company['competitive_advantage']}")
    st.markdown(f"- 业务流程梳理结论：{_text_or_missing(company.get('conclusion', ''))}")
    segments = company.get("business_segments") or []
    if segments:
        st.markdown("**业务板块（按阶段分类）**")
        for seg in segments:
            if isinstance(seg, dict):
                st.markdown(f"- {seg.get('name', '')} `{seg.get('category', '')}`：{seg.get('description', '')}")
    if company.get("risks"):
        st.markdown("**风险点**")
        for risk in company["risks"]:
            st.markdown(f"- {risk}")
    if company.get("verification_questions"):
        st.markdown("**需要进一步核实的问题**")
        for question in company["verification_questions"]:
            st.markdown(f"- {question}")
    if company.get("research_sources"):
        st.markdown("**研究来源**")
        for item in company["research_sources"]:
            if isinstance(item, dict):
                title = item.get("title", "")
                url = str(item.get("url") or "")
                note = f" — {item['note']}" if item.get("note") else ""
                if url.startswith(("http://", "https://")):
                    st.markdown(f"- [{title}]({url}){note}")
                else:
                    st.markdown(f"- {title}{note}")
            else:
                st.markdown(f"- {item}")
    else:
        st.caption("研究来源：暂无（完成 AI 整理后会列出资料依据）。")


def _render_financials_tab(company: dict) -> None:
    company_id = company["id"]
    rows = companies.list_financials(company_id)
    st.caption("财务数据需来自资料原文；AI 提取的条目会标记“AI 提取”，人工录入的条目在 AI 重新提取时保留。数值单位以条目为准。")
    if st.button("AI 从资料中提取财务数据", type="primary", key=f"company_ai_financials_{company_id}"):
        _run_company_action("AI 提取财务数据", lambda: company_service.extract_financials(company_id))
    if company.get("financial_ai_at"):
        st.caption(f"上次 AI 提取：{company['financial_ai_at']}")
    if company.get("financial_analysis"):
        st.markdown(f"**财务分析**：{company['financial_analysis']}")

    with st.expander("手动添加财务数据", expanded=False):
        with st.form(f"company_fin_add_form_{company_id}"):
            col1, col2, col3, col4 = st.columns(4)
            metric = col1.text_input("指标名称（必填）", key=f"company_fin_metric_{company_id}")
            value = col2.text_input("指标数值（必填）", key=f"company_fin_value_{company_id}")
            unit = col3.text_input("单位", key=f"company_fin_unit_{company_id}", placeholder="亿元 / %")
            period = col4.text_input("报告期", key=f"company_fin_period_{company_id}", placeholder="2025年中报")
            col5, col6, col7, col8 = st.columns(4)
            yoy = col5.text_input("同比", key=f"company_fin_yoy_{company_id}")
            qoq = col6.text_input("环比", key=f"company_fin_qoq_{company_id}")
            source_name = col7.text_input("来源名称", key=f"company_fin_source_name_{company_id}")
            source_url = col8.text_input("来源链接（可选）", key=f"company_fin_source_url_{company_id}", placeholder="https://")
            note = st.text_input("备注（可选）", key=f"company_fin_note_{company_id}")
            fin_submitted = st.form_submit_button("保存财务数据", key=f"company_fin_submit_{company_id}")
        if fin_submitted:
            try:
                company_service.create_financial(
                    company_id,
                    metric,
                    value,
                    report_period=period,
                    unit=unit,
                    yoy=yoy,
                    qoq=qoq,
                    source_name=source_name,
                    source_url=source_url,
                    note=note,
                    is_ai=0,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                set_flash("success", "财务数据已保存。")
                st.rerun()

    if not rows:
        st.info("暂无财务数据。可手动添加，或在关联研究任务资料齐备后点击「AI 从资料中提取财务数据」。")
        return
    for row in rows:
        cols = st.columns([8, 1])
        value_text = f"{row['value']}{row['unit']}"
        tag = "AI 提取" if row["is_ai"] else "人工录入"
        extras = []
        if row["report_period"]:
            extras.append(f"报告期 {row['report_period']}")
        if row["yoy"]:
            extras.append(f"同比 {row['yoy']}")
        if row["qoq"]:
            extras.append(f"环比 {row['qoq']}")
        if row["source_name"]:
            extras.append(f"来源 {row['source_name']}")
        if row["note"]:
            extras.append(f"备注 {row['note']}")
        line = f"**{row['metric_name']}：{value_text}** `{tag}`"
        if extras:
            line += " · " + " · ".join(extras)
        if row["source_url"]:
            line += f" · [来源链接]({row['source_url']})"
        cols[0].markdown(line)
        if cols[1].button("删除", key=f"company_fin_delete_{row['id']}", use_container_width=True):
            company_service.delete_financial(row["id"])
            set_flash("success", "财务数据已删除。")
            st.rerun()


def _render_announcements_tab(company: dict) -> None:
    company_id = company["id"]
    st.caption(
        "公告/合同阶段需区分「意向协议、框架协议」与「正式合同、已生效合同」，不把意向协议说成已生效合同。"
        "可用 AI 从公告原文提取要点（合同对方、金额、履行期限、阶段、风险）。"
    )
    ann_type_default = companies.ANNOUNCEMENT_TYPES.index("其他")
    with st.expander("添加公告与重大事项", expanded=False):
        with st.form(f"company_ann_add_form_{company_id}"):
            col1, col2, col3 = st.columns([4, 2, 2])
            title = col1.text_input("公告标题（必填）", key=f"company_ann_title_{company_id}")
            ann_type = col2.selectbox("公告类型", companies.ANNOUNCEMENT_TYPES, index=ann_type_default, key=f"company_ann_type_{company_id}")
            announced_at = col3.text_input("公告日期（未知留空）", key=f"company_ann_date_{company_id}", placeholder="YYYY-MM-DD")
            url = st.text_input("公告链接（可选）", key=f"company_ann_url_{company_id}", placeholder="https://")
            summary = st.text_input("摘要（可选）", key=f"company_ann_summary_{company_id}")
            content = st.text_area("公告正文（可选，供 AI 分析使用）", key=f"company_ann_content_{company_id}", height=120)
            ann_submitted = st.form_submit_button("保存公告", key=f"company_ann_submit_{company_id}")
        if ann_submitted:
            try:
                ann_id = company_service.create_announcement(
                    company_id,
                    title,
                    announcement_type=ann_type,
                    announced_at=announced_at,
                    url=url,
                    summary=summary,
                    content=content,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                set_flash("success", f"公告 #{ann_id} 已保存。")
                st.rerun()

    items = companies.list_announcements(company_id)
    if not items:
        st.info("暂无公告与重大事项。")
        return
    for item in items:
        ann_id = item["id"]
        with st.container(border=True):
            st.markdown(f"**{item['title']}** 　`{item['announcement_type']}`" + (f" · {item['announced_at']}" if item["announced_at"] else " · 日期未知"))
            if item["url"]:
                st.markdown(f"[公告原文]({item['url']})")
            if item["summary"]:
                st.markdown(f"摘要：{item['summary']}")
            if item.get("stage"):
                st.markdown(f"**合同/事项阶段**：{item['stage']}")
            contract = item.get("contract_analysis") or {}
            if isinstance(contract, dict) and any(contract.values()):
                st.markdown("**合同/事项要点**")
                for key, label in (
                    ("counterparty", "交易对方"),
                    ("amount", "金额"),
                    ("duration", "合同期限/履行期限"),
                    ("effective", "是否已签署生效"),
                    ("conditions", "履约条件"),
                    ("revenue_impact", "对收入/业绩影响"),
                    ("recognized_revenue", "是否等于已确认收入 / 营收占比"),
                    ("notes", "其他说明"),
                ):
                    if contract.get(key):
                        st.markdown(f"- {label}：{contract[key]}")
                st.markdown(f"- 是否仅为意向/框架：{'是' if contract.get('is_intent_only') else '否'}")
            if item.get("key_points"):
                st.markdown("**关键要点**")
                for point in item["key_points"]:
                    st.markdown(f"- {point}")
            if item.get("risks"):
                st.markdown("**风险提示**")
                for risk in item["risks"]:
                    st.markdown(f"- {risk}")
            if item.get("verification_questions"):
                st.markdown("**需要核实的问题**")
                for question in item["verification_questions"]:
                    st.markdown(f"- {question}")
            if item.get("ai_analysis"):
                st.markdown(f"**AI 分析**：{item['ai_analysis']}")
            if item.get("ai_analyzed"):
                st.caption("已 AI 分析 · 公告阶段与类型以公告原文为准，AI 标注仅供参考")
            else:
                st.caption("尚未 AI 分析")

            cols = st.columns([1.4, 1.4, 4])
            label = "重新 AI 分析" if item.get("ai_analyzed") else "AI 分析公告"
            if cols[0].button(label, key=f"company_ann_analyze_{ann_id}", use_container_width=True):
                _run_company_action("AI 分析公告", lambda: company_service.analyze_announcement(ann_id))
            confirm_key = f"fmh_company_confirm_del_ann_{ann_id}"
            if cols[1].button("删除", key=f"company_ann_delete_{ann_id}", use_container_width=True):
                st.session_state[confirm_key] = True
                st.rerun()
            if st.session_state.get(confirm_key):
                st.warning("确认删除该公告？")
                cc = st.columns([1, 1, 4])
                if cc[0].button("确认删除", key=f"company_ann_confirm_del_{ann_id}", type="primary"):
                    company_service.delete_announcement(ann_id)
                    st.session_state.pop(confirm_key, None)
                    set_flash("success", "公告已删除。")
                    st.rerun()
                if cc[1].button("取消", key=f"company_ann_cancel_del_{ann_id}"):
                    st.session_state.pop(confirm_key, None)
                    st.rerun()
            with st.expander(f"编辑公告阶段与摘要 #{ann_id}", expanded=False):
                stage_options = [""] + companies.CONTRACT_STAGES
                current_stage = item["stage"] if item["stage"] in stage_options else ""
                with st.form(f"company_ann_edit_form_{ann_id}"):
                    stage = st.selectbox(
                        "合同/事项阶段", stage_options, index=stage_options.index(current_stage), key=f"company_ann_edit_stage_{ann_id}"
                    )
                    type_current = item["announcement_type"] if item["announcement_type"] in companies.ANNOUNCEMENT_TYPES else "其他"
                    ann_type_edit = st.selectbox(
                        "公告类型",
                        companies.ANNOUNCEMENT_TYPES,
                        index=companies.ANNOUNCEMENT_TYPES.index(type_current),
                        key=f"company_ann_edit_type_{ann_id}",
                    )
                    summary_val = st.text_area("摘要", value=item["summary"], height=70, key=f"company_ann_edit_summary_{ann_id}")
                    edited = st.form_submit_button("保存", key=f"company_ann_edit_save_{ann_id}")
                if edited:
                    try:
                        company_service.update_announcement(
                            ann_id, stage=stage, announcement_type=ann_type_edit, summary=summary_val
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        set_flash("success", f"公告 #{ann_id} 已保存。")
                        st.rerun()


def _render_links_tab(company: dict) -> None:
    company_id = company["id"]
    links = companies.list_industry_links(company_id=company_id)
    st.caption("产业链关联来自「产业链分析」结果，也可手动补充。")
    if not links:
        st.info("暂无产业链关联。可在页面下方「产业链分析」中选择研究任务并运行 AI 产业链分析。")
        return
    tasks = {task["id"]: task for task in research.list_tasks()}
    for link in links:
        task = tasks.get(link["task_id"])
        with st.container(border=True):
            st.markdown(
                f"**研究任务：{task['title'] if task else link['task_id']}** · 环节：{link['chain_segment'] or '未填写'}"
            )
            if link["why_related"]:
                st.markdown(f"- 与主题的关联：{link['why_related']}")
            if link["evidence"]:
                st.markdown(f"- 资料依据：{link['evidence']}")
            if link["scale_importance"]:
                st.markdown(f"- 环节地位：{link['scale_importance']}")
            if link["uncertainties"]:
                st.markdown("- 不确定之处：" + "；".join(str(x) for x in link["uncertainties"]))
            if st.button("删除该关联", key=f"company_link_delete_{link['id']}"):
                company_service.delete_industry_link(link["id"])
                set_flash("success", "产业链关联已删除。")
                st.rerun()


def _render_company_detail(company: dict) -> None:
    company_id = company["id"]
    st.markdown(f"## 公司研究卡片 #{company_id}：{company['name']}")
    meta = [f"股票代码：{company['stock_code'] or '未填写'}", f"交易所：{company['exchange'] or '未填写'}", f"行业：{company['industry'] or '未填写'}"]
    if company.get("task_id"):
        meta.append(f"关联研究任务 #{company['task_id']}")
    st.caption(" · ".join(meta))

    tabs = st.tabs(["公司研究卡片", "财务数据", "公告与重大事项", "产业链关联"])
    with tabs[0]:
        _render_profile_tab(company)
    with tabs[1]:
        _render_financials_tab(company)
    with tabs[2]:
        _render_announcements_tab(company)
    with tabs[3]:
        _render_links_tab(company)

    with st.expander("编辑关联研究任务 / 删除公司", expanded=False):
        tasks = research.list_tasks()
        task_options = [0] + [task["id"] for task in tasks]
        labels = {0: "不关联研究任务"} | {task["id"]: f"#{task['id']} {task['title']}" for task in tasks}
        current = company["task_id"] if company.get("task_id") in task_options else 0
        with st.form(f"company_task_form_{company_id}"):
            new_task = st.selectbox("关联研究任务", task_options, index=task_options.index(current), format_func=lambda key: labels[key], key=f"company_task_select_{company_id}")
            saved = st.form_submit_button("保存关联任务", key=f"company_task_save_{company_id}")
        if saved:
            company_service.update_company(company_id, task_id=new_task or None)
            set_flash("success", f"公司 #{company_id} 关联研究任务已更新。")
            st.rerun()
        confirm_key = f"fmh_company_confirm_del_{company_id}"
        if st.button("删除公司卡片", key=f"company_delete_{company_id}"):
            st.session_state[confirm_key] = True
            st.rerun()
        if st.session_state.get(confirm_key):
            st.warning("确认删除该公司的研究卡片？其财务数据、公告与产业链关联将一并删除，不可恢复。")
            cc = st.columns([1, 1, 4])
            if cc[0].button("确认删除", key=f"company_confirm_del_{company_id}", type="primary"):
                company_service.delete_company(company_id)
                st.session_state.pop(confirm_key, None)
                st.session_state.pop("fmh_company_id", None)
                set_flash("success", f"公司 #{company_id} 已删除。")
                st.rerun()
            if cc[1].button("取消", key=f"company_cancel_del_{company_id}"):
                st.session_state.pop(confirm_key, None)
                st.rerun()


def _render_industry_chain_section() -> None:
    st.subheader("产业链分析")
    st.caption("选择研究任务，AI 根据研究资料、已研究公司与相关热点新闻梳理产业链，并关联资料中出现过的公司。")
    tasks = research.list_tasks()
    if not tasks:
        st.info("暂无研究任务，请先在「资料研究」创建任务并添加资料。")
        return
    labels = {task["id"]: f"#{task['id']} {task['title']}" for task in tasks}
    task_id = st.selectbox("选择研究任务", list(labels), format_func=lambda key: labels[key], key="company_chain_task")
    task = research.get_task(task_id)
    if st.button("AI 产业链分析", type="primary", key=f"company_ai_chain_{task_id}"):
        _run_company_action("AI 产业链分析", lambda: company_service.industry_chain_analysis(task_id))
    chain = (task or {}).get("industry_chain") or {}
    if isinstance(chain, dict) and (chain.get("summary") or chain.get("segments")):
        st.markdown(f"**产业链梳理**：{chain.get('summary') or chain.get('description') or ''}")
        for seg in chain.get("segments") or []:
            if isinstance(seg, dict):
                st.markdown(f"- {seg.get('segment', '')} · **{seg.get('name', '')}**：{seg.get('description', '')}")
        drivers = chain.get("drivers") or {}
        if isinstance(drivers, dict) and drivers:
            for key, label in (
                ("key_technologies", "核心技术和关键材料"),
                ("competition", "竞争格局"),
                ("supply_demand", "供需变化"),
                ("policy", "产业政策"),
                ("trends", "未来发展趋势"),
            ):
                if drivers.get(key):
                    st.markdown(f"- **{label}**：{drivers[key]}")
        if chain.get("open_questions"):
            st.markdown("**需要进一步核实的问题**")
            for question in chain["open_questions"]:
                st.markdown(f"- {question}")
    else:
        st.info("该研究任务尚未进行产业链分析。")

    links = companies.list_industry_links(task_id=task_id)
    if links:
        st.markdown(f"**该任务已关联公司（{len(links)}）**")
        for link in links:
            company = companies.get_company(link["company_id"])
            if not company:
                continue
            st.markdown(
                f"- {company['name']}（{company['stock_code'] or '代码未知'}）· 环节：{link['chain_segment'] or '未填写'} · "
                f"关联：{link['why_related'] or '—'}"
            )


def render() -> None:
    show_flash()
    st.title("上市公司研究")
    st.caption(
        "研究卡片只根据你收集的资料与公告整理；资料不足的字段显示「暂无可靠资料」，不编造业务、合同或财务数据，不提供买卖建议。"
    )

    metric_cols = st.columns(4)
    metric_cols[0].metric("公司卡片", companies.count_companies())
    metric_cols[1].metric("已关联研究任务", len({c["task_id"] for c in companies.list_companies() if c.get("task_id")}))
    metric_cols[2].metric("公告与重大事项", sum(len(companies.list_announcements(c["id"])) for c in companies.list_companies()))
    metric_cols[3].metric("产业链关联", len(companies.list_industry_links()))

    _render_create_form()

    st.divider()
    st.subheader("公司列表")
    filter_cols = st.columns([1.4, 2.5, 2])
    tasks = research.list_tasks()
    task_options = [0] + [task["id"] for task in tasks]
    task_labels = {0: "全部研究任务"} | {task["id"]: f"#{task['id']} {task['title']}" for task in tasks}
    task_filter = filter_cols[0].selectbox("按研究任务筛选", task_options, format_func=lambda key: task_labels[key], key="company_filter_task")
    keyword = filter_cols[1].text_input("搜索公司名称 / 代码 / 行业 / 主营业务", key="company_filter_keyword")
    selected_id = st.session_state.get("fmh_company_id")
    rows = companies.list_companies(task_id=task_filter or None, keyword=keyword)
    filter_cols[2].caption("公司卡片可关联一个研究任务，AI 整理与财务提取优先使用该任务的资料。")

    if not rows:
        st.info("暂无公司卡片。可在上方「新建公司研究卡片」创建，或在「产业链分析」中让 AI 自动建立资料中提到的公司。")
    else:
        for company in rows:
            company_id = company["id"]
            with st.container(border=True):
                cols = st.columns([6, 1.2])
                line = f"**#{company_id} {company['name']}**（{company['stock_code'] or '代码未知'}）"
                if company["industry"]:
                    line += f" · {company['industry']}"
                if company.get("task_id"):
                    line += f" · 研究任务 #{company['task_id']}"
                cols[0].markdown(line)
                cols[0].caption(f"主营：{_text_or_missing(company.get('main_business', ''))} · 更新于 {company['updated_at']}")
                cols[1].button(
                    "查看" if selected_id != company_id else "正在查看",
                    key=f"company_open_{company_id}",
                    on_click=_select_company,
                    args=(company_id,),
                    use_container_width=True,
                )

        selected = companies.get_company(selected_id) if selected_id else None
        if selected_id and selected is None:
            st.session_state.pop("fmh_company_id", None)
        if selected:
            st.divider()
            _render_company_detail(selected)
        else:
            st.caption("点击公司上的「查看」展开研究卡片、财务数据与公告。")

    st.divider()
    _render_industry_chain_section()
