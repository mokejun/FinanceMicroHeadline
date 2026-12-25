"""今日头条「优质观点」确定性自检。

按平台观点类内容的基本条件（观点浓度、个人表达、论点明确、可讨论性）与常见 AI 腔信号做规则检查，
结果用于一键出稿的自动修复清单和定稿前提示。规则只能发现明显缺陷，不能代替人工判断观点质量。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FIRST_PERSON_RE = re.compile(
    r"在我看来|依我看|我的(?:判断|看法|观点|意思)|我不(?:这么|这样)看|"
    r"我(?:倒|反倒|反而|更|其实|并|也|始终|一直|宁愿|宁可)?(?:不太|不)?"
    r"(?:觉得|认为|判断|相信|倾向|担心|同意|关心|愿意|想说|看好|怀疑|赞成)"
)
NEWS_OPENING_RE = re.compile(
    r"^(近日|日前|昨日|昨天|今日|今天|本周|上周|日内|\d{1,2}月\d{1,2}日|据[^，。]{0,16}(报道|消息|显示|统计)|"
    r"[^，。]{0,20}(联合)?(印发|发布|宣布|公布|出台|召开|举行|表示))"
)
ORDINAL_RE = re.compile(r"第[一二三四五]件|第[二三四五]个|第[一二三四五]点|首先[，,]|其次[，,]|再次[，,]|第[一二三四五][，,、]")
SUMMARY_ENDING_PHRASES = ("综上所述", "总而言之", "总的来说", "总之，", "一句话总结")
FACT_SENTENCE_RE = re.compile(
    r"\d[\d.,]*\s*(%|％|亿|万|元|吨|个百分点|倍|家|项|条|年|月|日)|据[^，。]{0,16}(报道|显示|统计|测算)|"
    r"(印发|发布|宣布|公布|出台|召开|表示|指出|显示|提出|明确)"
)
JUDGMENT_RE = re.compile(
    r"我|认为|看来|判断|意味着|说明|本质|关键|问题在于|原因|恐怕|未必|不等于|而是|其实|反而|真正|与其|不如|"
    r"应该|值得|难以|很难|只会|才会|决定|取决于|如果|一旦|会不会|是不是|为什么|\?|？"
)

HEDGE_RE = re.compile(
    r"未必|不一定|可能|或许|也许|并非|不等同于|不等于|前提是|基准情形|简化|需要区分|要分清|当然，|不是必然|条件性|恐怕|不能预设|不宜"
)
ENGLISH_WORD_RE = re.compile(r"(?<![A-Za-z])[a-z]{4,}(?![A-Za-z])")

MAX_FACT_SHARE = 0.70
MAX_HEDGES_PER_1K = 10.0
MIN_HEDGES_TO_FLAG = 6
FIX_MAX_GROWTH = 1.3
FIX_MAX_EXTRA_HEDGES = 4


@dataclass
class OpinionReport:
    first_person_count: int = 0
    opening_has_opinion: bool = False
    news_style_opening: bool = False
    ordinal_hits: list[str] = field(default_factory=list)
    summary_ending: str = ""
    hedge_count: int = 0
    english_words: list[str] = field(default_factory=list)
    fact_share: float = 0.0
    sentence_count: int = 0
    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed


def _paragraphs(content: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|\n", content or "") if p.strip()]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？!?；;])", text or "") if len(s.strip()) >= 6]


def _is_fact_sentence(sentence: str) -> bool:
    return bool(FACT_SENTENCE_RE.search(sentence)) and not FIRST_PERSON_RE.search(sentence)


def check_opinion_quality(title: str, content: str) -> OpinionReport:
    """对观点型微头条做规则自检，返回通过项、未通过项和可直接交给改稿器的问题清单。"""
    rep = OpinionReport()
    paras = _paragraphs(content)
    if not paras:
        rep.failed.append("正文为空")
        return rep

    rep.first_person_count = len(FIRST_PERSON_RE.findall(content))
    first = paras[0]
    rep.opening_has_opinion = bool(FIRST_PERSON_RE.search(first))
    rep.news_style_opening = bool(NEWS_OPENING_RE.match(first)) and not rep.opening_has_opinion
    rep.ordinal_hits = sorted(set(ORDINAL_RE.findall(content)))
    tail = paras[-1]
    rep.summary_ending = next((p for p in SUMMARY_ENDING_PHRASES if p in tail), "")
    rep.hedge_count = len(HEDGE_RE.findall(content))
    rep.english_words = sorted(set(ENGLISH_WORD_RE.findall(content)))

    sentences = _sentences(content)
    rep.sentence_count = len(sentences)
    if sentences:
        fact_only = [s for s in sentences if _is_fact_sentence(s) and not JUDGMENT_RE.search(s)]
        rep.fact_share = round(len(fact_only) / len(sentences), 2)

    def verdict(ok: bool, passed_text: str, failed_text: str, issue: dict | None) -> None:
        if ok:
            rep.passed.append(passed_text)
        else:
            rep.failed.append(failed_text)
            if issue:
                rep.issues.append({"category_label": "观点表达", **issue})

    verdict(
        rep.first_person_count >= 1,
        f"个人表达：有第一人称判断（{rep.first_person_count} 处）",
        "个人表达：全文没有“我认为/在我看来”这类第一人称判断，读起来像新闻稿",
        {
            "paragraph_index": 1,
            "issue": "全文缺少作者第一人称的主观判断",
            "action": "用“我认为/在我看来/我的看法是”等口吻亮出核心判断，全文至少两处，但不要每段都用；不得虚构亲身经历",
        },
    )
    verdict(
        rep.opening_has_opinion,
        "开头亮观点：第一段就给出了作者判断",
        "开头亮观点：第一段没有作者判断" + ("，是新闻式开头" if rep.news_style_opening else ""),
        {
            "paragraph_index": 1,
            "issue": "首段在交代新闻背景，没有直接亮出观点",
            "action": "把首段改成第一句就用第一人称说出核心判断和理由方向，事件只用半句话带过",
        },
    )
    verdict(
        rep.fact_share <= MAX_FACT_SHARE,
        f"观点浓度：纯事实交代句约占 {rep.fact_share:.0%}",
        f"观点浓度：纯事实交代句约占 {rep.fact_share:.0%}，观点篇幅偏少",
        {
            "paragraph_index": 2,
            "issue": "通篇以复述新闻数据为主，作者的分析和判断太少",
            "action": "压缩事实罗列，每组数据后跟上作者的解读：说明了什么、为什么、会怎样",
        },
    )
    verdict(
        len(rep.ordinal_hits) < 2,
        "行文自然：没有“第一/第二/第三”式对称排列",
        f"行文自然：出现「{'、'.join(rep.ordinal_hits)}」式对称排列，AI 味重",
        {
            "paragraph_index": 2,
            "issue": "分论点用“第一/第二/第三件”机械排列",
            "action": "去掉序号式排列，用因果或转折把分论点串起来，段落有长有短",
        },
    )
    verdict(
        not rep.summary_ending,
        "结尾：没有“综上所述”式总结",
        f"结尾：用了「{rep.summary_ending}」式总结",
        {
            "paragraph_index": len(paras),
            "issue": "结尾在复述前文",
            "action": "结尾改为往前推一步：推到极致、翻转视角或说明对普通人意味着什么",
        },
    )
    hedge_density = rep.hedge_count * 1000 / max(1, len(content))
    verdict(
        rep.hedge_count < MIN_HEDGES_TO_FLAG or hedge_density <= MAX_HEDGES_PER_1K,
        f"立场清晰：限定和对冲说法 {rep.hedge_count} 处",
        f"立场清晰：“可能/未必/并非”这类对冲说法有 {rep.hedge_count} 处，观点被稀释",
        {
            "paragraph_index": 2,
            "issue": "对冲限定说法过多，读者看不出作者到底站哪边",
            "action": "保留一处最关键的判断边界，其余“可能/未必/当然……也”之类的对冲删掉或改成明确判断",
        },
    )
    verdict(
        not rep.english_words,
        "用词：没有夹杂英文单词",
        f"用词：正文夹杂英文单词「{'、'.join(rep.english_words[:3])}」",
        {"paragraph_index": 1, "issue": "正文夹杂英文单词", "action": "改成对应的中文说法"},
    )
    return rep


def fix_regression(before_content: str, after_content: str, *, before_title: str = "", after_title: str = "") -> str:
    """判断自动修复是否把观点稿改坏了；改坏时返回原因，没改坏返回空字符串。"""
    before_len, after_len = len(before_content or ""), len(after_content or "")
    if before_len and after_len > before_len * FIX_MAX_GROWTH:
        return f"篇幅从 {before_len} 字膨胀到 {after_len} 字"
    before = check_opinion_quality(before_title, before_content)
    after = check_opinion_quality(after_title, after_content)
    if after.hedge_count - before.hedge_count >= FIX_MAX_EXTRA_HEDGES:
        return f"对冲说法从 {before.hedge_count} 处增加到 {after.hedge_count} 处，立场被稀释"
    broken = {x.split("：", 1)[0] for x in after.failed} - {x.split("：", 1)[0] for x in before.failed}
    if broken:
        return f"原本达标的「{'、'.join(sorted(broken))}」被改得不达标"
    return ""


def report_lines(rep: OpinionReport) -> list[str]:
    return [f"✓ {x}" for x in rep.passed] + [f"✗ {x}" for x in rep.failed]
