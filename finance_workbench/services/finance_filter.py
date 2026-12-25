"""财经相关性过滤：纯本地关键词规则，用于把娱乐、社会类条目挡在热点雷达之外。"""

from __future__ import annotations

from finance_workbench.models import industry_repo

FINANCE_KEYWORDS: tuple[str, ...] = (
    "经济", "金融", "财经", "股", "上市", "IPO", "港股", "美股", "债", "基金", "期货", "黄金", "原油",
    "汇率", "人民币", "美元", "利率", "加息", "降息", "银行", "保险", "券商", "证券", "信托", "贷款",
    "融资", "投资", "估值", "市值", "营收", "利润", "净利", "毛利", "财报", "业绩", "分红", "并购",
    "收购", "重组", "订单", "产能", "出货", "供应链", "产业", "行业", "企业", "公司", "集团", "市场",
    "价格", "涨价", "降价", "关税", "贸易", "进出口", "外贸", "制造业", "工业", "消费", "零售", "电商",
    "房地产", "楼市", "房价", "地产", "基建", "投资者", "评级", "目标价", "增资", "减资", "破产",
    "国资", "央企", "民企", "财政", "税", "补贴", "专项债", "通胀", "通缩", "就业", "PMI", "统计局",
)


def is_finance_relevant(title: str, summary: str = "", categories: list[dict] | None = None) -> bool:
    text = f"{title or ''}\n{summary or ''}"
    industries, _ = industry_repo.classify_text(text, categories)
    if industries:
        return True
    return any(kw in text for kw in FINANCE_KEYWORDS)
