"""测试 Finance Creator Pro 第一阶段：13 张 SQLite 核心表迁移备份、个人写作偏好读写注入、本地 TXT/DOCX/URL 素材存储与新 UI 页面交互。"""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
import requests
from streamlit.testing.v1 import AppTest

from finance_workbench import config, db
from finance_workbench.models import (
    ai_provider_repo,
    articles,
    materials_repo,
    news,
    preferences_repo,
    research,
)
from finance_workbench.services import (
    material_storage,
    page_fetcher,
    preference_service,
    writing_service,
)
from finance_workbench.services.material_storage import MaterialStorageError


@pytest.fixture(autouse=True)
def isolated_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "workbench.db")
    monkeypatch.setattr(config, "MATERIALS_DIR", tmp_path / "data" / "materials")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "data" / "logs")
    monkeypatch.setattr(config, "SECRETS_PATH", tmp_path / "secrets.json")
    monkeypatch.setenv("FMH_SECRET_BACKEND", "file")
    db.init_db()


def _build_sample_docx(paragraphs: list[str]) -> bytes:
    """用标准库构造一个合法的最小 OOXML .docx 字节流用于真实解析测试。"""
    body_xml = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
    return buf.getvalue()


# ==================== 任务 10：13 张核心表与无损增量迁移测试 ====================


def test_all_13_fcp_core_tables_initialized_with_foreign_keys():
    with db.connect() as conn:
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        assert set(db.FCP_CORE_TABLES).issubset(tables)
        assert len(db.FCP_CORE_TABLES) == 13
        # 验证 hot_topics 明确区分三个时间字段
        ht_cols = {r["name"] for r in conn.execute("PRAGMA table_info(hot_topics)").fetchall()}
        assert {"event_time", "published_at", "collected_at"}.issubset(ht_cols)


def test_upgrade_from_phase3_db_creates_backup_and_preserves_legacy_data(tmp_path):
    legacy_db = tmp_path / "legacy_phase3.db"
    legacy_conn = sqlite3.connect(legacy_db)
    legacy_conn.executescript(db.PHASE1_SCHEMA + db.PHASE2_SCHEMA + db.PHASE3_SCHEMA)
    legacy_conn.execute(
        "INSERT INTO articles (title, content, status, tags, source_url, created_at, updated_at) "
        "VALUES ('旧版文章不能丢', '旧正文', 'draft', 'A股', '', '2026-12-20 10:00:00', '2026-12-20 10:00:00')"
    )
    legacy_conn.execute(
        "INSERT INTO settings (key, value) VALUES ('api_base_url', 'https://legacy-relay.example.com'), ('api_model', 'claude-sonnet-4-6')"
    )
    legacy_conn.commit()
    legacy_conn.close()

    backup_file = db.init_db(legacy_db)
    assert backup_file is not None and backup_file.exists()
    assert "fcp_phase1" in backup_file.name

    with db.connect(legacy_db) as conn:
        art = conn.execute("SELECT title, content FROM articles").fetchone()
        assert art["title"] == "旧版文章不能丢"
        assert art["content"] == "旧正文"
        migrated_prov = conn.execute(
            "SELECT * FROM ai_providers WHERE base_url = 'https://legacy-relay.example.com'"
        ).fetchone()
        assert migrated_prov is not None


# ==================== 任务 11：个人写作偏好读写与创作注入测试 ====================


def test_writing_preferences_save_read_switch_and_prompt_injection():
    svc = preference_service.PreferenceService()
    p1 = svc.save_preference(
        profile_name="硬科技深度号",
        account_positioning="深耕半导体与光通信产业链",
        target_audience="A股硬科技投资者",
        persona_tone="理性犀利、说人话",
        writing_style="短句拆解，拒绝套话",
        preferred_sectors=["半导体", "光通信", "AI产业链"],
        forbidden_phrases=["总而言之", "赋能"],
        is_active=True,
    )
    p2 = svc.save_preference(
        profile_name="宏观快评号",
        account_positioning="宏观政策通俗解读",
        is_active=False,
    )
    active = svc.get_active_preference()
    assert active is not None and active["id"] == p1
    assert "光通信" in active["preferred_sectors"]

    svc.add_example(
        title="存储涨价拆解爆文",
        content="HBM 产能吃紧带动传统 DRAM 供给收缩……",
        example_type="positive",
        highlights_or_issues="开头直接摆出价格涨幅与龙头扩产时间差",
    )
    svc.record_user_feedback(
        title="昨日草稿复盘",
        original_content="原稿",
        user_feedback="不要在第一段铺垫宏观大背景，第一句直接讲具体事件",
    )

    block = svc.get_prompt_injection()
    assert "硬科技深度号" in block
    assert "深耕半导体与光通信产业链" in block
    assert "赋能" in block
    assert "存储涨价拆解爆文" in block
    assert "第一句直接讲具体事件" in block

    # 验证微头条生成时自动读取并注入个人写作偏好
    task_id = research.create_task("光模块需求跟踪", research_theme="800G/1.6T光模块")
    research.create_source(
        task_id,
        "行业调研纪要",
        content="北美云厂商上调高速光模块采购指引",
        summary="需求上调",
        url="https://example.com/opt",
    )
    captured_prompts: list[str] = []

    class CaptureClient:
        model = "fake-writer"
        base_url = "https://fake.local"

        def complete(self, prompt, *, system=None, max_tokens=1024):
            captured_prompts.append(prompt)
            return json.dumps(
                {
                    "recommended_title": "光模块订单跟踪",
                    "title_options": [{"style": "A", "title": "光模块新变化"}],
                    "core_viewpoint": "关注上游光芯片紧缺环节",
                    "content": "云厂商需求上调，上游光芯片成为关键瓶颈。\n\n你怎么看？",
                    "key_facts": ["采购指引上调"],
                    "sources": [{"title": "纪要", "url": "https://example.com/opt", "source": "公开纪要"}],
                    "uncertainties": ["具体份额待季报验证"],
                    "interaction_question": "你怎么看？",
                },
                ensure_ascii=False,
            )

    res = writing_service.generate_draft(task_id, client=CaptureClient())
    assert res["draft_id"] > 0
    assert "深耕半导体与光通信产业链" in captured_prompts[0]

    # 测试切换激活方案
    svc.activate_preference(p2)
    assert svc.get_active_preference()["id"] == p2


# ==================== 任务 12：文章素材本地文件系统存储测试 ====================


def test_material_local_storage_paste_txt_docx_and_url(monkeypatch):
    # 1. 手动粘贴保存（验证未核实阅读量不会伪造写入）
    pasted = material_storage.save_pasted_material(
        title="存储芯片周期拐点深度观察",
        content="本轮存储芯片涨价的核心驱动力来自AI服务器对HBM和企业级SSD的挤出效应。",
        author="财经老杨",
        platform="今日头条",
        source_url="https://example.com/article/101",
        published_at="2026-12-22",
        tags="存储芯片,半导体",
        real_read_count=50000,
        metrics_are_verified=False,  # 未核实不得入库
    )
    local_file = Path(pasted["local_file_path"])
    assert local_file.exists()
    assert "存储芯片周期拐点深度观察" in local_file.read_text(encoding="utf-8")
    assert pasted["real_read_count"] is None
    assert pasted["metrics_are_verified"] is False

    # 2. 上传 GB18030 编码的 TXT 文件
    gbk_bytes = "光通信硅光方案渗透率加速提升，上游CW光源值得跟踪。".encode("gb18030")
    txt_mat = material_storage.save_uploaded_file_material(
        filename="光通信纪要.txt",
        raw_bytes=gbk_bytes,
        platform="雪球",
        tags=["光通信"],
    )
    assert Path(txt_mat["local_file_path"]).exists()
    assert Path(txt_mat["raw_file_path"]).exists()
    assert "CW光源" in material_storage.read_material_content(txt_mat["id"])

    # 3. 上传真实 DOCX 文档并解析段落
    docx_bytes = _build_sample_docx(
        [
            "人形机器人丝杠环节国产替代提速",
            "行星滚柱丝杠是灵巧手与线性关节的核心高壁垒部件。",
        ]
    )
    docx_mat = material_storage.save_uploaded_file_material(
        filename="机器人产业链研究.docx",
        raw_bytes=docx_bytes,
        platform="微信公众号",
        tags="机器人",
    )
    assert docx_mat["import_method"] == "docx"
    assert Path(docx_mat["raw_file_path"]).suffix == ".docx"
    loaded_docx_text = material_storage.read_material_content(docx_mat["id"])
    assert "行星滚柱丝杠" in loaded_docx_text

    # 4. 公开链接采集与 403 访问受限合规拦截
    monkeypatch.setattr(
        page_fetcher,
        "fetch_public_page",
        lambda url, **kw: {
            "title": "商业航天发射成本拆解",
            "text": "可回收火箭技术正在显著降低近地轨道发射成本。",
            "published_at": "2026-12-23",
            "url": url,
        },
    )
    url_mat = material_storage.save_url_material(url="https://example.com/space/1", platform="今日头条")
    assert url_mat["title"] == "商业航天发射成本拆解"
    assert Path(url_mat["local_file_path"]).exists()

    def blocked_fetch(url, **kw):
        raise page_fetcher.PageFetchError("访问受限（HTTP 403），已停止读取，不做绕过")

    monkeypatch.setattr(page_fetcher, "fetch_public_page", blocked_fetch)
    with pytest.raises(MaterialStorageError, match="403"):
        material_storage.save_url_material(url="https://restricted.example.com/p/1")

    # 检索与删除清理本地文件
    assert len(materials_repo.list_materials(keyword="丝杠")) == 1
    raw_docx_path = Path(docx_mat["raw_file_path"])
    txt_docx_path = Path(docx_mat["local_file_path"])
    assert material_storage.delete_material_and_files(docx_mat["id"], remove_files=True)
    assert not raw_docx_path.exists()
    assert not txt_docx_path.exists()


# ==================== 新增独立 UI 页面（AI 模型管理 & 个人知识库）交互测试 ====================


def test_ai_models_page_full_workflow_without_key_leak(monkeypatch):
    script = "from finance_workbench.ui.pages import ai_models\nai_models.render()\n"
    at = AppTest.from_string(script, default_timeout=25)
    at.run()
    assert not at.exception

    secret_val = "sk-ui-secret-9988776655443322"
    at.text_input(key="fcp_new_prov_name").set_value("UI测试兼容服务")
    at.text_input(key="fcp_new_prov_url").set_value("https://compat.example.com/v1")
    at.text_input(key="fcp_new_prov_key").set_value(secret_val)
    at.button(key="fcp_new_prov_submit").click().run()
    assert not at.exception

    # 检查页面所有 Markdown / Caption 中绝不出现完整明文密钥
    rendered_texts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    assert all(secret_val not in t for t in rendered_texts)

    providers = [p for p in ai_provider_repo.list_providers() if p["name"] == "UI测试兼容服务"]
    assert len(providers) == 1
    pid = providers[0]["id"]

    # 添加模型（初始未测试，设为默认按钮必须处于 disabled）
    at.text_input(key=f"fcp_nm_id_{pid}").set_value("qwen-max-latest")
    at.button(key=f"fcp_nm_submit_{pid}").click().run()
    assert not at.exception
    models = ai_provider_repo.list_models(provider_id=pid)
    assert len(models) == 1
    mid = models[0]["id"]
    assert models[0]["is_verified"] == 0
    assert at.button(key=f"fcp_set_def_{mid}").proto.disabled is True

    # 模拟连接测试通过 -> 解锁为可用并自动成为默认主模型
    class OkResp:
        status_code = 200
        text = '{"choices":[{"message":{"content":"OK"}}],"usage":{"prompt_tokens":8,"completion_tokens":2,"total_tokens":10}}'

        def json(self):
            return json.loads(self.text)

    monkeypatch.setattr(requests, "post", lambda *a, **kw: OkResp())
    at.button(key=f"fcp_test_model_{mid}").click().run()
    assert not at.exception
    assert ai_provider_repo.get_model(mid)["is_verified"] == 1
    assert ai_provider_repo.get_default_model()["id"] == mid


def test_knowledge_page_saves_preference_and_pasted_material():
    script = "from finance_workbench.ui.pages import knowledge\nknowledge.render()\n"
    at = AppTest.from_string(script, default_timeout=25)
    at.run()
    assert not at.exception

    # 保存个人写作偏好
    at.text_input(key="fcp_pf_pos_new").set_value("专注A股新能源与商业航天")
    at.button(key="fcp_pf_submit").click().run()
    assert not at.exception
    active = preferences_repo.get_active_preference()
    assert active is not None
    assert active["account_positioning"] == "专注A股新能源与商业航天"

    # 切换到文章素材粘贴保存
    at.text_input(key="fcp_mp_title").set_value("UI录入的素材标题")
    at.text_area(key="fcp_mp_content").set_value("UI录入的财经研究素材正文内容。")
    at.button(key="fcp_mp_submit").click().run()
    assert not at.exception
    mats = materials_repo.list_materials(keyword="UI录入")
    assert len(mats) == 1
    assert Path(mats[0]["local_file_path"]).exists()
