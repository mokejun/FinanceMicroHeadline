"""提示词加载、动态渲染与数据库版本化联动。

加载优先级：
1. 若数据库中存在同名 `prompt_templates` 记录：
   - `is_enabled == True`：优先使用数据库中的当前版本内容与版本号（无需改代码即可实时生效）；
   - `is_enabled == False`：若为内置模板则回退读取 `prompts/{name}.md`，若为纯自定义模板则抛 `PromptError` 提示已停用。
2. 若数据库尚未初始化或无该记录，直接读取 `prompts/{name}.md` 文件，保持 100% 向后兼容。
"""

from __future__ import annotations

from pathlib import Path

from finance_workbench import config


class PromptError(Exception):
    """提示词缺失、停用或读取失败。"""


def prompt_path(name: str) -> Path:
    filename = name if name.endswith(".md") else f"{name}.md"
    base = config.PROMPTS_DIR.resolve()
    path = (base / filename).resolve()
    if path.parent != base:
        raise PromptError(f"非法的提示词名称：{name}")
    return path


def _load_file_prompt(name: str) -> str:
    path = prompt_path(name)
    if not path.exists():
        raise PromptError(f"提示词文件不存在：{path}")
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PromptError(f"提示词读取失败：{exc}") from exc


def load_prompt(name: str) -> str:
    from finance_workbench.models import prompts_repo

    db_tpl = prompts_repo.get_active_db_template(name)
    if db_tpl is not None:
        if db_tpl["is_enabled"]:
            return str(db_tpl["content"])
        if not db_tpl["is_builtin"]:
            raise PromptError(f"自定义提示词「{db_tpl['title']}（{db_tpl['name']}）」当前已停用，请先在 Prompt 管理页启用。")
    return _load_file_prompt(name)


def prompt_version(name: str) -> str:
    """返回当前生效的提示词版本号（数据库启用版本优先，否则读取文件首行注释）。"""
    from finance_workbench.models import prompts_repo

    db_tpl = prompts_repo.get_active_db_template(name)
    if db_tpl is not None and db_tpl["is_enabled"]:
        return str(db_tpl.get("current_version") or f"v{db_tpl.get('version_no', 1)}")
    try:
        first = _load_file_prompt(name).lstrip().split("\n", 1)[0]
    except PromptError:
        return "missing"
    marker = "prompt_version:"
    if first.startswith("<!--") and marker in first:
        return first.split(marker, 1)[1].replace("-->", "").strip() or "unversioned"
    return "unversioned"


def render_prompt(name: str, variables: dict[str, object]) -> str:
    """渲染 {{placeholder}} 占位符；不使用 str.format，避免 JSON 花括号冲突。"""
    text = load_prompt(name)
    for key, value in variables.items():
        text = text.replace("{{" + key + "}}", str(value if value is not None else ""))
    return text
