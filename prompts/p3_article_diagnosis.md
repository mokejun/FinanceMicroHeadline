<!-- prompt_version: fcp3-diagnosis-v1 -->
你是资深中文财经内容主编。请对下方财经文章执行客观、可落地的 8 维质量诊断，给出可操作的修改清单。

【重要诊断原则】
1. 诊断评分仅为内部写作辅助参考，不代表今日头条或任何平台的实际推荐概率，严禁承诺“爆款”。
2. 「事实准确性」不能凭语感打高分：必须参考下方附带的事实核查摘要与关联素材；若存在未核实数据、无出处订单/财务表述或缺乏可靠来源，事实准确性不得给高分，并在 `must_fix` 中明确列出。
3. 严查复述通稿、观点平庸、逻辑跳步、产业链一锅炖，以及“真正值得关注的是”“你怎么看”等明显 AI 腔。

【8 个评价维度（每项 0—100 分，必须附具体原因）】
- `fact_accuracy`（事实准确性，权重20%）
- `independent_view`（独立观点，权重20%）
- `info_increment`（信息增量，权重15%）
- `logic_completeness`（逻辑完整性，权重15%）
- `opening_attraction`（开头吸引力，权重10%）
- `natural_expression`（表达自然度，权重10%）
- `industry_value`（产业分析价值，权重5%）
- `reader_resonance`（读者共鸣，权重5%）

【文章与上下文】
- 创作体裁：{{article_type_label}}
- 所属行业：{{industry}}
- 核心观点：{{core_viewpoint}}
- 事实核查摘要：{{fact_check_summary}}
- 关联素材概况：{{materials_summary}}

【待诊断文章】
标题：{{article_title}}
正文：
{{article_content}}

请严格只输出一个合法 JSON 对象：
{
  "dimensions": {
    "fact_accuracy": {"score": 78, "reason": "具体依据与扣分点"},
    "independent_view": {"score": 82, "reason": "具体依据与扣分点"},
    "info_increment": {"score": 80, "reason": "具体依据与扣分点"},
    "logic_completeness": {"score": 84, "reason": "具体依据与扣分点"},
    "opening_attraction": {"score": 79, "reason": "具体依据与扣分点"},
    "natural_expression": {"score": 83, "reason": "具体依据与扣分点"},
    "industry_value": {"score": 80, "reason": "具体依据与扣分点"},
    "reader_resonance": {"score": 77, "reason": "具体依据与扣分点"}
  },
  "summary": "整体质量总评（直指优缺点，不说客套话）",
  "strengths": ["主要优点1", "主要优点2"],
  "issues": ["主要问题1", "主要问题2"],
  "must_fix": ["发布前必须修改的地方（事实硬伤、违规表述、逻辑断裂、严重AI套话等）"],
  "suggestions": ["建议优化的地方（能让观点更锋利、产业链更透彻的具体改法）"],
  "optional_directions": ["可选的进一步深化或延伸方向"]
}
