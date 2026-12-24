"""文章素材与爆款研究文章仓储层（对应 research_articles 表）。"""

from __future__ import annotations

import json
from typing import Any

from finance_workbench import db

VALID_IMPORT_METHODS = ("paste", "url", "txt", "docx", "search", "link_only")
IMPORT_METHOD_LABELS = {
    "paste": "手动粘贴",
    "url": "公开链接导入",
    "txt": "TXT/MD 文件上传",
    "docx": "DOCX 文档上传",
    "search": "搜索结果保存",
    "link_only": "标题+链接（无正文）",
}
CONTENT_STATUS_LABELS = {
    "full": "正文完整",
    "missing": "未获取正文",
}


def _parse_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except ValueError:
            return [s.strip() for s in raw.replace("，", ",").split(",") if s.strip()]
    return []


def _hydrate(row: Any) -> dict:
    data = dict(row)
    data["tags"] = _parse_tags(data.get("tags"))
    data["metrics_are_verified"] = bool(data.get("metrics_are_verified"))
    data["import_method_label"] = IMPORT_METHOD_LABELS.get(data["import_method"], data["import_method"])
    if "keywords" in data:
        data["keywords"] = _parse_tags(data.get("keywords"))
    if "is_favorite" in data:
        data["is_favorite"] = bool(data.get("is_favorite"))
    return data


def create_material(
    *,
    title: str,
    content: str,
    author: str = "",
    platform: str = "今日头条",
    source_url: str = "",
    import_method: str = "paste",
    file_format: str = "txt",
    local_file_path: str = "",
    raw_file_path: str = "",
    summary: str = "",
    word_count: int = 0,
    content_hash: str = "",
    published_at: str = "",
    collected_at: str | None = None,
    real_read_count: int | None = None,
    real_like_count: int | None = None,
    real_comment_count: int | None = None,
    metrics_are_verified: bool = False,
    tags: list[str] | str | None = None,
    notes: str = "",
    industry: str = "",
    keywords: list[str] | str | None = None,
    content_status: str = "",
    fetch_error: str = "",
    search_result_id: int | None = None,
) -> int:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("文章素材标题不能为空")
    if import_method not in VALID_IMPORT_METHODS:
        raise ValueError(f"不支持的素材导入方式：{import_method}")
    clean_url = (source_url or "").strip()
    if clean_url and not clean_url.startswith(("http://", "https://")):
        raise ValueError("文章原始链接必须以 http:// 或 https:// 开头")

    # 严格防虚构指标：只有明确标注 metrics_are_verified=True 时才允许写入真实阅读/点赞数据
    r_reads = int(real_read_count) if (metrics_are_verified and real_read_count is not None) else None
    r_likes = int(real_like_count) if (metrics_are_verified and real_like_count is not None) else None
    r_comments = int(real_comment_count) if (metrics_are_verified and real_comment_count is not None) else None

    now = db.now_str()
    collected = (collected_at or "").strip() or now
    tags_list = _parse_tags(tags)
    body = content or ""
    w_count = int(word_count) if word_count > 0 else len(body.strip())

    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute(
            "INSERT INTO research_articles "
            "(title, author, platform, source_url, import_method, file_format, local_file_path, "
            "raw_file_path, content, summary, word_count, content_hash, published_at, collected_at, "
            "real_read_count, real_like_count, real_comment_count, metrics_are_verified, tags, notes, "
            "status, industry, keywords, content_status, fetch_error, search_result_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)",
            (
                clean_title,
                (author or "").strip(),
                (platform or "今日头条").strip(),
                clean_url,
                import_method,
                (file_format or "txt").strip().lower(),
                (local_file_path or "").strip(),
                (raw_file_path or "").strip(),
                body,
                (summary or "").strip() or body[:200].strip(),
                w_count,
                (content_hash or "").strip(),
                (published_at or "").strip(),
                collected,
                r_reads,
                r_likes,
                r_comments,
                1 if (metrics_are_verified and any(x is not None for x in (r_reads, r_likes, r_comments))) else 0,
                json.dumps(tags_list, ensure_ascii=False),
                (notes or "").strip(),
                (industry or "").strip(),
                json.dumps(_parse_tags(keywords), ensure_ascii=False),
                content_status or ("full" if body.strip() else "missing"),
                (fetch_error or "")[:500],
                search_result_id,
                now,
                now,
            ),
        )
        return int(cur.lastrowid)


def get_material(article_id: int) -> dict | None:
    with db.connect(foreign_keys=True) as conn:
        row = conn.execute("SELECT * FROM research_articles WHERE id = ?", (int(article_id),)).fetchone()
        return _hydrate(row) if row else None


def list_materials(
    *,
    keyword: str = "",
    platform: str | None = None,
    import_method: str | None = None,
) -> list[dict]:
    sql = "SELECT * FROM research_articles WHERE status = 'active'"
    params: list[Any] = []
    if keyword and keyword.strip():
        like = f"%{keyword.strip()}%"
        sql += " AND (title LIKE ? OR content LIKE ? OR author LIKE ? OR tags LIKE ? OR notes LIKE ?)"
        params.extend([like, like, like, like, like])
    if platform and platform != "全部":
        sql += " AND platform = ?"
        params.append(platform)
    if import_method and import_method != "全部":
        sql += " AND import_method = ?"
        params.append(import_method)
    sql += " ORDER BY id DESC"
    with db.connect(foreign_keys=True) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [_hydrate(r) for r in rows]


def count_materials() -> int:
    with db.connect(foreign_keys=True) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM research_articles WHERE status = 'active'").fetchone()[0])


def delete_material(article_id: int) -> bool:
    with db.connect(foreign_keys=True) as conn:
        cur = conn.execute("DELETE FROM research_articles WHERE id = ?", (int(article_id),))
        return cur.rowcount > 0


# ==================== 第二阶段：研究资料库 ====================

_EDITABLE_META = {"title", "author", "platform", "published_at", "industry", "keywords", "tags", "notes", "source_url"}


class ArticleRepoError(ValueError):
    pass


def _article_filters(
    *,
    keyword: str = "",
    industry: str = "",
    platform: str = "",
    favorite_only: bool = False,
    content_status: str = "",
    analyzed: bool | None = None,
) -> tuple[str, list]:
    where, params = ["status = 'active'"], []
    for kw in (keyword or "").split():
        like = f"%{kw}%"
        where.append("(title LIKE ? OR content LIKE ? OR author LIKE ? OR keywords LIKE ? OR tags LIKE ? OR notes LIKE ?)")
        params.extend([like] * 6)
    if industry:
        where.append("industry = ?")
        params.append(industry)
    if platform:
        where.append("platform = ?")
        params.append(platform)
    if favorite_only:
        where.append("is_favorite = 1")
    if content_status:
        where.append("content_status = ?")
        params.append(content_status)
    if analyzed is not None:
        where.append("analysis_count > 0" if analyzed else "analysis_count = 0")
    return " WHERE " + " AND ".join(where), params


def list_articles(*, limit: int = 20, offset: int = 0, **filters) -> tuple[list[dict], int]:
    where, params = _article_filters(**filters)
    with db.connect() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM research_articles{where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM research_articles{where} ORDER BY id DESC LIMIT ? OFFSET ?", [*params, limit, offset]
        ).fetchall()
    return [_hydrate(r) for r in rows], int(total)


def distinct_values(column: str) -> list[str]:
    if column not in ("industry", "platform"):
        raise ArticleRepoError("不支持的字段")
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT DISTINCT {column} FROM research_articles WHERE status = 'active' AND {column} != '' ORDER BY {column}"
        ).fetchall()
    return [r[0] for r in rows]


def update_article_meta(article_id: int, **fields) -> None:
    """只更新元数据，不允许修改正文（正文为原始资料，永不覆盖）。"""
    unknown = set(fields) - _EDITABLE_META
    if unknown:
        raise ArticleRepoError(f"不允许修改字段：{'、'.join(sorted(unknown))}")
    sets, params = [], []
    for key, value in fields.items():
        if key in ("keywords", "tags"):
            value = json.dumps(_parse_tags(value), ensure_ascii=False)
        elif key == "title" and not (value or "").strip():
            raise ArticleRepoError("标题不能为空")
        elif key == "source_url" and value and not str(value).startswith(("http://", "https://")):
            raise ArticleRepoError("链接必须以 http:// 或 https:// 开头")
        sets.append(f"{key} = ?")
        params.append(value.strip() if isinstance(value, str) else value)
    if not sets:
        return
    sets.append("updated_at = ?")
    params.extend([db.now_str(), int(article_id)])
    with db.connect() as conn:
        conn.execute(f"UPDATE research_articles SET {', '.join(sets)} WHERE id = ?", params)


def supplement_content(article_id: int, *, content: str, content_hash: str, local_file_path: str) -> None:
    """为"无正文"的记录补充正文；已有正文的记录拒绝覆盖。"""
    with db.connect() as conn:
        row = conn.execute("SELECT content FROM research_articles WHERE id = ?", (int(article_id),)).fetchone()
        if row is None:
            raise ArticleRepoError("文章不存在")
        if (row["content"] or "").strip():
            raise ArticleRepoError("该文章已有正文，原始正文不能被覆盖")
        conn.execute(
            "UPDATE research_articles SET content = ?, content_hash = ?, local_file_path = ?, word_count = ?, "
            "summary = CASE WHEN summary = '' THEN ? ELSE summary END, content_status = 'full', fetch_error = '', "
            "updated_at = ? WHERE id = ?",
            (content, content_hash, local_file_path, len(content), content[:200], db.now_str(), int(article_id)),
        )


def set_fetch_error(article_id: int, error: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE research_articles SET fetch_error = ?, updated_at = ? WHERE id = ?",
            (error[:500], db.now_str(), int(article_id)),
        )


def set_article_favorite(article_id: int, favorite: bool) -> None:
    with db.connect() as conn:
        conn.execute(
            "UPDATE research_articles SET is_favorite = ?, updated_at = ? WHERE id = ?",
            (1 if favorite else 0, db.now_str(), int(article_id)),
        )


def find_by_url(url: str) -> dict | None:
    url = (url or "").strip()
    if not url:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM research_articles WHERE source_url = ? AND status = 'active' ORDER BY id LIMIT 1", (url,)
        ).fetchone()
    return _hydrate(row) if row else None


# ---------- article_analysis（多版本，不覆盖原文） ----------


def _analysis_row(row) -> dict:
    item = dict(row)
    for key in ("result_json", "method_json", "originality_warnings"):
        try:
            item[key.replace("_json", "")] = json.loads(item.get(key) or ("[]" if key == "originality_warnings" else "{}"))
        except json.JSONDecodeError:
            item[key.replace("_json", "")] = [] if key == "originality_warnings" else {}
    return item


def start_article_analysis(article_id: int, *, prompt_name: str, prompt_version: str, input_chars: int, input_truncated: bool) -> int:
    now = db.now_str()
    with db.connect() as conn:
        version = conn.execute(
            "SELECT COALESCE(MAX(version_no), 0) + 1 FROM article_analysis WHERE article_id = ?", (int(article_id),)
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO article_analysis (article_id, version_no, prompt_name, prompt_version, status, input_chars, "
            "input_truncated, started_at, created_at, updated_at) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)",
            (int(article_id), version, prompt_name, prompt_version, input_chars, 1 if input_truncated else 0, now, now, now),
        )
        return int(cur.lastrowid)


def finish_article_analysis(
    analysis_id: int,
    *,
    status: str,
    result: dict | None = None,
    method: dict | None = None,
    originality_warnings: list | None = None,
    raw_response: str = "",
    model_name: str = "",
    method_model_name: str = "",
    provider_name: str = "",
    error_message: str = "",
    legacy_fields: dict | None = None,
) -> None:
    now = db.now_str()
    legacy = legacy_fields or {}
    with db.connect() as conn:
        conn.execute(
            "UPDATE article_analysis SET status = ?, result_json = ?, method_json = ?, originality_warnings = ?, "
            "raw_response = ?, model_name = ?, method_model_name = ?, provider_name = ?, error_message = ?, "
            "title_attraction = ?, opening_design = ?, content_structure = ?, viewpoint_independence = ?, "
            "emotional_resonance = ?, information_increment = ?, ending_interaction = ?, how_we_write_better = ?, "
            "finished_at = ?, updated_at = ? WHERE id = ?",
            (
                status,
                json.dumps(result or {}, ensure_ascii=False),
                json.dumps(method or {}, ensure_ascii=False),
                json.dumps(originality_warnings or [], ensure_ascii=False),
                raw_response[:80000],
                model_name,
                method_model_name,
                provider_name,
                error_message[:2000],
                legacy.get("title_attraction", ""),
                legacy.get("opening_design", ""),
                legacy.get("content_structure", ""),
                legacy.get("viewpoint_independence", ""),
                legacy.get("emotional_resonance", ""),
                legacy.get("information_increment", ""),
                legacy.get("ending_interaction", ""),
                legacy.get("how_we_write_better", ""),
                now,
                now,
                int(analysis_id),
            ),
        )
        if status in ("success", "partial"):
            article_id = conn.execute("SELECT article_id FROM article_analysis WHERE id = ?", (int(analysis_id),)).fetchone()[0]
            conn.execute(
                "UPDATE research_articles SET analysis_count = analysis_count + 1, last_analyzed_at = ?, updated_at = ? WHERE id = ?",
                (now, now, article_id),
            )


def list_article_analyses(article_id: int) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM article_analysis WHERE article_id = ? ORDER BY version_no DESC, id DESC", (int(article_id),)
        ).fetchall()
    return [_analysis_row(r) for r in rows]


def get_article_analysis(analysis_id: int) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM article_analysis WHERE id = ?", (int(analysis_id),)).fetchone()
    return _analysis_row(row) if row else None
