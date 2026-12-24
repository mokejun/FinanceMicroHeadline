# Finance Creator Pro 开发实施计划（DEVELOPMENT_PLAN）

> 文档版本：v4.0  
> 制定日期：2026-12-23（2026-12-24 更新至第四阶段完整交付）  
> 工程原则：小步快跑、增量演进、模块解耦、每步必测、绝不破坏原有功能与数据。

---

## 一、总体演进路线图（4 个阶段）

| 阶段 | 阶段主题 | 核心交付物 | 状态 |
| :--- | :--- | :--- | :--- |
| **原基线** | FinanceMicroHeadline v0.1–v0.3 | 10 页面 Streamlit 工作台、RSS/网页热点采集、智能选题评分、资料研究、公司研究、微头条初版创作、101 项测试 | 已完成（受保护基线） |
| **第一阶段** | **多模型 AI 底座 + 核心 Schema + 个人偏好与本地素材库** | 项目规范体系、全量备份、可插拔 AI Provider Manager（五大协议 Adapter + Keychain/0600 密钥安全 + 重试与备用模型 + 任务路由 + 用量费用审计）、独立 AI 模型管理页、13 张核心 SQLite 表初始化、个人写作偏好读写与注入、文章素材本地文件系统存储、全量回归与新增测试 | 已完成 |
| **第二阶段** | **财经热点雷达升级 + 爆款文章研究中心** | 15 个可编辑行业分类、发布时间优先的时间筛选、信息源适配器（RSS / 网页 / 博查 / Tavily / Brave）、热点 AI 分析、文章导入与搜索、A–G 拆解与写作方法总结、研究资料库、个人写作知识库、研究关联、备份恢复 | 已完成（见 4.3） |
| **第三阶段** | **五体裁 AI 写作中心 + 观点引擎 + 事实核查与质量诊断 + Prompt 管理** | 独立 AI 写作工作台、五体裁差异化策略、观点引擎（7项提炼+5方向+7维评分）、三类素材整合、A/B/C多版本对比合并、标题与开头优化、14项优化器、12项财经事实核查、8维质量诊断、风格学习、作品管理（TXT/DOCX导出）、Prompt版本化管理 | 已完成（见 5.3） |
| **第四阶段（已完成）** | **AI文章质量诊断、原创性风险检测与发布前审核中心** | 9维100分制五体裁动态质量诊断引擎、15项财经事实核查与7态声明提取、观点独立性/信息增量/产业链深度/标题开头/AI腔黑名单/本地5库7维原创风险/财经逻辑谬误/共情价值专项诊断、15项定向优化器、逐段Diff对比恢复合并、A-E共25项发布前审核与四类人工签批、规则导入导出重置、个人质量偏好持续学习 | **已完成（见 6.3）** |

---

## 二、第一阶段工程实施详细计划（14 项任务）

### 阶段一模块划分与执行顺序

1. **任务 1：项目全面检查**
   - 梳理现有 Streamlit UI、Services、Models、SQLite 21 张表与 101 个测试用例。
   - 确认所有 `claude_client` 与 `ai_json.call_json` 调用点，设计零破坏兼容桥接方案。
2. **任务 2：备份项目和重要数据**
   - 使用 SQLite Online Backup API 备份 `data/workbench.db` 并执行 `PRAGMA integrity_check`。
   - 建立完整源码快照至 `backups/`，并在 `~/.config/finance_micro_headline/` 下备份本地 `0600` 密钥文件。
3. **任务 3：建立 `PROJECT_SPEC.md`**
   - 固化长期产品定位、多模型架构、六大业务模块、13 张核心表与安全合规红线。
4. **任务 4：建立 `DEVELOPMENT_PLAN.md`**
   - 明确四阶段路线图、第一阶段模块边界、依赖策略与验收清单。
5. **任务 5：建立 `CHANGELOG.md`**
   - 记录基线状态及每次模块新增/修改的文件、功能与验证情况。
6. **任务 6：建立 `TEST_REPORT.md`**
   - 记录升级前基线测试数据，随每个模块开发实时追加真实测试记录。
7. **任务 7：实现统一 AI Provider Manager**
   - 新增统一脱敏日志模块 `finance_workbench/logging_utils.py`。
   - 新增安全凭证管理模块 `finance_workbench/services/secret_store.py`（优先 macOS Keychain，自动回退 `0600` 本地安全文件，提供脱敏掩码函数 `mask_secret`）。
   - 新增协议适配器包 `finance_workbench/services/ai_adapters/`：
     - `base.py`：统一 `ChatRequest`、`ChatResponse`、`TokenUsage`、`ProviderAdapter` 抽象接口。
     - `openai_adapter.py`：支持 OpenAI 官方与 `openai_compatible` 接口。
     - `anthropic_adapter.py`：支持 Anthropic 官方与兼容网关接口。
     - `gemini_adapter.py`：支持 Google Gemini `generateContent` 接口。
     - `custom_adapter.py`：支持自定义 HTTP JSON 接口。
   - 新增统一管理器 `finance_workbench/services/ai_provider_manager.py`：封装服务商/模型选择、任务级模型路由、失败指数退避重试、主备模型自动切换、`ai_usage_logs` Token 与可靠费用统计。
8. **任务 8：实现多个 AI 服务商的配置和切换**
   - 新增仓储模块 `finance_workbench/models/ai_provider_repo.py`（操作 `ai_providers`、`ai_models`、`ai_usage_logs` 及任务路由配置）。
   - 自动将原有 `settings` 表中的旧版 API 配置平滑同步为一个初始兼容服务商条目（不丢失也不覆盖旧配置）。
   - 新增独立 UI 页面 `finance_workbench/ui/pages/ai_models.py`（「AI 模型管理」）：支持服务商增删改、模型管理、默认/备用模型切换、五大创作任务模型分配、Token/费用与历史调用日志看板。
9. **任务 9：实现模型连接测试**
   - 在 `AIProviderManager.test_model_connection()` 中对任意协议模型发起极简真实连通性探测，更新 `ai_models.is_verified`、`last_tested_at`、`last_test_ok`、`last_test_message`、`last_latency_ms`。
   - 严格执行准入规则：**未通过连接测试（`is_verified = 0`）的模型不可显示为可用，不可选为默认/备用/任务路由模型**；当关键连接参数（如 Base URL、协议、模型名、API Key）变更时自动重置验证状态并要求重新测试。
10. **任务 10：实现本地 SQLite 数据库初始化**
    - 在 `finance_workbench/db.py` 中新增 `FCP_PHASE1_SCHEMA`，完整创建规划的 **13 张核心数据表**（含主键、外键、索引、时间戳与外键约束支持），升级前自动备份现有数据库，保留原有全部 21 张表和数据不变。
11. **任务 11：实现个人写作偏好保存和读取**
    - 新增仓储 `finance_workbench/models/preferences_repo.py` 与服务 `finance_workbench/services/preference_service.py`（操作 `writing_preferences`、`writing_examples`、`revision_records`）。
    - 支持多套或当前激活的账号定位与个人写作偏好 CRUD，并提供 `build_preference_prompt_block()` 自动在 `writing_service` 微头条创作/改写时可选注入个人风格偏好。
    - 在新增的「知识库与素材」页面（`finance_workbench/ui/pages/knowledge.py`）提供直观的个人写作偏好保存、读取、编辑与写作案例管理界面。
12. **任务 12：实现文章素材的本地存储**
    - 新增服务 `finance_workbench/services/material_storage.py` 与仓储 `finance_workbench/models/materials_repo.py`（操作本地 `data/materials/` 目录与 `research_articles` 表）。
    - 支持文本粘贴、公开链接导入、上传 `.txt` 及 `.docx`（使用 Python 标准库 `zipfile` + `xml.etree.ElementTree` 解析 `.docx` 正文，零额外重型依赖，同时保留原始 `.docx` 文件副本！），计算 SHA-256 摘要，本地持久化保存原始文件与解析后正文，支持检索、读取、导出与二次确认删除。
    - 在「知识库与素材」页面提供完整的文章素材本地上传、保存、预览与筛选功能。
13. **任务 13：保证原有项目功能正常运行**
    - 桥接 `claude_client.get_configured_client()` 与 `ai_json.call_json(purpose=...)`：当新 `AIProviderManager` 存在已验证通过的默认/任务路由模型时自动通过新架构调度；若尚未在新界面配置已验证模型，则无缝兼容回退至原有 `settings` / 环境变量配置，确保所有既有业务流程与 101 项既有测试 100% 兼容。
    - 启动真实 Streamlit Headless 服务验证页面加载与无报错运行。
14. **任务 14：完成测试并输出报告**
    - 编写覆盖所有新增模块（多协议 Adapter、Provider Manager 重试/主备切换/Token 计费、密钥脱敏与存储、13 张 SQLite 新表与迁移备份、写作偏好读写注入、本地 TXT/DOCX 素材存储、新 UI 页面 AppTest）的自动化测试套件。
    - 运行全量 `pytest`，将真实结果完整写入 `TEST_REPORT.md` 与 `CHANGELOG.md`。

---

## 三、第三方依赖控制策略

遵循「不擅自引入不必要依赖」规范：
- **HTTP 多协议请求**：直接复用项目已安装的 `requests>=2.28` 与 `anthropic>=0.40`，无需额外安装 `openai` 或 `google-genai` 重型 SDK 即可原生精准适配五大协议并避免依赖冲突。
- **macOS Keychain 访问**：通过 Python 标准库 `subprocess` 调用 macOS 原生 `/usr/bin/security` 命令，零第三方 C 扩展依赖；若系统钥匙串锁定或受限，自动无感回退至 `0600` 本地安全配置文件。
- **DOCX 文档解析**：使用 Python 标准库 `zipfile` + `xml.etree.ElementTree` 原生读取 OOXML `word/document.xml` 段落文本并保存原始 `.docx` 文件，零新增包即可稳定工作。
- 因此，**第一阶段无需新增任何付费服务或破坏现有虚拟环境的第三方包**。

---

## 四、第二阶段：财经热点雷达 + 爆款文章研究中心

### 4.1 第二阶段开工前检查结论（2026-12-23）

| 检查项 | 结论 |
| :--- | :--- |
| 自动化测试 | 116 passed / 1 skipped |
| 数据库 | `PRAGMA integrity_check` = ok；原有 30 条新闻、4 个选题、6 个服务商配置完好 |
| AI 底座 | Provider Manager 可用；迁移来的模型尚未通过连接测试，AI 调用走原有配置兼容通道（可用） |
| 需处理的问题 | ① 原 `news_items` 与新 `hot_topics` 两套热点数据并存；② `hot_topics` / `research_articles` / `article_analysis` 缺少收藏、已读、状态、Prompt 版本等字段；③ 任务路由缺少新闻解读、文章结构分析、写作方法总结；④ 未配置任何搜索 API；⑤ 上传缺少大小校验；⑥ 无数据库恢复功能；⑦ 新旧两个"热点雷达"命名冲突 |

处理原则：`hot_topics` 作为新雷达主表，原新闻可一键导入（保留 `news_item_id` 关联）；原采集页改名"新闻采集（原热点雷达）"保留；表结构变更只增列/增表，迁移前自动备份。

### 4.2 模块顺序（每个模块完成后：检查代码 → 运行测试 → 修复 → 更新记录）

1. 热点雷达数据库与后端：`FCP_PHASE2_SCHEMA`（安全增列 + 新表 `industry_categories`、`topic_analysis`、`topic_article_relations`、`research_tags`、`user_feedback`、`article_search_results`、`source_fetch_logs`），`hot_topics_repo`，`radar_service`
2. 热点雷达前端：财经热点雷达列表、热点详情与 AI 分析页，统一分页/空状态/错误状态
3. 搜索信息源适配器：`source_adapters`（RSS、网页热榜、博查/Tavily/Brave 搜索 API、手动导入），信息源配置页
4. 热点 AI 分析：新闻解读（事件+事实核查）→ 热点分析（价值+创作角度），公司名防编造校验，版本化保存
5. 文章手动导入：粘贴 / 标题+链接 / TXT / DOCX，大小与类型校验，正文缺失如实标注
6. 文章自动搜索与正文获取：搜索结果表与正文抓取分离，搜索结果可无正文保存
7. 爆款文章 AI 拆解：结构分析（A–G）→ 写作方法总结（5.4），原文复用片段检测，多版本不覆盖正文
8. 研究资料库：检索、筛选、收藏、全文、分析历史、重新分析、删除、导出
9. 个人写作知识库：账号定位、优秀案例、偏好、分析反馈
10. 热点与文章关联：关联关系、行业/公司/关键词标签、备注、相关文章推荐（本地规则）
11. 数据库备份与恢复、导航分组与"规划中"标识
12. 全面测试与修复、文档更新

### 4.3 完成情况（2026-12-23）

| 模块 | 状态 | 说明 |
| :--- | :--- | :--- |
| 1 热点雷达数据库与后端 | 已完成 | 7 张新表 + 6 张表安全增列，迁移前自动备份 |
| 2 热点雷达前端 | 已完成 | 雷达列表、详情与 AI 分析页 |
| 3 搜索信息源适配器 | 已完成（需用户配置 Key） | 搜索 API 默认停用；未配置时搜索只在已订阅源中本地筛选，页面会明确说明 |
| 4 热点 AI 分析 | 已完成（需可用模型） | 无可用模型时按钮禁用并提示 |
| 5 文章手动导入 | 已完成 | |
| 6 文章自动搜索与正文获取 | 已完成（需用户配置 Key） | 不配置 Key 时不提供结果，也不生成模拟结果 |
| 7 爆款文章 AI 拆解 | 已完成（需可用模型） | |
| 8 研究资料库 | 已完成 | |
| 9 个人写作知识库 | 已完成 | |
| 10 热点与文章关联 | 已完成 | 推荐基于本地规则（行业、关键词、标题相似度），不调用 AI |
| 11 备份恢复与导航 | 已完成 | |
| 12 全面测试与文档 | 已完成 | 200 passed / 1 skipped，详见 `TEST_REPORT.md` |

遗留事项：

1. 真实 AI 模型、真实搜索 API 的端到端效果未验证（未配置 / 不擅自付费调用）。
2. 已有信息源"划水摸鱼"是综合热榜，内容大多不是财经，迁移时被默认归类为"财经媒体公开资讯"，建议用户在信息源配置中修改分类或停用。
3. 发布时间未知的条目按采集时间排序，所以在"最新"中可能排在有发布时间的条目前面（页面已标注"发布时间未知"）。
4. 第三阶段：AI 写作中心、文章诊断中心（当前标注"规划中"）。

---

## 五、第三阶段：AI 智能写作中心、观点引擎、事实核查与质量诊断

### 5.1 第三阶段开工前检查结论（2026-12-24）

| 检查项 | 现状结论 | 对第三阶段影响与处理策略 |
| :--- | :--- | :--- |
| 1. 自动化测试基线 | 全量 `200 passed, 1 skipped`（`FMH_LIVE_TEST=1` 付费拨测按规跳过） | 基线完好；所有新增代码每模块必跑回归 |
| 2. AI Provider Manager | 支持五大协议、Keychain/0600 脱敏存储、重试与备用模型降级、连接测试准入及兼容通道 | 完好；需扩展 `opinion_analysis`（观点分析）、`title_optimization`（标题优化）、`fact_check_assist`（事实核查辅助）三类任务路由 |
| 3. 热点雷达 & 爆款研究中心 | `hot_topics`、`topic_analysis`、`industry_categories`（15类可扩展）、`research_articles`、`article_analysis`、`topic_article_relations` 均已正常工作 | 可直接作为写作中心的事实素材、观点启发素材与方法参考来源 |
| 4. 个人写作知识库 | `writing_preferences`、`writing_examples`、`revision_records`、`user_feedback` 已建立 | 需补充面向作品的 10 类结构化 `writing_feedback` 与按当前主题动态筛选注入（不无差别塞入全部历史文章，不静默篡改全局偏好） |
| 5. 数据库结构与历史数据 | 真实库 `data/workbench.db` 完整性 `ok`，含 30 条 `news_items`、4 个 `topic_candidates`、6 个服务商；`writing_projects` 与 `generated_articles` 为第一阶段基础列 | 优先无损扩展 `writing_projects` 与 `generated_articles` 列，新增 `writing_sessions`、`writing_materials`、`writing_opinions`、`article_outlines`、`article_versions`、`article_titles`、`article_diagnostics`、`fact_check_records`、`writing_feedback`、`writing_task_logs`、`prompt_templates`、`prompt_template_versions`；迁移前自动在线备份 |
| 6. Prompt 机制 | 当前仅从 `prompts/*.md` 静态文件读取 | 升级为数据库版本化管理 + 磁盘内置模板双轨机制，支持界面在线编辑、启停、查看历史版本与回滚，兼容原有 `prompts.render_prompt` 调用 |
| 7. 文章保存与文件导出 | 原有 `writing_drafts` / `articles` 保留；已有 DOCX 导入解析但缺少 DOCX 导出 | 使用 Python 标准库 `zipfile` 生成标准 OOXML `.docx` 文档与 UTF-8 `.txt` 导出，零新增重型依赖 |
| 8. 前端导航结构 | 原有 12 页与第二阶段 10 页均正常；`planned_writing`、`planned_diagnosis`、`factcheck` 当前处于「规划中」分组 | 将「AI 写作工作台」「文章质量诊断」「财经事实核查」「作品管理中心」「Prompt 管理」上线为正式可用页面；「运营复盘（规划中）」继续留在「规划中」分组（第四阶段） |

### 5.2 第三阶段模块实施与测试顺序

1. **数据库安全迁移、仓储层与 AI 任务路由扩展**：`FCP_PHASE3_SCHEMA` + `FCP_PHASE3_COLUMNS`、`models/writing_studio_repo.py`、`models/prompts_repo.py`、`ai_provider_repo.py` 路由扩展，编写迁移与仓储单元测试。
2. **Prompt 管理系统底层与 12 套专业提示词模板**：`prompts/p3_*.md` + `services/prompt_manager.py` + `services/prompts.py` 数据库优先加载与版本回溯，编写 Prompt 管理测试。
3. **创作素材整合模块**：`services/material_integrator.py`，自动/手动聚合热点、新闻原文、热点 AI 分析、爆款拆解、相关研究文章、产业链与上市公司公开资料、个人知识库，严格区分「事实素材」「观点素材」「写作案例（仅学方法禁抄内容）」。
4. **观点引擎**：`services/opinion_engine.py`，实现 7 项深度观点提炼、至少 5 个差异化观点方向生成、7 维加权评分（独立性20%/事实20%/信息增量20%/逻辑15%/共鸣10%/产业价值10%/讨论5%，含逐项理由，声明仅供内部辅助判断），支持用户选择与自定义编辑确认。
5. **文章大纲生成与确认模块**：`services/outline_engine.py`，按五大体裁生成针对性结构/大纲，支持用户增删改确认后再进入正文生成。
6. **微头条与深度文章分阶段生成 + 多版本对比**：`services/article_generator.py`，四类微头条（观点型/热点解读型/共情型/产业链型）独立策略与反套路约束、A/B/C 三版本差异化生成与 7 维对比合并、财经深度文章（大纲驱动/全文/续写/局部重写/长文分段上下文控制）、任务日志与中断恢复。
7. **标题与开头优化 + 14 项 AI 文章优化器**：`services/title_opening_optimizer.py`（至少 5 类标题 + 反标题党夸大校验 + 至少 3 类切入开头）与 `services/article_optimizer.py`（14 项单项优化 + 自定义要求，保留修改前后对照与新版本，绝不覆盖原稿）。
8. **财经事实核查 + 文章质量诊断**：`services/fact_check_service.py`（12 项核查、4 类状态标注、上市公司防编造与投资合规词扫描、明确提示无实时核查能力）与 `services/article_diagnosis_service.py`（8 维加权评分、无可靠来源时事实准确性分数封顶、反 AI 腔与原创性检测）。
9. **个人写作风格学习 + 作品管理中心（含 TXT/DOCX 导出）**：`services/style_learning_service.py`（10 类反馈入库、按主题动态相关性注入、不擅自覆盖全局配置）与 `services/works_export_service.py`（草稿/已完成/已发布/收藏筛选、TXT 与标准库 OOXML DOCX 导出、删除影响范围提示且不删关联热点与研究文章）。
10. **前端工作台与专题页面开发**：`ai_writing.py`（非聊天式分步工作台）、`article_diagnosis.py`、`factcheck.py`、`works_center.py`、`prompt_manager.py`，以及 `knowledge.py` / `radar_detail.py` 快捷联动。
11. **六大实际创作验收测试、稳定性全量回归与文档更新**：完成测试一至测试六自动化验收、真实 Streamlit 服务进程检查，更新 4 份既有文档并新增 `PHASE3_FEATURES.md`、`WRITING_ENGINE_GUIDE.md`、`PROMPT_MANAGEMENT_GUIDE.md`、`ARTICLE_QUALITY_GUIDE.md`。

### 5.3 第三阶段完成情况（2026-12-24）

| 模块序号 | 模块名称 | 状态 | 验证与交付说明 |
| :--- | :--- | :--- | :--- |
| 1 | 数据库安全迁移、仓储层与 6 类 AI 任务路由 | **已完成** | 新增 12 张表 + 2 张表增量补列，升级前自动热备份，56 张表 `PRAGMA integrity_check = ok` |
| 2 | Prompt 管理系统与 12 套专业提示词 | **已完成** | 支持界面编辑保存新版本、启停、历史版本回滚、重置内置模板 |
| 3 | 创作素材整合（事实/观点/案例三隔离） | **已完成** | 自动关联热点、研究文章、产业链与公司卡片、个人案例，优秀案例禁抄原文 |
| 4 | 观点引擎（7项提炼 + 5方向 + 7维评分） | **已完成** | 正文生成前强制提炼独立观点，支持用户编辑确认 |
| 5 | 文章大纲生成与确认 | **已完成** | 支持五体裁结构生成与人工增删改章节 |
| 6 | 微头条引擎 + A/B/C 多版本对比合并 | **已完成** | 三种鲜明风格并行生成、7 维对比、择优合并、指定段落重写、保护手动修改稿 |
| 7 | 财经深度文章生成引擎 | **已完成** | 支持大纲驱动、全文、超长文分段生成、续写、指定章节重写 |
| 8 | 标题（5+）与开头（3+）优化 + 14项优化器 | **已完成** | 含反标题党/无依据数字/编造经历规则拦截，优化保留修改前后完整版本 |
| 9 | 12 项财经事实核查 | **已完成** | 四状态标注 + 股票代码/订单业绩/荐股承诺确定性护栏 + 明确非实时核查提示 |
| 10 | 8 维文章质量诊断 | **已完成** | 无可靠来源或有待核实项自动封顶事实准确性分数，联动反 AI 腔与 15 字原创检查 |
| 11 | 个人写作风格学习闭环 | **已完成** | 10 类反馈沉淀 + 按主题动态相关性注入 + 显式确认后才合并全局偏好 |
| 12 | 作品管理中心（含 TXT/DOCX 导出） | **已完成** | 多状态流转、多维检索、UTF-8 TXT 与标准库 OOXML DOCX 导出、两步确认删除保关联源 |
| 13 | 前端页面、全量验收测试与文档 | **已完成** | 全量自动化测试 `229 passed, 1 skipped`，六大创作验收全部通过，8 份文档齐备 |

---

## 六、第四阶段：AI文章质量诊断、原创性风险检测与发布前审核中心

### 6.1 第四阶段开工前检查结论（2026-12-24）

| 检查项 | 现状结论 | 第四阶段扩展与保护策略 |
| :--- | :--- | :--- |
| 1. 现有文档与测试基线 | 已审阅全部 9 份既有文档；全量测试 `229 passed, 1 skipped` | 严禁推倒重建或破坏第三阶段写作流程，所有修改增量兼容 |
| 2. 数据库与历史文章 | `data/workbench.db` 完整性 `ok`（56 张表，30 条新闻、4 个候选选题、6 个服务商完好） | 升级前自动执行 `reason="fcp_phase4"` 在线备份；保留 `article_diagnostics`，优先扩展 `fact_check_records` 与 `generated_articles` 列，新增 11 张质量管理核心表 |
| 3. 事实核查与质量评分 | 第三阶段已有 12 项事实核查与固定 8 维评分 | 扩展为 15 项事实核查 + `fact_claims` 7 态声明提取 + 多源冲突检测；升级为 9 维 100 分制五体裁可调动态权重体系与可信度评估 |
| 4. 原创性、逻辑、AI腔与发布审核 | 第三阶段仅有 15 字基础检测与简单套话列表，无逐段 Diff、无发布前审核与规则中心 | 新建 5 类本地资料库 7 维原创风险检查、6 类财经逻辑谬误检查、带单次容忍与个人黑名单的 AI 腔诊断、四大里程碑逐段 Diff 对比恢复合并、A~E 共 25 项发布前审核与规则/偏好中心 |
| 5. AI 任务路由与无 Key 降级 | 已有 6 类创作任务路由与 Prompt 版本管理 | 新增 `logic_analysis`、`originality_risk_analysis`、`expression_optimization` 任务路由及 13 套 `p4_*` 版本化 Prompt；所有模块构建确定性规则离线引擎确保无 API Key 时 100% 可用 |

### 6.2 严格按十八步顺序执行记录与完成情况（2026-12-24）

| 步骤 | 模块任务 | 状态 | 交付与测试验证 |
| :--- | :--- | :--- | :--- |
| 第一~二步 | 检查前三阶段功能，制定第四阶段数据模型与开发计划 | **已完成** | 完成 12 项既有能力盘点与零破坏增量扩展架构设计 |
| 第三~四步 | 统一质量诊断引擎 + 9维100分制五体裁动态综合评分与可信度系统 | **已完成** | `quality_diagnosis_engine.py`、`quality_scoring_service.py`、`test_phase4_foundation_and_scoring.py` 通过 |
| 第五步 | 财经事实核查中心（15项检查 + 独立 `fact_claims` 7态核验 + 防幻觉URL拦截） | **已完成** | `fact_check_service.py`、`test_phase4_fact_check.py` 通过 |
| 第六~八步 | 观点独立性（去新闻背景留存测试）+ 信息增量（术语空转识别）+ 产业链专项诊断（10项+主营核验） | **已完成** | `deep_content_checks.py`、`test_phase4_opinion_infogain_chain.py` 通过 |
| 第九~十步 | 标题（10项+5标题）与开头（6项+3开头）诊断 + AI腔检查（个人黑名单+一键替换） | **已完成** | `title_style_checks.py`、`test_phase4_title_and_style.py` 通过 |
| 第十一~十三步 | 原创性风险检查（5本地库+7维）+ 逻辑与可读性（6类财经谬误）+ 共情诊断 | **已完成** | `originality_check_service.py`、`logic_empathy_checks.py`、`test_phase4_originality_logic_empathy.py` 通过 |
| 第十四~十五步 | 文章优化中心（15项动作+8模式保原稿）+ 修改前后逐段 Diff 版本对比恢复合并 | **已完成** | `article_optimizer_service.py`、`version_diff_service.py`、`test_phase4_optimizer_diff_prepublish.py` 通过 |
| 第十六~十七步 | 发布前审核中心（A-E共25项+三级结论+四人工状态）+ 诊断规则配置与个人质量偏好学习 | **已完成** | `pre_publish_service.py`、`quality_preference_service.py`、16大前端功能视图与 `test_phase4_ui.py` 通过 |
| 第十八步 | 八大真实场景验收测试、系统稳定性回归与 9 份文档交付 | **已完成** | `test_phase4_acceptance.py` 8大场景全通，全量测试零失败，更新4份文档+新增5份专题指南 |

