"""第二阶段稳定性：无 Key 启动、API 失败、搜索失败、上传错误、中文内容、页面刷新、重启持久化、备份恢复。

全部在隔离目录运行，不访问真实数据库、Keychain 或付费服务。
"""

from __future__ import annotations

import csv
import io

import pytest
from streamlit.testing.v1 import AppTest

from finance_workbench import config, db
from finance_workbench.models import hot_topics_repo, materials_repo, relations_repo
from finance_workbench.services import (
    article_ai_analysis,
    backup_service,
    content_safety,
    material_storage,
    radar_service,
    research_library_service,
)
from finance_workbench.services.source_adapters import SourceAdapterError

pytestmark = pytest.mark.usefixtures("fcp_workspace")

BODY = "国产存储芯片厂商扩产，HBM 供不应求，资本开支持续上行。" * 20


class _FailingClient:
    model = "fake"
    provider_name = "测试"

    def complete(self, prompt, *, system=None, max_tokens=1024):
        raise RuntimeError("upstream 502 bad gateway")


class _BrokenFeed:
    supports_web_search = False

    def __init__(self, source):
        self.source = source

    def is_configured(self):
        return True, ""

    def fetch_latest(self, *, limit=30):
        raise SourceAdapterError("连接超时")

    def search(self, query, *, days=None, limit=10):
        raise SourceAdapterError("连接超时")


def test_app_starts_without_any_api_key(monkeypatch):
    from finance_workbench.services import today_service

    monkeypatch.setattr(today_service, "needs_auto_refresh", lambda now=None: False)
    at = AppTest.from_file(str(config.PROJECT_ROOT / "app.py"), default_timeout=30)
    at.run()
    assert not at.exception
    assert at.title[0].value == "今日选题"


def test_api_failure_keeps_original_text_and_records_error():
    art = material_storage.save_pasted_material(title="存储芯片周期", content=BODY)
    before = materials_repo.get_material(art["id"])["content"]
    outcome = article_ai_analysis.analyze_article(art["id"], client=_FailingClient())
    assert outcome.status == "failed" and "502" in outcome.error
    assert materials_repo.get_material(art["id"])["content"] == before
    rec = materials_repo.list_article_analyses(art["id"])[0]
    assert rec["status"] == "failed" and rec["error_message"]


def test_search_and_refresh_failure_reported_without_crash():
    res = radar_service.refresh_feeds(adapter_factory=_BrokenFeed)
    assert res.new == 0 and res.errors and "连接超时" in res.errors[0][1]
    res = radar_service.search_hotspots("机器人", adapter_factory=_BrokenFeed)
    assert res.found == 0 and res.errors


@pytest.mark.parametrize(
    "name,data,expect",
    [
        ("病毒.exe", b"MZ", "不支持"),
        ("空文件.txt", b"", "为空"),
        ("假文档.docx", b"not a zip", "docx"),
        ("超大.txt", b"a" * (content_safety.MAX_UPLOAD_BYTES + 1), "MB"),
    ],
)
def test_upload_errors_are_rejected_with_clear_message(name, data, expect):
    with pytest.raises(content_safety.UploadValidationError) as exc:
        content_safety.validate_upload(name, len(data), head=data[:8])
    assert expect in str(exc.value)


def test_chinese_content_round_trip_search_and_export():
    art = material_storage.save_pasted_material(
        title="「国产替代」新阶段：半导体设备订单观察", content=BODY, industry="半导体", keywords=["国产替代", "半导体设备"],
    )
    rows, total = materials_repo.list_articles(keyword="国产替代")
    assert total == 1 and rows[0]["keywords"] == ["国产替代", "半导体设备"]
    md = research_library_service.export_article_markdown(art["id"])
    assert "「国产替代」新阶段" in md
    raw = research_library_service.export_library_csv(rows)
    assert raw.startswith("\ufeff".encode("utf-8"))
    parsed = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    assert any("半导体设备订单观察" in v for v in parsed[0].values())


def test_page_refresh_keeps_data_and_does_not_duplicate():
    radar_service.add_manual_hotspot(title="央行降准 0.5 个百分点", url="https://example.com/rrr")
    for _ in range(3):
        at = AppTest.from_string("from finance_workbench.ui.pages import radar\nradar.render()\n", default_timeout=30)
        at.run()
        assert not at.exception
        at.run()
        assert not at.exception
    assert hot_topics_repo.list_hot_topics()[1] == 1


def test_restart_persists_topics_articles_relations():
    tid, _, _ = radar_service.add_manual_hotspot(title="HBM 价格上涨", url="https://example.com/hbm")
    art = material_storage.save_pasted_material(title="HBM 研究", content=BODY)
    relations_repo.link_topic_article(tid, art["id"], note="同一主题")
    hot_topics_repo.set_favorite([tid])
    assert db.init_db() is None  # 再次启动：幂等，不触发迁移备份
    assert hot_topics_repo.get_hot_topic(tid)["is_favorite"] == 1
    assert materials_repo.get_material(art["id"])["content"].startswith("国产存储芯片")
    assert relations_repo.articles_for_topic(tid)[0]["relation_note"] == "同一主题"


def test_backup_and_restore_keeps_safety_copy_and_rejects_bad_paths():
    tid, _, _ = radar_service.add_manual_hotspot(title="备份前的热点", url="https://example.com/b1")
    backup = backup_service.create_backup("manual")
    radar_service.add_manual_hotspot(title="备份后新增的热点", url="https://example.com/b2")
    assert hot_topics_repo.list_hot_topics()[1] == 2

    assert backup_service.verify_backup(backup.name)["counts"]["hot_topics"] == 1
    safety = backup_service.restore_backup(backup.name)
    rows, total = hot_topics_repo.list_hot_topics()
    assert total == 1 and rows[0]["id"] == tid
    assert safety is not None and safety.exists()
    assert {b.name for b in backup_service.list_backups()} >= {backup.name, safety.name}

    for bad in ("../workbench.db", "/etc/passwd", "missing.db"):
        with pytest.raises(backup_service.BackupError):
            backup_service.restore_backup(bad)
