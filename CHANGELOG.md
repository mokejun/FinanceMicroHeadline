# Finance Creator Pro 变更日志（CHANGELOG）

本文件如实记录项目从 `FinanceMicroHeadline` 升级为 `Finance Creator Pro` 过程中的每一次代码与架构修改。

---

## [v4.5.1] - 2026-12-25（进化卡按体裁分轨：微头条和文章各用各的写法）

- 进化卡新增「微头条轨」和「文章轨」（表 `writing_evolution_playbooks` 新增 `track_mode`、`article_rules_json`、`article_rhythm_guide`、`article_measured_stats_json`，只增不删）：提炼时微头条和文章分开选样本、分开做节奏实测统计、分别提炼规则和节奏指南；某一体裁完整样本不足 2 篇时该轨留空，不让模型凭空编造。
- 注入按体裁区分：一键出稿和微头条体裁（观点型、资讯型、共鸣型、产业链型）只带微头条轨；深度文章及文章优化等非微头条体裁只带文章轨；某一轨为空则该体裁不注入。Gemini 主编复核按稿件体裁取对应轨。
- 旧版混合卡（`track_mode='mixed'`）保持原行为：微头条与文章共用同一套内容，已生效的 v1 不受影响，页面上有提示。
- 提示词 `p5_viral_evolution` 升级到 v2（按体裁分别输出 `micro` / `article`，新增规则类别「结构层次」）；提炼结果无有效规则时自动重试一次。
- 「爆款进化 → AI 进化规则卡」审核页：分「微头条写法」「文章写法」两栏，可分别勾选、微调规则和节奏指南；生效提示词预览同时显示两个体裁实际注入的内容。

---

## [v4.5.0] - 2026-12-25（新增「爆款进化」：采集头条财经高赞微头条与文章 + AI 半自动审核写法进化）

- 新增 `services/toutiao_viral_service.py` 与表 `toutiao_viral_posts`：使用本地无痕无头 Chrome（独立临时目录、零登录、零账号风险）同时采集今日头条 PC「财经频道推荐流」与「当天在榜财经热点讨论流」，拿回真实的作者昵称与认证、阅读、点赞、收藏（文章返回真实收藏数；微头条接口固定返回 0，界面如实展示为 `—`）、评论及正文，并过滤娱乐豪门八卦与极端恐吓标题党；顺带自动补齐热榜纯标题话题的新闻导语正文。应用运行时后台每 4 小时自动补充一次。
- 新增 `services/viral_learning_service.py`、提示词 `prompts/p5_viral_evolution.md` 与表 `writing_evolution_playbooks`：对高互动样本做本地实测节奏统计（首段字数中位数、单段字数中位数、短段占比、设问占比）与 AI 跨篇提炼，生成可版本化管理的《高赞写法进化卡》，内置连续 12 字原文防照抄守卫与反面标题党隔离清单。
- 采用「半自动审核进化」机制：AI 新提炼的进化卡默认保存为 `draft`（待审核），不会自动改写你的出稿提示词；只有你在界面勾选/微调并点「保存并采纳生效」后，才会注入 `writing_strategies.build_dynamic_style_context`（观点提炼、微头条写稿、自动优化）和 `editor_review_service`（Gemini 主编复核润色），且可随时暂停或切回历史版本。
- 修复 `services/material_integrator.py` 对爆文研究库字段名（`do_not_copy` / `info_we_can_add` / `industry_chain_addition`）的读取不一致问题；支持把同行高赞内容一键归档进「爆文研究库」（真实核验指标 `metrics_are_verified=True`）。
- 每日创作导航新增第 4 项「爆款进化」（`ui/pages/viral_learning.py`），包含「同行高赞榜」（按综合互动/点赞/收藏/评论/阅读/互动率排序、子领域与体裁筛选、展开看全文与 AI 单篇拆解）与「AI 进化规则卡」审核台；「今日选题 → 头条财经热度」新增跳转入口。

---

## [v4.4.0] - 2026-12-25（今日选题接入今日头条热榜）

- 新增 `services/toutiao_hot_service.py` 和表 `toutiao_hot_snapshots`：抓取今日头条公开热榜（无需登录），每次抓取的 50 条全部留快照。只保留政策、市场和民生钱包类财经话题，按关键词分到社保医保养老、收入就业、物价油价、楼市房贷、股市基金、存款理财消费、宏观政策、国际财经等子领域；企业和人物动态（如高管卸任、企业融资）过滤掉，过滤结果可在页面上查看。
- 抓取时机：点「刷新」或打开今日选题自动刷新时抓一次；应用开着时后台每小时抓一次。
- 今日选题：正在热榜上的财经话题排在最前，组内按热度高低；标注热度和趋势（升温/降温/新上榜/已下榜）。热榜话题能对上已采集的新闻时挂到那条新闻上（有原文）；对不上的单独列出并标「只有标题，无原文」，同一事件有新闻原文时优先显示原文那条。
- 今日选题新增「头条财经热度」页：现在在榜的财经话题，以及近 7/14/30 天各子领域的上榜话题数和峰值热度合计（每个话题按峰值只算一次）。
- 一键出稿：热榜话题自动提示从读者的钱包、工作和生活成本切入；只有标题的热榜话题不再尝试抓取（话题页是前端渲染的，抓不到正文），直接提示本稿只基于标题、发布前务必自己核对事实。
- 热度值是头条给出的话题热度，不是单篇文章的阅读量，界面只按原值展示，不做换算。

---

## [v4.3.0] - 2026-12-25（一键出稿增加「主编复核润色」：换一个模型挑毛病再润色）

- 新增任务路由「主编复核润色模型」（`editor_review`）和 `services/editor_review_service.py`：一键出稿在自动修复之后，用另一个模型按头条优质观点 7 问打分（满分 7）、给出总评和问题清单，并在不改事实的前提下去模板化润色。未分配该模型时跳过这一步。
- 分配的主编模型调用失败（如免费额度用完返回 429）时，依次换同一服务商下其他可用模型；不会退回写稿模型自己复核自己。
- 润色稿本地校验，不通过就不采用、保留原稿，但复核意见照常显示：新增原稿和素材里都没有的数字（含“上百亿”“七成”这类中文数量词）、夹杂英文、用词过激、篇幅变化超过 25%、第一人称观点被改没或对冲说法明显增多。采用时追加新版本，原稿保留在历史版本里；采用后再跑一次事实核查生成待确认事项。
- 新增提示词 `prompts/p5_editor_review.md`；一键出稿页显示主编复核结果（分数、总评、问题、是否采用及原因）。
- `ai_adapters/gemini_adapter.py`：带 `thinkingConfig` 时收到任何 400 都去掉该参数重试（gemini-3.5-flash-lite 拒绝时只返回笼统的 “invalid argument”）。
- 路由调整：写稿与表达优化改回默认模型（DeepSeek），Gemini 只用于主编复核润色，省免费额度。

---

## [v4.2.0] - 2026-12-25（每日创作按今日头条「优质观点」标准重写）

### 写作规则（参照《老张的写作秘籍》三集）
- `writing_strategies.py` 观点型微头条策略、`prompts/p3_micro_headline_write.md`：第一段用第一人称直接亮观点（不再先写新闻背景）；新闻事实交代不超过三成；点出反对的主流看法以保证可讨论；至少两个各有实质论据的分论点、两种论证方式；层层递进；结尾往前推一步；禁止序号式对称排列和虚构亲身经历。
- `prompts/p3_opinion_extraction.md`：观点须通过“同意/不同意测试”，核心判断写成“很多人认为……，我认为……”；加字数硬限制，避免输出被截断。
- `prompts/p3_opinion_scoring.md` + `opinion_engine.py`：可讨论性权重 5% → 15%（信息增量 20% → 15%，产业研究价值 10% → 5%），正确的废话独立性和讨论空间不超过 50 分。

### 观点自检与自动修复
- 新增 `services/opinion_checks.py`：规则检查个人表达、开头亮观点、观点浓度（按句粗估）、序号式排列、总结式结尾、对冲说法密度和夹杂英文，结果显示在一键出稿页。
- 一键出稿（观点型）：自动修复只处理缺出处的句子和观点自检未过的项，不再按 AI 腔/逻辑检查改写（实测会把稿子改长 35%—68%、立场被大量对冲稀释）；修复后若篇幅膨胀超过 30%、对冲说法明显增加或原本达标的项被改坏，自动恢复初稿，修复版保留在历史版本中。
- `prompts/p4_article_optimization.md`：守住第一人称观点；只改问题句、篇幅不超过原稿 115%、不堆学术式对冲、不在首段集中下定义。

### 修复
- `ai_adapters/openai_adapter.py`：DeepSeek 默认关闭 thinking（推理 token 计入输出上限，曾导致观点生成 JSON 截断甚至为空，一键出稿的观点步骤每次都失败）；接口不认该参数时自动去掉重试。
- `fact_check_service.py`：数字核对前统一同义单位与千分位（如“万公吨”与“万吨”），不再把原文已有的数字误报为“素材未覆盖”。

### 同期其他改动
- 新增 `services/quick_draft_jobs.py`：一键出稿改为后台线程执行（同一时间只跑一篇），切换页面不再中断生成，回到页面可看到进度和结果。
- 主线连贯性：`today_service.is_roundup_topic()` 识别“隔夜要闻/早报”类拼盘热点并排到后面；`page_fetcher.py` 优先提取正文容器并去掉门户导航与 APP 推广尾巴；观点、写稿、改稿提示词加单主线铁律，避免把多条无关简讯拼成一篇。
- `ai_adapters/gemini_adapter.py`：默认 `thinkingBudget: 0`，模型拒绝时去掉重试；`ai_provider_repo.py` 补 `expression_optimize` → 表达优化模型路由。
- 一键出稿结果显示实际写稿模型；主模型限额或连接异常回退到备用模型时明确提示。

---

## [v4.1.0] - 2026-12-25（每日三步主线：今日选题 → 一键出稿 → 定稿发布）

### 新闻源与过滤
- 新增 `services/finance_filter.py`：入库前按行业分类与财经关键词过滤，非财经条目不再进入热点库（刷新结果会显示过滤条数）；`radar_service.archive_non_finance_topics()` 只归档、不删除已入库的非财经条目，用户手动添加的不处理。
- 新增新浪财经滚动 JSON 适配器（`sina_finance_roll`），并通过 `sources_repo.ensure_recommended_sources()` 一次性补充中新网财经 RSS 与新浪财经滚动两个公开源（用户之后删除或停用不会被加回）。

### 主线三页
- `services/today_service.py` + `ui/pages/today.py`（默认首页）：距上次刷新超过 2 小时则打开即自动刷新；按本地规则排序（政策/宏观、产业动向靠前，券商评级简讯靠后），合并不同媒体对同一事件的重复标题；可按需让 AI 给出写作角度。排序不代表任何平台推荐数据。
- `services/quick_draft_service.py` + `ui/pages/quick_draft.py`：一次串联建项目、取原文、整理素材、确定观点、写初稿、事实核查、AI 腔与逻辑检查、自动修复和定稿复核；各步骤失败相互隔离，初稿始终保留为版本 1，只展示成稿和最多 5 条需作者确认的事项。目前只支持微头条体裁。
- `ui/pages/finalize.py`：改稿另存新版本、复制全文、版本对照与恢复、手动标记待发布/已发布/暂缓（不自动发布）。
- `ui/nav.py`：导航收为「每日创作」3 页 + 「设置」3 页，其余页面全部保留并归入「高级工具」。

### 修复
- `services/article_optimizer_service.py`：代码传入的占位符名与 `prompts/p4_article_optimization.md` 不一致（模型收不到原标题、优化模式等），且解析的输出字段（`optimized_*`）与模板要求的（`revised_*`）不一致，导致 AI 定向优化一直退回到几乎不改动的规则版本。现已对齐占位符、兼容两套输出字段、`max_tokens` 提高到 8000，并返回 `ai_applied` / `manual_confirm` / `error_message`。
- `tests/conftest.py`：测试启动时把日志目录指向临时目录，测试不再写入真实 `data/logs/app.log`。

---

## [v4.0.0-phase4] - 2026-12-24（第四阶段：AI文章质量诊断、原创性风险检测与发布前审核中心）

### 0. 开发前全面检查
- 完整审阅 `PROJECT_SPEC.md`、`DEVELOPMENT_PLAN.md`、`CHANGELOG.md`、`TEST_REPORT.md`、`PHASE2_FEATURES.md`、`PHASE3_FEATURES.md`、`WRITING_ENGINE_GUIDE.md`、`PROMPT_MANAGEMENT_GUIDE.md`、`ARTICLE_QUALITY_GUIDE.md` 及第一至三阶段 12 大功能模块与 SQLite 数据状态，确认零破坏扩展路径。

### 1. 数据库安全增量迁移与仓储扩展
- `finance_workbench/db.py`：新增 `FCP_PHASE4_SCHEMA`（11 张新表：`article_quality_reports`、`quality_score_details`、`fact_claims`、`originality_check_records`、`similarity_matches`、`logic_check_records`、`expression_check_records`、`pre_publish_reviews`、`article_optimization_records`、`quality_rule_configs`、`quality_rule_history`、`quality_feedback_records`，连同无损扩列的 `fact_check_records` 构成 12 张核心质量管理表）与 `FCP_PHASE4_COLUMNS` / `FCP_PHASE4_INDEXES`；升级前自动执行 `reason="fcp_phase4"` 在线备份，不触碰用户 `settings` 与历史文章。
- 新增 `finance_workbench/models/quality_repo.py`：实现五体裁默认规则种子初始化、规则启停/导入导出/恢复出厂默认与修改历史记录、全系列诊断报告历史追加保存（绝不覆盖历史记录）、5 大来源文章无损桥接建档及版本回退。
- 扩展 `finance_workbench/models/writing_studio_repo.py`：新增人工发布审核状态 `pending_publish`（待发布）、`on_hold`（暂缓发布）、`abandoned`（已放弃），扩展级联清理同时严格保护 `hot_topics` 与 `research_articles`。

### 2. AI 任务路由扩展与 13 套独立版本化诊断 Prompt
- `finance_workbench/models/ai_provider_repo.py`：新增 `logic_analysis`（逻辑分析模型）、`originality_risk_analysis`（原创性风险分析模型）、`expression_optimization`（表达优化模型）任务路由及回退链。
- `finance_workbench/models/prompts_repo.py` & `prompts/p4_*.md`：新增并注册 13 套第四阶段独立版本化 Prompt（`QUALITY_SCORE_PROMPT`、`FACT_CHECK_PROMPT`、`OPINION_CHECK_PROMPT`、`INFORMATION_GAIN_PROMPT`、`INDUSTRY_CHAIN_CHECK_PROMPT`、`TITLE_REVIEW_PROMPT`、`OPENING_REVIEW_PROMPT`、`AI_STYLE_CHECK_PROMPT`、`ORIGINALITY_RISK_PROMPT`、`LOGIC_CHECK_PROMPT`、`EMPATHY_CHECK_PROMPT`、`PRE_PUBLISH_REVIEW_PROMPT`、`ARTICLE_OPTIMIZATION_PROMPT`）。

### 3. 十五大质量诊断、核查、优化、对比与审核后端模块
- `services/quality_scoring_service.py`：确定性文本规则检查器 + 9 维 100 分制五体裁动态加权评分引擎 + 无源/冲突事实准确性硬性封顶（`<=58%` / `<=52%` / `<=74%`）+ 评分可信度与非平台推荐声明。
- `services/fact_check_service.py`：升级 15 项财经事实检查 + `fact_claims` 独立声明提取与 7 类核查状态 + 多源数值冲突并列提示 + 上市公司代码正反向核验 + URL 白名单防幻觉编造 + 可选合法公开搜索与非实时核查诚实声明（兼容保留第三阶段 `run_fact_check`）。
- `services/deep_content_checks.py`：观点独立性诊断（含剥离新闻背景留存测试与 3 个新观点方向）、信息增量诊断（浅层财经术语空转识别）、产业链分析专项诊断（10 项传导检查 + 上市公司主营业务关联核验）。
- `services/title_style_checks.py`：标题（10 项检查 + 当前标题评分 + 5 个反标题党优化标题）与开头（6 项检查 + 3 类替代开头）诊断；AI 腔与模板化表达检查（10 项检查 + 单次出现容忍 + 个人 AI 黑名单 + 一键替换生成新版本 + 非 AI 生成概率鉴定声明）。
- `services/originality_check_service.py`：覆盖 5 类本地资料库（导入优秀文章、研究文章、历史发布作品、知识库案例、同项目其他版本）及可选公开搜索的 7 维相似风险检查，强制标注本地比对范围边界。
- `services/logic_empathy_checks.py`：逻辑与可读性诊断（含 6 类财经常见因果谬误与段落重写示范）及共情与读者价值诊断（反焦虑制造、反空洞鸡汤、非确定性读者心理声明）。
- `services/quality_diagnosis_engine.py`：统一文章质量诊断调度引擎，支持完整诊断与单项诊断、单模块异常隔离及无 API Key 全离线自动降级。
- `services/article_optimizer_service.py` & `services/version_diff_service.py`：15 项优化动作 + 8 种修复模式（保护原稿并生成新版本）；四大里程碑版本定位、逐段增删改不变与行内字符 Diff、旧版本恢复与跨版本段落合并。
- `services/pre_publish_service.py` & `services/quality_preference_service.py`：A~E 五大类共 25 项发布前审核清单、重大阻断项置顶、三级审核结论与四类人工签批（绝不自动外发）；个人质量偏好学习汇总、开关控制与显式确认权重微调。

### 4. 前端 16 大功能视图与全入口打通
- 新增与升级：`ui/quality_article_picker.py`、`ui/pages/article_diagnosis.py`（10 子视图统一诊断中心）、`ui/pages/factcheck.py`、`ui/pages/quality_optimize_diff.py`、`ui/pages/pre_publish_review.py`、`ui/pages/quality_rules.py`，并在 `ai_writing.py`、`works_center.py`、`article_detail.py`、`content.py` 打通快捷送检与送审入口；全程遵循最新 Streamlit `width="stretch"` 规范。

### 5. 全量测试与文档交付
- 新增 8 个第四阶段专项、UI 与八大场景真实测试模块（27 项综合测试），全量自动化测试 **`259 passed, 1 skipped, 0 failed`**。
- 更新 `PROJECT_SPEC.md`、`DEVELOPMENT_PLAN.md`、`CHANGELOG.md`、`TEST_REPORT.md`；新增 `PHASE4_FEATURES.md`、`QUALITY_REVIEW_GUIDE.md`、`FACT_CHECK_GUIDE.md`、`ORIGINALITY_CHECK_GUIDE.md`、`PRE_PUBLISH_GUIDE.md`。

---

## [v3.0.0-phase3] - 2026-12-24（第三阶段：AI 智能写作中心、观点引擎、事实核查与质量诊断）

### 0. 开工前全面检查
- 全量测试 `200 passed, 1 skipped`；真实数据库 `data/workbench.db` 完整性检查 `ok`（原 30 条新闻、4 个候选选题、6 个服务商完好保留）。
- 梳理第一、二阶段实现与第三阶段需求差距（见 `DEVELOPMENT_PLAN.md` 5.1），确立零破坏扩展方案。

### 1. 数据库安全迁移与任务路由扩展
- `finance_workbench/db.py`：新增 `FCP_PHASE3_SCHEMA`（12 张核心表：`writing_sessions`、`writing_materials`、`writing_opinions`、`article_outlines`、`article_versions`、`article_titles`、`article_diagnostics`、`fact_check_records`、`writing_feedback`、`writing_task_logs`、`prompt_templates`、`prompt_template_versions`），并为 `writing_projects` 与 `generated_articles` 安全增量补列（`FCP_PHASE3_COLUMNS`）及索引；升级前自动执行 SQLite 在线热备份。
- `finance_workbench/config.py`：新增可选环境变量 `FMH_DATA_DIR` 与 `FMH_DB_PATH` 覆盖支持（默认指向 `data/workbench.db`，便于隔离验证与测试）。
- `finance_workbench/models/ai_provider_repo.py`：扩展任务级模型路由，补齐第三阶段六大创作任务模型（`opinion_analysis` 观点分析、`micro_headline_writing` 微头条生成、`deep_article_writing` 深度文章、`title_optimization` 标题与开头优化、`article_quality_check` 文章质量诊断、`fact_check_assist` 事实核查辅助）及 `PURPOSE_TO_TASK_TYPE` 映射，支持回退主模型与备用模型降级。
- `finance_workbench/models/writing_studio_repo.py`：封装创作项目、草稿会话、三类素材、观点批次、文章大纲、生成作品、版本对比与手动修改保护、备选标题/开头、事实核查、质量诊断、写作反馈与任务日志全链路仓储读写。

### 2. Prompt 版本化管理系统
- 新增 `finance_workbench/models/prompts_repo.py` 与 `finance_workbench/services/prompt_manager.py`，升级 `finance_workbench/services/prompts.py` 为「SQLite 数据库优先 + 磁盘内置模板兜底」双轨机制，支持在线编辑保存新版本、启停控制、历史版本回滚与重置为内置模板。
- 新增 12 套第三阶段独立分步提示词文件（`prompts/p3_*.md`）：热点理解、素材整合、观点提炼、观点评分、文章大纲、微头条生成、深度文章生成、标题生成、开头生成、文章润色优化、事实核查、文章质量诊断。

### 3. 五体裁写作策略、素材整合与观点引擎
- 新增 `finance_workbench/services/writing_strategies.py`：实现观点型财经微头条、热点新闻解读型微头条、共情型个人观点微头条、产业链分析型微头条、财经深度文章五套独立结构与反套路规则、AI 套话检测器，以及按当前主题相关性动态筛选个人偏好/案例方法/历史反馈的上下文组装器（绝不无差别塞入全部历史文章）。
- 新增 `finance_workbench/services/material_integrator.py`：打通财经热点、新闻原文、热点 AI 分析、爆款文章拆解、相关研究文章、产业链资料、本地上市公司档案与个人知识库，强制区分「事实素材（`fact`）」「观点素材（`opinion`）」「优秀案例（`style_case`，仅学结构技巧、严禁注入全文抄袭）」，外部文本统一清洗并加不可信数据边界包裹。
- 新增 `finance_workbench/services/opinion_engine.py`：在生成正文前先执行 7 项深度观点提炼、生成至少 5 个差异化观点方向，并按 7 维权重（独立性20%/事实依据20%/信息增量20%/逻辑完整性15%/读者共鸣10%/产业研究价值10%/讨论空间5%）辅助评分及输出逐项理由，支持用户选择与自定义编辑确认。

### 4. 分阶段生成引擎、A/B/C 多版本对比、标题开头与 14 项优化器
- 新增 `finance_workbench/services/outline_engine.py` 与 `finance_workbench/services/article_generator.py`：
  - 微头条默认同时生成 A（观点鲜明型）、B（深度分析型）、C（共情表达型）三个切入点真正不同的版本及 7 维横向对比，支持短/中/长及自定义字数、指定段落重写、多版本择优合并，且重新生成时自动跳过用户已手动编辑的版本。
  - 财经深度文章支持大纲先行、直接全文、超 2600 字两阶段分段长文生成、按已有草稿续写、指定章节重写。
- 新增 `finance_workbench/services/title_opening_optimizer.py`：生成至少 5 类备选标题（含防标题党夸大、禁用词及无依据数字校验）与至少 3 类切入开头（含防慢热铺垫与防编造人物故事校验）。
- 新增 `finance_workbench/services/article_optimizer.py`：实现全部 14 项单项优化及自定义优化指令，每次生成新版本并完整保存优化时间、要求、修改前正文、修改后正文与模型信息，绝不覆盖原稿。

### 5. 12 项财经事实核查、8 维质量诊断、风格学习与作品管理中心
- 新增 `finance_workbench/services/fact_check_service.py`：逐项核查 12 类财经事实维度，四类标注（已有来源支持 / 需要进一步核实 / 当前素材无法证明 / 属于分析判断），内置未印证具体数字降级、6 位 A 股代码一致性校验、无出处商业订单/业绩断言拦截、违规收益承诺词拦截，并强制提示「当前无法完成实时事实核查」。
- 新增 `finance_workbench/services/article_diagnosis_service.py`：按 8 维权重执行质量诊断，对缺乏可靠事实来源或存在待核实/高风险项的文章强制执行「事实准确性」分数封顶（`55` / `58` / `72` 分上限）并标注「待核实」，联动 AI 腔扣分与 15 字连续片段原创性检测，声明评分仅为内部辅助指标。
- 新增 `finance_workbench/services/style_learning_service.py`：支持 10 类作品反馈入库、一键沉淀个人优秀案例、动态反哺后续同赛道写作，且更新全局写作偏好必须经用户显式勾选确认（`user_confirmed=True`）。
- 新增 `finance_workbench/services/works_export_service.py`：支持草稿箱/已完成/已发布/收藏与多维筛选检索、全文复制、UTF-8 `.txt` 及纯标准库 OOXML `.docx` 导出，两步确认删除并明确提示影响范围（保留关联热点与研究文章）。

### 6. 前端页面与导航升级
- 新增/升级页面：`ai_writing.py`（8 步专业非聊天式 AI 写作工作台，支持会话草稿自动保存恢复与中断重试）、`works_center.py`（作品管理中心）、`article_diagnosis.py`（文章质量诊断中心）、`factcheck.py`（财经事实核查中心）、`prompt_manager.py`（Prompt 版本管理中心）。
- 升级 `nav.py`、`app.py`、`home.py`、`radar_detail.py`（一键带热点进入 AI 写作）、`article_detail.py`（一键引用研究文章去写作）、`knowledge.py`（新增个人风格学习演进面板）。全部新改代码零使用已废弃的 `use_container_width`。

### 7. 测试与文档交付
- 新增 7 个第三阶段专项与端到端验收测试模块（覆盖全部六大实际创作验收测试与稳定性测试），扩展 `tests/test_ui.py` 至全部 26 个页面模块，全量自动化测试 **`229 passed, 1 skipped, 0 failed`**。
- 更新 `PROJECT_SPEC.md`、`DEVELOPMENT_PLAN.md`、`CHANGELOG.md`、`TEST_REPORT.md`；新增 `PHASE3_FEATURES.md`、`WRITING_ENGINE_GUIDE.md`、`PROMPT_MANAGEMENT_GUIDE.md`、`ARTICLE_QUALITY_GUIDE.md`。

---

## [v2.0.0-phase2] - 2026-12-23（第二阶段：财经热点雷达 + 爆款文章研究中心）

### 0. 开工检查
- 全量测试 116 passed / 1 skipped；数据库 integrity ok；发现 7 个需处理问题（见 `DEVELOPMENT_PLAN.md` 4.1）。

### 1. 数据库（只增表、增列，不删不改原数据）
- `db.py`：新增 7 张表 `industry_categories`、`topic_analysis`、`topic_article_relations`、`research_tags`、`user_feedback`、`article_search_results`、`source_fetch_logs`。
- 为 `hot_topics`、`research_articles`、`article_analysis`、`source_registry`、`writing_examples`、`writing_preferences` 安全增列（`PRAGMA table_info` 检查后 `ALTER TABLE ADD COLUMN`），迁移前自动备份（原因标记 `fcp_phase2`）。
- 预置 15 个可编辑行业分类；预置博查 / Tavily / Brave 三个搜索 API 信息源（默认停用，未填 Key 不可启用）。
- 已在真实数据库副本上验证：自动备份、integrity ok、原有 30 条新闻 / 4 个选题保留、二次启动不再迁移。

### 2. 财经热点雷达
- `models/hot_topics_repo.py`、`models/industry_repo.py`、`models/sources_repo.py`、`services/radar_service.py`：去重合并（URL 哈希 → 标题哈希 → 相似度）、发布时间优先的时间筛选、行业自动归类、收藏 / 已读 / 归档、仅允许删除用户手动添加的热点、原新闻一键导入、转为写作选题。
- `services/source_adapters/`：RSS、网页热榜、博查、Tavily、Brave 适配器；401/403/429/超时统一转为可读错误，不重试绕过。
- `services/content_fetch_service.py`：正文获取与抓取分离；页面正文少于 200 字视为未可靠获取。
- 页面：`radar.py`（财经热点雷达）、`radar_detail.py`（热点详情与 AI 分析）、`source_config.py`（信息源配置）。

### 3. 热点 AI 分析
- `services/topic_ai_analysis.py`：两步调用（新闻解读 → 价值与创作角度），事实核查四类分开保存，资料中未出现的公司自动标注"需核实"，少于 3 个角度或缺少必需角度标记为"部分完成"，每次分析新增版本。
- 新增任务类型：新闻解读、文章结构分析、写作方法总结（未单独配置时回退到上级任务的模型）。
- `services/ai_json.py`：JSON 解析失败自动修复重试一次，记录模型、服务商、原始输出。
- `services/content_safety.py`：外部文本清洗、长文截取、提示注入检测与数据边界包裹、上传类型 / 大小 / docx 文件头校验。

### 4. 爆款文章研究中心
- `services/material_storage.py`：粘贴 / 标题+链接 / TXT / DOCX 导入；链接无法读取时如实保存为"未获取正文"。
- `services/article_search_service.py`、`models/search_results_repo.py`：只调用已启用的搜索 API，结果单独保存，正文获取单独一步。
- `services/article_ai_analysis.py`：结构分析（A–G）→ 写作方法总结（5.4 全部产出），原文复用片段检测（15 字窗口），多版本保存，不改动原文。
- `services/research_library_service.py`：删除（连带标签、案例引用、搜索结果关联）、Markdown / CSV 导出（不输出任何估算指标）。
- 页面：`article_center.py`、`article_import.py`、`article_detail.py`、`article_library.py`。

### 5. 知识库与关联
- `preferences_repo` / `knowledge.py`：账号目标、喜欢 / 不喜欢的风格、常用结构、标题与开头偏好；优秀案例增加理由、结构、表达、适用类型；新增"AI 分析反馈"标签页（`models/feedback_repo.py`，8 类反馈）。反馈汇总会注入写作偏好提示。
- `models/relations_repo.py`、`relations.py`：热点 ↔ 文章关联、行业 / 公司 / 关键词 / 研究主题标签、本地相关文章推荐、研究资料集合导出。

### 6. 系统
- `services/backup_service.py` + 系统设置页：手动备份、备份列表、完整性检查后两步确认恢复；恢复前自动备份当前数据库；只允许选择备份目录内的文件。
- 导航分组：工作台 / 热点与选题 / 爆款文章研究 / 研究与创作 / 知识库 / 规划中 / 系统。原"热点雷达"页更名为"新闻采集（原热点雷达）"并保留；未开发的写作中心、诊断中心标注"规划中"且无可点击的空按钮。
- 首页新增热点雷达摘要与入口。
- 默认行业关键词修正：政策类去掉过宽的"意见""通知"，改为"指导意见""实施意见""印发"（真实 RSS 测试中发现"审计意见"被误归入政策）。

### 7. 测试与文档
- 新增 74 项第二阶段测试 + 10 个新页面渲染用例；全量 200 passed / 1 skipped。
- 新增 `PHASE2_FEATURES.md`、`DATA_SOURCE_GUIDE.md`、`AI_ANALYSIS_GUIDE.md`。

---

## [v1.0.0-phase1] - 2026-12-23（Finance Creator Pro 第一阶段完整交付）

### 1. 项目检查与三重安全备份（任务 1–2）
- 全面检查既有 Streamlit + Python + SQLite 三层架构、21 张原有表与 101 项既有测试。
- 执行数据库热备份：`data/backups/workbench_before_fcp_phase1_20261223_171823.db` 与迁移前自动备份 `workbench_before_fcp_phase1_20261223_174106.db`（`PRAGMA integrity_check = ok`）。
- 建立完整项目源码快照：`backups/fcp_phase1_pre_upgrade_20261223_171823/`。
- 备份本地 `0600` 密钥配置文件：`~/.config/finance_micro_headline/secrets.backup_20261223_171823.json`。
- 修改 `.gitignore` 与新增 `pytest.ini`：忽略备份目录、本地素材目录与所有密钥文件，固定 `pytest` 搜索路径。

### 2. 项目工程规范文档建立（任务 3–6）
- 新增 `PROJECT_SPEC.md`：固化八大产品目标、多模型架构、密钥安全规范、六大业务模块规格及 13 张核心表设计。
- 新增 `DEVELOPMENT_PLAN.md`：确立四阶段演进路线图与第一阶段 14 项子任务实施细节。
- 新增 `CHANGELOG.md`：记录所有新增与修改历史。
- 新增 `TEST_REPORT.md`：如实记录单元测试、集成测试、数据库校验与服务健康检查结果。

### 3. 统一日志脱敏与 macOS Keychain 安全密钥管理（任务 7 & 3.2）
- 新增 `finance_workbench/logging_utils.py`：实现统一滚动文件日志（`data/logs/app.log`）与 `SecretRedactingFilter` / `redact_secrets()`，拦截并掩码 `Bearer`、`x-api-key`、`x-goog-api-key`、`sk-*`、`AIza*` 及所有运行期注册密钥。
- 新增 `finance_workbench/services/secret_store.py`：优先通过 macOS 原生 `/usr/bin/security` 读写 **macOS Keychain**，受限或测试隔离环境下自动回退至权限 `0600` 的本地安全 JSON 文件；对外仅暴露 `SecretStatus` 与 `mask_secret()` 脱敏掩码。
- 修改 `finance_workbench/config.py`：新增 `MATERIALS_DIR`、`LOGS_DIR`、`DEFAULT_SECRETS_PATH`，100% 保留原有接口。

### 4. 可插拔多模型 AI Provider Manager 与模型连接测试（任务 7–9）
- 新增协议适配器包 `finance_workbench/services/ai_adapters/`：
  - `base.py`：定义 `ProviderAdapter`、`AdapterChatRequest`、`AdapterChatResponse`、`TokenUsage`、`AdapterError`。
  - `openai_adapter.py`：实现 `OpenAIAdapter` 与 `OpenAICompatibleAdapter`（智能适配 OpenAI、DeepSeek、通义千问、智谱、Ollama 等路径）。
  - `anthropic_adapter.py`：实现 `AnthropicAdapter`（Anthropic Messages API 协议）。
  - `gemini_adapter.py`：实现 `GeminiAdapter`（Google Gemini `v1beta` REST 协议，通过 `x-goog-api-key` 头传参）。
  - `custom_adapter.py`：实现 `CustomHTTPAdapter`（支持自定义认证头、字段映射与点路径响应解析）。
- 新增 `finance_workbench/models/ai_provider_repo.py`：管理服务商、模型、连接测试准入状态（`is_verified`）、全局主备模型、五大任务模型路由与精确费用核算。
- 新增 `finance_workbench/services/ai_provider_manager.py`：实现 `AIProviderManager` 与 `ManagedAIClient`，支持任务级路由、指数退避重试、主模型失败自动切换备用模型、连接测试准入与 `ai_usage_logs` 审计。
- 修改 `finance_workbench/services/ai_json.py` 与 `finance_workbench/services/claude_client.py`：在已配置验证可用模型时自动走 `AIProviderManager`，未配置时无缝回退至原有设置，确保既有业务零破坏。
- 新增独立页面 `finance_workbench/ui/pages/ai_models.py`（「AI 模型管理」）：支持服务商增删改、模型添加、连接测试、主备模型切换、按任务分配模型、Token 用量与可靠费用看板。

### 5. 本地 SQLite 13 张核心表初始化与无损迁移（任务 10）
- 修改 `finance_workbench/db.py`：新增 `FCP_PHASE1_SCHEMA`，初始化全部 13 张核心数据表（`hot_topics`、`research_articles`、`article_analysis`、`writing_projects`、`generated_articles`、`writing_preferences`、`writing_examples`、`revision_records`、`publishing_metrics`、`source_registry`、`ai_providers`、`ai_models`、`ai_usage_logs`）以及 `ai_task_routes` 和 `schema_migrations`；升级前自动在线备份旧库，自动预留五大类 AI 服务商并兼容同步原有 API 地址与信息源。

### 6. 个人写作偏好读写与文章素材本地存储（任务 11–12）
- 新增 `finance_workbench/models/preferences_repo.py` 与 `finance_workbench/services/preference_service.py`：支持个人写作偏好方案保存、读取、激活切换、正反面案例管理、人工修改意见沉淀，以及生成提示词注入块。
- 修改 `finance_workbench/services/writing_service.py`：在生成微头条草稿时自动读取激活的个人写作偏好并注入提示词。
- 新增 `finance_workbench/models/materials_repo.py` 与 `finance_workbench/services/material_storage.py`：支持手动粘贴、公开链接抓取（遵守 401/403/429 限制）、上传 `.txt`/`.md`（兼容 UTF-8/GB18030）与上传 `.docx`（标准库 OOXML 解析），将原始文件、标准化 UTF-8 文本与 `.meta.json` 持久化到 `data/materials/YYYY/MM/` 并建立数据库索引。
- 新增独立页面 `finance_workbench/ui/pages/knowledge.py`（「个人知识库与素材」）。

### 7. 导航联动与全量回归测试（任务 13–14）
- 修改 `finance_workbench/ui/nav.py`、`finance_workbench/ui/pages/__init__.py`、`finance_workbench/services/__init__.py`、`app.py`、`finance_workbench/ui/pages/home.py`、`finance_workbench/ui/pages/settings.py`：完整保留原有 10 个页面及功能，新增「个人知识库与素材」与「AI 模型管理」两个独立导航页。
- 新增测试文件 `tests/test_ai_provider_manager.py`、`tests/test_fcp_phase1_storage_and_ui.py`，更新 `tests/test_ui.py` 导航列表覆盖。全量测试 `116 passed, 1 skipped`。

---

## [v0.3.0-legacy] - 2026-12-22（历史基线：FinanceMicroHeadline 第一至第三阶段）

- 原有 10 页面工作台、热点雷达、智能选题、资料研究、上市公司研究、微头条创作与多版本管理。
