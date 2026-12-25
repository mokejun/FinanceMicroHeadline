"""财经事实核查服务（阶段三兼容 + 阶段四全面升级：15项范围、独立事实声明提取、7类状态、来源冲突与时效性核查）。

严格遵守核查铁律：
1. 不得虚构来源、公告、新闻、股票代码、企业客户、订单或财务数据；不得把 AI 推测当成已核实事实。
2. 无实时搜索能力时明确显示：「当前无法进行实时外部事实核查，以下结果仅基于已有素材分析。」
3. 不同参考来源数字冲突时明确标为 source_conflict 并展示各方差异，绝不自行择一当作确定事实。
4. 支持无 API Key 离线完整提取事实声明并生成核查报告。
"""

from __future__ import annotations

import re
import time
from typing import Any

from finance_workbench.models import companies, hot_topics_repo, quality_repo, sources_repo, writing_studio_repo
from finance_workbench.services import ai_json, content_safety, prompts, quality_scoring_service
from finance_workbench.services.source_adapters import build_adapter

SYSTEM_PROMPT = (
    "你是极其严谨的财经合规与事实核查员。你没有实时联网权限，只能对照给定的核对基准资料进行比对；"
    "任何基准资料中未明确印证的数字、订单、财报、份额、客户或因果归因一律不得标为可靠支持；"
    "严禁虚构来源URL或公告。只输出合法 JSON。"
)

REALTIME_FACT_CHECK_NOTICE = (
    "当前无法进行实时外部事实核查，以下结果仅基于已有素材分析。"
    "（当前无法完成实时事实核查：涉及最新股价、财报与订单披露，发布前请务必人工核对交易所原始公告与权威出处。）"
)

EXTERNAL_SEARCH_NOTICE = (
    "本次核查已结合已配置的公开搜索服务返回摘要与本地已有素材综合比对；"
    "搜索摘要不等同于交易所法定披露原文，关键财务与订单数字仍须人工核对原始公告。"
)

TWELVE_CHECK_ITEMS: list[tuple[int, str]] = [
    (1, "新闻事件是否真实"),
    (2, "发布时间是否准确"),
    (3, "数据是否有来源"),
    (4, "企业名称是否准确"),
    (5, "股票代码是否准确"),
    (6, "财务数据是否有依据"),
    (7, "行业数据是否有依据"),
    (8, "产业链关系是否合理"),
    (9, "是否存在未经证实的订单或合作信息"),
    (10, "是否将市场传闻当成事实"),
    (11, "是否把 AI 推测写成确定性结论"),
    (12, "是否使用过期数据描述当前情况"),
]

FIFTEEN_CHECK_ITEMS: list[tuple[int, str]] = [
    (1, "新闻事件是否真实"),
    (2, "新闻发布时间是否准确"),
    (3, "事件发生时间是否准确"),
    (4, "数据是否有可靠来源"),
    (5, "数字是否准确"),
    (6, "公司名称是否正确"),
    (7, "股票代码是否正确"),
    (8, "财务数据是否正确"),
    (9, "订单和合同信息是否有依据"),
    (10, "企业合作关系是否有依据"),
    (11, "行业市场规模是否有来源"),
    (12, "产业链上下游关系是否合理"),
    (13, "是否使用过期数据描述当前情况"),
    (14, "是否存在未经证实的市场传闻"),
    (15, "是否将推测写成确定性事实"),
]

_INVESTMENT_PROHIBITED_PATTERNS: tuple[str, ...] = (
    "稳赚",
    "保本",
    "包赚",
    "确定上涨",
    "必涨",
    "翻倍空间",
    "建议买入",
    "强烈推荐买入",
    "赶紧上车",
    "满仓干",
    "无脑抄底",
    "目标价看到",
)

_COMPANY_CLAIM_WORDS: tuple[str, ...] = (
    "中标",
    "拿下订单",
    "获得订单",
    "独家订单",
    "订单",
    "签下",
    "签订合同",
    "独家供货",
    "全部包销",
    "市场传闻",
    "打入供应链",
    "市场份额第一",
    "市占率达",
    "净利润增长",
    "营收增长",
    "受此消息刺激涨停",
    "直接引爆股价",
)

_FACT_TRIGGER_WORDS: tuple[str, ...] = (
    *_COMPANY_CLAIM_WORDS,
    "签订合同",
    "供应商",
    "实现量产",
    "已经量产",
    "市场规模",
    "渗透率",
    "出货量",
    "公告称",
    "披露",
    "同比",
    "环比",
    "营业收入",
    "净利润",
    "毛利率",
)

_OPINION_MARKERS: tuple[str, ...] = (
    "我认为",
    "笔者认为",
    "值得思考",
    "本质上",
    "关键在于",
    "意味着",
    "从长期看",
    "或许",
)

_CONCRETE_NUM_RE = re.compile(r"\d+(?:\.\d+)?(?:%|亿元|万元|亿美元|万亿|元/Wh|元/W|元/吨|GW|GWh|万吨|万片|倍)")
_ANY_DECIMAL_OR_NUM_RE = re.compile(r"\d+\.\d+|\d{2,}")
_UNIT_SYNONYMS = (("公吨", "吨"), ("％", "%"), ("亿美金", "亿美元"))
_THOUSANDS_SEP_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")


def _normalize_number_units(text: str) -> str:
    """把同义单位和千分位写法统一，避免“6370万公吨”与“6370万吨”被当成不同数字。"""
    out = _THOUSANDS_SEP_RE.sub("", text or "")
    for src, dst in _UNIT_SYNONYMS:
        out = out.replace(src, dst)
    return out


_STOCK_CODE_RE = re.compile(r"\b(?:60\d{4}|00\d{4}|30\d{4}|688\d{3}|8\d{5}|43\d{4})\b")
_YEAR_RE = re.compile(r"(201\d|202[0-6])年")
_PRESENT_TENSE_WORDS = ("目前", "当前", "今年", "眼下", "如今", "最新")
_CONFLICT_TOPIC_KEYS = ("市场规模", "渗透率", "出货量", "营业收入", "营收", "净利润", "毛利率", "市占率", "产能", "订单")


class FactCheckError(RuntimeError):
    """事实核查执行异常。"""


# 7状态 <-> 4状态双向映射
_V4_TO_V3_STATUS: dict[str, str] = {
    "reliable_supported": "sourced",
    "partial_supported": "need_verify",
    "missing_source": "unproven",
    "source_conflict": "unproven",
    "possibly_outdated": "need_verify",
    "need_user_confirm": "need_verify",
    "author_opinion": "opinion",
}

_V3_TO_V4_STATUS: dict[str, str] = {
    "sourced": "reliable_supported",
    "need_verify": "need_user_confirm",
    "unproven": "missing_source",
    "opinion": "author_opinion",
}


def _normalize_status(st: str) -> str:
    clean = (st or "").strip().lower()
    if clean in writing_studio_repo.FACT_CLAIM_STATUSES:
        return clean
    if clean in _V4_TO_V3_STATUS:
        return _V4_TO_V3_STATUS[clean]
    mapping = {
        "已有来源支持": "sourced",
        "已有可靠来源支持": "sourced",
        "需要进一步核实": "need_verify",
        "需要用户进一步确认": "need_verify",
        "存在部分来源支持": "need_verify",
        "数据可能过时": "need_verify",
        "当前素材无法证明": "unproven",
        "缺少可靠来源": "unproven",
        "存在来源冲突": "unproven",
        "属于分析判断": "opinion",
        "属于作者分析判断，不属于客观事实": "opinion",
    }
    return mapping.get(st.strip() if st else "", "need_verify")


def _normalize_v4_status(st: str) -> str:
    clean = (st or "").strip().lower()
    if clean in quality_repo.FACT_CLAIM_STATUSES_V4:
        return clean
    if clean in _V3_TO_V4_STATUS:
        return _V3_TO_V4_STATUS[clean]
    for k, label in quality_repo.FACT_CLAIM_STATUSES_V4.items():
        if st and st.strip() == label:
            return k
    return "need_user_confirm"


def collect_structured_reference_sources(
    project_id: int | None,
    content: str,
    *,
    hot_topic_id: int | None = None,
    query_title: str = "",
    use_external_search: bool = False,
    adapter_factory=build_adapter,
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    """按优先级收集结构化核对来源（1.本地上市公司公告与财报 > 2.项目已关联事实素材 > 3.关联热点 > 4.可选公开搜索）。"""
    sources: list[dict[str, Any]] = []
    search_errors: list[str] = []
    external_used = False

    # 1. 上市公司研究库（公告、财务数据、公开主营卡片）
    for comp in companies.list_companies()[:50]:
        if comp["name"] in (content or "") or (comp.get("stock_code") and comp["stock_code"] in (content or "")):
            fins = companies.list_financials(comp["id"])[:8]
            anns = companies.list_announcements(comp["id"])[:6]
            c_lines = [
                f"公司名称：{comp['name']}｜股票代码：{comp.get('stock_code') or '未录入'}｜交易所：{comp.get('exchange') or '未注明'}｜主营：{comp.get('main_business') or '未录入'}"
            ]
            for f in fins:
                c_lines.append(
                    f"财务指标：[{f.get('report_period')}] {f['metric_name']}={f['value']}{f.get('unit', '')}（同比:{f.get('yoy', '')}，来源:{f.get('source_name', '')}）"
                )
            for a in anns:
                c_lines.append(
                    f"公司公告：[{a.get('announced_at')}] {a['title']}（阶段:{a.get('stage', '')}） {a.get('summary') or ''}"
                )
            sources.append(
                {
                    "title": f"上市公司公开资料：{comp['name']}",
                    "source_name": "本地上市公司公告与财务档案",
                    "source_url": comp.get("website") or "",
                    "published_at": anns[0]["announced_at"] if anns else (comp.get("updated_at") or "")[:10],
                    "priority": 1,
                    "text": "\n".join(c_lines),
                }
            )

    # 2. 项目已关联事实素材
    seen_topic_ids: set[int] = set()
    if project_id:
        fact_mats = writing_studio_repo.list_materials(int(project_id), material_role="fact", enabled_only=True)
        for m in fact_mats:
            if m.get("source_type") == "hot_topic" and m.get("ref_id"):
                seen_topic_ids.add(int(m["ref_id"]))
            body = m.get("full_content") or m.get("content_excerpt") or m.get("summary") or ""
            sources.append(
                {
                    "title": m["title"],
                    "source_name": m.get("source_name") or "关联事实素材",
                    "source_url": m.get("source_url") or "",
                    "published_at": m.get("published_at") or "未知",
                    "priority": 2,
                    "text": f"{m['title']}\n{body[:2400]}",
                }
            )

    # 3. 作品直接关联但尚未拆入项目的热点
    if hot_topic_id and int(hot_topic_id) not in seen_topic_ids:
        ht = hot_topics_repo.get_hot_topic(int(hot_topic_id))
        if ht:
            sources.append(
                {
                    "title": ht["title"],
                    "source_name": ht.get("source_name") or "财经热点雷达",
                    "source_url": ht.get("source_url") or "",
                    "published_at": ht.get("published_at") or "未知",
                    "priority": 2,
                    "text": f"{ht['title']}\n{ht.get('summary') or ''}\n{(ht.get('raw_content') or '')[:2000]}",
                }
            )

    # 4. 可选合法公开搜索服务（仅当用户开启且已有已启用搜索源时调用，失败不中断核查）
    if use_external_search:
        enabled_search = sources_repo.list_sources(enabled_only=True, adapter_types=sources_repo.SEARCH_ADAPTERS)
        q = (query_title or (content or "")[:48]).strip()
        for src in enabled_search[:2]:
            if not q:
                break
            try:
                adapter = adapter_factory(src)
                items = adapter.search(q, limit=4)
                for it in items[:4]:
                    sources.append(
                        {
                            "title": it.title,
                            "source_name": f"公开搜索（{src['name']}）",
                            "source_url": it.url or "",
                            "published_at": it.published_at or "未知",
                            "priority": 3,
                            "text": f"{it.title}\n{it.summary or ''}",
                        }
                    )
                    external_used = True
            except Exception as exc:  # noqa: BLE001
                search_errors.append(f"{src['name']}：{exc}")

    return sources, external_used, search_errors


def build_reference_materials_for_fact_check(
    project_id: int | None,
    content: str,
    *,
    hot_topic_id: int | None = None,
    query_title: str = "",
    use_external_search: bool = False,
    adapter_factory=build_adapter,
) -> tuple[str, str]:
    """兼容接口：返回 (wrapped_block, raw_plain_ref)。"""
    sources, _, _ = collect_structured_reference_sources(
        project_id,
        content,
        hot_topic_id=hot_topic_id,
        query_title=query_title,
        use_external_search=use_external_search,
        adapter_factory=adapter_factory,
    )
    if not sources:
        return "（当前没有任何已关联的事实素材或本地公司研究卡片）", ""
    plain_parts = [
        f"[参考源{idx}] 标题：{s['title']}｜来源：{s['source_name']}｜链接：{s['source_url'] or '无'}｜发布时间：{s['published_at']}\n{s['text']}"
        for idx, s in enumerate(sources, 1)
    ]
    raw_plain = "\n\n".join(plain_parts)
    fitted, _ = content_safety.fit_long_text(raw_plain, 9000)
    return content_safety.wrap_untrusted(fitted), raw_plain


def detect_source_conflicts(ref_sources: list[dict[str, Any]], content: str) -> list[dict[str, Any]]:
    """检测不同参考来源对同一核心指标是否存在数值冲突（绝不替用户强选一个数字）。"""
    if len(ref_sources) < 2:
        return []
    conflicts: list[dict[str, Any]] = []
    for kw in _CONFLICT_TOPIC_KEYS:
        if kw not in (content or ""):
            continue
        source_nums: list[tuple[str, str]] = []
        for s in ref_sources:
            for sent in re.split(r"[。！？!?\n；;]+", s.get("text") or ""):
                if kw in sent:
                    nums = _CONCRETE_NUM_RE.findall(sent)
                    if nums:
                        source_nums.append((s["title"][:28], nums[0]))
                        break
        distinct_vals = {val for _, val in source_nums}
        if len(distinct_vals) >= 2:
            detail = " vs ".join(f"《{src_t}》记载为 {val}" for src_t, val in source_nums[:4])
            conflicts.append({"keyword": kw, "detail": f"不同参考资料中关于「{kw}」的数据存在冲突：{detail}"})
    return conflicts


def detect_outdated_statements(content: str, cutoff_year: int = 2024) -> list[dict[str, Any]]:
    """检测使用较早年份历史数据直接描述『目前/当前/今年』现状的过时风险。"""
    hits: list[dict[str, Any]] = []
    paras = quality_scoring_service.split_paragraphs(content)
    for p_idx, p in enumerate(paras, 1):
        for sent in re.split(r"[。！？!?]+", p):
            years = [int(y) for y in _YEAR_RE.findall(sent)]
            old_years = [y for y in years if y <= int(cutoff_year)]
            if old_years and any(pw in sent for pw in _PRESENT_TENSE_WORDS):
                hits.append(
                    {
                        "paragraph_index": p_idx,
                        "statement": sent.strip(),
                        "year": min(old_years),
                        "reason": f"句中引用 {min(old_years)} 年历史数据搭配「目前/当前/今年」描述现状，数据可能过时。",
                    }
                )
    return hits


def scan_deterministic_guards(content: str, raw_ref_text: str) -> dict:
    """确定性规则核验：未在基准素材出现的数字、股票代码不一致、无来源公司订单业绩归因、投资收益承诺。"""
    body = content or ""
    investment_warnings: list[str] = []
    company_warnings: list[str] = []
    unverified_numbers: list[str] = []

    for phrase in _INVESTMENT_PROHIBITED_PATTERNS:
        if phrase in body:
            investment_warnings.append(f"检测到违规投资承诺/荐股暗示表述「{phrase}」，必须删除或改为中性风险提示。")

    for num in dict.fromkeys(_CONCRETE_NUM_RE.findall(body)):
        if not raw_ref_text or num not in raw_ref_text:
            unverified_numbers.append(num)

    # 校验正文中出现的 6 位 A 股代码是否与本地已建档公司冲突
    local_companies = companies.list_companies()
    code_to_name = {c["stock_code"]: c["name"] for c in local_companies if c.get("stock_code")}
    name_to_code = {c["name"]: c["stock_code"] for c in local_companies if c.get("name") and c.get("stock_code")}
    for code in set(_STOCK_CODE_RE.findall(body)):
        if code in code_to_name and code_to_name[code] not in body:
            company_warnings.append(
                f"正文中出现股票代码「{code}」，本地档案对应公司为「{code_to_name[code]}」，请核对是否存在代码张冠李戴。"
            )
        elif code not in raw_ref_text and code not in code_to_name:
            company_warnings.append(
                f"正文中出现股票代码「{code}」，当前关联资料中无出处，请人工核对交易所代码。"
            )
    # 反向检查：正文同时写了已建档公司名称 + 错误代码（例如写了公司A但括号里跟了别的6位代码）
    for cname, real_code in name_to_code.items():
        if cname in body:
            nearby_m = re.search(rf"{re.escape(cname)}[（(](\d{{6}})[)）]", body)
            if nearby_m and nearby_m.group(1) != real_code:
                company_warnings.append(
                    f"公司「{cname}」旁标注的股票代码「{nearby_m.group(1)}」与本地档案代码「{real_code}」不一致！"
                )

    sentences = [s.strip() for s in re.split(r"[。！？\n]+", body) if s.strip()]
    for sent in sentences:
        for cw in _COMPANY_CLAIM_WORDS:
            if cw in sent and (not raw_ref_text or cw not in raw_ref_text):
                company_warnings.append(
                    f"句子「{sent[:52]}…」含有「{cw}」等重大业务/股价归因断言，但关联事实素材中未见明确出处，严禁未经证实写入定稿。"
                )
                break

    return {
        "investment_warnings": investment_warnings,
        "company_warnings": company_warnings,
        "unverified_numbers": unverified_numbers,
    }


def extract_deterministic_claims(
    content: str,
    ref_sources: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    outdated_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """无 AI 或补充 AI 时，从文章自然段中提取关键事实声明并匹配参考源。"""
    paras = quality_scoring_service.split_paragraphs(content)
    raw_ref_all = "\n".join(s["text"] for s in ref_sources)
    conflict_map = {c["keyword"]: c["detail"] for c in conflicts}
    outdated_map = {o["statement"]: o["reason"] for o in outdated_hits}
    claims: list[dict[str, Any]] = []

    for p_idx, p in enumerate(paras, 1):
        sub_p = re.sub(r"[，,](?=我认为|笔者认为|从长期看|本质上)", "。", p)
        for sent in [s.strip() for s in re.split(r"[。！？!?；;]+", sub_p) if len(s.strip()) >= 8]:
            nums = _CONCRETE_NUM_RE.findall(sent)
            codes = _STOCK_CODE_RE.findall(sent)
            has_fact_kw = any(fw in sent for fw in _FACT_TRIGGER_WORDS)
            is_opinion_only = any(om in sent for om in _OPINION_MARKERS) and not nums and not codes and not any(cw in sent for cw in _COMPANY_CLAIM_WORDS)

            if not (nums or codes or has_fact_kw or is_opinion_only):
                continue

            if is_opinion_only:
                claims.append(
                    {
                        "paragraph_index": p_idx,
                        "statement": sent,
                        "category": "分析判断",
                        "status_v4": "author_opinion",
                        "supporting_material": "属于作者基于现象的分析推演，非客观事实声明",
                        "source_url": "",
                        "source_published_at": "",
                        "conflict_detail": "",
                        "modify_reason": "",
                        "recommended_fix": "",
                    }
                )
                continue

            matched_conflict = next((det for kw, det in conflict_map.items() if kw in sent), "")
            if matched_conflict:
                claims.append(
                    {
                        "paragraph_index": p_idx,
                        "statement": sent,
                        "category": "多源数据核对",
                        "status_v4": "source_conflict",
                        "supporting_material": "存在多个相互冲突的参考材料",
                        "source_url": "",
                        "source_published_at": "",
                        "conflict_detail": matched_conflict,
                        "modify_reason": matched_conflict,
                        "recommended_fix": "请核查原始公告统计口径，明确注明数据来源与统计范围，勿单采一方数字作为定论",
                    }
                )
                continue

            if sent in outdated_map:
                claims.append(
                    {
                        "paragraph_index": p_idx,
                        "statement": sent,
                        "category": "数据时效性",
                        "status_v4": "possibly_outdated",
                        "supporting_material": "",
                        "source_url": "",
                        "source_published_at": "",
                        "conflict_detail": "",
                        "modify_reason": outdated_map[sent],
                        "recommended_fix": "明确标注历史数据所属年份，或补充最新年度/季度公开数据",
                    }
                )
                continue

            if not ref_sources:
                claims.append(
                    {
                        "paragraph_index": p_idx,
                        "statement": sent,
                        "category": "事实与数据声明",
                        "status_v4": "missing_source",
                        "supporting_material": "无已关联参考来源",
                        "source_url": "",
                        "source_published_at": "",
                        "conflict_detail": "",
                        "modify_reason": "当前文章未关联任何可靠事实来源，无法核实该客观声明",
                        "recommended_fix": "补充权威新闻/公告出处，或删除未经证实的具体数字与订单断言",
                    }
                )
                continue

            # 查找最匹配的参考源
            matched_src = None
            all_nums_found = all(n in raw_ref_all for n in nums) if nums else True
            for s in ref_sources:
                if nums and all(n in s["text"] for n in nums):
                    matched_src = s
                    break
            if matched_src is None:
                for s in ref_sources:
                    # 检查关键词重合
                    tokens = [t for t in re.findall(r"[\u4e00-\u9fff]{3,6}", sent) if t in s["text"]]
                    if len(tokens) >= 2:
                        matched_src = s
                        break

            has_unbacked_order = any(
                cw in sent and (cw not in raw_ref_all or not all_nums_found)
                for cw in _COMPANY_CLAIM_WORDS
            )
            if has_unbacked_order:
                st_v4 = "missing_source"
                reason = "涉及公司订单、传闻、份额或业绩增长的关键断言在参考资料中缺少可靠依据"
                fix = "删除未经公告证实的订单/客户/业绩表述，严禁将市场传闻当事实"
            elif matched_src and all_nums_found:
                st_v4 = "reliable_supported"
                reason = ""
                fix = ""
            elif matched_src and not all_nums_found:
                st_v4 = "partial_supported"
                reason = "事件背景有参考材料支撑，但句中部分具体数值未在已有素材中出现"
                fix = "核对具体数值原始出处，或改为有出处的准确区间"
            elif nums and not all_nums_found:
                st_v4 = "need_user_confirm"
                reason = f"具体数值（{'、'.join(nums)}）未在当前关联素材中检索到"
                fix = "请人工查证权威公告/统计公报后补齐来源，否则改为审慎定性表述"
            else:
                st_v4 = "need_user_confirm"
                reason = "当前关联资料未直接覆盖该细节，需人工进一步确认"
                fix = "核对公开权威渠道或补充对应事实素材"

            use_src = matched_src if (matched_src and st_v4 in ("reliable_supported", "partial_supported")) else None
            claims.append(
                {
                    "paragraph_index": p_idx,
                    "statement": sent,
                    "category": "订单与公司业务" if any(cw in sent for cw in _COMPANY_CLAIM_WORDS) else "数据与事件声明",
                    "status_v4": st_v4,
                    "supporting_material": f"{use_src['source_name']}：《{use_src['title']}》" if use_src else "无直接匹配材料",
                    "source_url": use_src["source_url"] if use_src else "",
                    "source_published_at": use_src["published_at"] if use_src else "",
                    "conflict_detail": "",
                    "modify_reason": reason,
                    "recommended_fix": fix,
                }
            )
            if len(claims) >= 18:
                break
        if len(claims) >= 18:
            break
    return claims


def run_comprehensive_fact_check(
    article_id: int,
    *,
    use_external_search: bool = False,
    allow_ai: bool = True,
    client=None,
    adapter_factory=build_adapter,
) -> dict:
    """阶段四完整 15 项财经事实核查（提取独立 fact_claims、7类状态、防虚构URL、多源冲突与过期检测、无Key可用）。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise FactCheckError(f"作品不存在：#{article_id}")
    project_id = art.get("project_id")
    ver_row = quality_repo.get_current_version_row(article_id)
    ver_id = int(ver_row["id"]) if ver_row else None
    ver_no = int(art.get("version_no") or 1)

    rules = quality_repo.get_effective_rules(art.get("article_type") or "viewpoint_micro")
    cutoff_year = int((rules["common"].get("fact_check_rules") or {}).get("outdated_year_cutoff", 2024))

    ref_sources, external_used, search_errors = collect_structured_reference_sources(
        project_id,
        art["content"],
        hot_topic_id=art.get("hot_topic_id"),
        query_title=art["title"],
        use_external_search=use_external_search,
        adapter_factory=adapter_factory,
    )
    allowed_urls = {s["source_url"].strip() for s in ref_sources if (s.get("source_url") or "").strip()}
    plain_parts = [
        f"[资料{idx}] 标题：{s['title']}｜来源：{s['source_name']}｜链接：{s['source_url'] or '无'}｜发布时间：{s['published_at']}\n{s['text']}"
        for idx, s in enumerate(ref_sources, 1)
    ]
    raw_ref = "\n\n".join(plain_parts)
    wrapped_ref = (
        content_safety.wrap_untrusted(content_safety.fit_long_text(raw_ref, 9000)[0])
        if raw_ref
        else "（当前没有任何已关联的事实素材或本地公司研究卡片）"
    )

    guards = scan_deterministic_guards(f"{art['title']}\n{art['content']}", raw_ref)
    conflicts = detect_source_conflicts(ref_sources, art["content"])
    outdated_hits = detect_outdated_statements(art["content"], cutoff_year=cutoff_year)

    pname = "p4_fact_check"
    pver = prompts.prompt_version(pname)
    provider_name = "deterministic"
    model_name = "fact_rule_engine_v4"
    ai_error = ""
    parsed: dict[str, Any] = {}

    if allow_ai:
        guard_summary = (
            f"未印证数字={guards['unverified_numbers']}；公司警告={len(guards['company_warnings'])}条；"
            f"投资合规警告={len(guards['investment_warnings'])}条；来源冲突={len(conflicts)}处；疑似过期={len(outdated_hits)}处"
        )
        rendered = prompts.render_prompt(
            pname,
            {
                "reference_materials_block": wrapped_ref,
                "deterministic_guard_summary": guard_summary,
                "article_title": art["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(art["content"][:7500]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="fact_check_assist",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=4000,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            provider_name = meta["provider"]
            model_name = meta["model"]
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    if search_errors:
        ai_error = (ai_error + "；公开搜索提示：" + "；".join(search_errors)).strip("；")

    # 汇总与防篡改校验 claims
    normalized_claims: list[dict[str, Any]] = []
    ai_claims = parsed.get("claims") if isinstance(parsed.get("claims"), list) else []
    for item in ai_claims:
        if not isinstance(item, dict):
            continue
        stmt = str(item.get("statement") or "").strip()
        if not stmt:
            continue
        st_v4 = _normalize_v4_status(str(item.get("status") or "need_user_confirm"))
        sup_mat = str(item.get("supporting_material") or item.get("evidence_or_issue") or "").strip()
        src_url = str(item.get("source_url") or "").strip()
        # 严禁模型虚构原始链接：凡不在本次真实参考资料中的 URL 一律清空！
        if src_url and src_url not in allowed_urls:
            src_url = ""
        src_pub = str(item.get("source_published_at") or "").strip()
        conf_det = str(item.get("conflict_detail") or "").strip()
        mod_reason = str(item.get("modify_reason") or "").strip()
        rec_fix = str(item.get("recommended_fix") or item.get("fix_suggestion") or "").strip()

        if st_v4 == "reliable_supported":
            if not ref_sources:
                st_v4 = "missing_source"
                mod_reason = "当前无任何已关联参考材料，严禁标为已有可靠来源支持"
                rec_fix = rec_fix or "补充权威来源或删除确定性事实断言"
            else:
                norm_stmt = _normalize_number_units(stmt)
                norm_ref = _normalize_number_units(raw_ref)
                nums_in_stmt = _CONCRETE_NUM_RE.findall(norm_stmt) + _ANY_DECIMAL_OR_NUM_RE.findall(norm_stmt)
                if any(n not in norm_ref for n in nums_in_stmt):
                    st_v4 = "need_user_confirm"
                    mod_reason = (mod_reason + "；句中含有已有素材未覆盖的具体数字，已降级为需要用户进一步确认").strip("；")
                    rec_fix = rec_fix or "人工核对原始公告或统计出处"

        st_v3 = _V4_TO_V3_STATUS[st_v4]
        normalized_claims.append(
            {
                "paragraph_index": int(item.get("paragraph_index") or 1),
                "statement": stmt,
                "category": str(item.get("category") or "事实声明").strip(),
                "status": st_v3,
                "status_v4": st_v4,
                "status_label": quality_repo.FACT_CLAIM_STATUSES_V4[st_v4],
                "supporting_material": sup_mat,
                "evidence_or_issue": mod_reason or sup_mat,
                "source_url": src_url,
                "source_published_at": src_pub,
                "conflict_detail": conf_det,
                "modify_reason": mod_reason,
                "recommended_fix": rec_fix,
                "fix_suggestion": rec_fix,
            }
        )

    # 若无 AI 结果或补充确定性提取到的冲突/过期/未印证声明
    det_claims = extract_deterministic_claims(art["content"], ref_sources, conflicts, outdated_hits)
    existing_blob = "\n".join(c["statement"] for c in normalized_claims)
    for dc in det_claims:
        if not ai_claims or dc["status_v4"] in ("source_conflict", "possibly_outdated", "missing_source") or dc["statement"][:18] not in existing_blob:
            st_v4 = dc["status_v4"]
            st_v3 = _V4_TO_V3_STATUS[st_v4]
            normalized_claims.append(
                {
                    **dc,
                    "status": st_v3,
                    "status_label": quality_repo.FACT_CLAIM_STATUSES_V4[st_v4],
                    "evidence_or_issue": dc["modify_reason"] or dc["supporting_material"],
                    "fix_suggestion": dc["recommended_fix"],
                }
            )
            existing_blob += "\n" + dc["statement"]

    for num in guards["unverified_numbers"][:6]:
        if num not in existing_blob:
            normalized_claims.append(
                {
                    "paragraph_index": 1,
                    "statement": f"文中具体数字「{num}」",
                    "category": "数字准确性与来源",
                    "status": "need_verify",
                    "status_v4": "missing_source" if not ref_sources else "need_user_confirm",
                    "status_label": quality_repo.FACT_CLAIM_STATUSES_V4["missing_source" if not ref_sources else "need_user_confirm"],
                    "supporting_material": "已有参考材料中未出现该数值",
                    "evidence_or_issue": "已有参考材料中未出现该数值，请人工核对权威公告或统计口径",
                    "source_url": "",
                    "source_published_at": "",
                    "conflict_detail": "",
                    "modify_reason": "缺少对应数值来源",
                    "recommended_fix": "补充原始数据出处或改为审慎区间表述",
                    "fix_suggestion": "补充原始数据出处或改为审慎区间表述",
                }
            )

    # 构建 15 项检查明细（同时兼容生成 12 项）
    raw_15 = parsed.get("fifteen_checks") if isinstance(parsed.get("fifteen_checks"), list) else []
    by_15 = {int(e.get("check_no", idx)): e for idx, e in enumerate(raw_15, 1) if isinstance(e, dict)}
    fifteen_checks: list[dict[str, Any]] = []
    for no, name in FIFTEEN_CHECK_ITEMS:
        ent = by_15.get(no, {})
        default_st = "need_user_confirm" if not ref_sources else "reliable_supported"
        if no == 7 and guards["company_warnings"]:
            default_st = "missing_source"
        elif no in (9, 10) and any("订单" in w or "供货" in w for w in guards["company_warnings"]):
            default_st = "missing_source"
        elif no == 13 and outdated_hits:
            default_st = "possibly_outdated"
        elif no in (4, 5) and conflicts:
            default_st = "source_conflict"
        elif no in (4, 5) and guards["unverified_numbers"]:
            default_st = "need_user_confirm"

        st_v4 = _normalize_v4_status(str(ent.get("status") or default_st))
        if not ref_sources and st_v4 == "reliable_supported" and no in (1, 2, 3, 4, 5, 8, 9, 10, 11):
            st_v4 = "missing_source"
        if no == 13 and outdated_hits and st_v4 == "reliable_supported":
            st_v4 = "possibly_outdated"
        fifteen_checks.append(
            {
                "check_no": no,
                "check_name": name,
                "status_v4": st_v4,
                "status": _V4_TO_V3_STATUS[st_v4],
                "status_label": quality_repo.FACT_CLAIM_STATUSES_V4[st_v4],
                "finding": str(ent.get("finding") or ("已结合规则与已有资料核对" if ref_sources else "缺少参考素材，待人工确认")).strip(),
            }
        )

    twelve_checks = [
        {
            "check_no": no,
            "check_name": name,
            "status": fifteen_checks[min(no - 1, len(fifteen_checks) - 1)]["status"],
            "status_label": fifteen_checks[min(no - 1, len(fifteen_checks) - 1)]["status_label"],
            "finding": fifteen_checks[min(no - 1, len(fifteen_checks) - 1)]["finding"],
        }
        for no, name in TWELVE_CHECK_ITEMS
    ]

    ai_comp_w = [str(x).strip() for x in (parsed.get("company_warnings") or []) if str(x).strip()] if isinstance(parsed.get("company_warnings"), list) else []
    ai_inv_w = [str(x).strip() for x in (parsed.get("investment_warnings") or []) if str(x).strip()] if isinstance(parsed.get("investment_warnings"), list) else []
    company_warnings = list(dict.fromkeys([*guards["company_warnings"], *ai_comp_w]))
    investment_warnings = list(dict.fromkeys([*guards["investment_warnings"], *ai_inv_w]))

    conflict_cnt = sum(1 for c in normalized_claims if c["status_v4"] == "source_conflict")
    partial_cnt = sum(1 for c in normalized_claims if c["status_v4"] == "partial_supported")
    outdated_cnt = sum(1 for c in normalized_claims if c["status_v4"] == "possibly_outdated")
    missing_cnt = sum(1 for c in normalized_claims if c["status_v4"] == "missing_source")
    confirm_cnt = sum(1 for c in normalized_claims if c["status_v4"] == "need_user_confirm")

    if investment_warnings or company_warnings or conflict_cnt > 0 or missing_cnt > 0:
        overall = "high_risk"
    elif partial_cnt > 0 or outdated_cnt > 0 or confirm_cnt > 0 or not ref_sources:
        overall = "warning"
    else:
        overall = "pass"

    notice = EXTERNAL_SEARCH_NOTICE if external_used else REALTIME_FACT_CHECK_NOTICE
    summary = str(parsed.get("summary") or "").strip()
    if not summary:
        summary = (
            f"共提取核查 {len(normalized_claims)} 条声明：可靠支持 {sum(1 for c in normalized_claims if c['status_v4'] == 'reliable_supported')} 条、"
            f"部分支持 {partial_cnt} 条、缺少来源 {missing_cnt} 条、来源冲突 {conflict_cnt} 条、"
            f"可能过时 {outdated_cnt} 条、待用户确认 {confirm_cnt} 条。"
        )

    conf_score = 0.86 if (ref_sources and provider_name != "deterministic") else (0.72 if ref_sources else 0.48)
    record = writing_studio_repo.save_fact_check_record(
        generated_article_id=article_id,
        project_id=project_id,
        article_version_id=ver_id,
        article_version_no=ver_no,
        title_snapshot=art["title"],
        content_snapshot=art["content"],
        realtime_available=external_used,
        external_search_used=external_used,
        realtime_notice=notice,
        overall_status=overall,
        summary=summary,
        claims=normalized_claims,
        twelve_checks=twelve_checks,
        fifteen_checks=fifteen_checks,
        company_warnings=company_warnings,
        investment_warnings=investment_warnings,
        conflict_count=conflict_cnt,
        partial_count=partial_cnt,
        outdated_count=outdated_cnt,
        confidence_score=conf_score,
        error_message=ai_error,
        provider_name=provider_name,
        model_name=model_name,
        prompt_name=pname,
        prompt_version=pver,
    )
    quality_repo.save_fact_claims_batch(
        fact_check_record_id=record["id"],
        generated_article_id=article_id,
        article_version_id=ver_id,
        claims=normalized_claims,
    )
    return writing_studio_repo.get_fact_check_record(record["id"])  # type: ignore[return-value]


def run_fact_check(
    article_id: int,
    *,
    client=None,
) -> dict:
    """保持与阶段三 100% 兼容的入口（使用 p3_fact_check 契约并同步写入阶段四 fact_claims 明细）。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise FactCheckError(f"作品不存在：#{article_id}")
    project_id = art.get("project_id")
    ver_row = quality_repo.get_current_version_row(article_id)
    ver_id = int(ver_row["id"]) if ver_row else None

    ref_block, raw_ref = build_reference_materials_for_fact_check(
        project_id, art["content"], hot_topic_id=art.get("hot_topic_id")
    )
    guards = scan_deterministic_guards(f"{art['title']}\n{art['content']}", raw_ref)

    pname = "p3_fact_check"
    pver = prompts.prompt_version(pname)
    rendered = prompts.render_prompt(
        pname,
        {
            "reference_materials_block": ref_block,
            "article_title": art["title"],
            "article_content": art["content"][:7000],
        },
    )
    log_id = writing_studio_repo.start_task_log(
        project_id=project_id,
        generated_article_id=article_id,
        step_name="fact_check",
        task_type="fact_check_assist",
        prompt_name=pname,
        prompt_version=pver,
        input_chars=len(rendered),
        input_summary=f"12项财经事实核查：《{art['title'][:26]}》",
    )
    t0 = time.perf_counter()
    try:
        meta = ai_json.call_json_with_meta(
            purpose="fact_check_assist",
            prompt_name=pname,
            prompt=rendered,
            system=SYSTEM_PROMPT,
            max_tokens=3600,
            expect=dict,
            client=client,
        )
        parsed = meta["parsed"]
    except Exception as exc:  # noqa: BLE001
        writing_studio_repo.finish_task_log(
            log_id, status="failed", latency_ms=int((time.perf_counter() - t0) * 1000), error_message=str(exc)
        )
        raise FactCheckError(str(exc)) from exc

    has_fact_mats = bool(
        project_id and writing_studio_repo.list_materials(int(project_id), material_role="fact", enabled_only=True)
    )

    claims: list[dict] = []
    for item in (parsed.get("claims") or []) if isinstance(parsed.get("claims"), list) else []:
        if not isinstance(item, dict):
            continue
        stmt = str(item.get("statement") or "").strip()
        if not stmt:
            continue
        st = _normalize_status(str(item.get("status") or "need_verify"))
        evidence = str(item.get("evidence_or_issue") or "").strip()
        if st == "sourced":
            if not has_fact_mats and not raw_ref:
                st = "unproven"
                evidence = "当前项目未关联任何事实素材，不能标记为已有来源支持。"
            elif not has_fact_mats:
                st = "unproven"
                evidence = "当前项目未关联任何事实素材（仅匹配到本地公司基础卡片），事件与行业数据无法证明。"
            else:
                norm_stmt = _normalize_number_units(stmt)
                norm_ref = _normalize_number_units(raw_ref)
                nums_in_stmt = _CONCRETE_NUM_RE.findall(norm_stmt) + _ANY_DECIMAL_OR_NUM_RE.findall(norm_stmt)
                if any(n not in norm_ref for n in nums_in_stmt):
                    st = "need_verify"
                    evidence = (evidence + "；该句包含关联素材未出现的具体数字，已降级为需要进一步核实").strip("；")
        st_v4 = _V3_TO_V4_STATUS[st]
        claims.append(
            {
                "statement": stmt,
                "category": str(item.get("category") or "事实陈述").strip(),
                "status": st,
                "status_v4": st_v4,
                "status_label": writing_studio_repo.FACT_CLAIM_STATUSES[st],
                "evidence_or_issue": evidence,
                "supporting_material": evidence if st == "sourced" else "",
                "modify_reason": "" if st in ("sourced", "opinion") else evidence,
                "fix_suggestion": str(item.get("fix_suggestion") or "").strip(),
                "recommended_fix": str(item.get("fix_suggestion") or "").strip(),
            }
        )

    existing_claim_blob = "\n".join(c["statement"] for c in claims)
    for num in guards["unverified_numbers"][:6]:
        if num not in existing_claim_blob:
            claims.append(
                {
                    "statement": f"文中出现具体数值「{num}」",
                    "category": "数据来源",
                    "status": "need_verify",
                    "status_v4": "need_user_confirm",
                    "status_label": writing_studio_repo.FACT_CLAIM_STATUSES["need_verify"],
                    "evidence_or_issue": "当前关联的事实素材中未检索到该数值，系统无实时数据库，请人工核对原始公告或统计口径。",
                    "modify_reason": "当前关联素材中未检索到该数值",
                    "fix_suggestion": "补充权威出处或改为定性审慎表述",
                    "recommended_fix": "补充权威出处或改为定性审慎表述",
                }
            )

    raw_twelve = parsed.get("twelve_checks") if isinstance(parsed.get("twelve_checks"), list) else []
    by_no: dict[int, dict] = {}
    for pos, entry in enumerate(raw_twelve, 1):
        if isinstance(entry, dict):
            no = int(entry.get("check_no", pos)) if str(entry.get("check_no", pos)).isdigit() else pos
            by_no[no] = entry
    twelve_checks: list[dict] = []
    for no, name in TWELVE_CHECK_ITEMS:
        entry = by_no.get(no, {})
        st = _normalize_status(str(entry.get("status") or ("need_verify" if not raw_ref else "sourced")))
        if not raw_ref and st == "sourced" and no in (1, 2, 3, 6, 7):
            st = "need_verify"
        twelve_checks.append(
            {
                "check_no": no,
                "check_name": name,
                "status": st,
                "status_label": writing_studio_repo.FACT_CLAIM_STATUSES[st],
                "finding": str(entry.get("finding") or "请结合关联素材人工复核").strip(),
            }
        )

    fifteen_checks = [
        {
            "check_no": no,
            "check_name": name,
            "status_v4": _V3_TO_V4_STATUS[twelve_checks[min(no - 1, len(twelve_checks) - 1)]["status"]],
            "status": twelve_checks[min(no - 1, len(twelve_checks) - 1)]["status"],
            "status_label": quality_repo.FACT_CLAIM_STATUSES_V4[
                _V3_TO_V4_STATUS[twelve_checks[min(no - 1, len(twelve_checks) - 1)]["status"]]
            ],
            "finding": twelve_checks[min(no - 1, len(twelve_checks) - 1)]["finding"],
        }
        for no, name in FIFTEEN_CHECK_ITEMS
    ]

    ai_comp_warns = [str(x).strip() for x in (parsed.get("company_warnings") or []) if str(x).strip()] if isinstance(parsed.get("company_warnings"), list) else []
    ai_inv_warns = [str(x).strip() for x in (parsed.get("investment_warnings") or []) if str(x).strip()] if isinstance(parsed.get("investment_warnings"), list) else []
    company_warnings = list(dict.fromkeys([*guards["company_warnings"], *ai_comp_warns]))
    investment_warnings = list(dict.fromkeys([*guards["investment_warnings"], *ai_inv_warns]))

    unproven_cnt = sum(1 for c in claims if c["status"] == "unproven")
    need_verify_cnt = sum(1 for c in claims if c["status"] == "need_verify")
    if investment_warnings or company_warnings or unproven_cnt > 0:
        overall = "high_risk"
    elif need_verify_cnt > 0 or not raw_ref:
        overall = "warning"
    else:
        overall = str(parsed.get("overall_status") or "pass")
        if overall not in ("pass", "warning", "high_risk"):
            overall = "warning"

    record = writing_studio_repo.save_fact_check_record(
        generated_article_id=article_id,
        project_id=project_id,
        article_version_id=ver_id,
        article_version_no=int(art.get("version_no") or 1),
        title_snapshot=art["title"],
        content_snapshot=art["content"],
        realtime_available=False,
        external_search_used=False,
        realtime_notice=REALTIME_FACT_CHECK_NOTICE,
        overall_status=overall,
        summary=str(parsed.get("summary") or "").strip(),
        claims=claims,
        twelve_checks=twelve_checks,
        fifteen_checks=fifteen_checks,
        company_warnings=company_warnings,
        investment_warnings=investment_warnings,
        provider_name=meta["provider"],
        model_name=meta["model"],
        prompt_name=pname,
        prompt_version=pver,
    )
    quality_repo.save_fact_claims_batch(
        fact_check_record_id=record["id"],
        generated_article_id=article_id,
        article_version_id=ver_id,
        claims=claims,
    )
    writing_studio_repo.finish_task_log(
        log_id,
        status="success",
        provider_name=meta["provider"],
        model_name=meta["model"],
        retry_count=max(0, int(meta["attempts"]) - 1),
        latency_ms=int((time.perf_counter() - t0) * 1000),
        output_chars=len(meta["raw"]),
        output_summary=f"事实核查完成：状态={overall}，支持={record['sourced_count']}，待核实={record['need_verify_count']}，无依据={record['unproven_count']}",
    )
    if project_id:
        writing_studio_repo.mark_project_stage(int(project_id), "fact_check", "done", f"核查结果：{overall}")
    return writing_studio_repo.get_fact_check_record(record["id"])  # type: ignore[return-value]
