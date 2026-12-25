"""阶段四模块二：15项财经事实核查、7类状态、来源冲突、过期数据与防虚构URL测试。"""

from __future__ import annotations

import json

from finance_workbench.models import companies, writing_studio_repo
from finance_workbench.services import fact_check_service


class _FakeHallucinatingURLClient:
    def complete(self, prompt: str, *, system=None, max_tokens: int = 4000) -> str:
        return json.dumps(
            {
                "overall_status": "warning",
                "summary": "发现股票代码错误、无依据订单、数据冲突及过期数据。",
                "claims": [
                    {
                        "paragraph_index": 1,
                        "statement": "中际旭创（600519）宣布拿下北美客户500亿元独家订单",
                        "category": "订单和合同信息",
                        "status": "missing_source",
                        "supporting_material": "无",
                        "source_url": "https://fake-hallucinated-domain.example.com/fake-ann",
                        "source_published_at": "",
                        "conflict_detail": "",
                        "modify_reason": "股票代码张冠李戴且500亿元独家订单无任何公告依据",
                        "recommended_fix": "核对真实代码300308并删除未经证实的500亿元订单传闻",
                    },
                    {
                        "paragraph_index": 2,
                        "statement": "全球光模块市场规模达到180亿美元",
                        "category": "行业市场规模",
                        "status": "reliable_supported",
                        "supporting_material": "研报A",
                        "source_url": "https://real-source.example.com/report-a",
                        "source_published_at": "2026-12-20",
                    },
                ],
                "fifteen_checks": [
                    {"check_no": no, "check_name": name, "status": "need_user_confirm", "finding": "已核查"}
                    for no, name in fact_check_service.FIFTEEN_CHECK_ITEMS
                ],
                "company_warnings": [],
                "investment_warnings": [],
            },
            ensure_ascii=False,
        )


def test_comprehensive_fact_check_15_items_conflicts_outdated_and_no_fake_url(fcp_workspace):
    # 录入真实公司卡片：中际旭创真实代码为 300308
    companies.create_company(name="中际旭创", stock_code="300308", exchange="SZSE", industry="光通信", main_business="高速光模块")

    proj = writing_studio_repo.create_project(title="光模块核查测试", article_type="chain_micro", industry="光通信")
    # 添加两条对「市场规模」存在数值冲突的事实素材
    writing_studio_repo.add_material(
        proj["id"],
        material_role="fact",
        source_type="manual",
        title="机构研报A：光模块规模统计",
        source_url="https://real-source.example.com/report-a",
        published_at="2026-12-20",
        full_content="2026年全球光模块市场规模达到120亿美元。",
    )
    writing_studio_repo.add_material(
        proj["id"],
        material_role="fact",
        source_type="manual",
        title="机构研报B：光模块规模口径",
        source_url="https://real-source.example.com/report-b",
        published_at="2026-12-21",
        full_content="2026年全球光模块市场规模预计为95亿美元。",
    )

    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="chain_micro",
        title="中际旭创拿下巨额订单",
        content=(
            "市场传闻中际旭创（600519）刚刚拿下北美客户500亿元独家订单。\n\n"
            "全球光模块市场规模达到180亿美元。目前行业渗透率在2021年仅为12%，因此今年全行业处于早期阶段。"
        ),
    )

    rec = fact_check_service.run_comprehensive_fact_check(art["id"], client=_FakeHallucinatingURLClient())
    assert rec["overall_status"] == "high_risk"
    assert "当前无法进行实时外部事实核查，以下结果仅基于已有素材分析。" in rec["realtime_notice"]
    assert len(rec["fifteen_checks"]) == 15
    assert len(rec["fact_claims"]) >= 3

    # 1. 验证模型编造的 fake-hallucinated-domain URL 被强制剥离，真实 URL 得以保留（但180亿不在素材中所以自动降级）
    urls = [c["source_url"] for c in rec["fact_claims"] if c["source_url"]]
    assert all("fake-hallucinated" not in u for u in urls)

    # 2. 验证股票代码错误（中际旭创写成600519）被确定性规则捕获
    assert any("300308" in w and "600519" in w for w in rec["company_warnings"])

    # 3. 验证多源冲突（120亿美元 vs 95亿美元）与过期年份（2021年搭配目前）均被检出且不自行选定数字
    statuses_v4 = {c["status"] for c in rec["fact_claims"]}
    assert "source_conflict" in statuses_v4
    assert "possibly_outdated" in statuses_v4
    assert rec["conflict_count"] >= 1
    assert rec["outdated_count"] >= 1


def test_comprehensive_fact_check_works_offline_without_api_key(fcp_workspace):
    proj = writing_studio_repo.create_project(title="无Key核查测试", article_type="viewpoint_micro")
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="viewpoint_micro",
        title="某公司获得订单",
        content="某企业宣布获得订单35亿元，我认为后续交付节奏仍取决于良率爬坡。",
    )
    rec = fact_check_service.run_comprehensive_fact_check(art["id"], allow_ai=False)
    assert rec["provider_name"] == "deterministic"
    assert len(rec["fifteen_checks"]) == 15
    st_set = {c["status"] for c in rec["fact_claims"]}
    assert "missing_source" in st_set
    assert "author_opinion" in st_set


def test_number_coverage_treats_unit_synonyms_as_same_number():
    norm = fact_check_service._normalize_number_units
    ref = norm("压榨量预计将达到6640万公吨，较预估的6,370万公吨增长4.2％。")
    stmt = norm("压榨量达到6640万吨，比预估的6370万吨增长4.2%")
    nums = fact_check_service._CONCRETE_NUM_RE.findall(stmt) + fact_check_service._ANY_DECIMAL_OR_NUM_RE.findall(stmt)
    assert nums and all(n in ref for n in nums)
