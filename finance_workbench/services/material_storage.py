"""文章素材本地文件系统存储服务。

将用户收集或导入的财经文章素材同时持久化到：
1. 本地文件系统：`data/materials/YYYY/MM/`（保留原始上传文件如 .docx/.txt + 标准化 UTF-8 文本 + 元数据 .meta.json）
2. SQLite 数据库：`research_articles` 表（支持结构化检索、标签管理与后续爆款拆解关联）
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path

from finance_workbench import config
from finance_workbench.models import materials_repo
from finance_workbench.services import content_fetch_service, content_safety, page_fetcher


class MaterialStorageError(Exception):
    """文章素材存储与解析业务异常。"""


def _safe_filename_stem(title: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", (title or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._")
    return (cleaned[:48] or "material").strip("_")


def decode_text_bytes(raw_bytes: bytes) -> str:
    """兼容 UTF-8（含 BOM）、GB18030/GBK 与 UTF-16 的中文文本解码。"""
    if not raw_bytes:
        return ""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def extract_text_from_docx_bytes(raw_bytes: bytes) -> str:
    """使用标准库解析 .docx（OOXML）正文段落与表格文本，无需额外第三方依赖。"""
    if not raw_bytes:
        raise MaterialStorageError("上传的 DOCX 文件为空。")
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            if "word/document.xml" not in zf.namelist():
                raise MaterialStorageError("无效的 DOCX 文件：缺少 word/document.xml。")
            xml_bytes = zf.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise MaterialStorageError("文件不是有效的 DOCX（ZIP）格式。") from exc

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise MaterialStorageError("DOCX 文档 XML 结构损坏，无法解析。") from exc

    paragraphs: list[str] = []
    # 遍历所有 w:p 段落节点，拼接其中的 w:t 文本运行
    for elem in root.iter():
        tag_local = elem.tag.rsplit("}", 1)[-1]
        if tag_local == "p":
            runs: list[str] = []
            for child in elem.iter():
                child_local = child.tag.rsplit("}", 1)[-1]
                if child_local == "t" and child.text:
                    runs.append(child.text)
                elif child_local in ("br", "cr"):
                    runs.append("\n")
                elif child_local == "tab":
                    runs.append("\t")
            para_text = "".join(runs).strip()
            if para_text:
                paragraphs.append(para_text)

    result = "\n\n".join(paragraphs).strip()
    if not result:
        raise MaterialStorageError("DOCX 文档中未提取到有效文字内容。")
    return result


def _target_month_dir() -> Path:
    now = datetime.now()
    folder = Path(config.MATERIALS_DIR) / now.strftime("%Y") / now.strftime("%m")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _write_local_bundle(
    *,
    title: str,
    content: str,
    raw_bytes: bytes | None = None,
    raw_ext: str = "",
    metadata: dict,
) -> tuple[Path, Path | None, str]:
    """将标准化 UTF-8 文本、可选原始文件与元数据 JSON 写入本地磁盘。"""
    clean_body = (content or "").strip()
    if not clean_body:
        raise MaterialStorageError("文章素材正文不能为空。")

    digest = hashlib.sha256(clean_body.encode("utf-8")).hexdigest()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = _safe_filename_stem(title)
    base_name = f"{stamp}_{stem}_{digest[:8]}"
    month_dir = _target_month_dir()

    txt_path = month_dir / f"{base_name}.txt"
    header = (
        f"# {title.strip()}\n"
        f"# 来源平台: {metadata.get('platform', '')} | 作者: {metadata.get('author', '')}\n"
        f"# 原始链接: {metadata.get('source_url', '')}\n"
        f"# 发布时间: {metadata.get('published_at') or '未知'} | 采集时间: {metadata.get('collected_at', '')}\n"
        f"{'-' * 60}\n\n"
    )
    txt_path.write_text(header + clean_body + "\n", encoding="utf-8")

    raw_path: Path | None = None
    if raw_bytes is not None and raw_ext:
        ext = raw_ext if raw_ext.startswith(".") else f".{raw_ext}"
        raw_path = month_dir / f"{base_name}_raw{ext}"
        raw_path.write_bytes(raw_bytes)

    meta_path = month_dir / f"{base_name}.meta.json"
    meta_payload = {
        **metadata,
        "title": title.strip(),
        "content_hash": digest,
        "word_count": len(clean_body),
        "local_txt_file": txt_path.name,
        "raw_file": raw_path.name if raw_path else "",
    }
    meta_path.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return txt_path, raw_path, digest


def save_pasted_material(
    *,
    title: str,
    content: str,
    author: str = "",
    platform: str = "今日头条",
    source_url: str = "",
    published_at: str = "",
    tags: list[str] | str | None = None,
    notes: str = "",
    real_read_count: int | None = None,
    real_like_count: int | None = None,
    real_comment_count: int | None = None,
    metrics_are_verified: bool = False,
    industry: str = "",
    keywords: list[str] | str | None = None,
) -> dict:
    clean_title = (title or "").strip()
    if not clean_title:
        raise MaterialStorageError("请填写文章标题。")
    clean_content = (content or "").strip()
    if not clean_content:
        raise MaterialStorageError("请粘贴文章正文内容。")

    collected_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    txt_path, _, digest = _write_local_bundle(
        title=clean_title,
        content=clean_content,
        metadata={
            "import_method": "paste",
            "platform": platform,
            "author": author,
            "source_url": source_url,
            "published_at": published_at,
            "collected_at": collected_at,
        },
    )
    article_id = materials_repo.create_material(
        title=clean_title,
        content=clean_content,
        author=author,
        platform=platform,
        source_url=source_url,
        import_method="paste",
        file_format="txt",
        local_file_path=str(txt_path),
        content_hash=digest,
        word_count=len(clean_content),
        published_at=published_at,
        collected_at=collected_at,
        real_read_count=real_read_count,
        real_like_count=real_like_count,
        real_comment_count=real_comment_count,
        metrics_are_verified=metrics_are_verified,
        tags=tags,
        notes=notes,
        industry=industry,
        keywords=keywords,
    )
    return materials_repo.get_material(article_id)  # type: ignore[return-value]


def save_uploaded_file_material(
    *,
    filename: str,
    raw_bytes: bytes,
    title: str = "",
    author: str = "",
    platform: str = "今日头条",
    source_url: str = "",
    published_at: str = "",
    tags: list[str] | str | None = None,
    notes: str = "",
    industry: str = "",
    keywords: list[str] | str | None = None,
) -> dict:
    try:
        content_safety.validate_upload(filename, len(raw_bytes or b""), head=(raw_bytes or b"")[:4])
    except content_safety.UploadValidationError as exc:
        raise MaterialStorageError(str(exc)) from exc
    suffix = Path(filename or "").suffix.lower()
    if suffix in (".txt", ".md"):
        extracted = decode_text_bytes(raw_bytes).strip()
        import_method = "txt"
        file_format = suffix.lstrip(".")
    elif suffix == ".docx":
        extracted = extract_text_from_docx_bytes(raw_bytes)
        import_method = "docx"
        file_format = "docx"
    else:
        raise MaterialStorageError("仅支持上传 .txt、.md 或 .docx 格式的文件。")

    if not extracted:
        raise MaterialStorageError("上传文件中没有可读取的正文内容。")

    inferred_title = (title or "").strip() or Path(filename).stem.strip() or extracted.splitlines()[0][:60]
    collected_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    txt_path, raw_path, digest = _write_local_bundle(
        title=inferred_title,
        content=extracted,
        raw_bytes=raw_bytes,
        raw_ext=suffix,
        metadata={
            "import_method": import_method,
            "original_filename": filename,
            "platform": platform,
            "author": author,
            "source_url": source_url,
            "published_at": published_at,
            "collected_at": collected_at,
        },
    )
    article_id = materials_repo.create_material(
        title=inferred_title,
        content=extracted,
        author=author,
        platform=platform,
        source_url=source_url,
        import_method=import_method,
        file_format=file_format,
        local_file_path=str(txt_path),
        raw_file_path=str(raw_path) if raw_path else "",
        content_hash=digest,
        word_count=len(extracted),
        published_at=published_at,
        collected_at=collected_at,
        tags=tags,
        notes=notes,
        industry=industry,
        keywords=keywords,
    )
    return materials_repo.get_material(article_id)  # type: ignore[return-value]


def save_url_material(
    *,
    url: str,
    title: str = "",
    author: str = "",
    platform: str = "今日头条",
    tags: list[str] | str | None = None,
    notes: str = "",
) -> dict:
    """从公开可访问链接抓取正文并持久化到本地文件与数据库（遇到访问限制立即停止，不绕过）。"""
    try:
        page = page_fetcher.fetch_public_page(url)
    except page_fetcher.PageFetchError as exc:
        raise MaterialStorageError(str(exc)) from exc

    body = (page.get("text") or "").strip()
    if not body:
        raise MaterialStorageError("该公开页面未能提取到正文文本（可能由前端脚本动态渲染），建议改用手动粘贴正文。")

    final_title = (title or "").strip() or (page.get("title") or "").strip() or url.strip()[:80]
    published_at = (page.get("published_at") or "").strip()
    collected_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    final_url = str(page.get("url") or url).strip()

    txt_path, _, digest = _write_local_bundle(
        title=final_title,
        content=body,
        metadata={
            "import_method": "url",
            "platform": platform,
            "author": author,
            "source_url": final_url,
            "published_at": published_at,
            "collected_at": collected_at,
        },
    )
    article_id = materials_repo.create_material(
        title=final_title,
        content=body,
        author=author,
        platform=platform,
        source_url=final_url,
        import_method="url",
        file_format="html_txt",
        local_file_path=str(txt_path),
        content_hash=digest,
        word_count=len(body),
        published_at=published_at,
        collected_at=collected_at,
        tags=tags,
        notes=notes,
    )
    return materials_repo.get_material(article_id)  # type: ignore[return-value]


def read_material_content(article_id: int) -> str:
    """读取文章素材正文（校验本地文件与数据库记录，优先返回纯净正文）。"""
    record = materials_repo.get_material(article_id)
    if record is None:
        raise MaterialStorageError(f"文章素材不存在：#{article_id}")
    if record.get("content"):
        return str(record["content"])
    local_path = Path(record["local_file_path"]) if record.get("local_file_path") else None
    if local_path and local_path.exists():
        return local_path.read_text(encoding="utf-8")
    return ""


def delete_material_and_files(article_id: int, *, remove_files: bool = True) -> bool:
    record = materials_repo.get_material(article_id)
    if record is None:
        return False
    if remove_files:
        for key in ("local_file_path", "raw_file_path"):
            val = record.get(key)
            if val:
                p = Path(val)
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
                meta_candidate = p.with_suffix(".meta.json")
                if meta_candidate.exists():
                    try:
                        meta_candidate.unlink()
                    except OSError:
                        pass
    return materials_repo.delete_material(article_id)


def save_link_article(
    *,
    url: str,
    title: str = "",
    author: str = "",
    platform: str = "今日头条",
    published_at: str = "",
    industry: str = "",
    keywords: list[str] | str | None = None,
    notes: str = "",
    fetch: bool = True,
    fetcher=None,
    search_result_id: int | None = None,
    summary: str = "",
) -> tuple[dict, str]:
    """标题+链接导入。能获取公开正文就保存正文；获取失败则如实保存为"未获取正文"，并返回失败原因。"""
    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        raise MaterialStorageError("链接需以 http:// 或 https:// 开头")
    existing = materials_repo.find_by_url(clean_url)
    if existing:
        raise MaterialStorageError(f"该链接已在研究资料库中（#{existing['id']}《{existing['title']}》）")

    result = content_fetch_service.fetch_body(clean_url, fetcher=fetcher) if fetch else None
    collected_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    method = "search" if search_result_id else ("url" if result and result.ok else "link_only")
    if result and result.ok:
        final_title = (title or "").strip() or result.title or clean_url[:80]
        txt_path, _, digest = _write_local_bundle(
            title=final_title,
            content=result.text,
            metadata={
                "import_method": method, "platform": platform, "author": author, "source_url": result.url,
                "published_at": published_at or result.published_at, "collected_at": collected_at,
            },
        )
        article_id = materials_repo.create_material(
            title=final_title, content=result.text, author=author, platform=platform, source_url=clean_url,
            import_method=method, file_format="html_txt", local_file_path=str(txt_path), content_hash=digest,
            published_at=published_at or result.published_at, collected_at=collected_at, notes=notes,
            industry=industry, keywords=keywords, content_status="full", search_result_id=search_result_id,
        )
        message = "已获取公开正文" + ("（正文较长已截断）" if result.truncated else "")
    else:
        final_title = (title or "").strip() or (result.title if result else "")
        if not final_title:
            raise MaterialStorageError("无法获取正文时需要手动填写文章标题")
        error = result.error if result else "未尝试获取正文"
        article_id = materials_repo.create_material(
            title=final_title, content="", author=author, platform=platform, source_url=clean_url,
            import_method=method, file_format="none", summary=summary, published_at=published_at,
            collected_at=collected_at, notes=notes, industry=industry, keywords=keywords,
            content_status="missing", fetch_error=error, search_result_id=search_result_id,
        )
        message = f"未获取到正文：{error}。已保存标题和链接，可稍后手动粘贴正文。"
    return materials_repo.get_material(article_id), message  # type: ignore[return-value]


def refetch_article_content(article_id: int, *, fetcher=None) -> tuple[bool, str]:
    """为未获取正文的文章重新尝试读取公开正文。"""
    record = materials_repo.get_material(article_id)
    if record is None:
        raise MaterialStorageError("文章不存在")
    if record["content"].strip():
        return True, "已有正文，无需获取"
    if not record["source_url"]:
        return False, "没有原文链接"
    result = content_fetch_service.fetch_body(record["source_url"], fetcher=fetcher)
    if not result.ok:
        materials_repo.set_fetch_error(article_id, result.error)
        return False, result.error
    supplement_article_content(article_id, result.text)
    return True, "已获取公开正文"


def supplement_article_content(article_id: int, content: str) -> None:
    """为"无正文"的文章补充正文（手动粘贴或重新获取）；已有正文时拒绝覆盖。"""
    record = materials_repo.get_material(article_id)
    if record is None:
        raise MaterialStorageError("文章不存在")
    clean = (content or "").strip()
    if not clean:
        raise MaterialStorageError("正文不能为空")
    if record["content"].strip():
        raise MaterialStorageError("该文章已有正文，原始正文不能被覆盖")
    txt_path, _, digest = _write_local_bundle(
        title=record["title"],
        content=clean,
        metadata={
            "import_method": "supplement", "platform": record["platform"], "author": record["author"],
            "source_url": record["source_url"], "published_at": record["published_at"],
            "collected_at": record["collected_at"],
        },
    )
    try:
        materials_repo.supplement_content(article_id, content=clean, content_hash=digest, local_file_path=str(txt_path))
    except materials_repo.ArticleRepoError as exc:
        raise MaterialStorageError(str(exc)) from exc
