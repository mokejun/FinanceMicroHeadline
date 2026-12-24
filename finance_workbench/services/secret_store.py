"""API 密钥安全存储模块（支持 macOS Keychain 优先 + 0600 本地安全文件回退 + 环境变量读取）。

设计原则：
1. API Key 仅在后端服务层按需读取，前端只拿到服务商名称、存储来源和脱敏掩码（如 sk-****9x2a）。
2. 在真实 macOS 本地环境中优先写入/读取 macOS Keychain（`/usr/bin/security`）；
   若钥匙串不可用、被锁定或在隔离测试环境（自定义 SECRETS_PATH / FMH_SECRET_BACKEND=file）下，
   自动使用权限 0600 的本地安全 JSON 文件保存。
3. 每次读取密钥自动向统一日志系统注册脱敏保护，防止异常堆栈或日志泄露完整密钥。
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from finance_workbench import config
from finance_workbench.logging_utils import get_logger, register_secret_for_redaction

logger = get_logger(__name__)

KEYCHAIN_SERVICE = "com.financecreatorpro.ai_provider_keys"
SECURITY_BIN = "/usr/bin/security"


@dataclass(frozen=True)
class SecretStatus:
    secret_ref: str
    is_configured: bool
    masked_value: str
    backend: str  # "macOS Keychain" | "本地安全配置 (0600)" | "环境变量 ..." | "未配置"


def mask_secret(value: str) -> str:
    """生成前端安全展示用的脱敏密钥掩码，绝不暴露完整密钥。"""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    length = len(cleaned)
    if length <= 4:
        return "****"
    if length <= 8:
        return f"{cleaned[:2]}****"
    if length <= 14:
        return f"{cleaned[:3]}****{cleaned[-2:]}"
    return f"{cleaned[:4]}****{cleaned[-4:]}"


def _should_use_keychain() -> bool:
    """判断当前运行环境是否启用 macOS Keychain。

    当单元测试重定向了 config.SECRETS_PATH 或显式指定 FMH_SECRET_BACKEND=file 时，
    使用隔离文件后端，避免测试污染用户真实的系统钥匙串。
    """
    backend_pref = os.environ.get("FMH_SECRET_BACKEND", "auto").strip().lower()
    if backend_pref == "file":
        return False
    if backend_pref == "keychain":
        return platform.system() == "Darwin" and bool(shutil.which(SECURITY_BIN) or Path(SECURITY_BIN).exists())
    # auto 模式：仅在默认路径且 macOS security 可用时优先 Keychain
    if Path(config.SECRETS_PATH).resolve() != Path(config.DEFAULT_SECRETS_PATH).resolve():
        return False
    return platform.system() == "Darwin" and Path(SECURITY_BIN).exists()


def _keychain_get(secret_ref: str) -> str:
    if not secret_ref or not _should_use_keychain():
        return ""
    try:
        proc = subprocess.run(
            [SECURITY_BIN, "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", secret_ref, "-w"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            val = (proc.stdout or "").strip()
            if val:
                register_secret_for_redaction(val)
            return val
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _keychain_set(secret_ref: str, value: str) -> bool:
    if not secret_ref or not _should_use_keychain():
        return False
    try:
        proc = subprocess.run(
            [
                SECURITY_BIN,
                "add-generic-password",
                "-U",
                "-s",
                KEYCHAIN_SERVICE,
                "-a",
                secret_ref,
                "-w",
                value,
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and _keychain_get(secret_ref) == value:
            register_secret_for_redaction(value)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def _keychain_delete(secret_ref: str) -> bool:
    if not secret_ref or not _should_use_keychain():
        return False
    try:
        proc = subprocess.run(
            [SECURITY_BIN, "delete-generic-password", "-s", KEYCHAIN_SERVICE, "-a", secret_ref],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _file_read_all() -> dict[str, str]:
    path = Path(config.SECRETS_PATH)
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items() if v is not None}
    except (OSError, ValueError):
        return {}


def _file_write_all(data: dict[str, str]) -> None:
    path = Path(config.SECRETS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(path, 0o600)


def save_provider_secret(secret_ref: str, api_key: str) -> str:
    """保存指定服务商密钥。返回实际生效的存储后端说明。"""
    ref = (secret_ref or "").strip()
    if not ref:
        raise ValueError("secret_ref 不能为空")
    cleaned = (api_key or "").strip()
    if not cleaned:
        delete_provider_secret(ref)
        return "已清除"

    register_secret_for_redaction(cleaned)
    if _keychain_set(ref, cleaned):
        # 清理可能残留的同 ref 明文文件副本，确保单点安全
        file_data = _file_read_all()
        if ref in file_data:
            file_data.pop(ref, None)
            _file_write_all(file_data)
        logger.info("Saved API secret for ref=%s via macOS Keychain (masked=%s)", ref, mask_secret(cleaned))
        return "macOS Keychain"

    file_data = _file_read_all()
    file_data[ref] = cleaned
    _file_write_all(file_data)
    logger.info("Saved API secret for ref=%s via 0600 local file (masked=%s)", ref, mask_secret(cleaned))
    return "本地安全配置 (0600)"


def delete_provider_secret(secret_ref: str) -> None:
    """从 Keychain 和本地安全文件中删除指定服务商保存的密钥（不影响环境变量）。"""
    ref = (secret_ref or "").strip()
    if not ref:
        return
    _keychain_delete(ref)
    file_data = _file_read_all()
    if ref in file_data:
        file_data.pop(ref, None)
        _file_write_all(file_data)
    logger.info("Deleted saved API secret for ref=%s", ref)


def resolve_provider_secret(secret_ref: str, env_key_name: str = "") -> tuple[str, str]:
    """仅限后端内部调用：解析真实 API Key 与来源说明。

    读取优先级：macOS Keychain > 本地 0600 安全配置文件 > 指定的环境变量。
    """
    ref = (secret_ref or "").strip()
    if ref:
        kc_val = _keychain_get(ref)
        if kc_val:
            return kc_val, "macOS Keychain"
        file_data = _file_read_all()
        file_val = str(file_data.get(ref, "")).strip()
        if file_val:
            register_secret_for_redaction(file_val)
            return file_val, "本地安全配置 (0600)"

    for env_candidate in [x.strip() for x in (env_key_name or "").split(",") if x.strip()]:
        env_val = os.environ.get(env_candidate, "").strip()
        if env_val:
            register_secret_for_redaction(env_val)
            return env_val, f"环境变量 {env_candidate}"

    return "", "未配置"


def get_secret_status(secret_ref: str, env_key_name: str = "") -> SecretStatus:
    """面向前端/UI 的安全查询接口：只返回脱敏掩码与来源，绝不包含真实密钥。"""
    raw_key, backend = resolve_provider_secret(secret_ref, env_key_name=env_key_name)
    if not raw_key:
        return SecretStatus(
            secret_ref=secret_ref,
            is_configured=False,
            masked_value="",
            backend="未配置",
        )
    return SecretStatus(
        secret_ref=secret_ref,
        is_configured=True,
        masked_value=mask_secret(raw_key),
        backend=backend,
    )
