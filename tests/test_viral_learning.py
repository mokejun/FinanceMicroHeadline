"""头条财经高互动内容采集、爆款规律提炼与半自动审核进化卡闭环测试。"""

from __future__ import annotations

import base64
import json

import pytest

from finance_workbench.models import hot_topics_repo, materials_repo
from finance_workbench.services import (
    quick_draft_service,
    toutiao_viral_service as viral,
    viral_learning_service as evo,
)

pytestmark = pytest.mark.usefixtures("fcp_workspace")


def test_parse_feed_item_handles_article_micro_base64_and_skips_video():
    art = viral.parse_feed_item(
        {
            "cell_type": 0,
            "group_source": 2,
            "item_id": "7723145004582994474",
            "title": "外媒发现：中国客户渐渐习惯了没有英伟达芯片",
            "abstract": "围绕国产算力替代与采购成本的深度拆解。",
            "media_name": "浅黑科技",
            "verified_content": "头条精选作者",
            "read_count": 170871,
            "digg_count": 1753,
            "repin_count": 596,
            "comment_count": 118,
            "behot_time": 1798176445,
        }
    )
    assert art is not None
    assert art.post_type == "article"
    assert art.read_count == 170871 and art.digg_count == 1753 and art.repin_count == 596 and art.comment_count == 118
    assert art.author == "浅黑科技" and art.url == "https://www.toutiao.com/article/7723145004582994474/"

    raw_wtt = json.dumps(
        {
            "id": "1885523050662020",
            "content": "<p>潘石屹跑了，是不是就拿他没办法？很多人忽略了税收居民的判定规则。</p><p>根据个人所得税法，境内资产和租金现金流都在监管范围内。</p>",
            "user": {"info": {"name": "六爷阿旦", "verified_content": "财经评论人"}},
            "action": {"read_count": 1790542, "digg_count": 1698, "repin_count": 0, "comment_count": 351},
        },
        ensure_ascii=False,
    )
    b64_wtt = base64.b64encode(raw_wtt.encode("utf-8")).decode("ascii")
    wtt = viral.parse_feed_item(
        {"cell_type": 32, "id": "1885523050662020", "raw_data": b64_wtt},
        source_channel="hot_topic",
        hot_cluster_id="999",
        hot_topic_title="跨境税务监管",
    )
    assert wtt is not None
    assert wtt.post_type == "micro" and wtt.author == "六爷阿旦"
    assert wtt.digg_count == 1698 and wtt.comment_count == 351
    assert "<p>" not in wtt.content and "个人所得税法" in wtt.content

    # 视频与广告直接跳过
    assert viral.parse_feed_item({"cell_type": 49, "id": "12345678901"}) is None
    assert viral.parse_feed_item({"cell_type": 0, "item_id": "12345678902", "title": "测试", "has_video": True}) is None
    assert viral.parse_feed_item({"cell_type": 0, "item_id": "12345678903", "title": "广告", "ad": True}) is None


def test_evaluate_candidate_filters_gossip_and_clickbait_keeps_finance():
    good = viral.RawViralCandidate(
        item_id="10000000001",
        post_type="article",
        source_channel="finance_feed",
        title="曾经号称取代现金的数字人民币，如今使用率如何提升",
        content="从支付习惯、银行结算成本与补贴场景拆解数字人民币推广瓶颈。" * 4,
        read_count=112299,
        digg_count=1034,
        repin_count=392,
        comment_count=428,
    )
    sub, kept, reason = viral.evaluate_candidate(good)
    assert kept and reason == "" and sub

    gossip = viral.RawViralCandidate(
        item_id="10000000002",
        post_type="micro",
        source_channel="finance_feed",
        title="大S留下的豪宅亏本卖了",
        content="汪小菲委托律师发布房贷声明。",
        read_count=80000,
        digg_count=100,
    )
    assert viral.evaluate_candidate(gossip)[1] is False

    clickbait = viral.RawViralCandidate(
        item_id="10000000003",
        post_type="article",
        source_channel="finance_feed",
        title="这就是赤裸裸的现实！中国银行已经到了最危险的时候？",
        content="银行息差分析。",
        read_count=15000,
        digg_count=110,
    )
    assert viral.evaluate_candidate(clickbait) == ("标题党", False, "极端恐吓式标题党")


def test_capture_upserts_metrics_backfills_hot_topic_and_syncs_library():
    ht_id, _ = hot_topics_repo.create_hot_topic(
        title="多地统一医保最低缴费年限男30女25年",
        source_url="https://www.toutiao.com/trending/7721933983583391295/",
        origin="toutiao_hot",
    )
    c1 = viral.RawViralCandidate(
        item_id="20000000001",
        post_type="micro",
        source_channel="finance_feed",
        title="老干妈营收重回54亿元背后的玻璃瓶账本",
        content=(
            "老干妈营收回到约54亿元，很多人只看口味，却没算过它现款现货的供应链账本。\n\n"
            "创业初期小订单没人接，合作厂接下之后几十年不换供应商。\n\n"
            "现款结算换来更低采购成本和稳定品控，这才是传统消费品穿越周期的底牌？"
        ),
        author="南京说故事",
        url="https://www.toutiao.com/w/20000000001/",
        read_count=120000,
        digg_count=90,
        repin_count=0,
        comment_count=25,
    )
    c2 = viral.RawViralCandidate(
        item_id="20000000002",
        post_type="article",
        source_channel="hot_topic",
        hot_cluster_id="7721933983583391295",
        hot_topic_title="多地统一医保最低缴费年限男30女25年",
        title="医保缴费年限调到30年，灵活就业人员这笔账该怎么算",
        content=(
            "河南与安徽相继明确职工医保最低缴费年限逐步统一到男30年、女25年。\n\n"
            "表面看是年限拉长，实质是老龄化背景下统筹基金要锁定长期可预测现金流。\n\n"
            "对40岁以后参保或跨省流动的打工人来说，省内实际缴费15年这条红线比总年限更关键。"
        ),
        author="民生算账人",
        url="https://www.toutiao.com/article/20000000002/",
        read_count=68000,
        digg_count=860,
        repin_count=410,
        comment_count=190,
    )
    lead_body = "河南省医保局和安徽省医保局先后发布通知，2027年1月1日起逐步调整职工医保最低缴费年限为男30年、女25年。" * 3

    res1 = viral.capture_viral_posts(
        browser_runner=lambda **kw: ([c1, c2], {ht_id: (lead_body, "红星新闻")}, [])
    )
    assert res1.kept == 2 and res1.inserted == 2 and res1.hot_topics_backfilled == 1
    updated_ht = hot_topics_repo.get_hot_topic(ht_id)
    assert updated_ht["content_status"] == "fetched" and "河南省医保局" in updated_ht["raw_content"]

    # 第二次采集同一条点赞上涨，应取较大值更新而不重复插入
    c1_higher = viral.RawViralCandidate(**{**c1.__dict__, "digg_count": 260, "read_count": 250000})
    res2 = viral.capture_viral_posts(browser_runner=lambda **kw: ([c1_higher], {}, []))
    assert res2.updated == 1 and res2.inserted == 0
    by_digg = viral.list_viral_posts(sort_by="digg")
    assert by_digg[0]["digg_count"] == 860 and by_digg[1]["digg_count"] == 260

    # 存入爆款研究资料库并保留已验证真实指标
    art_id = viral.save_post_to_research_library(int(by_digg[0]["id"]))
    lib_art = materials_repo.get_material(art_id)
    assert lib_art["metrics_are_verified"] is True
    assert lib_art["real_like_count"] == 860 and lib_art["real_comment_count"] == 190


class _EvoAndDraftClient:
    model = "fake-evo"
    provider_name = "模拟"

    def __init__(self, copied_span: str = ""):
        self.copied_span = copied_span
        self.prompts: list[str] = []

    def complete(self, prompt, *, system=None, max_tokens=4096):
        self.prompts.append(prompt)
        if "内容研究总监" in prompt:
            rules = [
                {
                    "category": "账本切入",
                    "rule": "第一段把宏观政策直接换算成打工人每月多掏或少拿的具体条件",
                    "how_to_apply": "先点出人群门槛，再推背后的财政或商业逻辑",
                    "anti_example": "泛泛谈论政策具有深远战略意义",
                },
                {
                    "category": "分段节奏",
                    "rule": "每两段长分析后插一句20字以内的判断独立成段",
                    "how_to_apply": "转折处单独成行制造阅读呼吸感",
                    "anti_example": "连续五段每段都写满150字",
                },
            ]
            if self.copied_span:
                rules.append({"category": "开头钩子", "rule": self.copied_span, "how_to_apply": "", "anti_example": ""})
            return json.dumps(
                {
                    "title": "短段顿挫+切身门槛算账法",
                    "summary": "高赞内容都把大政策拆成具体人群的触发门槛，并用短句分段提速。",
                    "micro": {
                        "rhythm_guide": "微头条首段不超过60字直接给判断；中间穿插单句短段；结尾落回现实门槛。",
                        "rules": rules,
                    },
                    "article": {
                        "rhythm_guide": "文章先立题再分三层递进，每层配一张可收藏的对照清单。",
                        "rules": [
                            {
                                "category": "结构层次",
                                "rule": "全文按三层递进展开，每层用一句小标题式判断开头",
                                "how_to_apply": "先讲规则变了什么，再讲谁受影响，最后讲怎么应对",
                                "anti_example": "整篇一个长段落没有层次",
                            }
                        ],
                    },
                    "avoid_patterns": ["用惊叹号制造倒闭恐慌"],
                    "post_analyses": [
                        {
                            "item_id": "20000000002",
                            "hook_method": "直接点出40岁参保人群的缴费红线",
                            "rhythm_feature": "三段短小紧凑",
                            "wallet_or_value": "省内实缴15年规则极具收藏价值",
                            "comment_trigger": "体制内外缴费稳定性差异引发讨论",
                            "one_takeaway": "挑最痛的一条细则切入",
                        }
                    ],
                },
                ensure_ascii=False,
            )
        if "资深主编" in prompt:
            return json.dumps(
                {
                    "score_7": 6,
                    "verdict": "节奏利落，账本清晰",
                    "problems": ["结尾略平"],
                    "polished_title": "降准落地，先松口气的是中小银行负债端",
                    "polished_content": "我认为降准真正解渴的是中小银行负债端。\n\n市场盯着放贷规模，其实看错了重点。\n\n负债成本降下来，比多放几笔贷款更实在。",
                    "change_summary": "按进化卡拆出短段顿挫",
                },
                ensure_ascii=False,
            )
        if "variants" in prompt:
            return json.dumps(
                {
                    "variants": [
                        {
                            "variant_key": "A",
                            "title": "降准落地后中小银行先松口气",
                            "content": "我认为降准真正松口气的是中小银行。\n\n市场第一反应是利好放贷，但负债端成本压力缓解更重要。",
                            "core_viewpoint": "降准对中小银行负债端更有意义",
                        }
                    ]
                },
                ensure_ascii=False,
            )
        return "{}"


def test_semi_auto_evolution_playbook_requires_approval_then_feeds_quick_draft():
    # 先准备两篇完整高互动样本
    c1 = viral.RawViralCandidate(
        item_id="20000000001",
        post_type="micro",
        source_channel="finance_feed",
        title="老干妈营收重回54亿元背后的玻璃瓶账本",
        content=(
            "老干妈营收回到约54亿元，很多人只看口味，却没算过它现款现货的供应链账本。\n\n"
            "现款结算换来更低采购成本和稳定品控。\n\n"
            "这才是传统消费品穿越周期的底牌？"
        ),
        author="南京说故事",
        read_count=250000,
        digg_count=260,
        comment_count=49,
    )
    c2 = viral.RawViralCandidate(
        item_id="20000000002",
        post_type="article",
        source_channel="finance_feed",
        title="医保缴费年限调到30年，灵活就业人员这笔账该怎么算",
        content=(
            "河南与安徽相继明确职工医保最低缴费年限逐步统一到男30年、女25年，不少临近退休的人开始重新算账。\n\n"
            "表面看只是数字统一，实质是老龄化加速背景下，各地统筹基金必须锁定更稳定、更可预测的长期缴费现金流。\n\n"
            "对40岁以后才参加职工医保或跨省换过工作的打工人来说，省内实际缴费满15年这条硬门槛，往往比30年总年限更容易卡人，退休前一次性补缴的成本也完全不同。"
        ),
        author="民生算账人",
        read_count=68000,
        digg_count=860,
        repin_count=410,
        comment_count=190,
    )
    c3 = viral.RawViralCandidate(
        item_id="20000000003",
        post_type="micro",
        source_channel="finance_feed",
        title="我认为油价下调真正受益的不是私家车主",
        content=(
            "我认为这轮油价下调，真正受益的不是私家车主，而是跑货运和网约车的人。\n\n"
            "一年下来多出的油钱，比很多人想的更接近一个月房租。\n\n"
            "你觉得下调之后，运价会跟着降吗？"
        ),
        author="油价观察员",
        read_count=120000,
        digg_count=300,
        comment_count=80,
    )
    c4 = viral.RawViralCandidate(
        item_id="20000000004",
        post_type="article",
        source_channel="finance_feed",
        title="个人养老金账户值不值得开：三类人的算账方式",
        content=(
            "个人养老金账户开了一年多，身边观望的人依然很多，核心疑问只有一个：到底划不划算。\n\n"
            "第一类是月收入刚过起征点的人，每年存入上限内的金额能抵扣的税很有限，更要看产品的长期收益能否跑赢通胀和手续费。\n\n"
            "第二类是税率档位较高的人，抵扣的税款相当于第一年就拿到的确定收益，这类人开户的性价比最高。\n\n"
            "第三类是自由职业者，没有单位补充养老，更需要把这个账户当作长期储蓄纪律的工具来用。"
        ),
        author="养老账本",
        read_count=52000,
        digg_count=410,
        repin_count=260,
        comment_count=70,
    )
    viral.capture_viral_posts(browser_runner=lambda **kw: ([c1, c2, c3, c4], {}, []))

    # 故意混入一条照抄原文超过12字的规则，验证防抄袭守卫自动剔除
    client = _EvoAndDraftClient(copied_span="现款结算换来更低采购成本和稳定品控")
    pb = evo.distill_playbook_draft(days=7, client=client)
    assert pb["status"] == "draft" and pb["version_no"] == 1
    assert pb["track_mode"] == "split"
    assert len(pb["rules"]) == 2  # 照抄样本原句的第3条被自动拦截
    assert len(pb["article_rules"]) == 1 and pb["article_rules"][0]["category"] == "结构层次"
    # 微头条和文章分别统计，不混在一起
    assert pb["measured_stats"]["sample_count"] == 2 and pb["measured_stats"]["micro_count"] == 2
    assert pb["article_measured_stats"]["sample_count"] == 2 and pb["article_measured_stats"]["article_count"] == 2
    assert pb["measured_stats"]["short_para_share"] > 0

    # 单篇拆解已回写到样本
    analyzed_post = next(p for p in viral.list_viral_posts() if p["item_id"] == "20000000002")
    assert analyzed_post["analysis"]["one_takeaway"] == "挑最痛的一条细则切入"

    # 未点击「采纳生效」前，一键出稿不得自动注入草稿进化卡
    topic_id, _ = hot_topics_repo.create_hot_topic(title="央行宣布降准0.5个百分点", published_at="2026-12-25 10:00:00")
    client_before = _EvoAndDraftClient()
    res_before = quick_draft_service.run_quick_draft(topic_id, angle="降准对中小银行负债端更有意义", client=client_before)
    assert res_before.applied_playbook == ""
    assert not any("短段顿挫+切身门槛算账法" in p for p in client_before.prompts)

    # 人工审核点击「采纳生效」后，一键出稿的写稿和主编润色均自动注入该进化卡
    evo.activate_playbook(int(pb["id"]))
    client_after = _EvoAndDraftClient()
    res_after = quick_draft_service.run_quick_draft(topic_id, angle="降准对中小银行负债端更有意义", client=client_after)
    assert "v1《短段顿挫+切身门槛算账法》" in res_after.applied_playbook
    write_prompts = [p for p in client_after.prompts if "variants" in p]
    editor_prompts = [p for p in client_after.prompts if "资深主编" in p]
    assert write_prompts and "短段顿挫+切身门槛算账法" in write_prompts[0]
    assert editor_prompts and "进化卡 v1" in editor_prompts[0]
    # 微头条写稿只拿到微头条那一轨，不带文章轨
    assert "微头条首段不超过60字" in write_prompts[0]
    assert "文章先立题再分三层递进" not in write_prompts[0]
    assert "适用体裁：微头条" in write_prompts[0]

    # 文章（深度文章）写稿只拿到文章轨
    from finance_workbench.services import writing_strategies

    deep_ctx = writing_strategies.build_dynamic_style_context(theme_title="养老金", article_type="deep_article")
    assert "文章先立题再分三层递进" in deep_ctx and "全文按三层递进展开" in deep_ctx
    assert "微头条首段不超过60字" not in deep_ctx and "适用体裁：文章" in deep_ctx
    micro_ctx = writing_strategies.build_dynamic_style_context(theme_title="养老金", article_type="viewpoint_micro")
    assert "微头条首段不超过60字" in micro_ctx and "文章先立题再分三层递进" not in micro_ctx

    # 随时可暂停退回基础策略
    evo.deactivate_playbook(int(pb["id"]))
    assert evo.get_active_playbook() is None


def test_playbook_track_empty_when_one_kind_lacks_samples_and_legacy_mixed_card_shared():
    from finance_workbench.services import writing_strategies

    micro_a = viral.RawViralCandidate(
        item_id="40000000001", post_type="micro", source_channel="finance_feed",
        title="我认为降息对房贷族的影响被高估了",
        content="我认为降息对房贷族的影响被高估了。\n\n多数人的房贷利率要等到每年一次的重定价日才会调整，中间这几个月月供其实纹丝不动。\n\n你的重定价日是哪一天？",
        author="甲", read_count=90000, digg_count=200, comment_count=60,
    )
    micro_b = viral.RawViralCandidate(
        item_id="40000000002", post_type="micro", source_channel="finance_feed",
        title="我认为社保缴费基数调整是一笔长期账",
        content="我认为社保缴费基数调整是一笔长期账。\n\n基数涨了，到手工资少了，但个人养老金账户里的积累也在同步增加，只是这笔钱要很多年后才能拿到。\n\n你愿意用现在的钱换以后的钱吗？",
        author="乙", read_count=80000, digg_count=180, comment_count=55,
    )
    viral.capture_viral_posts(browser_runner=lambda **kw: ([micro_a, micro_b], {}, []))

    pb = evo.distill_playbook_draft(days=7, client=_EvoAndDraftClient())
    # 没有文章样本：文章轨为空，模型即使编造了文章规则也被丢弃
    assert pb["track_mode"] == "split" and pb["article_rules"] == [] and pb["article_rhythm_guide"] == ""
    evo.activate_playbook(int(pb["id"]))
    assert evo.format_playbook_prompt_block(content_kind="article") == ""
    assert evo.get_active_playbook_for("article") is None
    assert evo.get_active_playbook_for("micro") is not None
    assert "进化卡" not in writing_strategies.build_dynamic_style_context(theme_title="x", article_type="deep_article")

    from streamlit.testing.v1 import AppTest

    page_script = (
        "from finance_workbench import db\n"
        "from finance_workbench.ui.pages import viral_learning\n"
        "db.init_db()\n"
        "viral_learning.render()\n"
    )
    at_split = AppTest.from_string(page_script, default_timeout=20)
    at_split.run()
    assert not at_split.exception

    # 旧版混合卡：微头条与文章共用同一套内容（向后兼容）
    from finance_workbench import db

    with db.connect() as conn:
        conn.execute("UPDATE writing_evolution_playbooks SET track_mode = 'mixed' WHERE id = ?", (int(pb["id"]),))
    at_legacy = AppTest.from_string(page_script, default_timeout=20)
    at_legacy.run()
    assert not at_legacy.exception
    legacy = evo.get_playbook(int(pb["id"]))
    assert evo.format_playbook_prompt_block(legacy, content_kind="article") == evo.format_playbook_prompt_block(
        legacy, content_kind="micro"
    ) != ""


def test_viral_learning_page_renders_cleanly():
    from streamlit.testing.v1 import AppTest

    c1 = viral.RawViralCandidate(
        item_id="30000000001",
        post_type="article",
        source_channel="finance_feed",
        title="数字人民币推广节奏变化背后的支付习惯",
        content="曾经被寄予厚望的数字人民币，为什么日常扫码里还不常见？\n\n核心在于微信和支付宝已经把零钱理财、信用卡还款和生活缴费绑成了一整套高频账本，单纯换支付通道很难撬动用户迁移。\n\n未来更有确定性的方向在大额政企结算、专项补贴定向发放和跨境结算场景。",
        author="支付观察室",
        read_count=98000,
        digg_count=920,
        repin_count=350,
        comment_count=280,
    )
    viral.capture_viral_posts(browser_runner=lambda **kw: ([c1], {}, []))

    at = AppTest.from_string(
        "from finance_workbench import db\n"
        "from finance_workbench.ui.pages import viral_learning\n"
        "db.init_db()\n"
        "viral_learning.render()\n",
        default_timeout=20,
    )
    at.run()
    assert not at.exception
    assert at.title[0].value == "爆款进化"

