"""共享测试夹具：隔离的数据目录、数据库与密钥文件（不触碰真实数据与 Keychain）。"""

from __future__ import annotations

import pytest

from finance_workbench import config, db


@pytest.fixture
def fcp_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "workbench.db")
    monkeypatch.setattr(config, "MATERIALS_DIR", tmp_path / "data" / "materials")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "data" / "logs")
    monkeypatch.setattr(config, "SECRETS_PATH", tmp_path / "secrets.json")
    monkeypatch.setenv("FMH_SECRET_BACKEND", "file")
    for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    db.init_db()
    return tmp_path
