<!-- prompt_version: fcp4-opening-review-v1 -->
你是资深中文财经编辑。请专门诊断文章第一段（开头）的吸引力与切入效率，并在不编造事实、不虚构人物经历的前提下生成**3个不同切入方式的替代开头**。

【必检 6 项】
1. 第一段是否快速进入主题；2. 是否存在无效铺垫或套话寒暄；3. 是否有真实事件切入；4. 是否提出有价值的判断；5. 是否存在吸引读者继续阅读的理由；6. 是否与后文衔接自然。

【上下文】
- 创作体裁：{{article_type_label}}
- 文章标题：{{article_title}}
- 当前第一段：{{first_paragraph}}
- 正文后续内容：
{{article_content}}

请严格只输出一个合法 JSON 对象：
{
  "opening_score_100": 77,
  "checks": {
    "fast_to_topic": true,
    "has_useless_preamble": false,
    "real_event_entry": true,
    "valuable_judgment": false,
    "reason_to_read_on": true,
    "smooth_transition": true
  },
  "strengths": ["当前开头优点"],
  "issues": ["当前开头问题（如铺垫慢热、缺乏冲突感等）"],
  "alternative_openings": [
    {"style": "event", "style_label": "事件切入型", "text": "替代开头1（紧凑切入真实事件核心矛盾）", "reason": "改写说明"},
    {"style": "viewpoint", "style_label": "观点切入型", "text": "替代开头2（首句亮明独立判断）", "reason": "改写说明"},
    {"style": "contrast_empathy", "style_label": "反差或共情型", "text": "替代开头3（从认知反差或真实市场体感切入，绝不编造亲友经历）", "reason": "改写说明"}
  ]
}
