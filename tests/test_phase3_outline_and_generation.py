"""第三阶段模块六、七、八：大纲引擎、微头条 A/B/C 三版本生成与对比合并、深度文章生成测试。"""

from __future__ import annotations

import json

import pytest

from finance_workbench.models import writing_studio_repo
from finance_workbench.services import article_generator, outline_engine

pytestmark = pytest.mark.usefixtures("fcp_workspace")


class FakeGenClient:
    model = "fake-writer-v1"
    provider_name = "模拟写作引擎"

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts: list[str] = []

    def complete(self, prompt, *, system=None, max_tokens=4096):
        self.prompts.append(prompt)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)


def test_cannot_generate_article_before_confirming_opinion():
    """未确认核心观点前禁止直接生成正文，防止产生空洞复述通稿。"""
    proj = writing_studio_repo.create_project(title="半导体设备国产替代节奏", article_type="viewpoint_micro")
    with pytest.raises(article_generator.ArticleGenerationError, match="尚未确认核心观点"):
        article_generator.generate_micro_headlines(proj["id"], client=FakeGenClient([]))


def test_micro_headline_three_variants_preserve_manual_edit_and_merge():
    """验证生成 A/B/C 三风格版本、保留人工修改稿不被覆盖、段落重写与多版本择优合并。"""
    proj = writing_studio_repo.create_project(
        title="HBM 扩产潮里的真假受益者", article_type="chain_micro", industry="存储芯片"
    )
    writing_studio_repo.create_manual_opinion(
        proj["id"],
        title="封测设备与先进封装材料比边缘模组厂更有确定性",
        core_judgment="HBM 核心增量在堆叠键合与测试时长翻倍，而非传统消费级存储模组。",
    )

    variants_payload = {
        "variants": [
            {
                "variant_key": "A",
                "variant_label": "观点鲜明型",
                "title": "别把存储涨价当成全行业普涨，HBM真正的门票在封装和测试",
                "content": "最近存储板块很热闹，但把所有带存储字样的公司一锅炖最容易踩坑。\n\nHBM和传统内存条完全是两套逻辑，核心瓶颈卡在TSV硅通孔和热压键合设备上。",
                "core_viewpoint": "HBM增量集中在先进封装设备与上游核心材料",
                "facts_used": ["HBM堆叠层数提升拉长测试周期"],
                "comparison": {"core_viewpoint": "开门见山破除普涨误区", "opening_hook": "反常识切入"},
            },
            {
                "variant_key": "B",
                "variant_label": "深度分析型",
                "title": "拆解HBM产业链账本：从晶圆、键合设备到散热材料的价值传导",
                "content": "如果把AI服务器的存储成本拆开看，利润分配正在发生明显偏移。\n\n上游晶圆原厂拿走大头，中游键合与测试设备订单先行，而缺乏颗粒配额的模组厂反而承受高价库存风险。",
                "core_viewpoint": "沿着原厂—设备—模组拆解议价权差异",
                "facts_used": ["原厂掌握HBM颗粒定价权"],
                "comparison": {"core_viewpoint": "上下游利润传导拆解", "opening_hook": "成本账本切入"},
            },
            {
                "variant_key": "C",
                "variant_label": "共情表达型",
                "title": "看到算力存储天天刷屏，普通投资者先别急着追概念名单",
                "content": "每次产业大风口来的时候，市场上流传最广的往往是几十家概念股名单。\n\n但真正落到财报上，蹭概念的业务可能连总营收的5%都不到，看清主营构成比听故事重要得多。",
                "core_viewpoint": "提醒普通投资者核对主营占比而非盲信概念名单",
                "facts_used": ["概念股名单常见主营错位"],
                "comparison": {"core_viewpoint": "投资者防坑视角", "opening_hook": "日常痛点切入"},
            },
        ]
    }
    res = article_generator.generate_micro_headlines(proj["id"], client=FakeGenClient([variants_payload]))
    arts = res["articles"]
    assert [a["variant_key"] for a in arts] == ["A", "B", "C"]
    assert arts[0]["comparison"]["opening_hook"] == "反常识切入"

    # 用户手动修改版本 A
    edited_a = writing_studio_repo.append_article_version(
        arts[0]["id"],
        content=arts[0]["content"] + "\n\n【作者手改补充】看财报时重点盯住合同负债与研发投向。",
        change_type="user_edit",
        mark_manual=True,
    )
    assert edited_a["is_manual_edited"] is True

    # 重新单独生成版本 B，绝不覆盖用户手动修改过的版本 A，且 active_article_id 保持指向手改稿 A
    single_b = {
        "variants": [
            {
                "variant_key": "B",
                "title": "重生成的B版深度拆解",
                "content": "重生成的第一段。\n\n重生成的第二段产业链风险提示。",
                "core_viewpoint": "重生成B核心判断",
            }
        ]
    }
    article_generator.generate_micro_headlines(
        proj["id"], single_variant="B", client=FakeGenClient([single_b])
    )
    reloaded_a = writing_studio_repo.get_generated_article(arts[0]["id"])
    assert "【作者手改补充】" in reloaded_a["content"]
    assert writing_studio_repo.get_project(proj["id"])["active_article_id"] == arts[0]["id"]

    # 合并版本 A 与版本 B 生成新作品，原 A/B 内容保持原样
    merged = article_generator.merge_article_variants(proj["id"], [arts[0]["id"], arts[1]["id"]], use_ai=False)
    assert merged["variant_key"] == "merged"
    assert "【作者手改补充】" in merged["content"]
    assert "利润分配正在发生明显偏移" in merged["content"]

    # 局部重写第 2 段，生成新版本而不丢失旧版本
    para_res = article_generator.regenerate_paragraph(
        merged["id"],
        1,
        instructions="补充设备验证周期说明",
        client=FakeGenClient([{"revised_content": "保留首段。\n\n重写后的第二段补充了12个月设备验证周期。"}]),
    )
    assert para_res["version_no"] == 2
    assert len(writing_studio_repo.list_article_versions(merged["id"])) == 2


def test_deep_article_outline_confirmation_and_chunked_generation():
    """验证财经深度文章：大纲生成 -> 用户编辑确认 -> 超长分段控长生成全文 -> 局部续写。"""
    proj = writing_studio_repo.create_project(
        title="AI算力基建下半场：液冷与数据中心供电链条深研",
        article_type="deep_article",
        industry="AI算力",
        target_length=3800,
    )
    writing_studio_repo.create_manual_opinion(
        proj["id"],
        title="单机柜功率跃升使供电与液冷从配角变成刚性瓶颈",
        core_judgment="高密度机柜倒逼液冷冷板、CDU与高效率电源升级，具备海外云厂认证的供应商率先兑现。",
    )

    outline_payload = {
        "title_suggestion": "单机柜迈向百千瓦时代：拆解AI数据中心液冷与供电产业链",
        "lead_idea": "从新一代GPU机柜功耗突破切入",
        "sections": [
            {"heading": "一、功耗密度跃升打破风冷极限", "core_point": "芯片TDP上升带来散热拐点", "fact_support": "公开机柜功率参数", "target_words": 900},
            {"heading": "二、液冷产业链价值拆解", "core_point": "CDU、冷板、快接头壁垒对比", "fact_support": "BOM构成", "target_words": 1000},
            {"heading": "三、服务器电源与变压器升级", "core_point": "高转换效率与备电要求", "fact_support": "行业技术规范", "target_words": 1000},
            {"heading": "四、风险与验证指标", "core_point": "价格竞争与交付周期风险", "fact_support": "订单转化节奏", "target_words": 900},
        ],
        "chain_points": ["上游精密加工—中游液冷模组与CDU—下游AIDC机房"],
        "key_data_needed": ["冷板与快接头国产化率"],
        "risk_points": ["技术方案未完全统一、客户认证周期长"],
        "closing_idea": "回归现金流与真实交付验证",
    }
    outline = outline_engine.generate_outline_for_project(
        proj["id"], auto_confirm=False, client=FakeGenClient([outline_payload])
    )
    assert outline["is_confirmed"] is False

    # 未确认大纲且开启 require_confirmed_outline 时阻止直接写全文
    with pytest.raises(article_generator.ArticleGenerationError, match="确认文章大纲"):
        article_generator.generate_deep_article(
            proj["id"], require_confirmed_outline=True, client=FakeGenClient([])
        )

    # 用户修改大纲并确认
    modified_sections = list(outline["sections"])
    modified_sections[1]["core_point"] = "人工强化：重点对比冷板式与浸没式商业化进度"
    confirmed = writing_studio_repo.update_outline(outline["id"], sections=modified_sections, confirm=True)
    assert confirmed["is_confirmed"] is True and confirmed["is_user_edited"] is True

    # 3800 字 + 4 章节自动触发两批分段控长生成
    part1 = {
        "title": "单机柜迈向百千瓦时代：拆解AI数据中心液冷与供电产业链",
        "lead_paragraph": "当单机柜功率密度跨过风冷物理经济边界，散热与供电不再是机房配角。",
        "sections": [
            {"heading": "一、功耗密度跃升打破风冷极限", "body": "前半部分第一章详实论述。" * 15},
            {"heading": "二、液冷产业链价值拆解", "body": "前半部分第二章对比冷板式与浸没式。" * 15},
        ],
        "content": "导语段。\n\n## 一、功耗密度跃升打破风冷极限\n\n前半部分正文。\n\n## 二、液冷产业链价值拆解\n\n冷板式与浸没式商业化对比。",
        "core_viewpoint": "液冷与供电成为AIDC刚性瓶颈",
        "facts_used": ["机柜功率密度参数"],
    }
    part2 = {
        "title": "单机柜迈向百千瓦时代：拆解AI数据中心液冷与供电产业链",
        "sections": [
            {"heading": "三、服务器电源与变压器升级", "body": "后半部分第三章电源升级。" * 15},
            {"heading": "四、风险与验证指标", "body": "后半部分第四章风险分析。" * 15},
        ],
        "content": "## 三、服务器电源与变压器升级\n\n电源模块效率要求提升。\n\n## 四、风险与验证指标\n\n警惕标准未统一与价格战风险。",
        "risk_notes": ["认证周期风险"],
    }
    deep_out = article_generator.generate_deep_article(
        proj["id"], require_confirmed_outline=True, client=FakeGenClient([part1, part2])
    )
    assert deep_out["chunked"] is True
    art = deep_out["article"]
    assert "冷板式与浸没式商业化对比" in art["content"]
    assert "警惕标准未统一与价格战风险" in art["content"]
    assert len(art["sections"]) == 4
