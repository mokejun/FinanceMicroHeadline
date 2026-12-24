import pytest

from finance_workbench import config, db
from finance_workbench.models import articles, hotspots, settings


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    db.init_db()


def test_article_crud():
    article_id = articles.create_article("央行降准", content="正文初稿", tags="宏观,政策")
    article = articles.get_article(article_id)
    assert article["title"] == "央行降准"
    assert article["content"] == "正文初稿"
    assert article["status"] == "draft"
    assert article["created_at"] and article["updated_at"]

    assert articles.update_article(article_id, title="央行降准点评", content="修改后", status="published")
    updated = articles.get_article(article_id)
    assert updated["title"] == "央行降准点评"
    assert updated["content"] == "修改后"
    assert updated["status"] == "published"

    assert [a["id"] for a in articles.list_articles(keyword="降准")] == [article_id]
    assert [a["id"] for a in articles.list_articles(status="published")] == [article_id]
    assert articles.list_articles(status="draft") == []
    assert articles.list_articles(keyword="不存在") == []
    assert articles.count_articles() == 1

    assert articles.delete_article(article_id)
    assert articles.get_article(article_id) is None
    assert not articles.delete_article(999)


def test_article_validation():
    with pytest.raises(ValueError):
        articles.create_article("   ")
    with pytest.raises(ValueError):
        articles.create_article("标题", status="unknown")
    article_id = articles.create_article("标题")
    with pytest.raises(ValueError):
        articles.update_article(article_id, title="")
    with pytest.raises(ValueError):
        articles.update_article(article_id, not_a_field="x")


def test_hotspot_crud():
    hotspot_id = hotspots.create_hotspot(
        "美联储议息会议",
        source_url="https://example.com/news/1",
        published_at="2026-12-20 08:30",
        summary="维持利率不变",
    )
    hotspot = hotspots.get_hotspot(hotspot_id)
    assert hotspot["title"] == "美联储议息会议"
    assert hotspot["source_url"] == "https://example.com/news/1"
    assert hotspot["published_at"] == "2026-12-20 08:30"
    assert hotspot["summary"] == "维持利率不变"

    assert hotspots.update_hotspot(hotspot_id, summary="更新摘要")
    assert hotspots.get_hotspot(hotspot_id)["summary"] == "更新摘要"
    assert [h["id"] for h in hotspots.list_hotspots(keyword="美联储")] == [hotspot_id]
    assert hotspots.count_hotspots() == 1

    assert hotspots.delete_hotspot(hotspot_id)
    assert hotspots.get_hotspot(hotspot_id) is None


def test_hotspot_validation():
    with pytest.raises(ValueError):
        hotspots.create_hotspot("")
    hotspot_id = hotspots.create_hotspot("标题")
    with pytest.raises(ValueError):
        hotspots.update_hotspot(hotspot_id, bad="x")
    with pytest.raises(ValueError):
        hotspots.update_hotspot(hotspot_id, title="")


def test_settings():
    assert settings.get_setting("api_model", "fallback") == "fallback"
    settings.set_setting("api_model", "claude-sonnet-4-6")
    settings.set_setting("api_model", "claude-opus-4-6")
    assert settings.get_setting("api_model") == "claude-opus-4-6"
    assert settings.get_all_settings() == {"api_model": "claude-opus-4-6"}
    settings.delete_setting("api_model")
    assert settings.get_setting("api_model", "fallback") == "fallback"
