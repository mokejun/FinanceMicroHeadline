"""规则分类与关键词提取（不依赖 AI，采集时即完成初分类）。"""

from __future__ import annotations

from finance_workbench.db import NEWS_CATEGORIES

CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "宏观经济": [
        "央行", "降准", "降息", "加息", "通胀", "CPI", "PPI", "GDP", "财政", "国债", "汇率",
        "人民币", "美联储", "货币政策", "社融", "信贷", "经济数据", "统计局", "国务院", "PMI",
    ],
    "产业政策": [
        "政策", "规划", "意见", "通知", "补贴", "监管", "发改委", "工信部", "商务部", "财政部",
        "证监会", "试点", "标准", "立法", "指导意见", "专项行动", "新规",
    ],
    "人工智能": [
        "人工智能", "AI", "大模型", "算力", "智算", "智能体", "机器人", "数据中心", "英伟达",
        "OpenAI", "生成式", "算法", "云计算",
    ],
    "半导体": [
        "半导体", "芯片", "晶圆", "光刻", "封装", "集成电路", "台积电", "国产替代", "存储芯片",
        "存储器", "EDA",
    ],
    "新能源": [
        "光伏", "风电", "储能", "锂电", "电池", "核电", "氢能", "充电桩", "电网", "逆变器",
        "硅料", "新能源",
    ],
    "汽车": [
        "汽车", "新能源车", "电动车", "车企", "销量", "智能驾驶", "自动驾驶", "整车", "零部件",
        "比亚迪", "特斯拉", "车展",
    ],
    "消费": [
        "消费", "白酒", "食品", "饮料", "零售", "旅游", "免税", "家电", "电商", "餐饮", "消费券",
        "服务消费",
    ],
    "医药医疗": [
        "医药", "医疗", "创新药", "疫苗", "医保", "药企", "集采", "生物医药", "CXO", "医疗器械",
        "药品",
    ],
    "金融证券": [
        "证券", "银行", "保险", "券商", "基金", "A股", "港股", "美股", "债市", "股市", "期货",
        "交易所", "IPO", "并购重组", "涨停", "股价", "沪深300",
    ],
    "房地产": ["房地产", "楼市", "房价", "地产", "房企", "房贷", "物业", "土地", "住房"],
    "出海与国际贸易": [
        "出海", "出口", "进口", "关税", "贸易", "外贸", "海外", "跨境", "一带一路", "反倾销",
        "国际贸易",
    ],
    "上市公司动态": [
        "公告", "股东", "回购", "增持", "减持", "业绩", "财报", "营收", "净利润", "中标", "合同",
        "停牌", "复牌", "董事长", "分红", "定增",
    ],
}

DEFAULT_CATEGORY = "其他财经热点"

_ALL_KEYWORDS: list[str] = []
for _category in NEWS_CATEGORIES:
    for _kw in CATEGORY_KEYWORDS.get(_category, []):
        if _kw not in _ALL_KEYWORDS:
            _ALL_KEYWORDS.append(_kw)


def _contains(text_lower: str, keyword: str) -> bool:
    kw = keyword.lower()
    return kw in text_lower


def score_categories(title: str, text: str = "") -> dict[str, int]:
    title_lower = (title or "").lower()
    text_lower = (text or "").lower()
    scores: dict[str, int] = {}
    for category, keywords in CATEGORY_KEYWORDS.items():
        score = 0
        for keyword in keywords:
            if _contains(title_lower, keyword):
                score += 2
            if _contains(text_lower, keyword):
                score += 1
        if score:
            scores[category] = score
    return scores


def classify_category(title: str, text: str = "") -> str:
    scores = score_categories(title, text)
    if not scores:
        return DEFAULT_CATEGORY
    return max(scores.items(), key=lambda item: item[1])[0]


def extract_keywords(text: str, limit: int = 8) -> list[str]:
    text_lower = (text or "").lower()
    counts: list[tuple[int, int, str]] = []
    for order, keyword in enumerate(_ALL_KEYWORDS):
        kw_lower = keyword.lower()
        count = text_lower.count(kw_lower)
        if count:
            counts.append((count, -order, keyword))
    counts.sort(reverse=True)
    return [keyword for _, _, keyword in counts[:limit]]
