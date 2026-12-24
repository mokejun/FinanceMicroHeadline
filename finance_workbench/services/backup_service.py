"""数据库备份与恢复。恢复前一定先备份当前数据库，且只能从备份目录内选择文件。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from finance_workbench import config, db


class BackupError(RuntimeError):
    pass


@dataclass
class BackupInfo:
    name: str
    path: Path
    size_bytes: int
    created_at: str


def backup_dir() -> Path:
    return Path(config.DB_PATH).parent / "backups"


def create_backup(reason: str = "manual") -> Path:
    safe_reason = "".join(ch for ch in reason if ch.isalnum() or ch in "_-")[:30] or "manual"
    dest = db.backup_database(reason=safe_reason)
    if dest is None:
        raise BackupError("数据库文件不存在或为空，无需备份。")
    return dest


def list_backups() -> list[BackupInfo]:
    folder = backup_dir()
    if not folder.exists():
        return []
    items = []
    for p in folder.glob("*.db"):
        stat = p.stat()
        items.append(BackupInfo(p.name, p, stat.st_size, datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")))
    return sorted(items, key=lambda b: b.created_at, reverse=True)


def _resolve(name: str) -> Path:
    folder = backup_dir().resolve()
    path = (folder / name).resolve()
    if path.parent != folder or path.suffix != ".db" or not path.is_file():
        raise BackupError("备份文件不存在或不在备份目录中。")
    return path


def verify_backup(name: str) -> dict:
    path = _resolve(name)
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            counts = {
                t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("research_articles", "hot_topics", "news_items", "topics")
                if t in tables
            }
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"备份文件无法读取：{exc}") from exc
    if ok != "ok":
        raise BackupError(f"备份文件完整性检查失败：{ok}")
    return {"integrity": ok, "counts": counts}


def restore_backup(name: str) -> Path:
    """用指定备份覆盖当前数据库；返回恢复前自动生成的当前库备份路径。"""
    path = _resolve(name)
    verify_backup(name)
    safety = db.backup_database(reason="restore")
    src = sqlite3.connect(path)
    dst = sqlite3.connect(config.DB_PATH)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    db.init_db()
    return safety
