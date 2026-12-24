"""模型调用日志仓储（不记录 API Key）。"""

from __future__ import annotations

from finance_workbench import db


def log_ai_call(
    *,
    purpose: str,
    prompt_name: str = "",
    model: str = "",
    base_url: str = "",
    ok: bool = False,
    latency_ms: int = 0,
    prompt_chars: int = 0,
    response_chars: int = 0,
    response_excerpt: str = "",
    error: str = "",
) -> int:
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO ai_call_logs (purpose, prompt_name, model, base_url, ok, latency_ms, prompt_chars, "
            "response_chars, response_excerpt, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                purpose,
                prompt_name,
                model,
                base_url,
                1 if ok else 0,
                int(latency_ms),
                int(prompt_chars),
                int(response_chars),
                (response_excerpt or "")[:1000],
                (error or "")[:1000],
                db.now_str(),
            ),
        )
        return int(cur.lastrowid)


def list_ai_logs(limit: int = 50) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM ai_call_logs ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(row) for row in rows]


def count_ai_logs() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM ai_call_logs").fetchone()[0])
