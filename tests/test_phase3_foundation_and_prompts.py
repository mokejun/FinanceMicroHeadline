"""第三阶段模块一：数据库安全迁移、核心仓储、AI 任务路由扩展与独立 Prompt 管理系统测试。"""

from __future__ import annotations

import sqlite3

import pytest

from finance_workbench import db
from finance_workbench.models import ai_provider_repo, hot_topics_repo, materials_repo, prompts_repo, writing_studio_repo
from finance_workbench.services import ai_provider_manager, material_storage, prompts

pytestmark = pytest.mark.usefixtures("fcp_workspace")


def test_phase3_migration_from_phase2_db_creates_backup_and_preserves_data(tmp_path):
    """从已有数据的第二阶段数据库平滑升级到第三阶段：自动生成 fcp_phase3 备份且不丢失旧数据。"""
    p2_db = tmp_path / "phase2_existing.db"
    conn = sqlite3.connect(p2_db)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        db.PHASE1_SCHEMA + db.PHASE2_SCHEMA + db.PHASE3_SCHEMA + db.FCP_PHASE1_SCHEMA + db.FCP_PHASE2_SCHEMA
    )
    db._apply_fcp_phase2(conn)
    db._seed_defaults(conn)
    db._seed_fcp_phase2(conn)
    now = db.now_str()
    conn.execute(
        "INSERT INTO writing_projects (title, status, created_at, updated_at) VALUES ('原有第一阶段立项', 'planned', ?, ?)",
        (now, now),
    )
    conn.execute(
        "INSERT INTO generated_articles (title, content, word_count, created_at, updated_at) VALUES ('原有生成稿', '旧正文内容', 5, ?, ?)",
        (now, now),
    )
    conn.commit()
    conn.close()

    backup = db.init_db(p2_db)
    assert backup is not None and "fcp_phase3" in backup.name and backup.exists()
    with db.connect(p2_db) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for table in db.FCP_PHASE3_TABLES:
            assert c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        proj_cols = db.table_columns(c, "writing_projects")
        art_cols = db.table_columns(c, "generated_articles")
        assert {"article_type", "industry", "selected_opinion_id", "current_stage"} <= proj_cols
        assert {"variant_key", "publish_status", "latest_version_no", "quality_score"} <= art_cols
        assert c.execute("SELECT title FROM writing_projects").fetchone()[0] == "原有第一阶段立项"
        assert c.execute("SELECT content FROM generated_articles").fetchone()[0] == "旧正文内容"
    # 幂等：二次初始化不再生成备份
    assert db.init_db(p2_db) is None


def test_ai_task_routing_supports_all_six_phase3_model_roles():
    """验证观点分析、微头条、深度文章、标题优化、质量诊断、事实核查辅助六类模型路由与父级回退。"""
    for required in (
        "opinion_analysis",
        "micro_headline_writing",
        "deep_article_writing",
        "title_optimization",
        "article_quality_check",
        "fact_check_assist",
    ):
        assert required in ai_provider_repo.TASK_TYPES

    pid = ai_provider_repo.create_provider(
        name="测试路由服务商", protocol="openai_compatible", base_url="https://api.example.com/v1", api_key="sk-test123456"
    )
    mid_write = ai_provider_repo.create_model(provider_id=pid, model_name="writer-pro")
    mid_opinion = ai_provider_repo.create_model(provider_id=pid, model_name="thinker-pro")
    ai_provider_repo.record_model_test_result(mid_write, ok=True, message="ok", latency_ms=20)
    ai_provider_repo.record_model_test_result(mid_opinion, ok=True, message="ok", latency_ms=25)
    ai_provider_repo.set_default_model(mid_write)
    ai_provider_repo.set_task_route("micro_headline_writing", mid_write)

    mgr = ai_provider_manager.AIProviderManager()
    # 未单独给 title_optimization 设路由时，自动沿用父级 micro_headline_writing 模型
    primary, _, task_type = mgr.resolve_models_for_task("title_generation")
    assert task_type == "title_optimization"
    assert primary is not None and primary["model_name"] == "writer-pro"

    # 单独给 opinion_analysis 绑定 thinker-pro 后，opinion_extraction 走专属模型且备用回退到默认模型
    ai_provider_repo.set_task_route("opinion_analysis", mid_opinion)
    op_primary, op_fallback, op_task = mgr.resolve_models_for_task("opinion_extraction")
    assert op_task == "opinion_analysis"
    assert op_primary["model_name"] == "thinker-pro"
    assert op_fallback is not None and op_fallback["model_name"] == "writer-pro"


def test_prompt_management_builtin_seed_edit_version_rollback_and_render():
    """验证 12 套第三阶段 Prompt 自动入库、在线调整无需改代码、保留历史版本与一键回滚。"""
    p3_list = prompts_repo.list_templates(phase3_only=True)
    names = {t["name"] for t in p3_list}
    expected = {
        "p3_hotspot_understanding",
        "p3_material_synthesis",
        "p3_opinion_extraction",
        "p3_opinion_scoring",
        "p3_article_outline",
        "p3_micro_headline_write",
        "p3_deep_article_write",
        "p3_title_generation",
        "p3_opening_generation",
        "p3_article_optimizer",
        "p3_fact_check",
        "p3_article_diagnosis",
    }
    assert expected <= names

    orig_ver = prompts.prompt_version("p3_title_generation")
    assert orig_ver == "fcp3-title-gen-v1"

    updated = prompts_repo.update_template(
        "p3_title_generation",
        content="自定义标题模板：主题={{current_title}}，观点={{core_viewpoint}}",
        version_tag="custom-title-v2",
        change_note="收紧标题风格约束",
    )
    assert updated["version_no"] == 2
    assert prompts.prompt_version("p3_title_generation") == "custom-title-v2"
    rendered = prompts.render_prompt("p3_title_generation", {"current_title": "光模块季报", "core_viewpoint": "分化加剧"})
    assert rendered == "自定义标题模板：主题=光模块季报，观点=分化加剧"

    versions = prompts_repo.list_versions("p3_title_generation")
    assert len(versions) == 2
    v1_id = next(v["id"] for v in versions if v["version_no"] == 1)
    rolled = prompts_repo.rollback_to_version("p3_title_generation", v1_id)
    assert rolled["version_no"] == 3
    assert "必须覆盖的五类标题" in prompts.load_prompt("p3_title_generation")

    # 再次执行 init_db 不会覆盖用户已经调整过的 Prompt
    custom2 = prompts_repo.update_template("p3_title_generation", content="持久化自定义版本 {{current_title}}", version_tag="keep-me")
    db.init_db()
    assert prompts.load_prompt("p3_title_generation") == "持久化自定义版本 {{current_title}}"
    assert custom2["version_no"] == 4


def test_writing_studio_repo_versions_never_overwrite_and_delete_preserves_sources():
    """验证创作项目、版本历史不可覆盖、恢复生成新版本，且删除作品绝不删除关联热点与研究文章。"""
    tid, _ = hot_topics_repo.create_hot_topic(title="存储晶圆合约价上调", industries=["存储芯片"])
    ra = material_storage.save_pasted_material(title="存储周期研报摘录", content="HBM 产能紧张带动原厂议价能力提升。" * 10)

    proj = writing_studio_repo.create_project(
        title="存储涨价潮谁真正受益",
        article_type="chain_micro",
        industry="存储芯片",
        hot_topic_id=tid,
        related_article_ids=[ra["id"]],
    )
    art = writing_studio_repo.create_generated_article(
        project_id=proj["id"],
        article_type="chain_micro",
        industry="存储芯片",
        hot_topic_id=tid,
        related_article_ids=[ra["id"]],
        title="初稿标题",
        content="第一版正文内容",
        core_viewpoint="上游原厂优先受益，模组厂需看库存成本",
    )
    assert art["version_no"] == 1

    art_v2 = writing_studio_repo.append_article_version(
        art["id"],
        title="人工润色标题",
        content="人工修改后的第二版正文内容",
        change_type="user_edit",
        mark_manual=True,
    )
    assert art_v2["version_no"] == 2 and art_v2["is_manual_edited"] is True
    versions = writing_studio_repo.list_article_versions(art["id"])
    assert [v["version_no"] for v in versions] == [2, 1]
    assert versions[0]["before_content"] == "第一版正文内容"
    assert versions[1]["content"] == "第一版正文内容"

    impact = writing_studio_repo.get_article_delete_impact(art["id"])
    assert impact["versions_count"] == 2
    assert impact["preserves_hot_topic_id"] == tid
    assert impact["preserves_research_article_ids"] == [ra["id"]]

    assert writing_studio_repo.delete_generated_article(art["id"]) is True
    assert writing_studio_repo.get_generated_article(art["id"]) is None
    # 关联热点和研究资料库文章完好保留
    assert hot_topics_repo.get_hot_topic(tid) is not None
    assert materials_repo.get_material(ra["id"]) is not None
