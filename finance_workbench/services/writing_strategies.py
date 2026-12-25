"""五大创作类型差异化写作策略与动态主题风格上下文构建器。

严格落实：
1. 五种体裁各自独立的写作策略、关注重点、结构弹性与反套路红线（绝不一套模板走天下）。
2. 根据当前创作主题、体裁与行业动态挑选最相关的知识库案例与历史反馈，绝不把所有历史文章无差别塞进 Prompt。
"""

from __future__ import annotations

import re

from finance_workbench.models import preferences_repo, writing_studio_repo

# 五大创作体裁的差异化策略定义
TYPE_STRATEGIES: dict[str, dict] = {
    "viewpoint_micro": {
        "label": "观点型财经微头条",
        "positioning": "今日头条优质观点：以作者第一人称亮出鲜明、有张力、可被反驳的个人判断，用素材里的实质论据层层推进，让读者看完能说出“我同意”或“我不同意”。",
        "must_have": [
            "第一段直接亮观点（3 秒原则）：用“我认为/在我看来/我的看法是”等第一人称说出判断和理由方向，事件只用半句话带过，严禁“近日，XX发布了……”式新闻开头",
            "观点浓度：新闻事实交代合计不超过全文三成，其余篇幅都是作者的判断、推理和解释；全文至少两处第一人称判断",
            "论点有张力、可讨论：点明大多数人的看法或常见误读，再说清你为什么不同意；不能是四平八稳、无人会反对的正确废话",
            "至少两个各干各活的分论点，每个分论点至少一个素材里的实质论据，混用至少两种论证方式（数据、案例、对比、逻辑推导）；删掉论据观点就站不住才算实质",
            "层层递进：问题是什么 → 为什么会这样 → 继续下去会怎样，读到后面理解要比开头更深",
            "结尾往前推一步（推到极致 / 翻转视角 / 对普通人意味着什么），不复述前文",
        ],
        "recommended_structure": [
            "首段：第一人称亮出核心判断 + 理由方向（可点出你反对的主流看法）",
            "分论点一 + 实质论据（如数据）",
            "分论点二 + 另一种论据（如对比或逻辑推导），与分论点一递进而非同义重复",
            "推进一层：继续下去会怎样 / 判断的边界在哪",
            "结尾：往前推一步，可以一句话成段",
        ],
        "taboos": [
            "把新闻快讯换个说法重抄一遍却没有自己的判断（新闻复述、知识科普都不算观点）",
            "通篇“一方面……另一方面……”没有结论，或只有情绪没有论点",
            "“第一……第二……第三……”“第二件是……第三件是……”式对称排列，每段一样长",
            "“综上所述/总而言之”式总结结尾，或硬塞“对此你怎么看？欢迎评论区留言”",
            "虚构亲身经历、职业身份或“我身边的朋友”来充当论据",
        ],
    },
    "news_micro": {
        "label": "热点新闻解读型微头条",
        "positioning": "针对突发或重要财经新闻，用最简练的文字交代事实后，重点拆解新闻背后的结构性变化、行业影响与未解问题。",
        "must_have": [
            "两三句话交代清楚新闻核心事实与发布时间口径",
            "重点回答四个问题：① 这件事为什么值得关注？② 它实质改变了什么？③ 背后有哪些值得研究的产业机会或分化？④ 还有哪些关键问题尚无答案？",
            "找到区别于通稿的独立解读视角，明确区分已证实信息与待落地细节",
        ],
        "recommended_structure": [
            "核心新闻事实极简交代",
            "点破这件事真正改变的变量（为什么重要）",
            "行业与上下游传导影响拆解",
            "尚未明朗的关键悬念与理性观察点",
        ],
        "taboos": [
            "把新闻通稿缩写或扩写一遍当作原创解读",
            "把政策意向、框架协议直接等同于短期业绩兑现",
        ],
    },
    "empathy_micro": {
        "label": "共情型个人观点微头条",
        "positioning": "从普通投资者、消费者或职场人的真实处境与切身感受出发，呈现现实矛盾与财富认知，引发自然代入与理性共鸣。",
        "must_have": [
            "从普通人可感知的生活细节、投资心态或消费变化切入",
            "呈现真实的现实两难与心理落差，但落脚点是有生活逻辑的清醒判断",
            "用平实、真诚的人类口吻交流，重在理解与启发而非贩卖恐慌",
        ],
        "recommended_structure": [
            "普通人日常可感知的真实场景或普遍心理切入",
            "点出表面情绪背后的现实经济/市场账本",
            "给出不灌鸡汤、不制造焦虑的个人思考",
            "温和有余味的收束",
        ],
        "taboos": [
            "严禁为了共情虚构人物经历（如“我有个亲戚/朋友去年投了XX血本无归”）",
            "严禁刻意煽情、哭穷或制造极端阶层/群体对立",
        ],
    },
    "chain_micro": {
        "label": "产业链分析型微头条",
        "positioning": "从真实产业事件切入，用普通读者听得懂的语言拆清上下游环节、价值传导路径、真正卡脖子或受益的环节及潜在风险。",
        "must_have": [
            "把专业术语翻译成大白话，讲清上游材料/设备、中游制造/模组、下游应用怎么分工",
            "分析利润和议价权如何在产业链里传导（例如区分芯片、服务器、光模块、光纤光缆、电源、液冷散热、数据中心、上游材料的不同门槛与弹性）",
            "严格区分“行业需求增长”与“单家上市公司实际业绩增长”",
            "明确指出产能过剩、技术路线切换、客户集中或价格战等产业风险",
        ],
        "recommended_structure": [
            "产业事件或供需信号切入",
            "产业链关键环节拆解与价值传导逻辑",
            "谁真正具备壁垒与兑现能力 vs 谁只是概念蹭热度",
            "不可忽视的产业风险与观察指标",
        ],
        "taboos": [
            "把整个板块一锅炖，宣称所有概念股都会同等受益",
            "堆砌晦涩英文缩写却不解释背后的商业账本",
        ],
    },
    "deep_article": {
        "label": "财经深度文章",
        "positioning": "系统性产业与公司深度研究长文，兼具事实厚度、产业链拆解、核心企业公开资料对比、独立核心论点与完整风险边界。",
        "must_have": [
            "清晰的事件背景与核心研究命题导语",
            "行业发展阶段与驱动力演变逻辑",
            "产业链上下游结构、成本构成与关键壁垒环节逐层拆解",
            "核心企业公开业务与财务/产能事实剖析（仅限有资料依据的内容，严禁编造）",
            "有数据口径支撑的独立核心判断",
            "专门的风险分析章节（周期、竞争、政策、估值或兑现节奏）与逻辑闭环结尾",
        ],
        "recommended_structure": [
            "导语：真实事件切口与全文核心判断",
            "一、现象与背景：表面热闹之下的真实变化",
            "二、产业逻辑：驱动本轮变化的核心变量",
            "三、产业链深拆：价值往哪个环节流动",
            "四、企业格局与验证指标：真壁垒与伪概念的分野",
            "五、风险与冷思考：哪些假设可能证伪",
        ],
        "taboos": [
            "为了凑字数反复车轱辘话重复同一段意思",
            "缺少数据出处或把研报预测当成既定事实",
        ],
    },
}

# 典型 AI 腔与套话短语库（用于生成约束与质量诊断检测）
AI_CLICHE_PHRASES: tuple[str, ...] = (
    "真正值得关注的是",
    "这才是最值得思考的地方",
    "你怎么看",
    "欢迎在评论区留言",
    "总而言之",
    "综上所述",
    "毫无疑问",
    "不难发现",
    "一场深刻的变革正在悄然发生",
    "在当今时代",
    "让我们拭目以待",
    "既是机遇也是挑战",
    "风口之上",
    "时代抛弃你的时候",
)


def get_strategy(article_type: str) -> dict:
    return TYPE_STRATEGIES.get(article_type, TYPE_STRATEGIES["viewpoint_micro"])


def format_strategy_prompt_block(article_type: str) -> str:
    spec = get_strategy(article_type)
    lines = [
        f"体裁定位：{spec['positioning']}",
        "核心要求：",
        *[f"  - {item}" for item in spec["must_have"]],
        "参考结构层次（请按具体主题自然组织，勿生硬套模板）：",
        *[f"  {idx}. {step}" for idx, step in enumerate(spec["recommended_structure"], 1)],
        "严禁事项：",
        *[f"  - {taboo}" for taboo in spec["taboos"]],
    ]
    return "\n".join(lines)


def _extract_tokens(text: str) -> set[str]:
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return set()
    ascii_words = set(re.findall(r"[a-z0-9]{2,}", cleaned))
    cjk_runs = re.findall(r"[\u4e00-\u9fff]{2,}", cleaned)
    grams: set[str] = set()
    for run in cjk_runs:
        if len(run) <= 4:
            grams.add(run)
        else:
            for i in range(len(run) - 1):
                grams.add(run[i : i + 2])
    return ascii_words | grams


def score_relevance(query_text: str, candidate_text: str, *, industry: str = "", article_type: str = "") -> float:
    q_tokens = _extract_tokens(query_text)
    c_tokens = _extract_tokens(candidate_text)
    score = 0.0
    if q_tokens and c_tokens:
        overlap = len(q_tokens & c_tokens)
        score += overlap / max(1, min(len(q_tokens), 12)) * 60.0
    if industry and industry in (candidate_text or ""):
        score += 25.0
    if article_type:
        type_label = writing_studio_repo.ARTICLE_TYPES.get(article_type, "")
        if type_label and any(part in (candidate_text or "") for part in (type_label[:3], article_type)):
            score += 15.0
    return round(score, 2)


def detect_ai_cliches(text: str, extra_forbidden: list[str] | None = None) -> list[str]:
    body = text or ""
    candidates = list(AI_CLICHE_PHRASES)
    for item in extra_forbidden or []:
        clean = (item or "").strip()
        if clean and clean not in candidates:
            candidates.append(clean)
    hits: list[str] = []
    for phrase in candidates:
        if phrase and phrase in body:
            hits.append(phrase)
    return hits


def build_dynamic_style_context(
    *,
    theme_title: str,
    article_type: str,
    industry: str = "",
    style_notes: str = "",
) -> str:
    """根据当前主题、行业与创作类型，按相关性动态组装个人风格与历史反馈注入块。

    严格遵守：
    1. 不把所有历史文章无差别塞进每次 Prompt。
    2. 优秀案例仅注入结构要点、表达亮点与优秀原因，绝不注入整篇原文以防抄袭。
    """
    pref = preferences_repo.get_active_preference()
    lines: list[str] = []

    if pref:
        lines.append(f"【个人账号定位与写作偏好（当前方案：{pref['profile_name']}）】")
        for label, key in (
            ("账号定位", "account_positioning"),
            ("目标读者", "target_audience"),
            ("人设与语气", "persona_tone"),
            ("行文风格", "writing_style"),
            ("喜欢风格", "liked_styles"),
            ("反感风格", "disliked_styles"),
            ("常用结构偏好", "common_structures"),
            ("标题偏好", "title_preference"),
            ("开头偏好", "opening_preference"),
            ("结尾互动偏好", "ending_style"),
            ("数据引用原则", "data_citation_rule"),
            ("额外要求", "custom_instructions"),
        ):
            val = str(pref.get(key) or "").strip()
            if val:
                lines.append(f"- {label}：{val[:220]}")
        if pref.get("account_goals"):
            lines.append(f"- 账号目标：{'、'.join(pref['account_goals'][:7])}")
        if pref.get("forbidden_phrases"):
            lines.append(f"- 作者自定义禁用词：{'、'.join(pref['forbidden_phrases'][:20])}")

    if (style_notes or "").strip():
        lines.append(f"- 本项目特定风格要求：{style_notes.strip()[:260]}")

    # 按当前主题相关性挑选最多 2 条正面案例方法论 + 1 条反面避坑提示（不含原文正文）
    positives = preferences_repo.list_writing_examples(example_type="positive")
    if positives:
        ranked_pos = sorted(
            positives,
            key=lambda ex: score_relevance(
                f"{theme_title} {industry}",
                " ".join(
                    [
                        str(ex.get("title") or ""),
                        str(ex.get("excellent_reason") or ""),
                        str(ex.get("structure_notes") or ""),
                        " ".join(ex.get("tags") or []),
                        " ".join(ex.get("applicable_types") or []),
                    ]
                ),
                industry=industry,
                article_type=article_type,
            ),
            reverse=True,
        )[:2]
        method_lines: list[str] = []
        for ex in ranked_pos:
            parts = [
                p
                for p in (
                    f"优点：{ex['excellent_reason'][:100]}" if ex.get("excellent_reason") else "",
                    f"结构：{ex['structure_notes'][:100]}" if ex.get("structure_notes") else "",
                    f"表达：{ex['expression_notes'][:100]}" if ex.get("expression_notes") else "",
                    f"要点：{ex['highlights_or_issues'][:100]}" if ex.get("highlights_or_issues") else "",
                )
                if p
            ]
            if parts:
                method_lines.append(f"  - 案例《{ex['title'][:32]}》（仅学写法禁抄内容）：{'；'.join(parts)}")
        if method_lines:
            lines.append("【匹配主题的优秀案例方法提炼】")
            lines.extend(method_lines)

    negatives = preferences_repo.list_writing_examples(example_type="negative")[:1]
    for ex in negatives:
        issue = (ex.get("highlights_or_issues") or "").strip()
        if issue:
            lines.append(f"- 历史反面避坑提醒（《{ex['title'][:28]}》）：{issue[:160]}")

    # 按体裁/行业筛选最近的历史写作反馈，提炼针对性改进要求
    feedbacks = writing_studio_repo.list_writing_feedback(limit=30)
    if feedbacks:
        tag_counts: dict[str, int] = {}
        relevant_comments: list[str] = []
        for fb in feedbacks:
            weight = 2 if (fb.get("article_type") == article_type or (industry and fb.get("industry") == industry)) else 1
            for tag in fb.get("feedback_tags") or []:
                if tag != "这篇文章满意":
                    tag_counts[tag] = tag_counts.get(tag, 0) + weight
            if fb.get("comment") and len(relevant_comments) < 4:
                relevant_comments.append(str(fb["comment"])[:140])
            for lp in fb.get("learned_points") or []:
                if lp and len(relevant_comments) < 6:
                    relevant_comments.append(str(lp)[:120])
        top_tags = [k for k, _ in sorted(tag_counts.items(), key=lambda kv: -kv[1])[:4]]
        if top_tags or relevant_comments:
            lines.append("【作者对过往作品的重点修正要求】")
            if top_tags:
                lines.append(f"- 高频指出的不足：{'、'.join(top_tags)}（本次创作请重点规避）")
            if relevant_comments:
                lines.append(f"- 具体修改意见记录：{'；'.join(relevant_comments)}")

    # 注入作者审核通过的「头条高赞写法进化卡」（未启用时不注入）
    from finance_workbench.services import viral_learning_service

    # 微头条与文章分轨：按当前体裁只注入对应那一轨
    evo_block = viral_learning_service.format_playbook_prompt_block(
        content_kind=viral_learning_service.content_kind_for_article_type(article_type)
    )
    if evo_block:
        lines.append(evo_block)

    return "\n".join(lines) if lines else "（当前未配置特定个人写作偏好，请采用扎实自然的专业财经评论风格）"
