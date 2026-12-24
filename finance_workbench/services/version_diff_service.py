"""阶段四模块十二：修改前后版本对比、里程碑版本定位、版本恢复与跨版本段落合并服务。"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from finance_workbench.models import quality_repo, writing_studio_repo
from finance_workbench.services import quality_scoring_service


def get_milestone_versions(article_id: int) -> dict[str, Any]:
    """返回一篇文章的四大里程碑版本信息及全部历史版本列表（按版本号升序）。"""
    vers_desc = writing_studio_repo.list_article_versions(article_id)
    vers = sorted(vers_desc, key=lambda v: int(v["version_no"]))
    if not vers:
        art = writing_studio_repo.get_generated_article(article_id)
        if art is None:
            raise ValueError(f"作品不存在：#{article_id}")
        vers = [
            {
                "id": 0,
                "generated_article_id": article_id,
                "version_no": int(art.get("version_no") or 1),
                "title": art["title"],
                "content": art["content"],
                "word_count": art["word_count"],
                "change_note": "初始版本",
                "created_at": art["created_at"],
            }
        ]

    ver_map = {int(v["version_no"]): v for v in vers}
    original_ver = vers[0]
    latest_ver = vers[-1]

    reports = quality_repo.list_quality_reports(generated_article_id=article_id, limit=100)
    first_diag_ver = original_ver
    if reports:
        oldest_rep = reports[-1]
        vno = int(oldest_rep.get("article_version_no") or 1)
        if vno in ver_map:
            first_diag_ver = ver_map[vno]

    opts = quality_repo.list_optimization_records(article_id, limit=50)
    optimized_ver = latest_ver
    if opts:
        opt_vno = int(opts[0].get("to_version_no") or latest_ver["version_no"])
        if opt_vno in ver_map:
            optimized_ver = ver_map[opt_vno]

    return {
        "all_versions": vers,
        "original_version": original_ver,
        "first_diagnosed_version": first_diag_ver,
        "optimized_version": optimized_ver,
        "latest_version": latest_ver,
    }


def _inline_char_diff_summary(old_text: str, new_text: str) -> list[dict[str, str]]:
    sm = SequenceMatcher(None, old_text, new_text, autojunk=False)
    tokens: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            tokens.append({"op": "unchanged", "text": old_text[i1:i2]})
        elif tag == "delete":
            tokens.append({"op": "deleted", "text": old_text[i1:i2]})
        elif tag == "insert":
            tokens.append({"op": "added", "text": new_text[j1:j2]})
        elif tag == "replace":
            tokens.append({"op": "deleted", "text": old_text[i1:i2]})
            tokens.append({"op": "added", "text": new_text[j1:j2]})
    return tokens


def compare_article_versions(
    article_id: int,
    left_version_no: int,
    right_version_no: int,
) -> dict[str, Any]:
    """逐段对比两个版本，返回标题变化、统计计数及标记为 added/deleted/modified/unchanged 的段落块。"""
    vers = {int(v["version_no"]): v for v in writing_studio_repo.list_article_versions(article_id)}
    if left_version_no not in vers or right_version_no not in vers:
        raise ValueError(f"未找到指定版本号（v{left_version_no} vs v{right_version_no}）")

    left_v = vers[left_version_no]
    right_v = vers[right_version_no]
    left_paras = quality_scoring_service.split_paragraphs(left_v["content"])
    right_paras = quality_scoring_service.split_paragraphs(right_v["content"])

    sm = SequenceMatcher(None, left_paras, right_paras, autojunk=False)
    blocks: list[dict[str, Any]] = []
    counts = {"unchanged": 0, "modified": 0, "added": 0, "deleted": 0}

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                blocks.append(
                    {
                        "status": "unchanged",
                        "status_label": "保持不变",
                        "left_para_no": i1 + offset + 1,
                        "right_para_no": j1 + offset + 1,
                        "left_text": left_paras[i1 + offset],
                        "right_text": right_paras[j1 + offset],
                        "inline_diff": [],
                    }
                )
                counts["unchanged"] += 1
        elif tag == "delete":
            for idx in range(i1, i2):
                blocks.append(
                    {
                        "status": "deleted",
                        "status_label": "删除内容",
                        "left_para_no": idx + 1,
                        "right_para_no": None,
                        "left_text": left_paras[idx],
                        "right_text": "",
                        "inline_diff": [{"op": "deleted", "text": left_paras[idx]}],
                    }
                )
                counts["deleted"] += 1
        elif tag == "insert":
            for idx in range(j1, j2):
                blocks.append(
                    {
                        "status": "added",
                        "status_label": "新增内容",
                        "left_para_no": None,
                        "right_para_no": idx + 1,
                        "left_text": "",
                        "right_text": right_paras[idx],
                        "inline_diff": [{"op": "added", "text": right_paras[idx]}],
                    }
                )
                counts["added"] += 1
        elif tag == "replace":
            left_chunk = left_paras[i1:i2]
            right_chunk = right_paras[j1:j2]
            pair_len = min(len(left_chunk), len(right_chunk))
            for k in range(pair_len):
                lp = left_chunk[k]
                rp = right_chunk[k]
                sim = SequenceMatcher(None, lp, rp).ratio()
                if sim >= 0.22:
                    blocks.append(
                        {
                            "status": "modified",
                            "status_label": "修改内容",
                            "left_para_no": i1 + k + 1,
                            "right_para_no": j1 + k + 1,
                            "left_text": lp,
                            "right_text": rp,
                            "similarity": round(sim, 3),
                            "inline_diff": _inline_char_diff_summary(lp, rp),
                        }
                    )
                    counts["modified"] += 1
                else:
                    blocks.append(
                        {
                            "status": "deleted",
                            "status_label": "删除内容",
                            "left_para_no": i1 + k + 1,
                            "right_para_no": None,
                            "left_text": lp,
                            "right_text": "",
                            "inline_diff": [{"op": "deleted", "text": lp}],
                        }
                    )
                    blocks.append(
                        {
                            "status": "added",
                            "status_label": "新增内容",
                            "left_para_no": None,
                            "right_para_no": j1 + k + 1,
                            "left_text": "",
                            "right_text": rp,
                            "inline_diff": [{"op": "added", "text": rp}],
                        }
                    )
                    counts["deleted"] += 1
                    counts["added"] += 1
            for extra_i in range(pair_len, len(left_chunk)):
                blocks.append(
                    {
                        "status": "deleted",
                        "status_label": "删除内容",
                        "left_para_no": i1 + extra_i + 1,
                        "right_para_no": None,
                        "left_text": left_chunk[extra_i],
                        "right_text": "",
                        "inline_diff": [{"op": "deleted", "text": left_chunk[extra_i]}],
                    }
                )
                counts["deleted"] += 1
            for extra_j in range(pair_len, len(right_chunk)):
                blocks.append(
                    {
                        "status": "added",
                        "status_label": "新增内容",
                        "left_para_no": None,
                        "right_para_no": j1 + extra_j + 1,
                        "left_text": "",
                        "right_text": right_chunk[extra_j],
                        "inline_diff": [{"op": "added", "text": right_chunk[extra_j]}],
                    }
                )
                counts["added"] += 1

    title_changed = left_v["title"].strip() != right_v["title"].strip()
    return {
        "left_version": left_v,
        "right_version": right_v,
        "title_changed": title_changed,
        "left_title": left_v["title"],
        "right_title": right_v["title"],
        "word_delta": int(right_v["word_count"]) - int(left_v["word_count"]),
        "counts": counts,
        "paragraph_blocks": blocks,
    }


def restore_to_version(article_id: int, target_version_no: int, *, reason: str = "") -> dict:
    """将指定历史版本设为最新当前版本，保留全部历史快照与回滚原因。"""
    return quality_repo.restore_article_to_version(article_id, target_version_no, note=reason)


def merge_paragraphs_across_versions(
    article_id: int,
    *,
    base_version_no: int,
    donor_version_no: int,
    paragraph_choices: list[tuple[str, int]],
    use_donor_title: bool = False,
    merge_reason: str = "",
) -> dict:
    """将 base 与 donor 两个版本按用户挑选的段落序列（[('base'|'donor', 1-based idx), ...]）合并为新版本。"""
    vers = {int(v["version_no"]): v for v in writing_studio_repo.list_article_versions(article_id)}
    if base_version_no not in vers or donor_version_no not in vers:
        raise ValueError("待合并版本号不存在")
    base_v = vers[base_version_no]
    donor_v = vers[donor_version_no]
    base_paras = quality_scoring_service.split_paragraphs(base_v["content"])
    donor_paras = quality_scoring_service.split_paragraphs(donor_v["content"])

    merged_paras: list[str] = []
    for src, idx1 in paragraph_choices:
        pool = donor_paras if src == "donor" else base_paras
        if 1 <= idx1 <= len(pool):
            merged_paras.append(pool[idx1 - 1])

    if not merged_paras:
        raise ValueError("合并后的段落列表不能为空")

    final_title = donor_v["title"] if use_donor_title else base_v["title"]
    note = merge_reason.strip() or f"合并 v{base_version_no} 与 v{donor_version_no} 指定段落生成新版本"
    return writing_studio_repo.append_article_version(
        article_id,
        title=final_title,
        content="\n\n".join(merged_paras),
        change_type="merge_versions",
        change_note=note,
        mark_manual=True,
    )
