"""阶段四模块八：原创性与内容相似风险检查服务（5类本地资料库 + 可选公开搜索 + 7维风险排查）。

重要合规与诚实边界：
1. 本功能旨在提醒作者避免抄袭、句式换词洗稿或过度依赖单篇参考文章，绝非官方平台查重，绝不伪造全网相似度，也不宣称能证明原创性。
2. 仅对比本地资料库时，强制展示：「本次检查仅覆盖本地资料库，不代表全网查重。」
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from finance_workbench.models import (
    articles as legacy_articles_repo,
    materials_repo,
    preferences_repo,
    quality_repo,
    sources_repo,
    writing_studio_repo,
)
from finance_workbench.services import ai_json, content_safety, prompts, quality_scoring_service
from finance_workbench.services.source_adapters import build_adapter

LOCAL_SCOPE_NOTICE = "本次检查仅覆盖本地资料库，不代表全网查重。"
PUBLIC_SEARCH_SCOPE_NOTICE = (
    "本次检查覆盖本地资料库及已配置公开搜索服务返回的参考摘要，仍不代表官方全网查重，不作为平台原创性证明。"
)

SYSTEM_PROMPT = (
    "你是严谨的内容原创度与独立思考审校专家。帮助作者识别过度依赖参考资料、换词改写或结构照搬问题，"
    "绝不伪造全网查重率或承诺通过平台检测，严格只输出合法 JSON。"
)

MATCH_TYPE_LABELS: dict[str, str] = {
    "exact_span": "连续文本重复",
    "high_similar_expr": "高度相似表达",
    "sentence_pattern": "特殊句式相似",
    "paragraph_structure": "段落结构过于接近",
    "viewpoint_overlap": "核心观点表达过于接近",
    "keyword_swap_paraphrase": "疑似仅替换关键词改写",
    "single_doc_reliance": "过度依赖单篇参考文章",
}


def _clean_for_ngrams(text: str) -> str:
    return re.sub(r"[\s，。！？、；：“”‘’（）()《》【】\[\]\-\—…,.!?;:\"'`]+", "", text or "")


def _char_ngrams(text: str, n: int = 4) -> set[str]:
    clean = _clean_for_ngrams(text)
    if len(clean) < n:
        return {clean} if clean else set()
    return {clean[i : i + n] for i in range(len(clean) - n + 1)}


def _sentence_skeleton(text: str) -> str:
    """保留虚词、连词、句式骨架词与标点节奏，抹去具体数字与专有名词片段，用于检测『换词改写/特殊句式相似』。"""
    s = re.sub(r"\d+(?:\.\d+)?[%亿元万倍A-Za-z]*", "#", text or "")
    skeleton_tokens = re.findall(
        r"(?:虽然|但是|然而|不仅|而且|之所以|是因为|表面上|实际上|意味着|换句话说|归根结底|一方面|另一方面|只有|才能|一旦|就会|不是|而是|[，。！？；：])",
        s,
    )
    return "".join(skeleton_tokens)


def _find_longest_exact_span(a: str, b: str, min_chars: int = 15) -> str:
    ca = _clean_for_ngrams(a)
    cb = _clean_for_ngrams(b)
    if len(ca) < min_chars or len(cb) < min_chars:
        return ""
    match = SequenceMatcher(None, ca, cb, autojunk=False).find_longest_match(0, len(ca), 0, len(cb))
    if match.size >= min_chars:
        return ca[match.a : match.a + match.size]
    return ""


def collect_comparison_corpus(
    article: dict,
    *,
    use_external_search: bool = False,
    adapter_factory=build_adapter,
) -> tuple[list[dict[str, Any]], bool, list[str]]:
    """收集 5 类本地对比资料 + 可选合法外部公开搜索结果。"""
    corpus: list[dict[str, Any]] = []
    aid = int(article["id"])
    origin_type = article.get("source_origin") or ""
    origin_id = article.get("source_origin_id")

    # 1 & 2. 第二阶段导入的优秀文章与历史研究文章（research_articles）
    r_items = materials_repo.list_materials()[:80]
    for r in r_items:
        if origin_type == "imported_research" and origin_id and int(r["id"]) == int(origin_id):
            continue
        body = (r.get("content") or r.get("summary") or "").strip()
        if len(body) >= 30:
            corpus.append(
                {
                    "source_type": "research_article",
                    "source_type_label": "本地导入/研究文章",
                    "source_id": int(r["id"]),
                    "title": r["title"],
                    "url": r.get("url") or "",
                    "content": body[:6000],
                }
            )

    # 3. 用户以前发布或保存的作品（generated_articles 及原有 articles 表）
    prev_works, _ = writing_studio_repo.list_generated_articles(limit=60)
    for w in prev_works:
        wid = int(w["id"])
        if wid == aid:
            continue
        # 同一项目下的 A/B/C 其他变体归入第 5 类『当前文章的其他版本』
        if article.get("project_id") and w.get("project_id") == article.get("project_id"):
            corpus.append(
                {
                    "source_type": "sibling_variant",
                    "source_type_label": "当前项目的其他版本",
                    "source_id": wid,
                    "title": f"{w['title']}（{w.get('variant_label') or w.get('variant_key') or '同项目版本'}）",
                    "url": "",
                    "content": (w.get("content") or "")[:6000],
                }
            )
        elif w.get("publish_status") == "published":
            corpus.append(
                {
                    "source_type": "published_work",
                    "source_type_label": "用户历史已发布作品",
                    "source_id": wid,
                    "title": w["title"],
                    "url": "",
                    "content": (w.get("content") or "")[:6000],
                }
            )

    for leg in legacy_articles_repo.list_articles()[:40]:
        if origin_type == "legacy_article" and origin_id and int(leg["id"]) == int(origin_id):
            continue
        if len((leg.get("content") or "").strip()) >= 30:
            corpus.append(
                {
                    "source_type": "legacy_article",
                    "source_type_label": "内容管理历史文章",
                    "source_id": int(leg["id"]),
                    "title": leg["title"],
                    "url": leg.get("source_url") or "",
                    "content": leg["content"][:5000],
                }
            )

    # 4. 当前知识库中的参考内容（writing_examples + 项目已关联参考素材）
    for ex in preferences_repo.list_writing_examples()[:40]:
        body = (ex.get("content") or "").strip()
        if len(body) >= 30:
            corpus.append(
                {
                    "source_type": "writing_example",
                    "source_type_label": "个人知识库案例",
                    "source_id": int(ex["id"]),
                    "title": ex["title"],
                    "url": ex.get("source_url") or "",
                    "content": body[:5000],
                }
            )

    if article.get("project_id"):
        for pm in writing_studio_repo.list_materials(int(article["project_id"]), enabled_only=False):
            if pm.get("source_type") in ("research_article", "writing_example"):
                continue
            body = (pm.get("full_content") or pm.get("content_excerpt") or "").strip()
            if len(body) >= 40:
                corpus.append(
                    {
                        "source_type": "project_material",
                        "source_type_label": "当前项目参考素材",
                        "source_id": int(pm["id"]),
                        "title": pm["title"],
                        "url": pm.get("source_url") or "",
                        "content": body[:4500],
                    }
                )

    # 可选公开搜索比对
    external_used = False
    search_errors: list[str] = []
    if use_external_search:
        enabled_search = sources_repo.list_sources(enabled_only=True, adapter_types=sources_repo.SEARCH_ADAPTERS)
        q = (article.get("title") or "")[:42].strip()
        for src in enabled_search[:2]:
            if not q:
                break
            try:
                adapter = adapter_factory(src)
                for hit in adapter.search(q, limit=4)[:4]:
                    if len((hit.summary or "").strip()) >= 25:
                        corpus.append(
                            {
                                "source_type": "public_search",
                                "source_type_label": f"公开搜索（{src['name']}）",
                                "source_id": None,
                                "title": hit.title,
                                "url": hit.url or "",
                                "content": f"{hit.title}\n{hit.summary}",
                            }
                        )
                        external_used = True
            except Exception as exc:  # noqa: BLE001
                search_errors.append(f"{src['name']}：{exc}")

    return corpus, external_used, search_errors


def run_originality_check(
    article_id: int,
    *,
    use_external_search: bool = False,
    allow_ai: bool = True,
    client=None,
    adapter_factory=build_adapter,
) -> dict[str, Any]:
    """对作品执行 7 维原创性与内容相似风险检查并持久化记录（绝不覆盖旧记录）。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise ValueError(f"作品不存在：#{article_id}")
    ver_row = quality_repo.get_current_version_row(article_id)
    ver_id = int(ver_row["id"]) if ver_row else None
    ver_no = int(art.get("version_no") or 1)

    rules = quality_repo.get_effective_rules(art.get("article_type") or "viewpoint_micro")
    orig_rules = rules["common"].get("originality_rules") or {}
    min_span = int(orig_rules.get("exact_span_min_chars", 15))
    high_th = float(orig_rules.get("high_similarity_threshold", 0.42))
    med_th = float(orig_rules.get("medium_similarity_threshold", 0.25))
    reliance_th = float(orig_rules.get("single_doc_reliance_threshold", 0.38))

    corpus, external_used, search_errors = collect_comparison_corpus(
        art, use_external_search=use_external_search, adapter_factory=adapter_factory
    )
    paras = quality_scoring_service.split_paragraphs(art["content"])
    art_ngrams = _char_ngrams(art["content"], 4)

    matches: list[dict[str, Any]] = []
    max_doc_sim = 0.0
    over_reliance_title = ""

    for doc in corpus:
        doc_text = doc["content"]
        doc_ngrams = _char_ngrams(doc_text, 4)
        if not art_ngrams or not doc_ngrams:
            continue
        doc_overlap = len(art_ngrams & doc_ngrams) / max(1, len(art_ngrams))
        if doc_overlap > max_doc_sim:
            max_doc_sim = doc_overlap
            if doc_overlap >= reliance_th:
                over_reliance_title = doc["title"]

        # 维度7：单篇参考文章过度依赖
        if doc_overlap >= reliance_th:
            matches.append(
                {
                    "match_type": "single_doc_reliance",
                    "paragraph_index": 1,
                    "article_excerpt": (art["content"][:85] + "…"),
                    "article_position": "全文整体重合度",
                    "ref_source_type": doc["source_type"],
                    "ref_source_id": doc["source_id"],
                    "ref_title": doc["title"],
                    "ref_url": doc["url"],
                    "ref_excerpt": doc_text[:85] + "…",
                    "similarity_score": round(doc_overlap, 4),
                    "risk_reason": f"全文与《{doc['title']}》（{doc['source_type_label']}）四字片段重合度达 {doc_overlap*100:.1f}%，存在过度依赖单篇资料风险",
                    "fix_suggestion": "打散原有资料叙事顺序，引入第二来源数据并用自己的分析框架重写核心论据",
                }
            )

        doc_paras = quality_scoring_service.split_paragraphs(doc_text)
        # 维度4：段落结构过于接近（段落数量相近且各段句式骨架顺序高度一致）
        if len(paras) >= 3 and abs(len(paras) - len(doc_paras)) <= 1:
            art_struct = "|".join(_sentence_skeleton(p)[:18] for p in paras[:4])
            doc_struct = "|".join(_sentence_skeleton(dp)[:18] for dp in doc_paras[:4])
            if len(art_struct) >= 12 and SequenceMatcher(None, art_struct, doc_struct).ratio() >= 0.78 and doc_overlap >= 0.15:
                matches.append(
                    {
                        "match_type": "paragraph_structure",
                        "paragraph_index": 1,
                        "article_excerpt": " → ".join(p[:18] for p in paras[:3]),
                        "article_position": f"第1—{min(4, len(paras))}段论证顺序",
                        "ref_source_type": doc["source_type"],
                        "ref_source_id": doc["source_id"],
                        "ref_title": doc["title"],
                        "ref_url": doc["url"],
                        "ref_excerpt": " → ".join(dp[:18] for dp in doc_paras[:3]),
                        "similarity_score": round(max(0.32, doc_overlap), 4),
                        "risk_reason": "段落推进节奏与转折结构同参考文章高度一致，存在结构照搬风险",
                        "fix_suggestion": "调整切入角度（如改由结论倒推或从产业链另一端切入），重排论证层次",
                    }
                )

        # 逐段精细比对（连续重复、高相似表达、换词改写、特殊句式）
        for p_idx, p in enumerate(paras, 1):
            p_ng = _char_ngrams(p, 4)
            if not p_ng:
                continue
            for dp in doc_paras:
                exact = _find_longest_exact_span(p, dp, min_chars=min_span)
                dp_ng = _char_ngrams(dp, 4)
                p_sim = len(p_ng & dp_ng) / max(1, len(p_ng)) if dp_ng else 0.0

                if exact:
                    matches.append(
                        {
                            "match_type": "exact_span",
                            "paragraph_index": p_idx,
                            "article_excerpt": p[:110],
                            "article_position": f"第{p_idx}段（连续重复 {len(exact)} 字：「{exact[:26]}…」）",
                            "ref_source_type": doc["source_type"],
                            "ref_source_id": doc["source_id"],
                            "ref_title": doc["title"],
                            "ref_url": doc["url"],
                            "ref_excerpt": dp[:110],
                            "similarity_score": round(max(p_sim, 0.65), 4),
                            "risk_reason": f"与《{doc['title']}》存在连续 {len(exact)} 字完全相同文本",
                            "fix_suggestion": "删除直接照搬的原句，仅保留客观事实内核并用独立语言重新表述",
                        }
                    )
                    break
                if p_sim >= high_th:
                    matches.append(
                        {
                            "match_type": "high_similar_expr",
                            "paragraph_index": p_idx,
                            "article_excerpt": p[:110],
                            "article_position": f"第{p_idx}段",
                            "ref_source_type": doc["source_type"],
                            "ref_source_id": doc["source_id"],
                            "ref_title": doc["title"],
                            "ref_url": doc["url"],
                            "ref_excerpt": dp[:110],
                            "similarity_score": round(p_sim, 4),
                            "risk_reason": f"段落措辞与《{doc['title']}》高度近似（片段重合 {p_sim*100:.0f}%）",
                            "fix_suggestion": "更换切入视角与论证案例，不要沿用参考文章的原话脉络",
                        }
                    )
                    break

                # 检测仅替换部分关键词但句式骨架高度雷同
                sk_a = _sentence_skeleton(p)
                sk_b = _sentence_skeleton(dp)
                if len(sk_a) >= 8 and len(sk_b) >= 8:
                    sk_ratio = SequenceMatcher(None, sk_a, sk_b).ratio()
                    if sk_ratio >= 0.82 and p_sim >= 0.18:
                        matches.append(
                            {
                                "match_type": "keyword_swap_paraphrase",
                                "paragraph_index": p_idx,
                                "article_excerpt": p[:110],
                                "article_position": f"第{p_idx}段（句式骨架重合 {sk_ratio*100:.0f}%）",
                                "ref_source_type": doc["source_type"],
                                "ref_source_id": doc["source_id"],
                                "ref_title": doc["title"],
                                "ref_url": doc["url"],
                                "ref_excerpt": dp[:110],
                                "similarity_score": round(max(p_sim, 0.36), 4),
                                "risk_reason": "句式关联词骨架与参考段落高度雷同，疑似仅替换部分名词的浅层改写",
                                "fix_suggestion": "彻底拆解原句逻辑，改为自己的短句算账或因果推演",
                            }
                        )
                        break

    # AI 补充语义观点重叠与隐蔽改写分析
    pname = "p4_originality_risk"
    pver = prompts.prompt_version(pname)
    provider_name = "deterministic"
    model_name = "local_similarity_v4"
    ai_error = ""

    if allow_ai and corpus:
        top_cands = sorted(matches, key=lambda x: x["similarity_score"], reverse=True)[:6]
        cand_lines = [
            f"- 命中类型={m['match_type']}｜参考文章=《{m['ref_title']}》｜待检片段={m['article_excerpt'][:70]}｜参考片段={m['ref_excerpt'][:70]}"
            for m in top_cands
        ] or [f"- 已扫描本地参考文章 {len(corpus)} 篇，最高片段重合度 {max_doc_sim*100:.1f}%"]
        rendered = prompts.render_prompt(
            pname,
            {
                "local_candidates_block": content_safety.wrap_untrusted("\n".join(cand_lines)),
                "article_title": art["title"],
                "numbered_paragraphs": quality_scoring_service.format_numbered_paragraphs(art["content"][:6500]),
            },
        )
        try:
            meta = ai_json.call_json_with_meta(
                purpose="originality_check",
                prompt_name=pname,
                prompt=rendered,
                system=SYSTEM_PROMPT,
                max_tokens=2400,
                expect=dict,
                client=client,
            )
            parsed = meta["parsed"]
            provider_name = meta["provider"]
            model_name = meta["model"]
            for sm in (parsed.get("semantic_matches") or []) if isinstance(parsed.get("semantic_matches"), list) else []:
                if isinstance(sm, dict) and str(sm.get("article_excerpt") or "").strip():
                    matches.append(
                        {
                            "match_type": str(sm.get("match_type") or "viewpoint_overlap"),
                            "paragraph_index": int(sm.get("paragraph_index") or 1),
                            "article_excerpt": str(sm["article_excerpt"]).strip(),
                            "article_position": f"第{int(sm.get('paragraph_index') or 1)}段（语义复核）",
                            "ref_source_type": "semantic_ref",
                            "ref_source_id": None,
                            "ref_title": str(sm.get("ref_title") or "本地参考资料"),
                            "ref_url": "",
                            "ref_excerpt": str(sm.get("ref_excerpt") or ""),
                            "similarity_score": 0.40,
                            "risk_reason": str(sm.get("risk_reason") or "核心表达或结构过于接近"),
                            "fix_suggestion": str(sm.get("fix_suggestion") or "补充独立论据重写"),
                        }
                    )
        except Exception as exc:  # noqa: BLE001
            ai_error = str(exc)

    if search_errors:
        ai_error = (ai_error + "；公开搜索异常：" + "；".join(search_errors)).strip("；")

    has_exact = any(m["match_type"] == "exact_span" for m in matches)
    if has_exact or max_doc_sim >= high_th or over_reliance_title:
        risk_level = "high"
    elif matches or max_doc_sim >= med_th:
        risk_level = "medium"
    else:
        risk_level = "low"

    scope_mode = "local_plus_public_search" if external_used else "local_only"
    scope_notice = PUBLIC_SEARCH_SCOPE_NOTICE if external_used else LOCAL_SCOPE_NOTICE
    summary = (
        f"已对比本地资料库 {len(corpus)} 篇文档，最高文本重合比例 {max_doc_sim*100:.1f}%，"
        f"检出相似风险项 {len(matches)} 处（整体风险：{risk_level}）。{scope_notice}"
    )

    return quality_repo.save_originality_record(
        generated_article_id=article_id,
        article_version_id=ver_id,
        article_version_no=ver_no,
        scope_mode=scope_mode,
        scope_notice=scope_notice,
        overall_risk_level=risk_level,
        compared_doc_count=len(corpus),
        max_similarity_ratio=max_doc_sim,
        over_reliance_doc_title=over_reliance_title,
        summary=summary,
        matches=matches[:20],
        provider_name=provider_name,
        model_name=model_name,
        prompt_name=pname,
        prompt_version=pver,
        error_message=ai_error,
    )
