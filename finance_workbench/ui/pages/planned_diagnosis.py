"""文章诊断中心兼容入口（转发至第三阶段正式文章质量诊断中心）。"""

from finance_workbench.ui.pages import article_diagnosis


def render() -> None:
    article_diagnosis.render()
