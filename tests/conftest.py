"""共享测试夹具：隔离的数据目录、数据库与密钥文件（不触碰真实数据与 Keychain）。"""

from __future__ import annotations

import logging
import tempfile
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from finance_workbench import config, db


def pytest_configure():
    # 模块级 logger 在导入时就绑定日志文件，必须在收集测试模块之前把日志目录指到临时目录，
    # 否则测试里故意触发的失败会写进真实 data/logs/app.log。
    logs_dir = Path(tempfile.mkdtemp(prefix="fcp_test_logs_"))
    config.LOGS_DIR = logs_dir
    for logger in list(logging.Logger.manager.loggerDict.values()):
        if not getattr(logger, "_fcp_configured", False):
            continue
        for handler in list(logger.handlers):
            if isinstance(handler, RotatingFileHandler):
                logger.removeHandler(handler)
                handler.close()
                temp_handler = RotatingFileHandler(logs_dir / "app.log", encoding="utf-8")
                temp_handler.setFormatter(handler.formatter)
                for flt in handler.filters:
                    temp_handler.addFilter(flt)
                logger.addHandler(temp_handler)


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
