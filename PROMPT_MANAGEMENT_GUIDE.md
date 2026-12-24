# Finance Creator Pro — Prompt 管理系统使用指南（PROMPT_MANAGEMENT_GUIDE）

第三阶段建立了独立的数据库级 **Prompt 版本管理系统**，将所有核心写作、优化、事实核查与诊断提示词从 Python 业务逻辑中彻底解耦。您无需修改任何代码即可随时微调提示词、对比效果并一键回滚历史版本。

---

## 一、核心架构与加载优先级

1. **双轨存储机制**：
   - **磁盘内置基线模板**：位于 `prompts/p3_*.md`（及第一、二阶段既有 `prompts/*.md`），作为出厂默认版本。
   - **SQLite 版本化主库**：启动时自动将内置模板幂等注册至 `prompt_templates` 与 `prompt_template_versions` 表（若用户已在线修改过，系统升级时**绝不覆盖用户版本**）。
2. **运行时解析规则（`services/prompts.py`）**：
   - 当某模板处于「已启用（`is_enabled = 1`）」状态时，优先读取数据库中当前激活的最新内容与版本号（如 `fcp3-micro-v1-r2`）。
   - 当您在界面中将某自定义模板设为「停用」时，系统会自动安全回退至磁盘内置基准模板，保证创作流程不断裂。
3. **全链路版本留痕**：
   - 每次生成观点、大纲、正文、标题、核查或诊断时，当前生效的 `prompt_name` 与 `prompt_version` 均会同步写入 `writing_task_logs`、`generated_articles`、`article_versions`、`fact_check_records` 与 `article_diagnostics`，方便复盘哪一版 Prompt 效果最好。

---

## 二、第三阶段内置 12 套专业 Prompt 一览

| 模板标识（`prompt_key`） | 名称与核心职责 | 绑定模型任务（`task_type`） |
| :--- | :--- | :--- |
| `p3_hotspot_understanding` | 热点深度理解：提炼事件本质、预期差与待查证疑点 | `opinion_analysis` |
| `p3_material_synthesis` | 多源素材整合：分离事实支撑点、产业逻辑链与空白点 | `opinion_analysis` |
| `p3_opinion_extraction` | 观点提炼与多角度生成：输出 7 项剖析 + 至少 5 个差异化观点方向 | `opinion_analysis` |
| `p3_opinion_scoring` | 观点 7 维加权评分：逐项打分并给出客观理由 | `opinion_analysis` |
| `p3_article_outline` | 五体裁文章大纲生成：生成导语、章节要点、所需数据与风险框架 | `deep_article_writing` |
| `p3_micro_headline_write` | 微头条多版本生成：按体裁策略并行产出 A/B/C 三种风格版本与反套路正文 | `micro_headline_writing` |
| `p3_deep_article_write` | 财经深度文章生成：支持全文、分段长文、续写与局部重写 | `deep_article_writing` |
| `p3_title_generation` | 标题备选生成：输出 5 类标题并标注吸引点、适用风格与潜在风险 | `title_optimization` |
| `p3_opening_generation` | 开头备选生成：输出事件切入、观点切入、反差/共情切入三类开头 | `title_optimization` |
| `p3_article_optimizer` | AI 单项文章优化器：执行 14 项定向优化或自定义改写指令 | `micro_headline_writing` |
| `p3_fact_check` | 12 项财经事实核查：对照基准素材做四状态标注与公司/合规排雷 | `fact_check_assist` |
| `p3_article_diagnosis` | 8 维文章质量诊断：输出维度得分、优点、硬伤、必改项与优化建议 | `article_quality_check` |

---

## 三、动态上下文占位符规范

系统不会无差别地把您的所有历史文章塞进每次 Prompt，而是按当前主题动态组装并替换双花括号变量 `{{variable_name}}`。在界面修改 Prompt 时，请保留模板中原有的关键占位符及 JSON 输出字段名：

- **通用创作变量**：
  - `{{theme_title}}` / `{{industry}}` / `{{article_type_label}}`：当前创作主题、所属行业与体裁名称。
  - `{{strategy_guide_block}}`：当前体裁专属的结构建议、核心问答与反模板要求。
  - `{{fact_materials_block}}`：经清洗与安全边界包裹的已启用**事实素材**。
  - `{{opinion_materials_block}}`：已启用的**观点启发素材**。
  - `{{style_case_block}}`：与当前主题相关的个人优秀案例**结构与技巧提炼**（不含案例全文）。
  - `{{preference_block}}`：当前激活的账号定位、语言偏好、反感 AI 套话词及高相关历史反馈权重。
- **正文与优化阶段变量**：
  - `{{selected_opinion_block}}`：用户已确认的核心观点、核心判断与分析逻辑。
  - `{{outline_block}}`：已确认的文章大纲结构。
  - `{{target_words}}` / `{{length_label}}` / `{{style_tone}}`：目标字数、篇幅档位与补充语调要求。
  - `{{optimization_instruction}}`：14 项优化器具体指令与用户补充说明。
  - `{{reference_materials_block}}`：事实核查专用的事实素材 + 本地上市公司档案基准文本。

---

## 四、如何在界面中调整、回滚与重置 Prompt

1. 打开左侧导航「系统 → Prompt 管理」。
2. **筛选与检索**：可按任务分类（如「观点分析」「微头条写作」「事实核查辅助」）或关键词定位目标 Prompt。
3. **在线编辑保存新版本**：
   - 在编辑器中调整提示词措辞（例如增加某细分行业的专业术语解释要求，或调整结尾收束语气）。
   - 填写「本次修改说明」（如“强化半导体设备订单与样机验证的区分要求”），点击「保存为新版本」。
   - 系统会自动递增版本号（如 `v2`、`v3`），不会覆盖旧版本记录。
4. **启用与停用切换**：取消勾选「启用数据库自定义版本」并保存后，系统将临时切回内置默认模板。
5. **历史版本回滚**：展开下方「历史版本记录」，可查看历次版本的完整内容、修改时间与备注，点击任意旧版本的「回滚到此版本」即可生成一条回滚后的新激活版本。
6. **恢复出厂默认**：点击「重置为内置默认模板」，即可重新读取磁盘 `prompts/*.md` 原始模板并保存为最新干净版本。
