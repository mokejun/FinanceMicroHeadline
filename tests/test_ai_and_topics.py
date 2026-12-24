import json
from datetime import datetime

import pytest

from finance_workbench import config, db
from finance_workbench.models import ai_logs, analyses, news, topics
from finance_workbench.services import (
    ai_json,
    claude_client,
    hotspot_analysis,
    news_collector,
    prompts,
    topic_center,
)
from finance_workbench.services.ai_json import AIOutputError, AIServiceError

TODAY = datetime.now().strftime("%Y-%m-%d")


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init_db()


class FakeClient:
    def __init__(self, responses, *, model="fake-model", base_url="https://fake.local"):
        self.responses = responses
        self.calls = []
        self.model = model
        self.base_url = base_url
        self.api_key = "SECRET-KEY-SHOULD-NEVER-BE-LOGGED"

    def complete(self, prompt, *, system=None, max_tokens=1024):
        self.calls.append({"prompt": prompt, "system": system, "max_tokens": max_tokens})
        index = len(self.calls)
        if callable(self.responses):
            item = self.responses(index, prompt)
        elif isinstance(self.responses, list):
            item = self.responses.pop(0) if self.responses else "{}"
        else:
            item = self.responses
        if isinstance(item, Exception):
            raise item
        return item


ANALYSIS_JSON = {
    "summary": "央行宣布下调存款准备金率0.5个百分点。",
    "key_facts": ["央行决定降准0.5个百分点"],
    "why_attention": "流动性宽松信号",
    "industries": ["银行", "证券"],
    "listed_companies": [{"name": "示例银行", "code": "", "angle": "受益于流动性"}],
    "chain_impact": "对银行负债成本可能有影响（推测）",
    "short_term_value": "高：政策落地即热点",
    "long_term_value": "中：需观察后续效果",
    "uncertainties": ["具体实施时间未明确"],
    "writing_angles": ["降准对普通人房贷的影响"],
    "confirmed_facts": ["央行公告降准"],
    "media_reports": ["媒体报道市场反应"],
    "reasonable_inferences": ["推测银行板块短期受关注"],
    "ai_opinions": ["AI认为需观察后续政策"],
    "evidence_gap": "资料不足，需要进一步核实",
}

SCORE_REASONS = {
    "hotspot_score": "热点高",
    "relevance_score": "财经相关",
    "industry_value_score": "产业链清晰",
    "company_link_score": "有上市公司关联",
    "reliability_score": "来源明确",
}


def _score_json(total: int, reasons=None) -> str:
    each = total / 5
    payload = {
        "hotspot_score": each,
        "relevance_score": each,
        "industry_value_score": each,
        "company_link_score": each,
        "reliability_score": each,
        "reasons": reasons if reasons is not None else SCORE_REASONS,
    }
    return json.dumps(payload, ensure_ascii=False)


# ---------- 提示词 ----------

def test_prompt_files_exist_and_render():
    for name in ("hotspot_analysis", "topic_scoring", "topic_recommendation"):
        text = prompts.load_prompt(name)
        assert len(text) > 200
    rendered = prompts.render_prompt("hotspot_analysis", {"news_title": "测试标题", "news_summary": "摘要"})
    assert "测试标题" in rendered and "摘要" in rendered
    with pytest.raises(prompts.PromptError):
        prompts.load_prompt("not_exists")
    with pytest.raises(prompts.PromptError):
        prompts.load_prompt("../config")


# ---------- JSON 提取与日志 ----------

def test_extract_json_variants():
    assert ai_json.extract_json('{"a": 1}') == {"a": 1}
    assert ai_json.extract_json('前言\n```json\n{"a": [1, 2], "b": "带}括号"}\n```\n后记') == {
        "a": [1, 2],
        "b": "带}括号",
    }
    assert ai_json.extract_json('说明文字 {"a": 1,} 结束') == {"a": 1}
    assert ai_json.extract_json('[{"x": 1}]') == [{"x": 1}]
    # 正文中的碎片不应干扰完整 JSON 的提取
    assert ai_json.extract_json('[1] 参考如下 {"topics": [{"title": "t"}]}') == {"topics": [{"title": "t"}]}
    with pytest.raises(AIOutputError):
        ai_json.extract_json("完全不是 JSON")
    with pytest.raises(AIOutputError):
        ai_json.extract_json("")


def test_ai_invoke_failure_logs_without_secret():
    class AuthError(Exception):
        status_code = 401
        message = "invalid api key"

    client = FakeClient([AuthError("401")])
    with pytest.raises(AIServiceError) as exc:
        ai_json.call_json(purpose="hotspot_analysis", prompt_name="hotspot_analysis", prompt="hi", client=client)
    assert "401" in str(exc.value)
    logs = ai_logs.list_ai_logs()
    assert logs[0]["ok"] == 0
    assert "401" in logs[0]["error"]
    assert "SECRET-KEY" not in json.dumps(logs, ensure_ascii=False)
    assert "SECRET-KEY" not in client.calls[0]["prompt"]


# ---------- 热点分析 ----------

def test_analyze_news_success_and_persists():
    nid = news_collector.add_manual_news(
        "央行宣布降准0.5个百分点", summary="央行公告", source_url="https://example.com/1"
    )["news_id"]
    client = FakeClient([json.dumps(ANALYSIS_JSON, ensure_ascii=False)])
    result = hotspot_analysis.analyze_news(nid, client=client)
    assert result["model"] == "fake-model"
    saved = analyses.get_latest_analysis(nid)
    assert saved["summary"] == ANALYSIS_JSON["summary"]
    assert saved["confirmed_facts"] == ["央行公告降准"]
    assert saved["reasonable_inferences"] == ["推测银行板块短期受关注"]
    assert saved["listed_companies"][0]["name"] == "示例银行"
    item = news.get_news_item(nid)
    assert item["is_analyzed"] == 1
    assert item["companies"] == ["示例银行"]
    assert "银行" in item["industries"]
    assert "资料不足" in item["risk_flag"]
    assert "央行宣布降准" in client.calls[0]["prompt"]
    logs = ai_logs.list_ai_logs()
    assert logs[0]["purpose"] == "hotspot_analysis" and logs[0]["ok"] == 1
    assert "SECRET-KEY" not in json.dumps(logs, ensure_ascii=False)


def test_analyze_news_invalid_output_and_validation():
    nid = news_collector.add_manual_news("测试新闻标题", summary="摘要")["news_id"]
    client = FakeClient(["抱歉，我无法输出 JSON"])
    with pytest.raises(AIOutputError):
        hotspot_analysis.analyze_news(nid, client=client)
    assert news.get_news_item(nid)["is_analyzed"] == 0
    assert ai_logs.list_ai_logs()[0]["ok"] == 1  # 调用成功但解析失败

    with pytest.raises(AIOutputError):
        hotspot_analysis.normalize_analysis({"summary": ""})
    with pytest.raises(AIOutputError):
        hotspot_analysis.normalize_analysis(["not dict"])

    fixed = hotspot_analysis.normalize_analysis(
        {"summary": "概述", "key_facts": "单条事实", "listed_companies": ["某公司", {"name": "乙公司"}]}
    )
    assert fixed["key_facts"] == ["单条事实"]
    assert [c["name"] for c in fixed["listed_companies"]] == ["某公司", "乙公司"]
    assert "资料不足" in fixed["evidence_gap"]

    with pytest.raises(ValueError):
        hotspot_analysis.analyze_news(99999, client=FakeClient(["{}"]))


def test_analyze_pending_batch_continues_after_failure():
    first = news_collector.add_manual_news("新闻一：央行降准", summary="摘要一")["news_id"]
    second = news_collector.add_manual_news("新闻二：芯片新品", summary="摘要二")["news_id"]
    calls = {"n": 0}

    def responses(index, prompt):
        calls["n"] += 1
        if calls["n"] == 2:
            return "不是 JSON"
        return json.dumps(ANALYSIS_JSON, ensure_ascii=False)

    client = FakeClient(responses)
    summary = hotspot_analysis.analyze_pending(client=client)
    assert summary["total"] == 2
    assert summary["ok"] == 1 and summary["failed"] == 1
    # 待分析列表按采集时间倒序：先分析 second，再分析 first
    assert summary["errors"][0]["news_id"] == first
    assert news.get_news_item(second)["is_analyzed"] == 1
    assert news.get_news_item(first)["is_analyzed"] == 0


# ---------- 选题评分 ----------

def test_score_topic_and_validation():
    topic_id = topics.create_topic(
        "降准对银行股的影响",
        news_id=1,
        core_facts=["央行降准"],
        sources=[{"title": "新闻", "url": "https://example.com/1", "source": "华尔街见闻"}],
    )
    client = FakeClient([_score_json(86)])
    score = topic_center.score_topic(topic_id, client=client)
    assert score["total_score"] == 86.0
    topic = topics.get_topic(topic_id)
    assert topic["recommendation_level"] == "优先推荐"
    assert topic["latest_score"]["reasons"]["hotspot_score"] == "热点高"
    assert "降准对银行股的影响" in client.calls[0]["prompt"]

    with pytest.raises(AIOutputError):
        topic_center.normalize_score_payload({"hotspot_score": 10})
    bad_reasons = {k: "" for k in topics.SCORE_KEYS}
    with pytest.raises(AIOutputError):
        topic_center.normalize_score_payload(
            {key: 10 for key in topics.SCORE_KEYS} | {"reasons": bad_reasons}
        )
    with pytest.raises(AIOutputError):
        topic_center.normalize_score_payload(
            {key: "abc" for key in topics.SCORE_KEYS} | {"reasons": SCORE_REASONS}
        )
    clamped, reasons = topic_center.normalize_score_payload(
        {key: 99 for key in topics.SCORE_KEYS} | {"reasons": SCORE_REASONS}
    )
    assert all(value == 20.0 for value in clamped.values())
    with pytest.raises(topic_center.TopicCenterError):
        topic_center.score_topic(99999, client=FakeClient(["{}"]))


def test_manual_override_score():
    topic_id = topics.create_topic("人工评分选题")
    topic_center.score_topic(topic_id, client=FakeClient([_score_json(70)]))
    manual = topic_center.manual_override_score(
        topic_id, {key: 19 for key in topics.SCORE_KEYS}, reason="人工复核后上调"
    )
    assert manual["total_score"] == 95.0
    topic = topics.get_topic(topic_id)
    assert topic["score_is_manual"] == 1
    assert topic["recommendation_level"] == "优先推荐"
    assert topic["latest_score"]["reasons"]["hotspot_score"] == "人工复核后上调"


# ---------- 每日选题生成 ----------

def _seed_news():
    first = news_collector.add_manual_news(
        "某芯片公司发布新一代算力芯片",
        summary="该公司称新品性能提升，具体订单未披露",
        source_name="华尔街见闻",
        source_url="https://example.com/chip",
        published_at=f"{TODAY} 09:00:00",
        companies=["某芯片公司"],
    )["news_id"]
    second = news_collector.add_manual_news(
        "央行开展逆回购操作",
        summary="央行公开市场操作维护流动性",
        source_name="手动录入",
        source_url="https://example.com/pboc",
        published_at=f"{TODAY} 10:00:00",
    )["news_id"]
    return first, second


def test_generate_daily_topics_scoring_buckets_and_guardrails():
    first, second = _seed_news()
    # 预先存在的收藏选题：同名标题应被跳过，且收藏状态不被改变
    favorite_id = topics.create_topic(
        "重复的收藏选题", generated_date=TODAY, recommended_date=TODAY, status="favorited"
    )

    recommendation = {
        "topics": [
            {
                "title": "重复的收藏选题",
                "news_id": first,
                "reason": "重复",
                "sources": [],
            },
            {
                "title": "算力芯片新品发布：国产替代进展几何",
                "news_id": first,
                "related_news_ids": [first, 99999],
                "reason": "芯片新品与国产替代相关",
                "core_facts": ["某芯片公司发布新一代算力芯片"],
                "chain_direction": "上游晶圆—中游设计—下游算力",
                "related_companies": [
                    {"name": "某芯片公司", "code": "", "angle": "新品发布"},
                    {"name": "完全不存在的虚构公司", "code": "000000", "angle": "编造"},
                ],
                "writing_angle": "从国产算力供给角度解读",
                "verification_questions": ["新品性能数据是否来自公司公告"],
                "sources": [
                    {"url": "https://example.com/chip", "title": "原标题", "source": "华尔街见闻"},
                    {"url": "https://fabricated.example/nope", "title": "编造链接"},
                ],
            },
            {
                "title": "逆回购操作释放什么流动性信号",
                "news_id": second,
                "reason": "流动性观察",
                "sources": [{"url": "https://fabricated.example/only", "title": "只有编造链接"}],
            },
            {"title": "选题三：芯片产业链的订单能否兑现", "news_id": first, "reason": "产业链"},
            {"title": "选题四：流动性宽松对市场的影响", "news_id": second, "reason": "市场"},
            {"title": "选题五：政策预期与现实的差距", "news_id": second, "reason": "政策"},
            {"title": "选题六：超出数量的选题", "news_id": second, "reason": "多余"},
        ]
    }
    score_values = [88, 82, 74, 66, 55]

    def responses(index, prompt):
        if "选题评分提示词" in prompt:
            scoring_index = index - sum(
                1 for call in client.calls if "选题评分提示词" not in call["prompt"]
            ) - 1
            return _score_json(score_values[min(scoring_index, len(score_values) - 1)])
        return json.dumps(recommendation, ensure_ascii=False)

    client = FakeClient(responses)
    result = topic_center.generate_daily_topics(target_date=TODAY, client=client)

    assert result["date"] == TODAY
    assert result["skipped_duplicates"] == 1
    assert len(result["created"]) == 5
    # 60 分以下为暂缓创作，不进入优先推荐/备选分层
    assert result["priority"] == 3 and result["backup"] == 1
    assert result["errors"] == []

    # 收藏选题未被删除或修改
    favorite = topics.get_topic(favorite_id)
    assert favorite["status"] == "favorited"

    created_ids = [entry["topic_id"] for entry in result["created"]]
    generated = [topics.get_topic(tid) for tid in created_ids]
    titles = [t["title"] for t in generated]
    assert "重复的收藏选题" not in titles
    assert "选题六：超出数量的选题" not in titles

    chip_topic = next(t for t in generated if t["title"].startswith("算力芯片新品发布"))
    assert [c["name"] for c in chip_topic["related_companies"]] == ["某芯片公司"]
    assert [s["url"] for s in chip_topic["sources"]] == ["https://example.com/chip"]
    assert chip_topic["related_news_ids"] == [first]
    assert "99999" not in str(chip_topic["related_news_ids"])

    pboc_topic = next(t for t in generated if t["title"].startswith("逆回购操作"))
    assert [s["url"] for s in pboc_topic["sources"]] == ["https://example.com/pboc"]  # 编造链接被丢弃后自动补全

    buckets = sorted((t["total_score"], t["recommend_bucket"]) for t in generated)
    assert [b for _, b in buckets] == ["", "backup", "priority", "priority", "priority"]
    scores = sorted(t["total_score"] for t in generated)
    assert scores == [55.0, 66.0, 74.0, 82.0, 88.0]
    levels = {t["total_score"]: t["recommendation_level"] for t in generated}
    assert levels[88.0] == "优先推荐"
    assert levels[82.0] == "值得研究"
    assert levels[74.0] == "值得研究"
    assert levels[66.0] == "暂时备选"
    assert levels[55.0] == "暂缓创作"


def test_generate_daily_topics_errors():
    with pytest.raises(topic_center.TopicCenterError):
        topic_center.generate_daily_topics(client=FakeClient(["{}"]))

    _seed_news()
    with pytest.raises(AIOutputError):
        topic_center.generate_daily_topics(client=FakeClient(["不是JSON"]))

    with pytest.raises(AIOutputError):
        topic_center.generate_daily_topics(client=FakeClient(['{"topics": []}']))

    # 评分失败不影响已生成选题，错误被记录
    recommendation = {"topics": [{"title": "只有一条的选题", "news_id": 1, "reason": "测试"}]}
    client = FakeClient(
        lambda index, prompt: json.dumps(recommendation, ensure_ascii=False)
        if "选题推荐提示词" in prompt
        else "评分格式错误"
    )
    result = topic_center.generate_daily_topics(client=client)
    assert len(result["created"]) == 1
    assert len(result["errors"]) == 1
    assert result["priority"] == 0 and result["backup"] == 0
    stored = topics.get_topic(result["created"][0]["topic_id"])
    assert stored["recommend_bucket"] == ""
    assert stored["recommendation_level"] == "暂缓创作"
