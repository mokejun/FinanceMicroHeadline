from finance_workbench.services import opinion_checks

NEWS_STYLE = (
    "七部门联合印发30条措施，覆盖公平竞争、涉企执法等七个方面。\n\n"
    "第二件是钱能不能收回来。通知提出优化供应链融资审判规则。\n\n"
    "第三件是招标里的机会给不给。\n\n"
    "综上所述，这份文件意义重大。"
)

OPINION_STYLE = (
    "我认为这30条里最值钱的不是融资，而是执法尺子统一，很多人恰恰看反了。\n\n"
    "同一笔生意，甲地没事乙地挨罚。通知要求制定行政处罚裁量规定，等于先把尺子发下去。\n\n"
    "融资当然重要，但钱的问题银行能解决，尺子的问题只有规则能解决。\n\n"
    "在我看来，明年真正的考验是：同一个案子在两个省，判法会不会一样？"
)


def test_news_style_draft_fails_opinion_basics():
    rep = opinion_checks.check_opinion_quality("30条措施", NEWS_STYLE)
    assert not rep.ok
    assert rep.first_person_count == 0
    assert rep.news_style_opening
    assert {"第二件", "第三件"} <= set(rep.ordinal_hits)
    assert rep.summary_ending == "综上所述"
    actions = " ".join(i["action"] for i in rep.issues)
    assert "第一人称" in actions and "首段" in actions


HEDGED_REWRITE = OPINION_STYLE.replace(
    "融资当然重要，但钱的问题银行能解决，尺子的问题只有规则能解决。",
    "当然，这未必适用于所有地区，可能要区分情形，并非必然，前提是口径统一，否则也可能不成立。",
)


def test_fix_regression_flags_bloat_hedging_and_lost_voice():
    assert opinion_checks.fix_regression(OPINION_STYLE, OPINION_STYLE) == ""
    assert "篇幅" in opinion_checks.fix_regression(OPINION_STYLE, OPINION_STYLE * 2)
    assert "对冲" in opinion_checks.fix_regression(OPINION_STYLE, HEDGED_REWRITE)
    lost_voice = OPINION_STYLE.replace("我认为", "").replace("在我看来，", "")
    assert "个人表达" in opinion_checks.fix_regression(OPINION_STYLE, lost_voice)
    assert opinion_checks.check_opinion_quality("", "豆粕要靠降价去absorb海外买盘，Conab和USDA的数据也这么说。").english_words == ["absorb"]


def test_first_person_variants_are_recognized():
    for opening in ("我倒觉得真正的信号在后面。", "市场普遍这么读，我不这么看。", "我反倒担心这是涨价窗口。", "我并不认为这是利好。"):
        assert opinion_checks.check_opinion_quality("", opening + "\n\n第二段。").opening_has_opinion, opening
    assert not opinion_checks.check_opinion_quality("", "自我认知很重要。\n\n第二段。").opening_has_opinion


def test_first_person_opinion_draft_passes():
    rep = opinion_checks.check_opinion_quality("民企最怕的是尺子", OPINION_STYLE)
    assert rep.ok, rep.failed
    assert rep.first_person_count == 2
    assert rep.opening_has_opinion
    lines = opinion_checks.report_lines(rep)
    assert lines and all(line.startswith("✓") for line in lines)
