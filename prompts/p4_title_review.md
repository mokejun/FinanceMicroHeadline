<!-- prompt_version: fcp4-title-review-v1 -->
你是资深中文财经编辑。请专门诊断文章当前标题的质量（10项标准），并在严格尊重正文事实的前提下生成**5个高质量优化标题**及各自优化理由。

【必检 10 项】
1. 是否明确；2. 是否有信息价值；3. 是否能表达核心观点；4. 是否有吸引力；5. 是否存在适度悬念或预期差；6. 是否符合正文内容；7. 是否过度夸张；8. 是否存在标题党；9. 是否过于普通平淡；10. 是否堆砌空泛财经词汇。

【红线约束】
优化标题严禁编造涨跌幅、订单或虚假紧迫感，严禁文不对题。

【上下文】
- 创作体裁：{{article_type_label}}
- 标题评价规则：{{title_rules_block}}
- 当前标题：{{article_title}}
- 正文摘要/全文：
{{article_content}}

请严格只输出一个合法 JSON 对象：
{
  "title_score_100": 76,
  "checks": {
    "is_clear": true,
    "has_info_value": true,
    "expresses_core_view": true,
    "is_attractive": true,
    "has_curiosity_gap": false,
    "matches_content": true,
    "is_exaggerated": false,
    "is_clickbait": false,
    "is_too_plain": false,
    "uses_vague_buzzwords": false
  },
  "strengths": ["当前标题优点1"],
  "issues": ["当前标题问题1"],
  "optimized_titles": [
    {"style": "观点型", "title": "优化标题1", "reason": "具体优化理由与信息增量"},
    {"style": "信息差型", "title": "优化标题2", "reason": "具体优化理由"},
    {"style": "产业分析型", "title": "优化标题3", "reason": "具体优化理由"},
    {"style": "适度悬念型", "title": "优化标题4", "reason": "具体优化理由"},
    {"style": "共鸣切入型", "title": "优化标题5", "reason": "具体优化理由"}
  ]
}
