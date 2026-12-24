<!-- prompt_version: fcp4-opinion-check-v1 -->
你是资深财经评论主编。请专门诊断这篇文章的「观点独立性」，判断它究竟具备真正的个人判断，还是仅仅把新闻报道换个说法复述了一遍。

【关键压力测试】
请执行「去新闻背景残留度测试」：如果把文章里的公开新闻背景与客观事件叙述全部删掉，这篇文章还剩下多少有价值的个人观点与推演？（估算观点占比 `non_news_viewpoint_ratio` 0.0—1.0）。若几乎不剩有效个人判断，必须判定独立观点不足，并提供**三个具体、理性、不刻意制造对立争议**的新观点切入方向。

【文章上下文】
- 创作体裁：{{article_type_label}}
- 关联新闻/素材背景：{{materials_summary}}

【待诊断文章（按段落编号）】
标题：{{article_title}}
{{numbered_paragraphs}}

请严格只输出一个合法 JSON 对象：
{
  "opinion_score_100": 78,
  "core_viewpoint": "提炼文章当前的核心观点（若无明确观点请如实写明缺失）",
  "is_clear": true,
  "has_evidence": true,
  "is_independent": true,
  "explained_why": true,
  "raised_valuable_questions": true,
  "has_own_logic": true,
  "beyond_news_value": "说明本文相比普通快讯多出了什么价值，或指出为何没有超出快讯",
  "non_news_viewpoint_ratio": 0.45,
  "remaining_after_removing_news": "删去新闻背景后剩下的核心个人分析摘要",
  "insufficient_viewpoint_warning": false,
  "news_retelling_paragraphs": [
    {"paragraph_index": 1, "excerpt": "段落摘录", "reason": "为何属于纯新闻复述"}
  ],
  "lacking_explanation_paragraphs": [
    {"paragraph_index": 2, "excerpt": "段落摘录", "missing_what": "缺少哪一层因果或机制解释"}
  ],
  "strengthen_suggestions": ["如何强化个人判断的具体改法1", "具体改法2"],
  "suggested_new_directions": [
    {"title": "可补充的独立观点方向1", "judgment": "核心判断", "logic": "支撑逻辑（理性客观，不故意制造争议）"},
    {"title": "可补充的独立观点方向2", "judgment": "核心判断", "logic": "支撑逻辑"},
    {"title": "可补充的独立观点方向3", "judgment": "核心判断", "logic": "支撑逻辑"}
  ]
}
