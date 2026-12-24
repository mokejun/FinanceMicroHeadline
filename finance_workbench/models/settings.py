"""应用设置仓储：仅保存非敏感配置（Base URL、模型名等）。密钥不落数据库。"""

from __future__ import annotations

from finance_workbench import db

KEY_API_BASE_URL = "api_base_url"
KEY_API_MODEL = "api_model"


def get_setting(key: str, default: str = "") -> str:
    with db.connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else default


def set_setting(key: str, value: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def delete_setting(key: str) -> None:
    with db.connect() as conn:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))


def get_all_settings() -> dict[str, str]:
    with db.connect() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {str(row["key"]): str(row["value"]) for row in rows}
