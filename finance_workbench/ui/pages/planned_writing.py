"""AI 写作中心兼容入口（转发至第三阶段正式 AI 智能写作工作台）。"""

from finance_workbench.ui.pages import ai_writing


def render() -> None:
    ai_writing.render()
