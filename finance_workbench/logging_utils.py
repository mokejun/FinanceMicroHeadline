"""统一日志与敏感信息脱敏工具。

安全红线：绝不允许任何完整 API Key、Bearer Token 或认证头写入日志文件或异常摘要。
"""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from typing import Iterable

from finance_workbench import config

_REGISTERED_SECRETS: set[str] = set()

# 常见 API Key / Token 模式脱敏正则
_SECRET_PATTERNS = [
    # Authorization: Bearer xxx
    re.compile(r"(Bearer\s+)([A-Za-z0-9._\-]{8,})", re.IGNORECASE),
    # Header style: x-api-key: xxx / x-goog-api-key: xxx
    re.compile(r"((?:x-api-key|x-goog-api-key|api-key|authorization)\s*[:=]\s*['\"]?)([A-Za-z0-9._\-]{8,})", re.IGNORECASE),
    # JSON / query style: "api_key": "xxx" or ?key=xxx
    re.compile(r"((?:[\"']?(?:api_key|apikey|auth_token|access_token|secret)[\"']?\s*[:=]\s*[\"']?)|(?:\bkey=))([A-Za-z0-9._\-]{8,})", re.IGNORECASE),
    # Prefix patterns: sk-..., sk-ant-..., AIza...
    re.compile(r"\b(sk-(?:ant-|proj-)?|AIza)([A-Za-z0-9._\-]{8,})\b"),
]


def mask_token_inline(token: str) -> str:
    """将单个敏感字符串脱敏为保留首尾极少字符的掩码。"""
    cleaned = (token or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:3]}****{cleaned[-3:]}"


def register_secret_for_redaction(secret: str) -> None:
    """将运行期读取到的真实密钥登记到脱敏集合（仅驻留进程内存，不落盘）。"""
    cleaned = (secret or "").strip()
    if len(cleaned) >= 6:
        _REGISTERED_SECRETS.add(cleaned)


def redact_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """对任意日志或错误消息执行多轮敏感信息脱敏。"""
    if not text:
        return ""
    result = str(text)
    for secret in list(_REGISTERED_SECRETS) + [s for s in extra_secrets if s]:
        cleaned = str(secret).strip()
        if len(cleaned) >= 6 and cleaned in result:
            result = result.replace(cleaned, mask_token_inline(cleaned))

    for pattern in _SECRET_PATTERNS:
        result = pattern.sub(lambda m: f"{m.group(1)}{mask_token_inline(m.group(2))}", result)
    return result


class SecretRedactingFilter(logging.Filter):
    """标准 logging 过滤器：自动对 msg 与 args 脱敏。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a) if isinstance(a, str) else a
                    for a in record.args
                )
        return True


def get_logger(name: str = "finance_creator_pro") -> logging.Logger:
    """获取绑定了本地滚动文件与敏感词脱敏过滤器的统一 Logger。"""
    logger = logging.getLogger(name)
    if getattr(logger, "_fcp_configured", False):
        return logger

    logger.setLevel(logging.INFO)
    redactor = SecretRedactingFilter()
    logger.addFilter(redactor)

    try:
        config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_file = config.LOGS_DIR / "app.log"
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        )
        file_handler.addFilter(redactor)
        logger.addHandler(file_handler)
    except OSError:
        null_handler = logging.NullHandler()
        logger.addHandler(null_handler)

    logger.propagate = False
    setattr(logger, "_fcp_configured", True)
    return logger
