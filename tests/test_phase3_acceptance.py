"""第三阶段六大实际创作验收测试套件（严格对应任务书第二十章测试一至测试六）。

注：所有测试数据均使用贴近真实中文财经场景的明确测试样本，通过可控的模拟多模型响应验证完整业务链路，
不伪造外部实时联网或付费 API Key，同时严格检验观点独立性、产业链传导区分度、自然共情、事实核查边界与安全稳定性。
"""

from __future__ import annotations

import json
import logging

from streamlit.testing.v1 import AppTest

from finance_workbench import db
from finance_workbench.models import (
    ai_provider_repo,
    companies,
    hot_topics_repo,
    preferences_repo,
    relations_repo,
    writing_studio_repo,
)
from finance_workbench.logging_utils import SecretRedactingFilter
from finance_workbench.services.ai_adapters import AdapterChatResponse, AdapterError, TokenUsage
from finance_workbench.services import (
    ai_provider_manager,
    article_diagnosis_service,
    article_generator,
    article_optimizer,
    fact_check_service,
    material_integrator,
    material_storage,
    opinion_engine,
    outline_engine,
    secret_store,
    style_learning_service,
    title_opening_optimizer,
    works_export_service,
    writing_strategies,
)


class _ScenarioAIClient:
    """按阶段返回结构化高质量中文财经创作内容的测试模型客户端，记录全部实际收到的 Prompt 以便验收断言。"""

    def __init__(self, *, scenario: str, model: str = "test-fin-pro-v3", provider_name: str = "测试财经模型"):
        self.scenario = scenario
        self.model = model
        self.provider_name = provider_name
        self.prompts: list[str] = []

    def complete(self, prompt: str, *, system=None, max_tokens: int = 4096) -> str:
        self.prompts.append(prompt)

        # 1. 观点提炼（7项剖析 + >=5个差异化方向）
        if '"extraction"' in prompt and '"opinions"' in prompt:
            return json.dumps(self._opinion_extraction_payload(), ensure_ascii=False)

        # 2. 观点 7 维评分
        if '"evaluations"' in prompt and "fact_basis" in prompt:
            return json.dumps(self._opinion_scoring_payload(), ensure_ascii=False)

        # 3. 文章大纲生成
        if '"title_suggestion"' in prompt and '"sections"' in prompt:
            return json.dumps(self._outline_payload(), ensure_ascii=False)

        # 4. 微头条 A/B/C 三版本生成
        if '"variants"' in prompt:
            return json.dumps(self._micro_variants_payload(), ensure_ascii=False)

        # 5. 深度长文生成
        if "p3_deep_article_write" in prompt or ('"lead_paragraph"' in prompt and '"risk_section"' not in prompt and "深度文章" in (system or "" + prompt)):
            return json.dumps(self._deep_article_payload(), ensure_ascii=False)

        # 6. 5+ 标题生成
        if '"titles"' in prompt:
            return json.dumps(self._titles_payload(), ensure_ascii=False)

        # 7. 单项文章优化器
        if '"revised_content"' in prompt:
            return json.dumps(self._optimizer_payload(), ensure_ascii=False)

        # 8. 12项事实核查
        if '"twelve_checks"' in prompt:
            return json.dumps(self._fact_check_payload(), ensure_ascii=False)

        # 9. 8维文章质量诊断
        if '"optional_directions"' in prompt and '"must_fix"' in prompt:
            return json.dumps(self._diagnosis_payload(), ensure_ascii=False)

        # 兜底深度文章 JSON
        if '"lead_paragraph"' in prompt:
            return json.dumps(self._deep_article_payload(), ensure_ascii=False)

        raise AssertionError(f"未匹配的测试 Prompt 阶段：{prompt[:180]}")

    def _opinion_extraction_payload(self) -> dict:
        return {
            "extraction": {
                "most_noteworthy": "超过70家上市公司披露回购增持专项贷款公告，高股息央国企与现金流充沛民企成为主力",
                "overlooked_by_news": [
                    "专项贷款年化利率虽在2.25%附近，但只有自由现金流稳定且分红率高于资金成本的企业才具备真实套利安全垫",
                    "部分高负债率公司跟风申请增持贷款反而可能放大股权质押与偿债压力",
                ],
                "core_research_questions": ["哪些公司的净资产收益率与股息率能持续覆盖专项贷款利率？"],
                "independent_judgments": ["回购增持再贷款不是普涨催化剂，而是A股审美从讲故事转向自由现金流定价的分水岭"],
                "discussion_angles": ["借钱回购注销与借钱仅做市值管理护盘的本质差异"],
                "industry_research_angles": ["公用事业、航运港口、成熟制造龙头与高估值概念股的受益分化"],
                "reader_empathy_angles": ["散户不应一看到回购公告就盲目追高，要学会看是否注销股份"],
            },
            "opinions": [
                {
                    "direction_type": "市场定价逻辑重构",
                    "title": "回购增持贷款密集落地，真正改写的是A股对现金流资产的定价权",
                    "core_judgment": "低成本专项资金只会长期流向股息率稳定高于2.25%且愿意注销股本的现金牛公司，绩差股难以借此翻身。",
                    "fact_basis": "首批超70家公司披露专项贷款上限合计逾300亿元，集中在高分红龙头",
                    "analysis_logic": "2.25%贷款成本与4%~6%股息率之间存在正利差，驱动产业资本主动锁仓核心资产",
                    "content_value": "帮读者区分注销式回购与形式化护盘",
                    "to_verify": ["核对最新披露公司家数与实际已提款比例"],
                },
                {
                    "direction_type": "产业链与企业分化",
                    "title": "同样申请增持贷款，注销股本与用于员工持股对中小股东意义截然不同",
                    "core_judgment": "只有回购并注销才能永久增厚每股收益，若未来低价授出则可能摊薄老股东权益。",
                    "fact_basis": "各家公告披露的回购用途条款存在明显差异",
                    "analysis_logic": "拆解股本分母缩减与库存股二次流通的财务影响",
                    "content_value": "提供实用的公告阅读抓手",
                    "to_verify": ["对比典型公司回购用途比例"],
                },
                {
                    "direction_type": "银行风控视角",
                    "title": "商业银行放贷审资质：专项贷款天然筛选出了基本面最硬的一批公司",
                    "core_judgment": "商业银行自担信用风险的机制决定了现金流脆弱的公司很难拿到足额授信。",
                    "fact_basis": "政策明确商业银行自主决策、自担风险",
                    "analysis_logic": "从银行信贷审批标准倒推标的资产质量",
                    "content_value": "提供信贷端独特视角",
                    "to_verify": ["跟踪不同规模民企获批授信额度差异"],
                },
                {
                    "direction_type": "普通投资者避坑",
                    "title": "看到大股东增持公告先别急着冲，先看上限和下限差了多少倍",
                    "core_judgment": "需要警惕个别公司高调宣布上限却仅按最低下限象征性买入。",
                    "fact_basis": "历史回购执行率分化显著",
                    "analysis_logic": "对比授信额度上限与实际二级市场成交进度",
                    "content_value": "保护普通投资者不被文字游戏误导",
                    "to_verify": ["统计过往一年回购完成率中位数"],
                },
                {
                    "direction_type": "长期制度演进",
                    "title": "从融资市走向回报市，工具创新背后是资本市场存量博弈规则的转向",
                    "core_judgment": "当大股东用真金白银和信用背书增持时，长期耐心资本才有锚定的基本面土壤。",
                    "fact_basis": "新国九条以来分红与回购金额创历史同期新高",
                    "analysis_logic": "连接宏观货币工具创新与微观公司治理改善",
                    "content_value": "兼具宏观视野与中长期参考意义",
                    "to_verify": ["对比海外成熟市场回购注销占总市值比重"],
                },
            ],
        }

    def _opinion_scoring_payload(self) -> dict:
        return {
            "evaluations": [
                {
                    "index": i,
                    "scores": {
                        "independence": {"score": 88 - i * 2, "reason": "跳出了利好复述，切入资金利差与注销条款"},
                        "fact_basis": {"score": 85 - i, "reason": "有专项贷款利率2.25%及首批披露公告支撑"},
                        "info_increment": {"score": 86 - i * 2, "reason": "提供了区分注销式回购与员工持股的实操增量"},
                        "logic_completeness": {"score": 85 - i, "reason": "利率成本—股息收益—行为动机闭环严密"},
                        "reader_resonance": {"score": 82, "reason": "切中散户看公告防踩坑的痛点"},
                        "industry_value": {"score": 84, "reason": "有助于筛选现金流龙头"},
                        "discussion_space": {"score": 80, "reason": "利差边界具备理性讨论空间"},
                    },
                    "overall_comment": f"候选方向 {i + 1} 论证扎实",
                }
                for i in range(5)
            ]
        }

    def _outline_payload(self) -> dict:
        return {
            "title_suggestion": "先进封装与HBM扩产提速：国产半导体后道设备谁能真正兑现订单？",
            "lead_idea": "从晶圆厂资本开支结构转向先进封装切入，指出价值量正从传统焊线向混合键合、临时键合与高并发测试机迁移。",
            "sections": [
                {
                    "heading": "一、后摩尔时代资本开支的结构性转向",
                    "purpose": "交代真实产业事件背景",
                    "key_points": ["CoWoS与HBM堆叠层数提升拉动后道设备占比上升", "传统消费级封测稼动率温和复苏与高端先进封装满产并存"],
                    "evidence_needed": ["关联热点披露的扩产产线规划与测试时长变化"],
                    "target_words": 450,
                },
                {
                    "heading": "二、产业链上下游拆解：哪些环节壁垒最高",
                    "purpose": "分析价值传导与竞争壁垒",
                    "key_points": ["上游核心零部件（精密运动台、高精密光学镜头）仍待突破", "中游减薄、键合、晶圆级检测与SoC/存储测试机单机价值量跃升", "下游封测厂利润受制于折旧与大客户议价"],
                    "evidence_needed": ["各环节国产化率区间与认证周期"],
                    "target_words": 650,
                },
                {
                    "heading": "三、行业景气不等于普涨：甄别真订单与概念炒作",
                    "purpose": "独立判断与企业研究方法",
                    "key_points": ["看合同负债与发出商品而非仅看送样传闻", "区分产线Demo样机验证通过与批量重复订单"],
                    "evidence_needed": ["本地公司研究卡片中的主营构成与合同阶段"],
                    "target_words": 500,
                },
                {
                    "heading": "四、不可忽视的三大产业风险",
                    "purpose": "客观提示风险",
                    "key_points": ["海外高端零部件断供或交期延长风险", "下游产线扩产节奏不及预期", "同质化中低端测试设备价格竞争"],
                    "evidence_needed": ["行业周期历史波动特征"],
                    "target_words": 350,
                },
            ],
            "key_data_needed": ["合同负债增速", "样机验证转批量周期"],
            "chain_points": ["核心零部件 -> 前道/后道先进封装设备 -> 晶圆级封测厂 -> AI算力芯片客户"],
            "risk_points": ["验证周期长达12-18个月", "毛利率受新机调试成本扰动"],
            "closing_idea": "回归财务报表里的合同负债与重复订单率，耐心跟踪具备核心工艺卡位能力的设备商。",
        }

    def _micro_variants_payload(self) -> dict:
        if self.scenario == "chain":
            return {
                "variants": [
                    {
                        "variant_key": "A",
                        "variant_label": "观点鲜明型",
                        "title": "AI算力扩产不等于产业链雨露均沾，利润正在向光芯片与液冷电源卡位环节集中",
                        "lead_paragraph": "北美与国内云厂商同步上调算力资本开支，但二级市场最容易犯的错，就是把行业需求高增直接等同于所有相关公司业绩增长。",
                        "content": "云厂商新一轮算力招标启动，800G需求延续高景气，1.6T进入小批量导入。但算力需求爆发绝不代表整条产业链雨露均沾。\n\n拆开上下游看，上游高速光芯片、CW光源与磷化铟衬底扩产周期长，掌握配额的环节拥有定价权；中游光模块封装与AI服务器代工分化极大，只有进入头部云厂直供名单且良率过关的企业才能兑现毛利，边缘代工厂反而面临压价和垫资压力；配套的高功率服务器电源与冷板式液冷因单柜功耗突破40kW而迎来刚性升级。\n\n同时必须警惕两大风险：一是上游核心物料紧缺限制实际出货，二是下一代CPO或硅光方案迭代带来的技术路线切换风险。看懂谁卡住瓶颈，比盲目追逐算力概念标签重要得多。",
                        "core_viewpoint": "算力产业链价值向光芯片、直供头部光模块与高功率电源液冷集中，边缘组装厂面临压价风险",
                        "comparison": {
                            "opening_attraction": "直接戳破行业景气等于全员赚钱的常见误区",
                            "fact_support": "锚定800G/1.6T导入与单柜功耗突破40kW事实",
                            "info_increment": "清晰拆解光芯片、光模块封装、服务器代工、电源液冷四层传导差异",
                            "logic_completeness": "上游瓶颈—中游分化—配套升级—迭代风险闭环完整",
                            "reader_resonance": "帮投资者避开纯概念边缘标的",
                            "natural_expression": "行文干脆平实，无排比套话",
                        },
                    },
                    {
                        "variant_key": "B",
                        "variant_label": "深度分析型",
                        "title": "从一块光模块到整机柜散热：拆解AI数据中心资本开支的真实传导链",
                        "lead_paragraph": "一笔100亿元的数据中心硬件预算花出去，不同环节拿走的毛利率可能相差五倍以上。",
                        "content": "顺着数据中心采购账单往下算：AI芯片拿走大头后，网络侧的光模块与光连接占比持续抬升，但模块厂赚的是工程化响应与良率的钱，上游EML电吸收调制激光器和硅光芯片才是利润率最高的咽喉；往基础设施端看，光纤光缆受益于集群内部互联密度翻倍，而高密度机柜倒逼供电架构从传统UPS升级到HVDC高压直流，散热从风冷转向冷板液冷。\n\n这里最关键的区分是：有概念关联不等于有实际收入。不少公司仅处于送样测试甚至早期意向阶段，距离批量供货还有漫长认证期，一旦大客户压降年降幅度，缺乏核心器件自研能力的厂商增收不增利。",
                        "core_viewpoint": "按毛利率与认证壁垒拆解数据中心账单，甄别送样概念与批量直供的本质区别",
                        "comparison": {
                            "opening_attraction": "用采购账单毛利率差距具象化切入",
                            "fact_support": "涵盖芯片、光模块、光纤、HVDC电源、液冷与数据中心全环节",
                            "info_increment": "点出年降压力与送样认证周期的产业常识",
                            "logic_completeness": "资金流向与利润分配一脉相承",
                            "reader_resonance": "通俗账单视角普通读者一读就懂",
                            "natural_expression": "像产业研究员面对面拆账本",
                        },
                    },
                    {
                        "variant_key": "C",
                        "variant_label": "共情表达型",
                        "title": "每次算力板块大涨都有人追高被套：分清主业兑现与蹭概念到底有多重要",
                        "lead_paragraph": "不少普通投资者都有过类似困惑：明明看的行业大趋势一点没错，为什么买进的算力相关股票一到财报季就原形毕露？",
                        "content": "原因其实藏在产业链的残酷分工里。AI算力确实在高速扩建，但下游云巨头议价能力极强，只有手握上游紧缺光芯片配额、或者在光模块、高速铜连接、服务器电源散热环节真正拿到核心份额的公司，订单才能变成实打实的净利润。\n\n那些主业还在传统低毛利领域、只靠一纸框架合作就贴上算力标签的公司，热闹过后往往只剩一地鸡毛。看清公司在产业链里到底是不可替代的收费站，还是随时可换的搬运工，才是守住本金的第一步。",
                        "core_viewpoint": "产业看对但个股亏钱往往源于混淆了核心卡位商与边缘概念股",
                        "comparison": {
                            "opening_attraction": "从看对行业却亏在财报季的真实困惑切入",
                            "fact_support": "结合云厂商议价权与财报兑现逻辑",
                            "info_increment": "用收费站与搬运工比喻议价壁垒",
                            "logic_completeness": "痛点—产业原因—选研标准",
                            "reader_resonance": "高度贴合散户财报季体感",
                            "natural_expression": "克制诚恳，不煽情不喊单",
                        },
                    },
                ]
            }

        if self.scenario == "empathy":
            return {
                "variants": [
                    {
                        "variant_key": "A",
                        "variant_label": "观点鲜明型",
                        "title": "板块一天换三个领涨方向，普通投资者最吃亏的动作就是天天追着阳线跑",
                        "lead_paragraph": "上午看半导体冲高心动，下午见消费反弹又想切换，一天盯盘四小时下来，账户磨损往往比指数跌幅还大。",
                        "content": "在存量轮动加快的市场里，量化资金和短线席位拼的是毫秒级通道和信息速度，普通上班族隔着手机屏幕去追日内热点，从交易起跑线上就已经处于劣势。\n\n这种焦虑本质上是因为怕错过任何一次上涨，结果把原本拿得住的好公司卖在黎明前，又在热门板块情绪最拥挤的时候去接最后一棒。承认自己赚不到每一分快钱并不丢人，守住自己看得懂行业逻辑、现金流健康、估值合理的标的，把操作频率降下来，反而能找回生活和投资的主动权。",
                        "core_viewpoint": "在快速轮动行情中降低无效换手、守住能力圈比追逐日内热点更能保护普通人本金与心态",
                        "comparison": {
                            "opening_attraction": "真实还原上班族盘中频繁想换仓的心理拉扯",
                            "fact_support": "契合存量轮动与交易摩擦成本客观规律",
                            "info_increment": "拆解信息链与速度劣势背后的博弈不对等",
                            "logic_completeness": "日常体感—亏损机制—理性对策",
                            "reader_resonance": "直击普通投资者高频换仓痛点且不贩卖焦虑",
                            "natural_expression": "平实自然的人类口吻，零虚构故事",
                        },
                    },
                    {
                        "variant_key": "B",
                        "variant_label": "深度分析型",
                        "title": "为什么越努力盯盘账户越难赚钱？算清频繁换仓背后的隐性损耗账",
                        "lead_paragraph": "很多人只算单笔买卖的手续费，却很少算过一年二十次追涨杀跌累积下来的滑点与择时容错率。",
                        "content": "在震荡市里，绝大多数行业的年度涨幅往往集中在短短十几个交易日。如果因为眼红隔壁板块脉冲上涨而频繁切换持仓，大概率会在两边震荡洗盘时反复挨耳光。\n\n对没有全职调研条件的人来说，与其把精力花在猜测明天哪个题材发酵，不如每季度静下心读透两三份财报，看清企业自由现金流和行业供需拐点。慢一点，恰恰是普通人最稀缺的护城河。",
                        "core_viewpoint": "高频择时的数学胜率极低，季度维度的基本面跟踪更适合普通人",
                        "comparison": {
                            "opening_attraction": "从隐性交易损耗账切入",
                            "fact_support": "符合震荡市收益分布特征",
                            "info_increment": "给出季度财报跟踪替代日内盯盘的可执行路径",
                            "logic_completeness": "成本核算与替代方案清晰",
                            "reader_resonance": "温和理性，给读者安定感",
                            "natural_expression": "克制流畅",
                        },
                    },
                    {
                        "variant_key": "C",
                        "variant_label": "共情表达型",
                        "title": "投资本来是为了让生活更从容，别让红绿跳动的分时图绑架了下班后的心情",
                        "lead_paragraph": "收盘后还在反复翻看自选股涨幅榜、懊悔早上那笔没卖在最高点的单子，这大概是不少个人投资者最真实的疲惫瞬间。",
                        "content": "市场每天都有涨停板，但那些热闹绝大多数原本就不属于我们的认知范围。工作和家庭才是普通人最稳定的现金流来源，股票账户只是财富增值的长期工具，不该反过来吞噬日常的专注与平和。\n\n留足家庭应急备用金，用闲钱配置看懂了产业逻辑的资产，关掉盘中不必要的弹窗推送，你会发现少做几次冲动决定，收益和睡眠往往都会变好。",
                        "core_viewpoint": "用闲钱与主业现金流做底气，让投资回归服务生活的本位",
                        "comparison": {
                            "opening_attraction": "收盘后翻涨幅榜懊悔的普遍生活细节",
                            "fact_support": "基于家庭资产配置与闲钱投资常识",
                            "info_increment": "把职场主业现金流与二级市场波动风险关联思考",
                            "logic_completeness": "情绪共鸣到仓位管理自然过渡",
                            "reader_resonance": "温暖真实、不刻意煽情、不编造人物",
                            "natural_expression": "真诚自然",
                        },
                    },
                ]
            }

        # 默认：观点型微头条 & 风格学习对比场景
        latest_prompt = self.prompts[-1] if self.prompts else ""
        has_style_hint = "少用感叹号" in latest_prompt or "注销条款" in latest_prompt or "禁止套话" in latest_prompt
        prefix_note = "（已融合简洁短句与反感词规避偏好）" if has_style_hint else ""
        return {
            "variants": [
                {
                    "variant_key": "A",
                    "variant_label": "观点鲜明型",
                    "title": "超70家公司披露回购增持专项贷款：A股定价锚正转向真金白银的自由现金流",
                    "lead_paragraph": "首批超过70家上市公司密集披露回购增持专项贷款公告，合计授信上限逾300亿元，但这绝不是绩差题材股的狂欢信号。",
                    "content": f"首批超70家A股公司公告申请回购增持专项贷款，资金成本普遍在2.25%附近。看懂这件事的关键不在于数公告家数，而在于算清一笔账：谁才敢借钱买自家股票。\n\n只有股息率常年稳定在4%以上、经营现金流充沛的行业龙头，借入2.25%的专项资金增持或回购注销，才能稳定覆盖资金成本并获得正利差、增厚每股收益；反观常年亏损、现金流紧绷的公司，既过不了商业银行自主风控的关，也承受不起刚性还本付息的压力。\n\n未来看这类公告只需紧盯两个硬指标：一是回购股份到底注销不注销，二是最终实际买入金额占上限的比例。真注销、真掏钱的公司，正在重塑A股的价值底盘。{prefix_note}",
                    "core_viewpoint": "专项贷款以市场化利差筛选出高股息真现金流龙头，回购是否注销是核心试金石",
                    "comparison": {
                        "opening_attraction": "用70家与300亿真实规模切入，立刻否定普涨误判",
                        "fact_support": "引用70家、300亿元与2.25%利率核心事实",
                        "info_increment": "给出4%股息率正利差模型与两条读公告硬指标",
                        "logic_completeness": "事件—利差账本—银行风控—实操检验四步递进",
                        "reader_resonance": "直接教投资者怎么看回购公告不踩坑",
                        "natural_expression": "自然犀利，无排比与反问套话",
                    },
                },
                {
                    "variant_key": "B",
                    "variant_label": "深度分析型",
                    "title": "拆解2.25%回购增持再贷款背后的三方账本：大股东、银行与中小投资者",
                    "lead_paragraph": "一项资本市场新工具能不能走远，取决于参与三方的利益能不能算平。",
                    "content": "对大股东与上市公司而言，当估值处于历史低位、分红收益率显著高于2.25%融资成本时，申请专项贷款增持是一笔划算的长期财务投资；对商业银行而言，政策明确自主决策、自担风险，这决定了信贷资源必然优先投向资产负债表健康的央国企与细分制造业隐形冠军；对普通投资者而言，回购并注销直接减少总股本，相当于在不追加投入的情况下提升了持股含金量。\n\n仍需跟踪的是后续季度实际提款与二级市场成交进度，防止个别公司只发公告赚吆喝。",
                    "core_viewpoint": "从大股东利差、银行风控与股本缩减三方账本解析工具长效机制",
                    "comparison": {
                        "opening_attraction": "三方算账框架清晰",
                        "fact_support": "紧扣自主决策自担风险与2.25%利率规则",
                        "info_increment": "引入商业银行信贷审批视角",
                        "logic_completeness": "三方激励相容分析严密",
                        "reader_resonance": "客观透彻",
                        "natural_expression": "沉稳专业",
                    },
                },
                {
                    "variant_key": "C",
                    "variant_label": "共情表达型",
                    "title": "经历过口号式护盘的老股民都明白：愿意借钱注销股份的才是真诚意",
                    "lead_paragraph": "过去几年不少投资者之所以对部分增持回购公告脱敏，是因为见过太多雷声大雨点小的文字游戏。",
                    "content": "有的公司喊出几亿回购上限，到期一看只买了零头；有的低价回购完转头做极低门槛的激励，普通股东并没分到多少实惠。而这一批专项贷款最大的不同，在于真有银行信贷审核把关，且越来越多现金牛龙头明确写进了注销减资条款。\n\n市场信心的修复从来不靠口号，靠的就是这种一笔一划写进章程、真金白银缩减股本的实在动作。",
                    "core_viewpoint": "银行信贷把关叠加注销减资条款，回应了投资者对过往形式化回购的关切",
                    "comparison": {
                        "opening_attraction": "道出投资者对以往口号式回购的真实审慎心理",
                        "fact_support": "对比历史执行痛点与当前注销条款变化",
                        "info_increment": "点明信贷约束与减资条款的治理意义",
                        "logic_completeness": "历史痛点—机制改进—信心修复",
                        "reader_resonance": "高度贴合老股民真实感受",
                        "natural_expression": "平实自然",
                    },
                },
            ]
        }

    def _deep_article_payload(self) -> dict:
        return {
            "title": "先进封装与HBM扩产潮深度拆解：国产半导体后道设备谁在兑现真订单？",
            "lead_paragraph": "随着AI算力芯片普遍采用CoWoS与HBM高多层堆叠工艺，半导体资本开支增量正加速向晶圆减薄、混合键合与高并发测试设备倾斜。",
            "content": (
                "## 一、后摩尔时代资本开支的结构性迁移\n\n"
                "当先进制程微缩逼近物理与成本极限，通过2.5D/3D先进封装提升互连密度成为算力芯片迭代的主航道。"
                "据关联产业研究资料，HBM堆叠层数从8层迈向12层乃至16层，芯片厚度大幅减薄，单颗芯片晶圆级测试时长成倍增加，直接拉动后道核心设备在产线投资中的占比抬升。\n\n"
                "## 二、产业链上下游传导：高壁垒卡位与低端同质化分化\n\n"
                "从上游核心零部件看，超高精密气浮运动台、高数值孔径光学检测镜头与高频探针卡仍是制约产能爬坡的关键咽喉；"
                "中游设备端，超精密晶圆减薄机、混合键合设备、三维形貌量测以及SoC/高带宽存储测试机技术壁垒最高，头部厂商一旦通过晶圆厂与封测龙头产线验证，客户粘性极强；"
                "而在传统引线键合与中低端分选环节，行业存量竞争依然激烈，并不能简单套用先进封装的高估值逻辑。\n\n"
                "## 三、核心企业跟踪框架：用合同负债与验证阶段甄别真伪\n\n"
                "结合本地上市公司研究卡片（如长川科技、华峰测控等测试设备企业公开资料），判断一家设备公司是否真正受益，不能只听概念传闻，必须核对三项硬指标："
                "第一，产线机器是处于早期Demo送样还是已进入批量重复采购；第二，资产负债表中的合同负债与发出商品是否连续两个季度同步增长；第三，高端机型收入占比是否带动综合毛利率企稳回升。\n\n"
                "## 四、风险提示与理性结语\n\n"
                "仍需清醒看到三大潜在风险：一是高端光学与精密机械零部件海外交期波动；二是先进封装新工艺验证周期通常长达12至18个月，短期业绩兑现节奏切忌线性外推；"
                "三是若下游AI服务器资本开支阶段性放缓，设备扩产招标可能顺延。唯有紧盯真实产线验证与财报合同负债转化，才能在硬科技长跑中去伪存真。"
            ),
            "core_viewpoint": "先进封装设备红利高度集中在减薄、键合、量测与高端测试机环节，须以合同负债和重复订单甄别真伪",
            "sections": [
                {"heading": "一、后摩尔时代资本开支的结构性迁移"},
                {"heading": "二、产业链上下游传导：高壁垒卡位与低端同质化分化"},
                {"heading": "三、核心企业跟踪框架：用合同负债与验证阶段甄别真伪"},
                {"heading": "四、风险提示与理性结语"},
            ],
            "data_sources": ["关联热点与行业研究资料", "本地上市公司公开研究卡片"],
            "unverified_notes": ["具体单一晶圆厂招标份额需对照正式中标公告核实"],
        }

    def _titles_payload(self) -> dict:
        return {
            "titles": [
                {
                    "style_type": "观点型",
                    "content": "超70家公司申请回购增持贷款：真正受益的是高股息真现金流龙头",
                    "attraction_point": "开门见山给出筛选标准",
                    "applicable_style": "观点型微头条",
                    "potential_issue": "需在正文核对最新披露家数",
                },
                {
                    "style_type": "悬念型",
                    "content": "同样是2.25%回购增持贷款，为什么有的公司增厚收益、有的却只是赚吆喝？",
                    "attraction_point": "指向注销条款与执行率差异",
                    "applicable_style": "深度拆解",
                    "potential_issue": "避免泛指具体合规公司",
                },
                {
                    "style_type": "信息差型",
                    "content": "读懂回购增持贷款公告的两个关键细节：股息利差与注销减资条款",
                    "attraction_point": "直接提供实操读公告方法",
                    "applicable_style": "干货分析",
                    "potential_issue": "标题偏理性稳重",
                },
                {
                    "style_type": "产业分析型",
                    "content": "2.25%专项贷款落地：商业银行风控正在帮A股筛选核心现金牛资产",
                    "attraction_point": "从信贷风控切入资产定价",
                    "applicable_style": "机构视角解读",
                    "potential_issue": "需说明银行自主决策原则",
                },
                {
                    "style_type": "情绪共鸣型",
                    "content": "看惯了雷声大雨点小的口号式增持，真金白银注销股本才最让人安心",
                    "attraction_point": "贴合中小股东对真实回报的期待",
                    "applicable_style": "共情型观点",
                    "potential_issue": "语气需保持客观克制",
                },
            ]
        }

    def _optimizer_payload(self) -> dict:
        return {
            "revised_title": "先进封装扩产潮深度拆解：从上游零部件到高端测试机的价值传导与订单甄别",
            "revised_lead": "HBM堆叠升至12-16层倒逼后道工艺革新，上游精密部件与中游键合量测测试设备迎来确定性卡位窗口。",
            "revised_content": (
                "## 一、后摩尔时代资本开支的结构性迁移\n\n"
                "算力芯片采用CoWoS与HBM高多层堆叠（8层向12/16层演进），晶圆减薄与晶圆级高并发测试时长成倍增加。\n\n"
                "## 二、全产业链价值传导深拆（已强化上下游议价权分析）\n\n"
                "上游精密气浮台、光学镜头与探针卡毛利率最高但国产化率最低；中游减薄机、混合键合机、三维量测与高端存储/SoC测试机单机价值量显著放大；"
                "下游封测代工厂重资产折旧压力较大，设备商在扩产早期的业绩弹性往往先于封测代工兑现。\n\n"
                "## 三、核心企业验证指标与四大风险提示\n\n"
                "重点核查合同负债、发出商品与重复订单比例；警惕海外核心部件交期、12-18个月长验证周期及下游资本开支波动风险。"
            ),
            "core_viewpoint": "先进封装价值链中上游核心部件与中游高端减薄键合测试设备弹性优于重资产封测组装",
            "change_summary": "强化了上游精密部件、中游核心设备与下游重资产封测三层毛利与现金流弹性对比",
            "remaining_to_verify": ["核对目标公司最新季报合同负债余额"],
        }

    def _fact_check_payload(self) -> dict:
        return {
            "overall_status": "pass",
            "summary": "核心事件与政策利率均有已关联事实素材支撑，未发现编造公司订单或违规荐股表述。",
            "claims": [
                {
                    "statement": "首批超70家公司公告申请回购增持专项贷款，利率在2.25%附近",
                    "category": "新闻与政策事实",
                    "status": "sourced",
                    "evidence_or_issue": "与项目已关联热点事实素材一致",
                    "fix_suggestion": "",
                },
                {
                    "statement": "只有股息率常年稳定在4%以上的龙头才具备稳定正利差",
                    "category": "分析推演",
                    "status": "opinion",
                    "evidence_or_issue": "属于基于利率与分红率的财务逻辑判断",
                    "fix_suggestion": "",
                },
            ],
            "twelve_checks": [
                {"check_no": no, "check_name": name, "status": "sourced", "finding": "已核对关联事实素材无冲突"}
                for no, name in fact_check_service.TWELVE_CHECK_ITEMS
            ],
            "company_warnings": [],
            "investment_warnings": [],
        }

    def _diagnosis_payload(self) -> dict:
        return {
            "dimensions": {
                "fact_accuracy": {"score": 86, "reason": "关键数字与关联事实素材吻合，无虚构订单"},
                "independent_view": {"score": 90, "reason": "提出利差筛选与注销条款试金石，非新闻复述"},
                "info_increment": {"score": 87, "reason": "拆解了银行自主风控与三方账本"},
                "logic_completeness": {"score": 88, "reason": "事件—原因—产业/财务逻辑—实操指标闭环"},
                "opening_attraction": {"score": 85, "reason": "首句即打破普涨误区"},
                "natural_expression": {"score": 89, "reason": "语言自然平实，无AI腔排比与生硬提问"},
                "industry_value": {"score": 84, "reason": "提供清晰的上市公司筛选维度"},
                "reader_resonance": {"score": 85, "reason": "回应普通股东对口号式回购的真实关切"},
            },
            "strengths": ["观点独立鲜明", "算账逻辑通俗透彻", "无AI套话"],
            "issues": ["可进一步补充具体行业分红率分布案例"],
            "must_fix": [],
            "suggestions": ["发布前再次核对最新披露公司总数"],
            "optional_directions": ["后续可专题对比注销式回购与股权激励回购的长期股价表现"],
            "summary": "是一篇有事实依据、有独立判断、有实操信息增量的高质量财经原创内容。",
        }


# ==============================================================================
# 测试一：观点型微头条（完整 9 步闭环验收）
# ==============================================================================
def test_acceptance_1_viewpoint_micro_headline(fcp_workspace):
    tid, _ = hot_topics_repo.create_hot_topic(
        title="首批超70家A股上市公司披露回购增持专项贷款公告，合计上限超300亿元",
        summary="专项再贷款年利率1.75%，商业银行贷款利率原则上不超过2.25%，自主决策、自担风险，集中在股息率4%以上高股息行业龙头。",
        source_name="权威财经快讯（测试样本）",
        published_at="2026-12-23 19:30:00",
        industries=["A股"],
    )
    art_ref = material_storage.save_pasted_material(
        title="上市公司回购注销与市值管理制度解读",
        content="注销式回购直接减少注册资本并增厚EPS，而用于员工持股计划的回购需关注后续授予价格。" * 5,
        industry="A股",
    )
    relations_repo.link_topic_article(tid, art_ref["id"])

    # 1 & 2. 读取热点并自动整理事实素材与观点素材
    proj = writing_studio_repo.create_project(
        title="回购增持专项贷款首批落地深评",
        article_type="viewpoint_micro",
        industry="A股",
        theme_input="超70家公司申请2.25%回购增持贷款，对A股生态意味着什么",
        hot_topic_id=tid,
        related_article_ids=[art_ref["id"]],
    )
    assoc = material_integrator.auto_associate_materials(proj["id"])
    assert assoc["counts"]["fact"] >= 1
    assert assoc["counts"]["opinion"] >= 1
    mats = writing_studio_repo.list_materials(proj["id"])
    assert any(m["material_role"] == "fact" for m in mats)
    assert any(m["material_role"] == "opinion" for m in mats)

    client = _ScenarioAIClient(scenario="viewpoint")

    # 3 & 4. 提炼 5 个观点并执行 7 维评分
    op_res = opinion_engine.generate_opinions_for_project(proj["id"], client=client)
    assert len(op_res["opinions"]) == 5
    assert op_res["extraction"]["most_noteworthy"]
    for op in op_res["opinions"]:
        assert op["weighted_score"] > 0
        assert len(op["scores"]["dimensions"]) == 7

    # 5. 选择一个观点确认
    chosen = writing_studio_repo.select_opinion(proj["id"], op_res["opinions"][0]["id"])
    assert chosen["is_selected"] is True

    # 6. 生成三个不同风格版本 A / B / C
    gen_res = article_generator.generate_micro_headlines(proj["id"], client=client)
    variants = gen_res["articles"]
    assert [v["variant_key"] for v in variants] == ["A", "B", "C"]
    # 验证具有真正独立观点、无 AI 套话、且不是简单复述新闻摘要
    main_art = variants[0]
    assert "正利差" in main_art["content"] and "注销" in main_art["content"]
    assert writing_strategies.detect_ai_cliches(main_art["content"]) == []
    assert "你怎么看" not in main_art["content"]

    # 7. 生成 5 个备选标题
    titles = title_opening_optimizer.generate_titles_for_article(main_art["id"], client=client)
    assert len(titles) == 5

    # 8. 执行事实核查与文章质量诊断
    fc = fact_check_service.run_fact_check(main_art["id"], client=client)
    assert fc["realtime_available"] is False
    diag = article_diagnosis_service.diagnose_article(main_art["id"], client=client)
    assert diag["overall_score"] >= 80.0
    assert diag["fact_accuracy_capped"] is False

    # 9. 保存为已完成作品
    final_art = writing_studio_repo.set_article_publish_status(main_art["id"], "completed")
    assert final_art["publish_status"] == "completed"


# ==============================================================================
# 测试二：产业链微头条（上下游拆解、区分行业景气与个股兑现、提示风险）
# ==============================================================================
def test_acceptance_2_industry_chain_micro_headline(fcp_workspace):
    tid, _ = hot_topics_repo.create_hot_topic(
        title="云厂商上调AI算力基础设施资本开支，800G需求延续高增且单机柜功耗突破40kW",
        summary="光连接、服务器电源与液冷散热同步迎来规格升级。",
        source_name="产业研究快讯（测试样本）",
        published_at="2026-12-24 08:30:00",
        industries=["AI算力", "光通信"],
    )
    proj = writing_studio_repo.create_project(
        title="AI算力扩产产业链价值传导分析",
        article_type="chain_micro",
        industry="AI算力",
        theme_input="算力资本开支高增下芯片、光模块、电源与液冷的真实受益分化",
        hot_topic_id=tid,
    )
    material_integrator.auto_associate_materials(proj["id"])
    writing_studio_repo.create_manual_opinion(
        proj["id"],
        title="算力扩产不等于产业链全员赚钱，利润向光芯片与高功率液冷电源集中",
        core_judgment="必须区分掌握上游核心器件配额的直供龙头与仅靠送样蹭概念的边缘组装厂。",
        fact_basis="800G/1.6T升级与单柜功耗突破40kW",
        analysis_logic="上游光芯片扩产慢享溢价，中游代工受制良率与年降，电源液冷迎刚性升级",
    )

    client = _ScenarioAIClient(scenario="chain")
    variants = article_generator.generate_micro_headlines(proj["id"], client=client)["articles"]
    assert len(variants) == 3
    body_all = "\n".join(v["content"] for v in variants)

    # 验证 5 项产业链核心要求
    for seg in ("光芯片", "光模块", "服务器", "电源", "液冷"):
        assert seg in body_all
    assert "雨露均沾" in variants[0]["content"] or "有概念关联不等于有实际收入" in body_all
    assert "风险" in variants[0]["content"] and ("CPO" in variants[0]["content"] or "紧缺" in variants[0]["content"])


# ==============================================================================
# 测试三：共情型微头条（自然共鸣、不刻意煽情、有独立观点、零虚构个人经历）
# ==============================================================================
def test_acceptance_3_empathy_micro_headline(fcp_workspace):
    proj = writing_studio_repo.create_project(
        title="板块快速轮动下普通投资者的换仓焦虑",
        article_type="empathy_micro",
        industry="A股",
        theme_input="普通上班族在震荡轮动行情中频繁追涨杀跌的真实心态与破局思考",
    )
    writing_studio_repo.create_manual_opinion(
        proj["id"],
        title="少追日内脉冲热点，守住主业现金流与看得懂的资产才是普通人的优势",
        core_judgment="普通投资者拼不过通道速度，降低换手率才能避免反复磨损本金与生活心力。",
    )
    client = _ScenarioAIClient(scenario="empathy")
    variants = article_generator.generate_micro_headlines(proj["id"], client=client)["articles"]
    assert len(variants) == 3

    for v in variants:
        assert writing_strategies.detect_ai_cliches(v["content"]) == []
        assert title_opening_optimizer.check_opening_compliance(v["content"]) == []
        for fake_story in ("我有个朋友", "我表哥", "我认识一位大爷", "崩溃大哭"):
            assert fake_story not in v["content"]
        assert v["core_viewpoint"]


# ==============================================================================
# 测试四：财经深度文章（生成大纲 -> 修改确认大纲 -> 全文 -> 强化产业链 -> 核查 -> 诊断 -> 多版本保存）
# ==============================================================================
def test_acceptance_4_deep_financial_article(fcp_workspace):
    tid, _ = hot_topics_repo.create_hot_topic(
        title="HBM堆叠迈向12至16层，先进封装产线扩产带动减薄键合与测试设备需求",
        summary="CoWoS与HBM产能持续扩张，晶圆级测试时长翻倍。",
        industries=["半导体"],
    )
    comp_id = companies.create_company(
        "华峰测控",
        stock_code="688200",
        exchange="上海证券交易所",
        industry="半导体",
        main_business="半导体自动化测试系统的研发、生产和销售",
        chain_position="中游半导体测试设备核心企业",
    )
    proj = writing_studio_repo.create_project(
        title="国产半导体先进封装与测试设备深度研究",
        article_type="deep_article",
        industry="半导体",
        theme_input="HBM与CoWoS扩产周期中，国产后道设备哪些环节真正兑现订单",
        hot_topic_id=tid,
        target_length=2200,
    )
    material_integrator.add_hot_topic_materials(proj["id"], tid)
    material_integrator.add_company_material(proj["id"], comp_id)
    writing_studio_repo.create_manual_opinion(
        proj["id"],
        title="先进封装设备红利集中在减薄、混合键合与高并发测试机，需用合同负债验真",
        core_judgment="高壁垒卡位设备商弹性优于传统低端封测，但须警惕12-18个月长验证周期。",
        fact_basis="HBM层数升级与本地测试设备公司公开业务档案",
    )

    client = _ScenarioAIClient(scenario="deep")

    # 1 & 2. 生成大纲 -> 用户修改大纲并确认
    outline = outline_engine.generate_outline_for_project(proj["id"], target_length=2200, client=client)
    assert len(outline["sections"]) == 4
    modified_sections = list(outline["sections"])
    modified_sections[2]["heading"] = "三、核心企业跟踪：紧盯合同负债、发出商品与重复订单（用户修订）"
    confirmed_outline = writing_studio_repo.update_outline(
        outline["id"],
        title_suggestion="先进封装扩产潮：如何用财务硬指标筛选国产设备真龙头？",
        sections=modified_sections,
        confirm=True,
    )
    assert confirmed_outline["is_confirmed"] is True
    assert confirmed_outline["is_user_edited"] is True

    # 3. 生成深度全文（验证修订后的大纲已注入 Prompt）
    deep_art = article_generator.generate_deep_article(proj["id"], write_mode="full", target_length=2200, client=client)["article"]
    assert "用户修订" in client.prompts[-1]
    assert deep_art["version_no"] == 1
    assert "风险" in deep_art["content"]

    # 4. 单项优化：增加产业链分析（生成 v2）
    opt_res = article_optimizer.optimize_article(deep_art["id"], "add_industry_chain", client=client)
    assert opt_res["article"]["version_no"] == 2

    # 5 & 6. 执行事实核查与文章质量诊断
    fc = fact_check_service.run_fact_check(deep_art["id"], client=client)
    assert len(fc["twelve_checks"]) == 12
    diag = article_diagnosis_service.diagnose_article(deep_art["id"], client=client)
    assert diag["overall_score"] > 0

    # 7. 用户手动微调保存 v3，验证 v1 / v2 / v3 全部完整保留
    v3_art = writing_studio_repo.append_article_version(
        deep_art["id"],
        content=opt_res["after_content"] + "\n\n（作者审校注：发布前人工核对三季报合同负债明细。）",
        change_type="user_edit",
        change_note="终审补充核对注记",
        mark_manual=True,
    )
    assert v3_art["version_no"] == 3
    versions = writing_studio_repo.list_article_versions(deep_art["id"])
    assert [v["version_no"] for v in versions] == [3, 2, 1]


# ==============================================================================
# 测试五：个人风格学习（修改偏好 -> 保存优秀案例 -> 提交文章修改意见 -> 再次生成同主题自动注入）
# ==============================================================================
def test_acceptance_5_personal_style_learning(fcp_workspace):
    # 1. 修改用户全局写作偏好
    pref_id = preferences_repo.save_preference(
        profile_name="硬核现金流研究号",
        account_positioning="只讲真数据与财务常识的A股独立评论员",
        writing_style="短句为主，少用感叹号，直接给算账过程",
        forbidden_phrases=["史诗级利好", "躺赢"],
        custom_instructions="分析回购必须区分是否注销条款",
        is_active=True,
    )
    assert pref_id > 0

    # 2. 保存一篇优秀案例（用于学习结构与表达方法）
    preferences_repo.add_writing_example(
        title="高股息资产算账范文",
        content="这是一段仅用于结构示范的范文正文，不应被直接复制进新文章。" * 3,
        example_type="positive",
        preference_id=pref_id,
        excellent_reason="首段直接算融资成本与股息率利差账",
        structure_notes="事件切入 -> 利差算账 -> 风险边界",
        tags=["A股", "回购"],
    )

    # 3. 对上一篇生成的文章提交修改意见
    prev_art = writing_studio_repo.create_generated_article(
        article_type="viewpoint_micro",
        industry="A股",
        title="前期A股回购短评",
        content="前期初稿内容。",
    )
    style_learning_service.submit_article_feedback(
        generated_article_id=prev_art["id"],
        feedback_tags=["缺少产业链分析", "信息增量不足"],
        other_comment="下次写A股回购要加上商业银行信贷审批视角",
        disliked_expressions="无脑看多",
    )

    # 4 & 5. 再次创建同主题（A股回购）创作项目并生成文章，验证历史偏好、案例方法与反馈意见均已注入 Prompt
    proj2 = writing_studio_repo.create_project(
        title="二批回购增持专项贷款跟踪",
        article_type="viewpoint_micro",
        industry="A股",
        theme_input="后续批次上市公司回购增持贷款观察",
    )
    writing_studio_repo.create_manual_opinion(
        proj2["id"],
        title="持续跟踪回购注销执行率",
        core_judgment="信贷审批与注销减资共同构成筛选器。",
    )
    client = _ScenarioAIClient(scenario="viewpoint")
    arts = article_generator.generate_micro_headlines(proj2["id"], client=client)["articles"]
    sent_prompt = client.prompts[-1]

    assert "少用感叹号" in sent_prompt
    assert "分析回购必须区分是否注销条款" in sent_prompt
    assert "首段直接算融资成本与股息率利差账" in sent_prompt
    assert "商业银行信贷审批视角" in sent_prompt
    assert "无脑看多" in sent_prompt
    # 严禁将优秀案例原文整段塞进 Prompt
    assert "这是一段仅用于结构示范的范文正文" not in sent_prompt
    assert "已融合简洁短句与反感词规避偏好" in arts[0]["content"]


# ==============================================================================
# 测试六：数据与稳定性（重启恢复、版本持久、导出、调用失败主备自动恢复、Key零泄露、多模型切换）
# ==============================================================================
def test_acceptance_6_data_persistence_recovery_security_and_switching(fcp_workspace, monkeypatch):
    fake_secret = "sk-super-secret-phase3-never-leak-998877"

    # 配置两个不同服务商与多个任务模型路由，测试不同任务模型切换 + 主模型故障自动切换备用模型
    providers = ai_provider_repo.list_providers()
    openai_p = next(p for p in providers if p["protocol"] == "openai")
    compat_p = next(p for p in providers if p["protocol"] == "openai_compatible")
    ai_provider_repo.update_provider(openai_p["id"], api_key=fake_secret, enabled=True)
    ai_provider_repo.update_provider(compat_p["id"], api_key=fake_secret, enabled=True)

    m_primary_broken = ai_provider_repo.create_model(
        provider_id=openai_p["id"],
        model_name="broken-primary-model",
        display_name="故障主模型",
        enabled=True,
    )
    m_backup_ok = ai_provider_repo.create_model(
        provider_id=compat_p["id"],
        model_name="healthy-backup-model",
        display_name="健康备用模型",
        enabled=True,
    )
    m_deep_model = ai_provider_repo.create_model(
        provider_id=compat_p["id"],
        model_name="deep-research-pro",
        display_name="深度长文专用模型",
        enabled=True,
    )
    for mid in (m_primary_broken, m_backup_ok, m_deep_model):
        ai_provider_repo.record_model_test_result(mid, ok=True, message="连接正常", latency_ms=50)

    ai_provider_repo.set_default_model(m_primary_broken)
    ai_provider_repo.set_fallback_model(m_backup_ok)

    # 为不同任务绑定不同主备模型（验证 7：多任务模型切换正常）
    ai_provider_repo.set_task_route("micro_headline_writing", m_primary_broken)
    ai_provider_repo.set_task_route("deep_article_writing", m_deep_model)
    ai_provider_repo.set_task_route("opinion_analysis", m_backup_ok)

    mgr = ai_provider_manager.AIProviderManager()
    p_micro, fb_micro, _ = mgr.resolve_models_for_task("micro_headline_generation")
    p_deep, _, _ = mgr.resolve_models_for_task("deep_article_generation")
    p_op, _, _ = mgr.resolve_models_for_task("opinion_extraction")
    assert p_micro["model_name"] == "broken-primary-model"
    assert fb_micro["model_name"] == "healthy-backup-model"
    assert p_deep["model_name"] == "deep-research-pro"
    assert p_op["model_name"] == "healthy-backup-model"

    # 验证 5：模拟主模型超时/报错后，AIProviderManager 自动切换备用模型恢复成功，且不暴露 Key
    scenario_helper = _ScenarioAIClient(scenario="viewpoint")

    def _mock_invoke(self, model_record, *, prompt, system=None, max_tokens=2048, override_retries=None):
        if model_record["model_name"] == "broken-primary-model":
            raise AdapterError(f"模拟上游网关 502 错误（附带敏感串测试 {fake_secret}）")
        out = scenario_helper.complete(prompt, system=system, max_tokens=max_tokens)
        return (
            AdapterChatResponse(
                text=out,
                model=model_record["model_name"],
                usage=TokenUsage(prompt_tokens=120, completion_tokens=260, total_tokens=380),
            ),
            45,
            0,
        )

    monkeypatch.setattr(ai_provider_manager.AIProviderManager, "_invoke_single_model", _mock_invoke)

    proj = writing_studio_repo.create_project(
        title="稳定性与主备故障恢复测试项目",
        article_type="viewpoint_micro",
        industry="A股",
        theme_input="回购增持再贷款稳定性测试",
    )
    writing_studio_repo.create_manual_opinion(
        proj["id"], title="核心观点", core_judgment="关注注销与现金流利差。"
    )
    # 写入未提交编辑缓冲草稿
    writing_studio_repo.update_session(
        proj["id"], current_step="editing", draft_buffer="未完成草稿内容：重启后仍在"
    )

    generated = article_generator.generate_micro_headlines(proj["id"])["articles"]
    assert len(generated) == 3
    # 主模型失败后自动由 healthy-backup-model 完成生成！
    assert generated[0]["model_name"] == "healthy-backup-model"

    # 追加手动编辑生成 v2
    art_id = generated[0]["id"]
    writing_studio_repo.append_article_version(
        art_id, content=generated[0]["content"] + "\n人工补充核实备注。", change_type="user_edit"
    )

    # 验证 1, 2, 3：模拟软件关闭重新启动（重新执行 db.init_db），检查草稿缓冲与历史版本完好无损
    db.init_db()
    sess_after_restart = writing_studio_repo.get_or_create_session(proj["id"])
    assert sess_after_restart["draft_buffer"] == "未完成草稿内容：重启后仍在"
    vers_after_restart = writing_studio_repo.list_article_versions(art_id)
    assert [v["version_no"] for v in vers_after_restart] == [2, 1]

    # 验证 4：检查 TXT 与 DOCX 均正常导出
    assert "人工补充核实备注" in works_export_service.export_article_txt(art_id)
    docx_raw = works_export_service.export_article_docx_bytes(art_id)
    assert "人工补充核实备注" in material_storage.extract_text_from_docx_bytes(docx_raw)

    # 验证 6：全方位检查 API Key 未泄露在日志过滤、数据库调用日志或前端页面中
    filt = SecretRedactingFilter()
    rec = logging.LogRecord("test", logging.ERROR, __file__, 1, f"请求头 Authorization: Bearer {fake_secret}", (), None)
    filt.filter(rec)
    assert fake_secret not in rec.getMessage()

    call_logs = ai_provider_repo.list_usage_logs(limit=20)
    assert len(call_logs) >= 2
    for row in call_logs:
        assert fake_secret not in json.dumps(row, ensure_ascii=False)

    for page_mod in ("ai_models", "ai_writing", "works_center"):
        at = AppTest.from_string(f"from finance_workbench.ui.pages import {page_mod}\n{page_mod}.render()\n", default_timeout=20)
        at.run()
        assert not at.exception
        rendered_blob = "\n".join([m.value for m in at.markdown] + [c.value for c in at.caption])
        assert fake_secret not in rendered_blob
