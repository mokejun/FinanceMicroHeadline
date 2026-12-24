"""路径、环境变量与本地安全配置。

密钥读取优先级：本地安全配置文件（界面保存）> 进程环境变量 > 项目 .env（python-dotenv 注入环境变量）。
任何情况下密钥都不会写入数据库或代码。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("FMH_DATA_DIR", str(PROJECT_ROOT / "data")))
DB_PATH = Path(os.environ.get("FMH_DB_PATH", str(DATA_DIR / "workbench.db")))
MATERIALS_DIR = DATA_DIR / "materials"
LOGS_DIR = DATA_DIR / "logs"
PROMPTS_DIR = PROJECT_ROOT / "prompts"

DEFAULT_SECRETS_PATH = Path.home() / ".config" / "finance_micro_headline" / "secrets.json"
SECRETS_PATH = Path(
    os.environ.get(
        "FMH_SECRETS_PATH",
        str(DEFAULT_SECRETS_PATH),
    )
)

ENV_BASE_URL = "ANTHROPIC_BASE_URL"
ENV_API_KEY = "ANTHROPIC_AUTH_TOKEN"
ENV_API_KEY_ALT = "ANTHROPIC_API_KEY"
ENV_DEFAULT_MODEL = "FMH_DEFAULT_MODEL"

DEFAULT_BASE_URL = "https://api.anthropic.com"
DEFAULT_MODEL = "claude-sonnet-4-6"


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file)


_load_dotenv()


def _read_secrets() -> dict:
    if not SECRETS_PATH.exists():
        return {}
    try:
        data = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_secret(name: str, value: str) -> None:
    """将密钥写入本地安全配置文件，权限 600。"""
    SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    data = _read_secrets()
    if value:
        data[name] = value
    else:
        data.pop(name, None)
    SECRETS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(SECRETS_PATH, 0o600)


def has_saved_secret(name: str) -> bool:
    return bool(str(_read_secrets().get(name, "")).strip())


@dataclass(frozen=True)
class ApiKeyInfo:
    key: str
    source: str  # 人类可读的来源说明
    is_configured: bool


def get_api_key() -> ApiKeyInfo:
    """优先级：界面保存的本地安全配置 > 进程环境变量 > 项目 .env（已注入环境变量）。"""
    secrets = _read_secrets()
    for name in (ENV_API_KEY, ENV_API_KEY_ALT):
        value = str(secrets.get(name, "")).strip()
        if value:
            return ApiKeyInfo(key=value, source="本地安全配置", is_configured=True)
    for name in (ENV_API_KEY, ENV_API_KEY_ALT):
        value = os.environ.get(name, "").strip()
        if value:
            return ApiKeyInfo(key=value, source=f"环境变量 {name}", is_configured=True)
    return ApiKeyInfo(key="", source="未配置", is_configured=False)


def get_default_base_url() -> str:
    return os.environ.get(ENV_BASE_URL, "").strip() or DEFAULT_BASE_URL


def get_default_model() -> str:
    return os.environ.get(ENV_DEFAULT_MODEL, "").strip() or DEFAULT_MODEL
