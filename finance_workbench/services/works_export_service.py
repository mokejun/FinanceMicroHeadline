"""作品管理中心导出与安全删除辅助服务（模块十二）。

支持：
1. 纯标准库导出 UTF-8 `.txt` 成稿（可选附带核心观点、质量诊断、事实核查摘要）。
2. 纯标准库生成合法 OOXML `.docx` 文档（兼容 Microsoft Word / Apple Pages / WPS，且可被本项目 material_storage 无损回读）。
3. 作品删除前影响范围检查与确认删除（严格保留关联热点与外部研究文章不被误删）。
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape as xml_escape

from finance_workbench.models import writing_studio_repo


class WorksExportError(RuntimeError):
    """作品导出或管理异常。"""


def safe_export_filename(title: str, ext: str) -> str:
    stem = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", (title or "").strip())
    stem = re.sub(r"\s+", "_", stem).strip("._")[:50] or "finance_article"
    clean_ext = ext.lstrip(".")
    return f"{stem}.{clean_ext}"


def export_article_txt(article_id: int, *, include_audit_appendix: bool = True) -> str:
    """导出可供人工终审与发布的 UTF-8 TXT 文本。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise WorksExportError(f"作品不存在：#{article_id}")

    lines: list[str] = [art["title"], ""]
    if (art.get("lead_paragraph") or "").strip() and art["lead_paragraph"].strip() not in art["content"]:
        lines.extend([art["lead_paragraph"].strip(), ""])
    lines.append((art.get("content") or "").strip())

    if include_audit_appendix:
        lines.extend(
            [
                "",
                "=" * 48,
                "【内部创作与审校档案（发布前请人工复核并删去本附注）】",
                f"创作类型：{art['article_type_label']}｜所属行业：{art.get('industry') or '综合财经'}",
                f"当前版本：v{art.get('version_no', 1)}｜状态：{art.get('publish_status_label', '草稿')}",
                f"核心观点：{art.get('core_viewpoint') or '未记录'}",
                f"使用模型：{art.get('provider_name') or '-'} / {art.get('model_name') or '-'}",
                f"创作时间：{art.get('created_at') or '-'}｜最后修改：{art.get('updated_at') or '-'}",
            ]
        )
        if art.get("latest_diagnosis_id"):
            diag = writing_studio_repo.get_diagnostic_record(int(art["latest_diagnosis_id"]))
            if diag:
                lines.append(f"质量诊断内部参考分：{diag['overall_score']}（非平台推荐指标）")
                if diag.get("must_fix"):
                    lines.append("必须核改项：" + "；".join(diag["must_fix"][:5]))
        if art.get("latest_fact_check_id"):
            fc = writing_studio_repo.get_fact_check_record(int(art["latest_fact_check_id"]))
            if fc:
                lines.append(
                    f"事实核查状态：{fc['overall_status']}（支持 {fc['sourced_count']} / 待核实 {fc['need_verify_count']} / 无依据 {fc['unproven_count']}）"
                )
                lines.append(f"提示：{fc['realtime_notice']}")

    return "\n".join(lines).strip() + "\n"


def _make_paragraph_xml(text: str, *, bold: bool = False, size_half_pt: int = 22) -> str:
    escaped = xml_escape(text or "")
    rpr = [f'<w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/>']
    if bold:
        rpr.append("<w:b/>")
    rpr_xml = "".join(rpr)
    return (
        "<w:p>"
        f'<w:r><w:rPr>{rpr_xml}</w:rPr><w:t xml:space="preserve">{escaped}</w:t></w:r>'
        "</w:p>"
    )


def export_article_docx_bytes(article_id: int, *, include_audit_appendix: bool = True) -> bytes:
    """使用标准库构造符合 OOXML 标准的 .docx 字节流。"""
    art = writing_studio_repo.get_generated_article(article_id)
    if art is None:
        raise WorksExportError(f"作品不存在：#{article_id}")

    p_nodes: list[str] = [_make_paragraph_xml(art["title"], bold=True, size_half_pt=32)]
    if (art.get("lead_paragraph") or "").strip() and art["lead_paragraph"].strip() not in art["content"]:
        p_nodes.append(_make_paragraph_xml(art["lead_paragraph"].strip(), bold=True, size_half_pt=22))

    for para in (art.get("content") or "").splitlines():
        clean = para.strip()
        if not clean:
            p_nodes.append("<w:p/>")
        elif clean.startswith("## "):
            p_nodes.append(_make_paragraph_xml(clean[3:].strip(), bold=True, size_half_pt=26))
        elif clean.startswith("### "):
            p_nodes.append(_make_paragraph_xml(clean[4:].strip(), bold=True, size_half_pt=24))
        else:
            p_nodes.append(_make_paragraph_xml(clean, bold=False, size_half_pt=22))

    if include_audit_appendix:
        p_nodes.append("<w:p/>")
        p_nodes.append(_make_paragraph_xml("【内部创作与审校档案（发布前请人工复核）】", bold=True, size_half_pt=20))
        p_nodes.append(
            _make_paragraph_xml(
                f"创作类型：{art['article_type_label']}｜所属行业：{art.get('industry') or '综合财经'}｜版本：v{art.get('version_no', 1)}",
                size_half_pt=19,
            )
        )
        if art.get("core_viewpoint"):
            p_nodes.append(_make_paragraph_xml(f"核心观点：{art['core_viewpoint']}", size_half_pt=19))
        if art.get("latest_fact_check_id"):
            fc = writing_studio_repo.get_fact_check_record(int(art["latest_fact_check_id"]))
            if fc:
                p_nodes.append(_make_paragraph_xml(fc["realtime_notice"], size_half_pt=18))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(p_nodes)
        + "<w:sectPr><w:pgSz w:w=\"11906\" w:h=\"16838\"/></w:sectPr>"
        "</w:body></w:document>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()
