"""研究资料库：导出、删除等跨表操作。"""

from __future__ import annotations

import csv
import io

from finance_workbench import db
from finance_workbench.models import materials_repo
from finance_workbench.services import material_storage


def delete_article(article_id: int) -> bool:
    """删除用户选定的文章：本地文件、分析记录（级联）、关联与标签一并删除。调用方负责二次确认。"""
    with db.connect() as conn:
        conn.execute("DELETE FROM research_tags WHERE entity_type = 'article' AND entity_id = ?", (int(article_id),))
        conn.execute("UPDATE writing_examples SET article_id = NULL WHERE article_id = ?", (int(article_id),))
        conn.execute("UPDATE article_search_results SET saved_article_id = NULL, status = 'new' WHERE saved_article_id = ?", (int(article_id),))
    return material_storage.delete_material_and_files(article_id)


def _lines(items) -> str:
    return "\n".join(f"- {i}" for i in items if str(i).strip()) or "- （无）"


def export_article_markdown(article_id: int, *, include_content: bool = True) -> str:
    article = materials_repo.get_material(article_id)
    if article is None:
        raise ValueError("文章不存在")
    out = [f"# {article['title']}", ""]
    out.append(f"- 平台：{article['platform']}　作者：{article['author'] or '未注明'}")
    out.append(f"- 原文链接：{article['source_url'] or '无'}")
    out.append(f"- 发布时间：{article['published_at'] or '未知'}　导入时间：{article['collected_at']}")
    out.append(f"- 行业：{article.get('industry') or '未分类'}　关键词：{'、'.join(article.get('keywords') or []) or '无'}")
    out.append("- 阅读量/点赞量/转发量：系统未获取，不做估算")
    if article["notes"]:
        out.append(f"- 备注：{article['notes']}")
    analyses = materials_repo.list_article_analyses(article_id)
    latest = next((a for a in analyses if a["status"] in ("success", "partial")), None)
    if latest:
        s, m = latest["result"], latest["method"]
        out += ["", f"## AI 拆解（v{latest['version_no']} · {latest['finished_at']} · {latest['model_name']}）", ""]
        out.append(f"**文章概要：** {s.get('summary', '')}")
        labels = [("title", "A 标题"), ("opening", "B 开头"), ("structure", "C 结构"), ("viewpoint", "D 观点"),
                  ("info_increment", "E 信息增量"), ("emotion", "F 情绪共鸣"), ("ending", "G 结尾")]
        for key, label in labels:
            sec = s.get(key) or {}
            out += ["", f"### {label}"]
            for field, value in sec.items():
                value = "、".join(value) if isinstance(value, list) else value
                if value:
                    out.append(f"- {field}：{value}")
        if m:
            out += ["", "## 写作方法与原创方向", "", "### 最值得学习的地方"]
            out.append(_lines(f"{p['point']}（用法：{p['how_to_apply']}）" for p in m.get("learnable_points", [])))
            out += ["", "### 不应模仿的地方", _lines(m.get("do_not_copy", []))]
            out += ["", "### 我的账号可以补充的信息", _lines(m.get("info_we_can_add", []))]
            out += ["", f"**独立观点：** {m.get('independent_angle', '')}"]
            out += [f"**产业链分析：** {m.get('industry_chain_addition', '')}"]
            out += [f"**投资者共情：** {m.get('investor_empathy_addition', '')}"]
            out += ["", "### 原创方向"]
            out.append(_lines(f"{d['title']}：{d['core_view']}" for d in m.get("original_directions", [])))
            out += ["", "### 更好的原创结构", _lines(m.get("better_structure", []))]
        if latest["originality_warnings"]:
            out += ["", "### 原创性提醒", _lines(latest["originality_warnings"])]
    out += ["", f"## 分析历史（共 {len(analyses)} 次）"]
    out.append(_lines(f"v{a['version_no']} {a['created_at']} {a['status']} {a['model_name']}" for a in analyses))
    if include_content:
        out += ["", "## 原文正文（原始资料，仅供个人研究）", "", article["content"] or "（未获取正文）"]
    return "\n".join(out) + "\n"


def export_library_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "标题", "平台", "作者", "链接", "发布时间", "导入时间", "行业", "关键词", "收藏", "正文状态", "分析次数", "备注"])
    for r in rows:
        writer.writerow([
            r["id"], r["title"], r["platform"], r["author"], r["source_url"], r["published_at"], r["collected_at"],
            r.get("industry", ""), "、".join(r.get("keywords") or []), "是" if r.get("is_favorite") else "",
            materials_repo.CONTENT_STATUS_LABELS.get(r.get("content_status", ""), ""), r.get("analysis_count", 0), r["notes"],
        ])
    return buf.getvalue().encode("utf-8-sig")
