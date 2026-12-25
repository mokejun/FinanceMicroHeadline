import pytest
from streamlit.testing.v1 import AppTest

from finance_workbench import config, db
from finance_workbench.models import articles, hotspots, settings as settings_repo


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    from finance_workbench.services import today_service

    monkeypatch.setattr(config, "DB_PATH", tmp_path / "ui.db")
    monkeypatch.setattr(today_service, "needs_auto_refresh", lambda now=None: False)
    db.init_db()


def _page_app(module_name: str) -> AppTest:
    script = (
        "from finance_workbench.ui.pages import %s\n"
        "%s.render()\n" % (module_name, module_name)
    )
    return AppTest.from_string(script, default_timeout=20)


@pytest.mark.parametrize(
    "module_name",
    [
        "home",
        "hotspots",
        "topics",
        "research",
        "company",
        "writing",
        "factcheck",
        "content",
        "review",
        "settings",
        "knowledge",
        "ai_models",
        "radar",
        "radar_detail",
        "source_config",
        "planned_writing",
        "planned_diagnosis",
        "article_center",
        "article_import",
        "article_detail",
        "article_library",
        "relations",
        "ai_writing",
        "works_center",
        "article_diagnosis",
        "quality_optimize_diff",
        "pre_publish_review",
        "quality_rules",
        "prompt_manager",
        "today",
        "quick_draft",
        "finalize",
    ],
)
def test_page_renders_without_exception(module_name):
    at = _page_app(module_name)
    at.run()
    assert not at.exception


def test_app_entry_renders_today_as_default():
    at = AppTest.from_file(str(config.PROJECT_ROOT / "app.py"), default_timeout=20)
    at.run()
    assert not at.exception
    assert at.title[0].value == "今日选题"


def test_navigation_sections_keep_all_original_pages():
    from finance_workbench.ui import nav

    keys = [spec[0] for spec in nav._PAGE_SPECS]
    titles = {spec[0]: spec[1] for spec in nav._PAGE_SPECS}
    # 原有 12 个页面全部保留
    for key in ("home", "hotspots", "topics", "research", "company", "writing", "factcheck",
                "content", "review", "settings", "knowledge", "ai_models"):
        assert key in keys
    assert titles["hotspots"] == "新闻采集（原热点雷达）"
    assert titles["radar"] == "财经热点雷达"
    assert len(set(keys)) == len(keys)
    assert sum(1 for spec in nav._PAGE_SPECS if spec[3]) == 1
    # 未开发模块明确标注"规划中"，且集中在"规划中"分组
    planned = [spec for spec in nav._PAGE_SPECS if spec[4] == "规划中"]
    assert planned and all("（规划中）" in spec[1] for spec in planned)
    assert all("规划中" not in spec[1] for spec in nav._PAGE_SPECS if spec[4] != "规划中")
    # 每日创作主线包含四步，默认打开今日选题
    main = [spec[0] for spec in nav._PAGE_SPECS if spec[4] == nav.MAIN_SECTION]
    assert main == ["today", "quick_draft", "finalize", "viral_learning"]
    assert next(spec[0] for spec in nav._PAGE_SPECS if spec[3]) == "today"


def test_writing_create_then_edit_existing():
    at = _page_app("writing")
    at.run()
    at.text_input(key="fmh_art_new_0_title").input("测试微头条")
    at.text_area(key="fmh_art_new_0_content").input("这是正文内容")
    at.text_input(key="fmh_art_new_0_tags").input("测试,宏观")
    at.button(key="fmh_art_new_0_save").click().run()
    assert not at.exception
    rows = articles.list_articles()
    assert len(rows) == 1
    created = rows[0]
    assert created["title"] == "测试微头条"
    assert created["content"] == "这是正文内容"
    assert created["tags"] == "测试,宏观"
    assert any("已保存" in s.value for s in at.success)

    # 打开已有文章进行编辑
    article_id = created["id"]
    at2 = _page_app("writing")
    at2.session_state["fmh_edit_id"] = article_id
    at2.run()
    prefix = f"fmh_art_{article_id}_0"
    at2.text_input(key=f"{prefix}_title").input("修改后的标题")
    at2.text_area(key=f"{prefix}_content").input("修改后的正文")
    at2.button(key=f"{prefix}_save").click().run()
    assert not at2.exception
    updated = articles.get_article(article_id)
    assert updated["title"] == "修改后的标题"
    assert updated["content"] == "修改后的正文"


def test_writing_blank_title_rejected():
    at = _page_app("writing")
    at.run()
    at.button(key="fmh_art_new_0_save").click().run()
    assert not at.exception
    assert articles.count_articles() == 0
    assert any("标题" in e.value for e in at.error)


def test_content_view_and_delete():
    article_id = articles.create_article("待管理文章", content="可查看的正文")
    at = _page_app("content")
    at.run()
    at.button(key=f"view_article_{article_id}").click().run()
    assert not at.exception
    assert any("可查看的正文" in m.value for m in at.markdown)

    at.button(key=f"delete_article_{article_id}").click().run()
    assert articles.get_article(article_id) is not None
    at.button(key=f"confirm_delete_article_{article_id}").click().run()
    assert not at.exception
    assert articles.get_article(article_id) is None
    assert any("已删除" in s.value for s in at.success)


def test_hotspots_create_edit_delete():
    at = _page_app("hotspots")
    at.run()
    at.text_input(key="fmh_new_hs_title").input("美联储议息会议")
    at.text_input(key="fmh_new_hs_url").input("https://example.com/news/1")
    at.text_input(key="fmh_new_hs_published").input("2026-12-20 08:30")
    at.text_area(key="fmh_new_hs_summary").input("维持利率不变")
    at.button(key="fmh_new_hs_submit").click().run()
    assert not at.exception
    rows = hotspots.list_hotspots()
    assert len(rows) == 1
    hotspot = rows[0]
    assert hotspot["title"] == "美联储议息会议"
    assert hotspot["source_url"] == "https://example.com/news/1"
    assert hotspot["published_at"] == "2026-12-20 08:30"
    assert hotspot["summary"] == "维持利率不变"

    hotspot_id = hotspot["id"]
    at.text_area(key=f"hs_summary_{hotspot_id}").input("更新后的摘要")
    at.button(key=f"hs_save_{hotspot_id}").click().run()
    assert not at.exception
    assert hotspots.get_hotspot(hotspot_id)["summary"] == "更新后的摘要"

    at.button(key=f"delete_hotspot_{hotspot_id}").click().run()
    assert hotspots.get_hotspot(hotspot_id) is not None
    at.button(key=f"confirm_delete_hotspot_{hotspot_id}").click().run()
    assert not at.exception
    assert hotspots.get_hotspot(hotspot_id) is None


def test_hotspots_reject_invalid_url():
    at = _page_app("hotspots")
    at.run()
    at.text_input(key="fmh_new_hs_title").input("坏链接热点")
    at.text_input(key="fmh_new_hs_url").input("javascript:alert(1)")
    at.button(key="fmh_new_hs_submit").click().run()
    assert hotspots.count_hotspots() == 0
    assert any("http" in e.value for e in at.error)


def test_settings_save_base_url_and_model():
    at = _page_app("settings")
    at.run()
    at.text_input(key="fmh_set_base_url").input("https://custom.example/v1/")
    at.text_input(key="fmh_set_model").input("claude-test-model")
    at.button(key="fmh_set_save").click().run()
    assert not at.exception
    assert settings_repo.get_setting(settings_repo.KEY_API_BASE_URL) == "https://custom.example"
    assert settings_repo.get_setting(settings_repo.KEY_API_MODEL) == "claude-test-model"
    assert any("已保存" in s.value for s in at.success)

    at2 = _page_app("settings")
    at2.run()
    at2.text_input(key="fmh_set_base_url").input("not-a-url")
    at2.button(key="fmh_set_save").click().run()
    assert any("http" in e.value for e in at2.error)
    assert settings_repo.get_setting(settings_repo.KEY_API_BASE_URL) == "https://custom.example"
