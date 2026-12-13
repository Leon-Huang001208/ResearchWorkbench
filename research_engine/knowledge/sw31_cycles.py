"""V2-5.5 & V2-5.6: All 31 Shenwan Level-1 Industry Cycle Playbooks + 57 Atomic Institute Skills.

Provides:
- Authoritative structured specifications for all 31 Shenwan Level-1 industries (`801010.SI`..`801980.SI`),
  including core drivers, big/small cycles, stock-leads-spot months, live chart module linkage,
  stage-based stock selection ordering, and falsification checklists.
- Authoritative registry of 57 new atomic skills (31 SW1 industry cycle skills + 4 GJ PPTX S09-S12
  report skills + 12 F5 single-indicator atomic skills + 10 high-win-rate pattern/quant/macro/flow skills),
  expanding RWB public atomic skills beyond 100+ while preserving strict <=3 skills/agent isolation.
- Generators for `docs/research_manuals/industry_cycles/`, WorkDisk `research-wiki/03-industries/`,
  and `app/research_web/skills/atomic-institute/`.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from research_engine.ingest.lake_store import (
    connect_research,
    utc_now_iso,
    verify_workdisk_identity,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sw1IndustryCycleSpec:
    index_code: str
    name: str
    slug: str
    wiki_file: str
    institute_group: str
    keywords: tuple[str, ...]
    core_drivers: str
    big_cycle: str
    small_cycle: str
    lead_lag_months: str
    live_chart_modules: tuple[str, ...]
    stage_stock_selection: str
    falsification_checklist: tuple[str, ...]


SW31_INDUSTRY_SPECS: tuple[Sw1IndustryCycleSpec, ...] = (
    Sw1IndustryCycleSpec(
        index_code="801010.SI",
        name="农林牧渔",
        slug="sw1-cycle-agriculture",
        wiki_file="ind_sw1_agriculture.md",
        institute_group="consumer",
        keywords=("农林牧渔", "农林", "牧渔", "生猪", "猪周期", "养殖", "种业", "禽链", "饲料"),
        core_drivers="能繁母猪存栏去化、粮价/豆粕饲料成本、疫病扰动与猪粮比价。",
        big_cycle="3.5–4.5 年蛛网产能周期（补栏扩张 → 深度亏损去产能 → 供给短缺涨价）。",
        small_cycle="6–12 个月季节性消费与压栏/二育库存波动周期。",
        lead_lag_months="股价平均领先全国生猪现货均价拐点 6–9 个月（见底先行、现货新高前提前见顶）。",
        live_chart_modules=(
            "commodity_spot_fundamentals_pit:hog_spot",
            "industry_alt_series_pit:sow_inventory",
        ),
        stage_stock_selection="左侧亏损去化期选头均市值最低+资产负债表稳健弹性标的；右侧反转兑现期选完全成本最低龙头；现货创历史极值时逢高兑现。",
        falsification_checklist=(
            "能繁母猪存栏连续 3 月环比转增且高于均衡线",
            "资产负债率 > 75% 且现金流枯竭触发再融资稀释",
            "猪价跌破现金成本但龙头拒绝去产能",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801030.SI",
        name="基础化工",
        slug="sw1-cycle-basic-chemicals",
        wiki_file="ind_sw1_basic_chemicals.md",
        institute_group="energy_materials",
        keywords=(
            "基础化工",
            "化工",
            "化学原料",
            "农化",
            "聚氨酯",
            "钛白粉",
            "制冷剂",
            "氟化工",
            "纯碱",
            "MDI",
        ),
        core_drivers="全球资本开支（在建工程/固定资产比）、原油/煤炭成本差、配额供给约束与下游地产/出口补库。",
        big_cycle="5–7 年产能资本开支周期（高盈利引发大规模扩产 → 产能过剩跌破现金成本 → 停产并购出清）。",
        small_cycle="12–18 个月下游制造业补库与价差（价-原料）修复周期。",
        lead_lag_months="股价通常领先化工品现货价差拐点 3–6 个月，滞后于在建工程增速见顶回落拐点。",
        live_chart_modules=(
            "commodity_spot_fundamentals_pit:chemical_spreads",
            "macro_series_pit:cn_ppi_yoy",
        ),
        stage_stock_selection="周期底部优选在建工程占比见顶回落、具备煤/气成本护城河的一体化龙头；配额刚性品种（制冷剂/磷矿）重盈利中枢抬升。",
        falsification_checklist=(
            "行业在建工程同比仍 > 25% 且新产能集中投放",
            "原油暴涨导致成本无法向下游传导、价差持续收窄",
            "下游出口订单与 PMI 新订单双弱",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801040.SI",
        name="钢铁",
        slug="sw1-cycle-steel",
        wiki_file="ind_sw1_steel.md",
        institute_group="energy_materials",
        keywords=("钢铁", "普钢", "特钢", "铁矿石", "螺纹钢", "热卷"),
        core_drivers="地产新开工与基建实物工作量、铁矿石/焦炭议价权、行政粗钢平控与制造业特钢升级。",
        big_cycle="8–10 年城镇化基建大周期 + 供给侧产能置换政策周期。",
        small_cycle="6–12 个月金三银四/金九银十社库与钢厂利润（吨钢毛利）波动。",
        lead_lag_months="股价领先螺纹钢现货与吨钢毛利拐点 2–4 个月，但受估值 PB 破净均值回归强约束。",
        live_chart_modules=(
            "commodity_spot_fundamentals_pit:rebar_spot",
            "macro_series_pit:cn_realestate_starts",
        ),
        stage_stock_selection="普钢看低 PB（<0.7）+ 行政限产政策脉冲；长期底仓仅选高壁垒特钢、油气/核电用钢及高分红龙头。",
        falsification_checklist=(
            "钢厂盈利面 < 20% 但日均铁水产量拒不减产",
            "铁矿石价格涨幅吞噬全部成材涨价",
            "地产新开工持续两位数负增长且无基建对冲",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801050.SI",
        name="有色金属",
        slug="sw1-cycle-nonferrous-metals",
        wiki_file="ind_sw1_nonferrous_metals.md",
        institute_group="energy_materials",
        keywords=(
            "有色金属",
            "有色",
            "黄金",
            "贵金属",
            "铜",
            "铝",
            "锂",
            "碳酸锂",
            "稀土",
            "小金属",
            "钴",
            "钨",
        ),
        core_drivers="全球矿山资本开支不足、美联储实际利率与美元周期、央行购金及 AI 电网/新能源需求增量。",
        big_cycle="10–15 年矿业超级周期（勘探到投产长达 7–10 年，供给刚性极强）。",
        small_cycle="1.5–3 年全球制造业 PMI 与显性库存（LME/SHFE）周期。",
        lead_lag_months="黄金股与黄金现货高度同步（0–2 个月）；铜/铝/锂股平均领先商品现货拐点 3–6 个月。",
        live_chart_modules=(
            "frameworks/embeds/gold-cycle",
            "frameworks/embeds/dollar",
            "commodity_spot_fundamentals_pit:gold_copper_lithium",
        ),
        stage_stock_selection="黄金看储量增长+克金成本（熊市避险直配 518880.SH）；铜铝选资源自给率高+低电价电解铝；锂矿严控产能出清前不接飞刀。",
        falsification_checklist=(
            "美债实际利率大幅飙升且央行购金骤停（黄金证伪）",
            "全球制造业 PMI 跌破 48 且 LME 显性库存持续累库（铜证伪）",
            "高成本矿山未停产前盲目博弈碳酸锂反转",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801080.SI",
        name="电子",
        slug="sw1-cycle-electronics",
        wiki_file="ind_sw1_electronics.md",
        institute_group="tech",
        keywords=(
            "电子",
            "半导体",
            "芯片",
            "存储",
            "消费电子",
            "PCB",
            "面板",
            "光学",
            "果链",
            "设备材料",
        ),
        core_drivers="全球半导体销售额周期、AI 算力资本开支、存储芯片合约价、智能手机/PC 换机与国产替代招标。",
        big_cycle="5–10 年技术创新大周期（PC → 移动互联 → AI 算力与端侧硬件革新）。",
        small_cycle="3–4 年全球半导体库存周期（主动去库 → 被动去库 → 主动补库 → 过热）。",
        lead_lag_months="费城半导体/A 股电子股价平均领先全球半导体月度销售额增速拐点 4–6 个月，领先晶圆厂稼动率 1–2 季。",
        live_chart_modules=(
            "frameworks/embeds/ai-economy",
            "frameworks/embeds/memory-chips-60",
            "frameworks/embeds/inference-chips-42",
            "industry_alt_series_pit:fred_semi_ppi",
        ),
        stage_stock_selection="海外算力链盯北美四大云厂 CapEx 与业绩兑现真龙头；国产半导体盯先进制程扩产与设备材料订单；大跌后严守业绩上修三分法。",
        falsification_checklist=(
            "北美四大云厂季度 CapEx 指引下修",
            "存储现货/合约价连续 2 月下跌且原厂库存天数回升",
            "高估值纯概念标的连续 2 季业绩不及预期且上方套牢盘 >= 45%",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801110.SI",
        name="家用电器",
        slug="sw1-cycle-home-appliances",
        wiki_file="ind_sw1_home_appliances.md",
        institute_group="consumer",
        keywords=("家用电器", "家电", "白电", "黑电", "小家电", "空调", "厨电", "扫地机"),
        core_drivers="内销以旧换新补贴、海外新兴市场出口份额、铜/铝/海运成本及龙头高分红自由现金流。",
        big_cycle="存量更新 + 全球化出海品牌升级长周期（格局寡头化、ROE 长期稳定 18%+）。",
        small_cycle="12–24 个月渠道排产库存、高温天气与原材料/汇率波动周期。",
        lead_lag_months="股价领先空调排产同比与出口交货值拐点 2–4 个月；高股息白电呈类债绝对收益特征。",
        live_chart_modules=(
            "macro_series_pit:cn_retail_sales",
            "commodity_spot_fundamentals_pit:copper_spot",
        ),
        stage_stock_selection="防御与震荡市优选低 PE + 高股息（>4%）白电寡头；景气弹性期精选出海高增黑电/清洁电器。",
        falsification_checklist=(
            "铜价暴涨叠加海运费翻倍吞噬毛利率",
            "渠道库存创 3 年新高引发价格战",
            "龙头下调分红比例或资本开支无序扩张",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801120.SI",
        name="食品饮料",
        slug="sw1-cycle-food-beverage",
        wiki_file="ind_sw1_food_beverage.md",
        institute_group="consumer",
        keywords=("食品饮料", "白酒", "啤酒", "乳制品", "调味品", "零食", "饮料", "茅台"),
        core_drivers="居民收入预期与商务宴请活跃度、高端白酒批价与渠道库存周期、大众品成本与渠道变革。",
        big_cycle="5–8 年白酒消费升级与渠道去库存周期（批价周期决定估值中枢）。",
        small_cycle="6–12 个月春节/中秋动销旺季与渠道回款节奏。",
        lead_lag_months="白酒股价领先报表营收增速拐点 2–3 个季度，与高端飞天批价边际变化高度同步（领先 1–3 个月）。",
        live_chart_modules=("macro_series_pit:cn_cpi_yoy", "macro_series_pit:cn_m1_yoy"),
        stage_stock_selection="白酒左侧看批价企稳+渠道库存去化+股息率锚；大众品看零食量贩/功能饮料等新渠道放量单品。",
        falsification_checklist=(
            "核心大单品批价跌破经销商打款成本线引发倒挂抛货",
            "应收账款/合同负债恶化表明向渠道压货",
            "估值 > 35x PE 但业绩增速降至个位数",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801130.SI",
        name="纺织服饰",
        slug="sw1-cycle-textiles-apparel",
        wiki_file="ind_sw1_textiles_apparel.md",
        institute_group="consumer",
        keywords=("纺织服饰", "纺织", "服装", "运动服饰", "代工", "棉花", "出海纺织"),
        core_drivers="欧美品牌商去库/补库周期、国内社零服装动销、人民币汇率及东南亚产能关税政策。",
        big_cycle="全球供应链产能转移与国内运动户外品牌集中度提升周期。",
        small_cycle="12–18 个月欧美服装批发库存周期与国内换季气温扰动。",
        lead_lag_months="纺织制造股价领先欧美品牌商库存见底与订单增速拐点 3–5 个月。",
        live_chart_modules=(
            "macro_series_pit:us_retail_inventory",
            "commodity_spot_fundamentals_pit:cotton_spot",
        ),
        stage_stock_selection="制造端选海外产能布局完善+高股息龙头；品牌端选户外功能性高增长细分与直营库销比健康标的。",
        falsification_checklist=(
            "欧美零售库销比回升引发砍单",
            "关税大幅加征冲击出口产能且无海外工厂缓冲",
            "品牌存货周转天数持续上升导致打折去库",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801140.SI",
        name="轻工制造",
        slug="sw1-cycle-light-manufacturing",
        wiki_file="ind_sw1_light_manufacturing.md",
        institute_group="consumer",
        keywords=("轻工制造", "轻工", "造纸", "家居", "包装", "文具", "木浆", "出口链"),
        core_drivers="地产竣工与二手房成交、木浆/废纸大宗原料价格、美国降息地产补库及跨境电商出海。",
        big_cycle="地产后周期 3–5 年波动 + 造纸林浆纸一体化产能周期。",
        small_cycle="6–12 个月浆价周期（浆跌纸涨赚剪刀差）与美国补库节奏。",
        lead_lag_months="家居股领先地产竣工与二手房成交拐点 2–4 个月；造纸股领先浆纸价差拐点 2–3 个月。",
        live_chart_modules=(
            "macro_series_pit:cn_realestate_sales",
            "commodity_spot_fundamentals_pit:pulp_spot",
        ),
        stage_stock_selection="造纸选自有林浆一体化龙头；家居严控地产应收风险，优先出海跨境高成长与高分红标的。",
        falsification_checklist=(
            "地产销售与竣工持续低于预期",
            "木浆价格暴涨但文化纸/箱板纸提价失败",
            "海外海运费飙升侵蚀跨境出海净利率",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801150.SI",
        name="医药生物",
        slug="sw1-cycle-pharmaceuticals",
        wiki_file="ind_sw1_pharmaceuticals.md",
        institute_group="healthcare",
        keywords=(
            "医药生物",
            "医药",
            "生物",
            "创新药",
            "CXO",
            "中药",
            "医疗器械",
            "疫苗",
            "血制品",
            "医美",
        ),
        core_drivers="医保集采政策边际、全球生物医药投融资利率（美债利率）、创新药出海 BD 授权与老龄化刚需。",
        big_cycle="5–8 年医药创新技术代际周期（ADC/GLP-1/双抗/核药）+ 集采出清政策周期。",
        small_cycle="12–24 个月美债利率影响 Biotech 融资与院内诊疗量/招标节奏。",
        lead_lag_months="CXO 股价领先全球生物医药投融资额与在手订单拐点 3–6 个月；创新药由临床读数与 BD 催化驱动。",
        live_chart_modules=(
            "macro_series_pit:us_10y_yield",
            "industry_alt_series_pit:biotech_funding",
        ),
        stage_stock_selection="进攻选具备全球 BIC/FIC 潜力并已获海外大药企 BD 验真的创新药；防御选血制品/品牌中药/低估值出海器械。",
        falsification_checklist=(
            "核心管线三期临床未达主要终点",
            "集采降幅远超预期且无新产品梯队接力",
            "Biotech 现金仅够维持 < 12 个月且融资困难",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801160.SI",
        name="公用事业",
        slug="sw1-cycle-utilities",
        wiki_file="ind_sw1_utilities.md",
        institute_group="energy_materials",
        keywords=("公用事业", "电力", "水电", "核电", "火电", "燃气", "绿电", "长江电力"),
        core_drivers="10 年期国债收益率（类债贴现率）、煤炭成本（火电）、来水丰枯（水电）、容量电价与 AI 算力用电增长。",
        big_cycle="利率下行长周期重估水电/核电永续现金流 + 电力市场化改革周期。",
        small_cycle="6–12 个月动力煤价格剪刀差与季节性来水/迎峰度夏负荷。",
        lead_lag_months="火电股价领先动力煤现货价格见顶下跌 1–3 个月；水电/核电与 10Y 国债收益率呈高度负相关。",
        live_chart_modules=(
            "frameworks/embeds/bond-framework",
            "commodity_spot_fundamentals_pit:thermal_coal",
        ),
        stage_stock_selection="熊市/震荡防御首选高股息水电与核电；煤价下行周期博弈火电盈利修复弹性。",
        falsification_checklist=(
            "长端国债收益率大幅上行削弱红利比价优势",
            "市场化交易电价大幅下调超预期",
            "来水持续偏枯或煤价反弹吞噬火电利润",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801170.SI",
        name="交通运输",
        slug="sw1-cycle-transportation",
        wiki_file="ind_sw1_transportation.md",
        institute_group="energy_materials",
        keywords=(
            "交通运输",
            "交运",
            "航运",
            "油运",
            "集运",
            "航空",
            "快递",
            "公路",
            "港口",
            "物流",
        ),
        core_drivers="全球贸易量与地缘航线绕行（BDI/SCFI/BDTI）、油价与汇率（航空）、快递件量与价格战出清、高股息收费公路。",
        big_cycle="造船产能 8–12 年长周期决定油运/干散供给刚性；公路/港口随无风险利率定价。",
        small_cycle="6–12 个月航运运价旺季脉冲与航空春运/暑运客座率。",
        lead_lag_months="航运股在运价底部领先 1–3 个月，但在运价暴涨高点往往提前 2–4 个月见顶（经典低 PE 陷阱）。",
        live_chart_modules=(
            "commodity_spot_fundamentals_pit:bdi_scfi_freight",
            "commodity_spot_fundamentals_pit:crude_oil",
        ),
        stage_stock_selection="防御选高股息公路/港口；周期进攻选在手新船订单占比处历史低位的油运/干散；快递看单票盈利拐点。",
        falsification_checklist=(
            "新船交付高峰临近且运价见顶回落（高盈利低 PE 陷阱）",
            "快递行业重启恶性价格战导致单票利润下滑",
            "油价大涨叠加人民币贬值双杀航空",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801180.SI",
        name="房地产",
        slug="sw1-cycle-real-estate",
        wiki_file="ind_sw1_real_estate.md",
        institute_group="financials",
        keywords=("房地产", "地产", "物业", "二手房", "土拍", "房企", "REITs"),
        core_drivers="人口与城镇化长期拐点、按揭利率与限购政策、二手房挂牌去化周期及央国企信用分化。",
        big_cycle="18–20 年库兹涅茨房地产大周期（当前处于高杠杆出清后的存量稳态过渡期）。",
        small_cycle="6–18 个月政策放松脉冲 → 销售短暂回暖 → 基本面检验周期。",
        lead_lag_months="地产股领先政策放松预期与一二线二手房成交量拐点 1–3 个月，纯政策博弈持续性常短于基本面反转。",
        live_chart_modules=("macro_series_pit:cn_realestate_sales", "macro_series_pit:cn_lpr_5y"),
        stage_stock_selection="严格经排雷门剔除债务违约房企；仅博弈核心一二线土储优质、融资成本低、现金流稳健的央国企龙头或商业地产/REITs。",
        falsification_checklist=(
            "政策落地后 30 城高频销售 4 周内冲高回落",
            "房企净负债率恶化或公开债展期违约",
            "一二线二手房价格继续加速下探",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801200.SI",
        name="商贸零售",
        slug="sw1-cycle-commercial-trade",
        wiki_file="ind_sw1_commercial_trade.md",
        institute_group="consumer",
        keywords=("商贸零售", "商贸", "零售", "百货", "超市", "跨境电商", "黄金珠宝", "免税"),
        core_drivers="社零增速、渠道业态迭代（折扣店/会员店/跨境电商）、金价波动（黄金珠宝）与消费补贴。",
        big_cycle="线下百货向即时零售、仓储会员与品牌出海重构的 5–10 年业态周期。",
        small_cycle="6–12 个月节假日促销、调改开店节奏与金价急涨抑制克重消费周期。",
        lead_lag_months="零售股领先同店销售（SSSG）拐点与调改单店盈利验证 1–3 个月。",
        live_chart_modules=(
            "macro_series_pit:cn_retail_sales",
            "commodity_spot_fundamentals_pit:gold_spot",
        ),
        stage_stock_selection="精选具备同店客流真实改善的调改龙头、高景气品牌出海跨境及现金流丰厚的细分渠道商。",
        falsification_checklist=(
            "同店增速持续为负且依赖补贴维持客流",
            "黄金急涨导致加盟商拿货锐减",
            "线下租金与人工刚性上涨吞噬毛利",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801210.SI",
        name="社会服务",
        slug="sw1-cycle-social-services",
        wiki_file="ind_sw1_social_services.md",
        institute_group="consumer",
        keywords=("社会服务", "社服", "旅游", "酒店", "餐饮", "景区", "教育", "人服"),
        core_drivers="居民出行人次与客单价、酒店 RevPAR、节假日错期、教培政策边际与服务消费占比提升。",
        big_cycle="人均 GDP 跨越 1.2 万美元后的体验型服务消费结构扩张周期。",
        small_cycle="3–12 个月暑期/国庆/春节旺季脉冲与商旅景气周期。",
        lead_lag_months="酒店/景区股价通常在旺季前 1–2 个月提前反应，旺季兑现日易见阶段高点。",
        live_chart_modules=("macro_series_pit:cn_cpi_services", "macro_series_pit:cn_pmi_non_mfg"),
        stage_stock_selection="选轻资产连锁酒店（RevPAR 拐点+加盟扩张）、稀缺自然景区（交通改善扩容）与刚需职业教育龙头。",
        falsification_checklist=(
            "酒店 RevPAR 连续 2 季同比下滑叠加供给过剩",
            "餐饮同店翻台率下滑且开店放缓",
            "旺季出游人均消费明显降级",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801230.SI",
        name="综合",
        slug="sw1-cycle-conglomerates",
        wiki_file="ind_sw1_conglomerates.md",
        institute_group="consumer",
        keywords=("综合", "综合类", "多元控股", "创投", "资产重组"),
        core_drivers="国企改革资产注入、并购重组政策宽松度、NAV 折价修复与跨界转型催化。",
        big_cycle="资本市场并购重组与国企证券化政策松紧周期（3–5 年）。",
        small_cycle="主题事件催化与小盘风格风险偏好脉冲。",
        lead_lag_months="无统一商品现货锚，高度同步并购重组政策与小盘流动性周期。",
        live_chart_modules=(
            "market_regime_daily:fan_rotation_speed",
            "event_timeline_pit:ma_restructuring",
        ),
        stage_stock_selection="严守排雷门排除壳股/绩差雷区；仅参与有明确优质资产注入预期、NAV 显著折价且大股东信用过硬的国资平台。",
        falsification_checklist=(
            "重组预案终止或问询函揭示标的资产盈利存疑",
            "主业持续亏损触发退市/ST 风险红线",
            "纯概念爆炒换手率 > 20% 放量滞涨",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801710.SI",
        name="建筑材料",
        slug="sw1-cycle-building-materials",
        wiki_file="ind_sw1_building_materials.md",
        institute_group="energy_materials",
        keywords=("建筑材料", "建材", "水泥", "玻璃", "玻纤", "防水", "涂料", "管材", "消费建材"),
        core_drivers="基建实物落地、二手房翻新/存量重涂、错峰生产协同与煤炭/纯碱成本变化。",
        big_cycle="地产新建驱动向存量翻新与出海非洲/中亚产能转移的转型周期。",
        small_cycle="6–12 个月水泥出货率/库容比与浮法玻璃冷修产能周期。",
        lead_lag_months="建材股价领先水泥/玻璃现货提价拐点 2–4 个月，受房企应收账款计提高度影响。",
        live_chart_modules=(
            "commodity_spot_fundamentals_pit:cement_glass_spot",
            "macro_series_pit:cn_infra_fai",
        ),
        stage_stock_selection="剔除高地产应收雷区；优选 C 端零售占比高/现金流健康的消费建材龙头，以及出海高盈利水泥/玻纤龙头。",
        falsification_checklist=(
            "水泥行业错峰协同破裂引发区域价格战",
            "应收账款/营收比持续恶化引发大额信用减值",
            "浮法玻璃库存创多年新高且冷修缓慢",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801720.SI",
        name="建筑装饰",
        slug="sw1-cycle-construction-decoration",
        wiki_file="ind_sw1_construction_decoration.md",
        institute_group="energy_materials",
        keywords=(
            "建筑装饰",
            "建筑",
            "基建",
            "建筑央企",
            "一带一路",
            "国际工程",
            "钢结构",
            "化学工程",
        ),
        core_drivers="财政赤字与超长期特别国债发行节奏、化债改善回款、一带一路海外订单及国企估值考核（市值管理）。",
        big_cycle="财政基建逆周期扩张与海外基建出海周期。",
        small_cycle="季度专项债发行与建筑央企新签订单/经营现金流改善节奏。",
        lead_lag_months="建筑央企股价领先财政发债实物工作量落地 3–6 个月，与化债政策高度敏感。",
        live_chart_modules=(
            "macro_series_pit:cn_fiscal_bond_issuance",
            "macro_series_pit:cn_infra_fai",
        ),
        stage_stock_selection="选低 PB（破净）+ 高股息 + 经营现金流转正 + 海外高毛利订单占比提升的建筑央企/国际工程龙头。",
        falsification_checklist=(
            "财政化债推进不及预期导致应收账款继续膨胀",
            "经营现金流连续多季大额净流出",
            "海外地缘冲突导致重大工程停工",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801730.SI",
        name="电力设备",
        slug="sw1-cycle-power-equipment",
        wiki_file="ind_sw1_power_equipment.md",
        institute_group="manufacturing",
        keywords=(
            "电力设备",
            "电新",
            "新能源",
            "光伏",
            "风电",
            "锂电池",
            "电池",
            "储能",
            "电网",
            "特高压",
            "逆变器",
        ),
        core_drivers="全球能源转型装机、欧美电网老化改造与 AI 数据中心配电需求、产业链产能出清与原材料价格。",
        big_cycle="5–8 年新能源平价扩张 → 资本开支过剩内卷 → 落后产能出清重回寡头周期。",
        small_cycle="12–18 个月组件/电芯库存与电网招标交付周期。",
        lead_lag_months="光伏/锂电股价在供给侧产能出清与现金成本见底前 3–6 个月企稳；电网设备紧跟海内外招标订单。",
        live_chart_modules=(
            "industry_alt_series_pit:grid_capex_and_pv_price",
            "commodity_spot_fundamentals_pit:lithium_polysilicon",
        ),
        stage_stock_selection="优先景气度与出海壁垒双高的电网/变压器与大储逆变器龙头；锂电/光伏严格等待产能出清、二三线退出且单位盈利企稳后选绝对成本龙头。",
        falsification_checklist=(
            "产业链价格持续跌破现金成本但新增产能仍未停止",
            "欧美对中国电池/组件/逆变器加征惩罚性关税",
            "头部企业资本开支再次无序扩张",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801740.SI",
        name="国防军工",
        slug="sw1-cycle-defense-military",
        wiki_file="ind_sw1_defense_military.md",
        institute_group="manufacturing",
        keywords=(
            "国防军工",
            "军工",
            "航空装备",
            "导弹",
            "船舶",
            "军工电子",
            "低空经济",
            "商业航天",
            "卫星",
        ),
        core_drivers="五年规划装备采购周期、军费预算增速、地缘紧张与军贸出海、民船大周期及商业航天新质生产力。",
        big_cycle="5 年国家装备建设规划周期（前低后高交付节奏）+ 15 年船舶换代周期。",
        small_cycle="半年/年度订单下发、预收款/合同负债确认与地缘事件催化。",
        lead_lag_months="股价领先主机厂合同负债与上游军工电子营收确认 2–3 个季度。",
        live_chart_modules=(
            "macro_series_pit:cn_defense_budget",
            "event_timeline_pit:geopolitics_defense",
        ),
        stage_stock_selection="订单启动前期选弹性最大的上游元器件/新材料；批产放量期选格局垄断的主机厂与高景气造船/军贸龙头。",
        falsification_checklist=(
            "五年规划中期调整导致大额订单持续延迟",
            "军品审价降价幅度超预期压缩毛利率",
            "纯主题概念无实际订单与合同负债支撑",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801750.SI",
        name="计算机",
        slug="sw1-cycle-computers",
        wiki_file="ind_sw1_computers.md",
        institute_group="tech",
        keywords=(
            "计算机",
            "软件",
            "信创",
            "AI应用",
            "大模型",
            "云计算",
            "网络安全",
            "智驾软件",
            "SaaS",
        ),
        core_drivers="AI 大模型应用商业化（ARR/付费率）、财政信创与政府 IT 预算、利率流动性与风险偏好。",
        big_cycle="5–10 年通用软件技术范式跃迁周期（ERP → 云 SaaS → AI Agent 应用）。",
        small_cycle="12–24 个月财政 IT 招标、流动性风险偏好与四季度回款季节性。",
        lead_lag_months="计算机属高估值弹性板块，股价显著领先业绩兑现 6–12 个月，但也极易在业绩证伪窗口剧烈回撤。",
        live_chart_modules=(
            "frameworks/embeds/ai-economy",
            "frameworks/embeds/model-hardware-chain",
        ),
        stage_stock_selection="风偏扩张期选卡位核心入口/AI 商业化 ARR 可追踪龙头；严禁在熊市或电风扇期重仓无现金流纯概念软件股。",
        falsification_checklist=(
            "AI 功能仅增成本无真实客户付费转化（ARR 停滞）",
            "应收账款/商誉占比畸高且现金流连续为负",
            "市场风偏转向熊市或流动性收紧",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801760.SI",
        name="传媒",
        slug="sw1-cycle-media",
        wiki_file="ind_sw1_media.md",
        institute_group="tech",
        keywords=("传媒", "游戏", "影视", "出版", "广告", "AI视频", "短剧", "IP谷子"),
        core_drivers="游戏版号供给与大作流水、AI 多模态降本增效、宏观广告投放景气、电影档期及出版高股息。",
        big_cycle="媒介与内容生产技术周期（图文 → 短视频 → AI 多模态交互娱乐）。",
        small_cycle="3–12 个月核心游戏产品上线排期、电影春节/暑期档与内容监管松紧。",
        lead_lag_months="游戏/影视股在新产品上线前 1–3 个月博弈预期，上线首周流水/票房即定胜负。",
        live_chart_modules=(
            "frameworks/embeds/ai-economy",
            "industry_alt_series_pit:game_approval_boxoffice",
        ),
        stage_stock_selection="防御选低估值高股息国企出版；进攻选产品管线清晰、出海流水验证的游戏龙头与强 IP 变现平台。",
        falsification_checklist=(
            "重磅产品上线首月流水/留存大幅不及预期",
            "宏观经济疲软导致品牌广告主削减预算",
            "高商誉并购后业绩承诺期结束引发减值",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801770.SI",
        name="通信",
        slug="sw1-cycle-communications",
        wiki_file="ind_sw1_communications.md",
        institute_group="tech",
        keywords=("通信", "光模块", "算力", "CPO", "运营商", "交换机", "液冷", "光纤", "卫星通信"),
        core_drivers="北美/国内 AI 集群以太网与 800G/1.6T 光模块需求、三大运营商资本开支下降+分红率提升。",
        big_cycle="5–7 年通信代际升级（4G → 5G → AI 智算中心高速互联周期）。",
        small_cycle="12–24 个月北美云厂季度 CapEx 指引与光模块代际放量爬坡。",
        lead_lag_months="光模块龙头股价领先北美云厂季度 CapEx 财报与出货量放量 1–2 个季度；运营商锚定无风险利率与分红率。",
        live_chart_modules=(
            "frameworks/embeds/ai-economy",
            "frameworks/embeds/model-hardware-chain",
            "industry_alt_series_pit:us_cloud_capex",
        ),
        stage_stock_selection="双主线杠铃：进攻选切入北美一线大厂供应链、业绩持续上修的光模块/液冷真龙头；防御选高股息三大运营商。",
        falsification_checklist=(
            "北美云厂下调年度 AI CapEx 或推迟下一代集群部署",
            "光模块价格战导致毛利率连续 2 季下滑",
            "核心大客户份额流失或关税制裁阻断交付",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801780.SI",
        name="银行",
        slug="sw1-cycle-banking",
        wiki_file="ind_sw1_banking.md",
        institute_group="financials",
        keywords=("银行", "国有大行", "股份行", "城商行", "农商行", "净息差", "红利银行"),
        core_drivers="净息差（NIM）边际、社融信贷投放、城投/地产不良资产质量出清及高股息险资配置需求。",
        big_cycle="信用周期 + 利率下行背景下的高股息红利资产重估长周期。",
        small_cycle="6–18 个月 LPR 重定价、存款降息对冲与财政化债节奏。",
        lead_lag_months="银行股领先社融企稳与净息差降幅收窄拐点 1–2 个季度；国有大行与 10Y 国债收益率呈强负相关。",
        live_chart_modules=(
            "frameworks/embeds/bond-framework",
            "macro_series_pit:cn_social_financing",
        ),
        stage_stock_selection="熊市/震荡配置高股息国有大行作压舱石；经济复苏/化债顺周期优选区域经济强劲、拨备覆盖率 > 350% 的优质城农商行。",
        falsification_checklist=(
            "净息差加速失守且存款成本刚性无法下调",
            "区域城投/小微不良生成率显著抬升",
            "大额增发摊薄每股股息与 ROE",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801790.SI",
        name="非银金融",
        slug="sw1-cycle-nonbank-financials",
        wiki_file="ind_sw1_nonbank_financials.md",
        institute_group="financials",
        keywords=("非银金融", "非银", "券商", "证券", "保险", "金融科技", "互金", "多元金融"),
        core_drivers="全市场日均成交额与两融余额（券商）、长端利率与权益资产弹性/NBV 增速（保险）、资本市场并购政策。",
        big_cycle="5–7 年牛熊流动性大周期（券商是典型高 Beta 牛市旗手）。",
        small_cycle="1–6 个月市场成交额脉冲、监管松紧与保险开门红节奏。",
        lead_lag_months="券商股与大盘成交额/风险偏好几乎零滞后同步启动；保险股同时受长端利率与股市 Beta 驱动。",
        live_chart_modules=(
            "market_regime_daily:trend_score",
            "macro_series_pit:cn_margin_balance",
        ),
        stage_stock_selection="大盘放量突破/牛市初期首选高弹性互联网券商与头部并购受益券商；长端利率企稳+股市回暖配高 NBV 增速寿险龙头。",
        falsification_checklist=(
            "全市场日成交额迅速萎缩回落且两融净流出",
            "长端国债利率破位暴跌引发保险利差损担忧",
            "券商 PB 超过历史 85% 分位叠加市场泡沫温度 >= 85",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801880.SI",
        name="汽车",
        slug="sw1-cycle-automobiles",
        wiki_file="ind_sw1_automobiles.md",
        institute_group="manufacturing",
        keywords=(
            "汽车",
            "整车",
            "新能源车",
            "汽车零部件",
            "智能驾驶",
            "重卡",
            "摩托车",
            "机器人汽零",
        ),
        core_drivers="新能源渗透率与智能驾驶平权、海外出口销量、以旧换新政策及头部车企爆款产品周期。",
        big_cycle="5–10 年燃油车向电动化与高阶智能驾驶重构周期（淘汰赛与全球化）。",
        small_cycle="6–18 个月新车型发布周期、渠道库存与价格战烈度。",
        lead_lag_months="整车股价领先月度批发/零售爆款放量 1–3 个月；汽零紧跟核心大客户排产与机器人第二曲线。",
        live_chart_modules=(
            "industry_alt_series_pit:ev_monthly_sales",
            "macro_series_pit:cn_retail_sales",
        ),
        stage_stock_selection="整车选具备爆款周期+出海高毛利+智驾领先的头部强者；零部件选单车价值量提升、平台化出海或切入人形机器人高壁垒环节。",
        falsification_checklist=(
            "行业价格战再度升级导致单车毛利率大幅下滑",
            "核心新车型上市 2 个月订单不及预期",
            "海外重点出口市场关税与准入壁垒骤增",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801890.SI",
        name="机械设备",
        slug="sw1-cycle-machinery",
        wiki_file="ind_sw1_machinery.md",
        institute_group="manufacturing",
        keywords=(
            "机械设备",
            "机械",
            "工程机械",
            "机器人",
            "人形机器人",
            "机床",
            "自动化",
            "轨交",
            "叉车",
            "油服",
        ),
        core_drivers="制造业朱格拉设备更新周期、工程机械内外销与出海份额、人形机器人量产催化与轨交维保。",
        big_cycle="8–10 年朱格拉设备资本开支更新周期（挖掘机/机床/工控换代）。",
        small_cycle="1.5–3 年制造业 PMI 主动补库与基建开工小时数周期。",
        lead_lag_months="工程机械与工控股价领先挖机国内销量同比/PMI 拐点 3–5 个月。",
        live_chart_modules=(
            "macro_series_pit:cn_pmi_mfg",
            "industry_alt_series_pit:excavator_sales",
        ),
        stage_stock_selection="周期复苏选出海占比高+毛利率抬升的工程机械/叉车龙头；科技成长选已获头部客户定点验证的机器人丝杠/减速器/传感器核心环节。",
        falsification_checklist=(
            "制造业 PMI 连续跌破荣枯线且企业中长期贷款走弱",
            "机器人量产时间表一再推迟且估值泡沫化",
            "海外工程机械需求下滑导致出口失速",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801950.SI",
        name="煤炭",
        slug="sw1-cycle-coal",
        wiki_file="ind_sw1_coal.md",
        institute_group="energy_materials",
        keywords=("煤炭", "动力煤", "焦煤", "长协煤", "高股息煤炭", "神华"),
        core_drivers="煤矿资本开支长期受限（双碳约束）、长协煤价格中枢、水电出力替代与高股息类债定价。",
        big_cycle="供给侧改革后的高自由现金流长周期（资本开支骤降 → 高分红类公用事业化）。",
        small_cycle="6–12 个月迎峰度夏/冬储日耗、进口煤增减与港口库存周期。",
        lead_lag_months="煤炭股在纯弹性阶段领先煤价 2–4 个月；高分红阶段锚定股息率与无风险利率差。",
        live_chart_modules=(
            "commodity_spot_fundamentals_pit:thermal_coal",
            "frameworks/embeds/bond-framework",
        ),
        stage_stock_selection="震荡/防御首选长协比例高、现金充沛、股息率 > 6% 的动力煤央国企龙头；顺周期补库博弈高弹性焦煤标的。",
        falsification_checklist=(
            "动力煤现货持续跌破长协中枢且港口库存创 3 年新高",
            "水电/风光大发显著挤压火电耗煤需求",
            "龙头企业资本开支重返扩张并下调分红率",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801960.SI",
        name="石油石化",
        slug="sw1-cycle-petroleum-petrochem",
        wiki_file="ind_sw1_petroleum_petrochem.md",
        institute_group="energy_materials",
        keywords=(
            "石油石化",
            "石油",
            "石化",
            "原油",
            "炼化",
            "民营大炼化",
            "三桶油",
            "天然气",
            "油气",
        ),
        core_drivers="布伦特原油价格（OPEC+ 供给纪律与地缘冲突）、炼油裂解价差、民营大炼化景气与央企高分红。",
        big_cycle="10 年全球上游油气资本开支周期（低投入支撑油价中枢）+ 央企 ROE/分红提升。",
        small_cycle="6–18 个月全球原油供需平衡、成品油裂解价差与 PTA/烯烃库存。",
        lead_lag_months="上游油气开采与布伦特原油高度同步（领先 0–2 个月）；下游炼化在油价温和回落+需求回升时毛利扩张。",
        live_chart_modules=(
            "commodity_spot_fundamentals_pit:crude_oil",
            "frameworks/embeds/dollar",
        ),
        stage_stock_selection="油价中高位震荡+防御市配高股息上游油气央企（三桶油）；化工下游景气拐点配一体化成本最低民营大炼化。",
        falsification_checklist=(
            "OPEC+ 减产协议瓦解叠加全球衰退引发油价暴跌破 55 美元",
            "高油价叠加国内化工需求疲软导致下游炼化亏损扩大",
            "央企分红承诺下调",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801970.SI",
        name="环保",
        slug="sw1-cycle-environmental",
        wiki_file="ind_sw1_environmental.md",
        institute_group="energy_materials",
        keywords=("环保", "水务", "固废", "垃圾焚烧", "环卫", "再生资源", "碳中和"),
        core_drivers="地方财政化债改善应收账款回款、垃圾焚烧/水务资本开支见顶转自由现金流（类公用事业化）与提价。",
        big_cycle="从 PPP 工程加杠杆周期转向存量运营高现金流高分红周期。",
        small_cycle="财政化债政策落地与水价/燃气顺价调整节奏。",
        lead_lag_months="环保运营股领先地方财政化债回款改善与分红率提升拐点 1–2 个季度。",
        live_chart_modules=(
            "macro_series_pit:cn_fiscal_bond_issuance",
            "frameworks/embeds/bond-framework",
        ),
        stage_stock_selection="严防工程类高应收环保股；仅选资本开支已大幅下降、自由现金流转正、具备水务/垃圾焚烧特许经营权的高分红运营龙头。",
        falsification_checklist=(
            "政府应收账款持续账龄拉长导致坏账计提",
            "垃圾焚烧国补退坡或处理费下调",
            "企业再度重启高杠杆 PPP 工程扩张",
        ),
    ),
    Sw1IndustryCycleSpec(
        index_code="801980.SI",
        name="美容护理",
        slug="sw1-cycle-beauty-care",
        wiki_file="ind_sw1_beauty_care.md",
        institute_group="consumer",
        keywords=(
            "美容护理",
            "美护",
            "化妆品",
            "护肤",
            "医美",
            "重组胶原蛋白",
            "玻尿酸",
            "国货美妆",
        ),
        core_drivers="国货替代市占率、核心成分研发壁垒（重组胶原/多肽）、抖音/天猫线上流量 ROI 与医美三类械审批。",
        big_cycle="国货美妆品牌心智崛起与轻医美渗透率提升 5–8 年成长周期。",
        small_cycle="6–12 个月 618/双 11 大促 GMV、新品大单品生命周期与线上投流成本波动。",
        lead_lag_months="股价领先电商月度高频 GMV 同比与医美新证获批放量 1–3 个月。",
        live_chart_modules=(
            "macro_series_pit:cn_retail_cosmetics",
            "industry_alt_series_pit:beauty_online_gmv",
        ),
        stage_stock_selection="选研发驱动+多品牌矩阵+复购率高+投流费用率可控的国货美妆或三类械稀缺医美龙头。",
        falsification_checklist=(
            "大促 GMV 同比下滑且销售费用率飙升侵蚀净利率",
            "核心大单品生命周期见顶而新品接力失败",
            "医美上游同类竞品集中获批引发价格战",
        ),
    ),
)

SW31_BY_SLUG: dict[str, Sw1IndustryCycleSpec] = {s.slug: s for s in SW31_INDUSTRY_SPECS}
SW31_BY_NAME: dict[str, Sw1IndustryCycleSpec] = {s.name: s for s in SW31_INDUSTRY_SPECS}


@dataclass(frozen=True)
class AtomicSkillMeta:
    slug: str
    name: str
    institute_group: str
    category: str
    description: str
    scenarios: tuple[str, ...]
    required_tools: tuple[str, ...]
    body_md: str
    playbook_md: str


def build_all_57_atomic_skills() -> list[AtomicSkillMeta]:
    """Assemble the complete 57-skill Track D atomic skill expansion (31 SW1 + 4 GJ + 12 F5 + 10 thematic)."""
    items: list[AtomicSkillMeta] = []

    # 1. All 31 Shenwan Level-1 Industry Cycle Specialist Skills
    for sw in SW31_INDUSTRY_SPECS:
        body = "\n".join(
            [
                f"## {sw.name}（`{sw.index_code}`）周期研判铁律",
                f"- **核心供需驱动**：{sw.core_drivers}",
                f"- **大周期结构**：{sw.big_cycle}",
                f"- **小周期波动**：{sw.small_cycle}",
                f"- **股价领先现货/景气实证**：{sw.lead_lag_months}",
                f"- **联动活图表与数据锚**：{', '.join(f'`{m}`' for m in sw.live_chart_modules)}",
                f"- **分阶段选股排序**：{sw.stage_stock_selection}",
                "\n## 核心证伪红线清单",
                *[f"{idx}. {rule}" for idx, rule in enumerate(sw.falsification_checklist, start=1)],
            ]
        )
        playbook = "\n".join(
            [
                f"# {sw.name}（{sw.index_code}）行业周期操作手册",
                f"\n- **所属研究所分组**：`{sw.institute_group}`",
                f"- **右脑知识库节点**：`research-wiki/03-industries/{sw.wiki_file}`",
                "- **严格 PIT 纪律**：财报与产能指标严格遵循 `available_at <= T`，严禁事后数据穿越。",
                f"\n## 路由关键词\n{', '.join(sw.keywords)}",
                f"\n## 选股与风控执行\n{sw.stage_stock_selection}",
            ]
        )
        items.append(
            AtomicSkillMeta(
                slug=sw.slug,
                name=f"{sw.name}行业周期专员（SW1）",
                institute_group=sw.institute_group,
                category="行业",
                description=f"申万一级行业「{sw.name}({sw.index_code})」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
                scenarios=(f"{sw.name}行业周期研判", f"{sw.name}阶段选股与证伪核验"),
                required_tools=(
                    "research_run_script",
                    "get_index_kline",
                    "get_industry_classification",
                    "get_stock_financials",
                    "get_industry_chain_metrics",
                ),
                body_md=body,
                playbook_md=playbook,
            )
        )

    # 2. 4 GJ PPTX S09-S12 Report Skills (from Track C-P2 CAPABILITY_REGISTRATION_MANIFEST)
    gj_specs = [
        (
            "etf-index-valuation-report",
            "ETF / 指数投价报告（国金 S09）",
            "quant",
            "基金",
            "对照国金 PPTX S09 六章体系，消费 Option-A 统一仓与 research-wiki 生成 ETF/宽基与行业指数投价报告。",
            ("ETF 指数投价报告", "宽基与行业估值分位报告"),
            (
                "research_run_script",
                "get_stock_kline",
                "get_economic_series",
                "get_global_fund_flows",
                "search_research_reports",
            ),
            "## S09 六章标准结构\n1. 标的概况与指数定位\n2. 历史走势、区间收益与最大回撤（动态复权）\n3. 估值分位与股债性价比（ERP）\n4. 宏观流动性与 research-wiki Era 锚定\n5. 资金面、情绪宽度与拥挤度\n6. 配置结论与证伪底线\n\n> 执行入口：`app.research_web.research_skills.report_skills:generate_report_skill('etf-index-valuation-report', target)`。",
        ),
        (
            "fund-six-module-analysis",
            "基金 6 模块深度分析（国金 S10）",
            "quant",
            "基金",
            "对照国金 PPTX S10 六大模块框架，基于本地 PIT 基金仓/DataHub 与知识图谱输出公募基金深度分析。",
            ("基金 6 模块深度分析", "基金持仓与风格归因报告"),
            (
                "research_run_script",
                "get_fund_detail",
                "get_fund_kline",
                "get_global_fund_flows",
                "search_research_reports",
            ),
            "## S10 六大模块\n1. 基金基本档案、费率与规模容量\n2. 业绩收益、夏普与最大回撤\n3. 持仓穿透、行业分布与集中度\n4. 风格暴露、择时与选股归因\n5. 基金经理稳定性与言行一致性\n6. 同类对比、组合定位与风险边界\n\n> 执行入口：`app.research_web.research_skills.report_skills:generate_report_skill('fund-six-module-analysis', target)`。",
        ),
        (
            "stock-review",
            "个股 7 章深度复盘（国金 S11）",
            "common",
            "公司",
            "对照国金 PPTX S11 七章深度复盘体系，打通统一仓行情/财报/龙虎榜/威科夫/大师评分与 research-wiki Era 链。",
            ("个股 7 章深度复盘", "个股多维历史复盘"),
            (
                "research_run_script",
                "get_stock_profile",
                "get_stock_kline",
                "get_stock_financials",
                "get_stock_holders_events",
                "get_stock_board",
                "search_announcements",
            ),
            "## S11 七章标准结构\n1. 公司画像、申万行业定位与主营标签\n2. 历史价格结构、波段复盘与威科夫量价信号\n3. PIT 财务质量、估值位置与大师加权评分\n4. 资金筹码、股东户数变化与龙虎榜席位画像\n5. research-wiki 逻辑演变链（Active Era 与核心分歧）\n6. 行业景气与市场土壤对照\n7. 核心催化、排雷核查清单与证伪底线",
        ),
        (
            "earnings-comment",
            "财报业绩点评（国金 S12）",
            "common",
            "公司与业绩",
            "对照国金 PPTX S12 业绩点评框架，严守 PIT 披露日期并对接公告龙虎榜、research-wiki 与 Excel 三表底稿。",
            ("财报业绩点评", "业绩超预期与盈利预测调整"),
            (
                "research_run_script",
                "get_stock_financials",
                "search_announcements",
                "get_earnings_transcript",
                "read_research_report",
            ),
            "## S12 六章业绩点评协议\n1. 业绩快览与 PIT 披露时点核验\n2. 收入、利润、盈利能力与现金流拆解\n3. 一致预期对照与超/不及预期归因\n4. 重大公告、电话会纪要与边际变化\n5. 盈利预测调整与 Excel 底稿联动提示\n6. 估值定位与核心风险提示",
        ),
    ]
    for slug, name, grp, cat, desc, scens, tools, body in gj_specs:
        items.append(
            AtomicSkillMeta(
                slug=slug,
                name=name,
                institute_group=grp,
                category=cat,
                description=desc,
                scenarios=scens,
                required_tools=tools,
                body_md=body,
                playbook_md=f"# {name}\n\n{body}\n",
            )
        )

    # 3. Complete all 15 F5 Single-Indicator Pure Atomic Skills (12 new + 3 existing pure: chip/boll/macd = 15)
    f5_atomic = [
        (
            "indicator-kdj",
            "KDJ(9,3,3) 纯单指标实证",
            "纯粹从 KDJ(9,3,3) 低位金叉、高位钝化与 J 值极端背离评估短线赔率与牛熊边界。",
        ),
        (
            "indicator-rsi",
            "RSI(6,12,24) 强弱指标纯视角实证",
            "纯粹从 RSI(6,12,24) 超买超卖区、顶底背离与中轴 50 强弱分水岭诊断趋势动能。",
        ),
        (
            "indicator-bias",
            "BIAS(6,12,24) 乖离率纯视角实证",
            "纯粹从股价偏离均线的正负乖离率历史分位识别短期过热回归与恐慌超跌反抽。",
        ),
        (
            "indicator-ma-ribbon",
            "均线簇 MA5–250 纯视角实证",
            "纯粹从 MA5/10/20/60/120/250 多空排列、粘合发散与回踩支撑评估中长期趋势结构。",
        ),
        (
            "indicator-obv",
            "OBV 能量潮纯视角实证",
            "纯粹从 OBV 能量潮先行创新高与量价背离识别主力隐蔽吸筹与高位派发。",
        ),
        (
            "indicator-vr-volume-ratio",
            "VR(26) 成交量变异率纯视角实证",
            "纯粹从 VR 成交量变异率低位枯竭区（<70）与过热警戒区（>350）判断交投冷热极值。",
        ),
        (
            "indicator-ema-expma",
            "EXPMA(12,50) 指数平滑均线实证",
            "纯粹从 EXPMA 金叉/死叉与快慢线斜率过滤震荡假突破并跟踪机构趋势段。",
        ),
        (
            "indicator-dmi-adx",
            "DMI / ADX(14) 趋势强度纯视角实证",
            "纯粹从 +DI/-DI 交叉与 ADX 趋势强度阈值区分单边主升段与无趋势电风扇箱体。",
        ),
        (
            "indicator-cci",
            "CCI(14) 顺势指标纯视角实证",
            "纯粹从 CCI 突破 +100 强势加速区与跌破 -100 超跌拐点捕捉极端波段起爆。",
        ),
        (
            "indicator-wr-williams",
            "WR(10,6) 威廉指标纯视角实证",
            "纯粹从威廉指标高位钝化与 80–100 冰点反抽定位短线择时窗口。",
        ),
        (
            "indicator-atr-volatility",
            "ATR(14) 真实波幅与动态止损实证",
            "纯粹从 ATR 真实波幅收敛识别变盘前夜，并基于 2×ATR 动态设定防洗盘止损位。",
        ),
        (
            "indicator-psy-emotion",
            "PSY(12,6) 心理线情绪纯视角实证",
            "纯粹从 PSY 心理线极高（>=75）与极低（<=25）定位短期群体情绪过热或冰点。",
        ),
    ]
    for slug, name, desc in f5_atomic:
        body = (
            f"## {name} 原子化执行标准\n"
            f"- **单一职责原则**：本 Skill 仅输出 `{slug}` 自身严格 PIT 口径的计算信号、历史胜率边界与失真盲区，严禁越权替代基本面或宏观裁决。\n"
            f"- **牛熊钝化防线**：强趋势主升期严禁仅凭超买机械卖飞；熊市主跌期严禁仅凭超卖/底背离盲目接飞刀。\n"
            f"- **与 F5 对齐**：参数 1:1 复刻 RWB 资产页 F5 副图口径，输入序列仅读取 `close_qfq` 严格因果窗口。"
        )
        items.append(
            AtomicSkillMeta(
                slug=slug,
                name=name,
                institute_group="quant",
                category="量化研究",
                description=desc,
                scenarios=(name, "F5 单指标纯视角诊断"),
                required_tools=("research_run_script", "get_stock_kline"),
                body_md=body,
                playbook_md=f"# {name}\n\n{body}\n",
            )
        )

    # 4. 10 High-Win-Rate Micro-Patterns + Quant/Strategy/Macro/Flow Thematic Atomic Skills
    thematic = [
        (
            "pattern-vcp-volatility-contraction",
            "VCP 波动率逐级收敛突破实证",
            "quant",
            "量化研究",
            "专注识别第二阶段多头趋势中的 VCP 波动率收敛（振幅与量能逐级递减）放量突破买点与失败止损边界。",
            ("VCP 波动率收敛突破", "右侧趋势低风险买点"),
            ("research_run_script", "get_stock_kline"),
        ),
        (
            "pattern-cup-and-handle-breakout",
            "杯柄形态与 250 日新高突破实证",
            "quant",
            "量化研究",
            "专注检验杯柄结构与一年平台新高突破在非熊市、低上方套牢盘条件下的历史胜率与盈亏比。",
            ("杯柄形态突破", "一年平台新高识别"),
            ("research_run_script", "get_stock_kline"),
        ),
        (
            "pattern-limit-up-first-board-rebound",
            "长横盘试盘涨停与首板反包实证",
            "quant",
            "量化研究",
            "专注区分底部缩量长横盘试盘涨停（主力建仓激活）与高位缩量一字/烂板派发陷阱，严格遵守 T+1 与一字板买不进约束。",
            ("试盘涨停识别", "首板反包胜率评估"),
            ("research_run_script", "get_stock_kline", "get_stock_board"),
        ),
        (
            "pattern-top-distribution-warning",
            "顶部派发与 A 杀预警形态实证",
            "quant",
            "量化研究",
            "专注识别高位天量滞涨、长上影墓碑线、断板巨阴与获利盘 >=90% 放量派发信号，触发强制锁利与移动止盈。",
            ("顶部派发预警", "规避高位 A 杀锁利"),
            ("research_run_script", "get_stock_kline", "get_stock_flow_margin"),
        ),
        (
            "quant-multifactor-ic-cne6-audit",
            "日周频多因子 IC 与 CNE6 中性化审计",
            "quant",
            "因子研究",
            "执行全市场横截面 IC/RankIC/ICIR、分层单调性、SW1+市值+CNE6 风格中性化及带空仓阴影净值检验，剔除伪 Alpha。",
            ("多因子 IC 中性化审计", "因子货架准入评审"),
            (
                "research_run_script",
                "search_quant_factors",
                "get_quant_factor_values",
                "get_risk_model",
                "get_stock_kline",
            ),
        ),
        (
            "quant-paper-six-step-reproduction",
            "金工研报与量化论文六步 PIT 复现",
            "quant",
            "因子研究",
            "按六步复现流水线（公式抽取→标准仓映射→IC/分层→CNE6 中性化→quant_audit R1-R10 门禁→上架/避坑库）独立复现金工研报与前沿论文。",
            ("金工论文六步复现", "量化研报打假与上架"),
            (
                "research_run_script",
                "search_quant_papers",
                "search_quant_factors",
                "get_risk_model",
            ),
        ),
        (
            "strategy-dynamic-framework-meta-regime",
            "Meta-Regime 动态常胜框架调度器",
            "strategy",
            "研究框架",
            "每日/每周诊断大盘土壤（牛/震荡/熊、电风扇速度、泡沫温度、风格跷跷板），自动输出激活顺风框架权重与红灯强制休眠清单。",
            ("Meta-Regime 动态框架调度", "强制空仓开关切换"),
            (
                "research_run_script",
                "get_macro_allocation_signals",
                "get_index_kline",
                "get_quant_portfolios_signals",
            ),
        ),
        (
            "strategy-portfolio-risk-budget-and-journal",
            "组合风险预算器与交易决策复盘账本",
            "strategy",
            "研究框架",
            "执行行业上限、主题相关性防假分散、风格偏离、流动性容量与月度回撤熔断，并记录 7 维快照与止损位自动复盘滑点与纪律违背。",
            ("组合级风险预算约束", "交易决策复盘与纪律审计"),
            (
                "research_run_script",
                "get_stock_risk_metrics",
                "get_industry_classification",
                "get_stock_kline",
            ),
        ),
        (
            "macro-liquidity-ipo-drain-monitor",
            "宏观流动性、社融与 IPO 抽血监测",
            "macro",
            "宏观与资产",
            "跟踪 M1-M2 剪刀差、社融脉冲、中美利差、IPO/再融资抽血与南向资金分流，严守月度官方发布滞后（DQ5_MACRO_LAG）。",
            ("宏观流动性与抽血监测", "股债资金面拐点评估"),
            (
                "research_run_script",
                "get_economic_series",
                "get_global_fund_flows",
                "get_macro_allocation_signals",
            ),
        ),
        (
            "flow-institutional-and-northbound-tracking",
            "机构持仓、北向与股东筹码集中追踪",
            "strategy",
            "市场",
            "基于严格公告日 PIT 股东户数变化、十大流通股东（国家队/社保/北向/公募/险资）打标与龙虎榜机构席位评估筹码定价权。",
            ("机构持仓与股东筹码追踪", "主力定价权切换分析"),
            (
                "research_run_script",
                "get_stock_holders_events",
                "get_stock_flow_margin",
                "get_stock_board",
            ),
        ),
    ]
    for slug, name, grp, cat, desc, scens, tools in thematic:
        body = (
            f"## {name} 执行协议\n"
            f"- **核心定位**：{desc}\n"
            f"- **硬风控约束**：所有股票标的必须先过 `veto_flags_daily` 五大排雷硬红线（触发即 0% 仓位），策略结论必须附带适用土壤与证伪条件。\n"
            f"- **时间因果铁律**：严格遵循 `available_at <= T`，拒绝事后数据穿越。"
        )
        items.append(
            AtomicSkillMeta(
                slug=slug,
                name=name,
                institute_group=grp,
                category=cat,
                description=desc,
                scenarios=scens,
                required_tools=tools,
                body_md=body,
                playbook_md=f"# {name}\n\n{body}\n",
            )
        )
    return items


ATOMIC_INSTITUTE_SKILLS: tuple[AtomicSkillMeta, ...] = tuple(build_all_57_atomic_skills())
ATOMIC_INSTITUTE_BY_SLUG: dict[str, AtomicSkillMeta] = {s.slug: s for s in ATOMIC_INSTITUTE_SKILLS}


def generate_atomic_skill_directories(skills_root: Path) -> dict[str, Any]:
    """Materialize SKILL.md + references/playbook.md under `app/research_web/skills/atomic-institute/`."""
    target_dir = skills_root / "atomic-institute"
    target_dir.mkdir(parents=True, exist_ok=True)
    now = utc_now_iso()
    created: list[str] = []

    for meta in ATOMIC_INSTITUTE_SKILLS:
        sdir = target_dir / meta.slug
        rdir = sdir / "references"
        rdir.mkdir(parents=True, exist_ok=True)
        skill_md = f"""---
name: {meta.slug}
description: {meta.description}
---

# {meta.name}

- **所属研究所分组**：`{meta.institute_group}`
- **分类标签**：{meta.category}
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

{meta.body_md}
"""
        (sdir / "SKILL.md").write_text(skill_md, encoding="utf-8")
        (rdir / "playbook.md").write_text(meta.playbook_md, encoding="utf-8")
        created.append(meta.slug)

    manifest = {
        "updated_at": now,
        "total_atomic_skills": len(created),
        "sw31_industry_skills": sum(1 for s in created if s.startswith("sw1-cycle-")),
        "gj_report_skills": 4,
        "f5_single_indicator_skills": sum(1 for s in created if s.startswith("indicator-")),
        "thematic_pattern_quant_skills": len(created) - 31 - 4 - 12,
        "slugs": created,
    }
    (target_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def generate_sw31_cycle_playbooks(
    output_dir: Path,
    *,
    wiki_industries_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Generate all 31 SW1 individual industry cycle playbooks + panorama index (+ optional Wiki sync)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    now = utc_now_iso()

    # Optional live PIT momentum snapshot from research.sqlite3
    sw_stats: dict[str, dict[str, Any]] = {}
    if db_path is not None and db_path.is_file():
        try:
            with connect_research(db_path=db_path, readonly=True) as conn:
                rows = conn.execute("""
                    SELECT symbol, name, trade_date, close
                    FROM index_daily_bars
                    WHERE kind = 'sw1'
                    ORDER BY symbol, trade_date DESC
                    """).fetchall()
                mem_rows = conn.execute("""
                    SELECT index_code, COUNT(DISTINCT symbol) AS cnt
                    FROM industry_membership_pit
                    GROUP BY index_code
                    """).fetchall()
            mem_map = {str(r["index_code"]): int(r["cnt"]) for r in mem_rows}
            by_sym: dict[str, list[Any]] = {}
            for r in rows:
                lst = by_sym.setdefault(str(r["symbol"]), [])
                if len(lst) < 65:
                    lst.append(r)
            for sym, rlist in by_sym.items():
                closes = [float(x["close"]) for x in rlist if x["close"] is not None]
                if len(closes) >= 21:
                    ret20 = (closes[0] / closes[20] - 1.0) * 100.0 if closes[20] > 0 else 0.0
                    base60 = closes[min(60, len(closes) - 1)]
                    ret60 = (closes[0] / base60 - 1.0) * 100.0 if base60 > 0 else 0.0
                    ma60 = sum(closes[:60]) / min(60, len(closes))
                    sw_stats[sym] = {
                        "as_of": str(rlist[0]["trade_date"]),
                        "close": round(closes[0], 2),
                        "ret20_pct": round(ret20, 2),
                        "ret60_pct": round(ret60, 2),
                        "above_ma60": bool(closes[0] > ma60),
                        "member_count": mem_map.get(sym, 0),
                    }
        except (sqlite3.Error, ValueError, TypeError, KeyError) as exc:
            log.warning("sw31_live_stats_read_skipped error=%s", exc)

    index_lines = [
        "# 申万 31 个一级行业独立周期说明书全景总目录",
        f"\n> **生成时间**：{now} ｜ **覆盖范围**：全部 31 个申万 2021 一级行业（`801010.SI`–`801980.SI`）｜ **配套专属 Skill**：`sw1-cycle-*`（共 31 项，已接入 `resolve_specialist_committee` 路由）\n",
        "| 指数代码 | 申万一级行业 | 研究所分组 | 专属 Skill | 股价领先现货/景气月数 | 成分股数 | 近 20 日涨跌 | 站上 MA60 | 独立说明书 |",
        "| :--- | :--- | :--- | :--- | :--- | ---: | ---: | :---: | :--- |",
    ]

    written_docs: list[str] = []
    wiki_updated = 0

    for sw in SW31_INDUSTRY_SPECS:
        st = sw_stats.get(sw.index_code, {})
        ret20_str = f"{st['ret20_pct']:+.2f}%" if "ret20_pct" in st else "--"
        ret60_str = f"{st['ret60_pct']:+.2f}%" if "ret60_pct" in st else "--"
        ma60_str = "✅" if st.get("above_ma60") else ("⚠️" if "above_ma60" in st else "--")
        mem_cnt = st.get("member_count", "--")
        fname = f"{sw.slug}.md"

        doc_md = (
            "\n".join(
                [
                    f"# {sw.name}（`{sw.index_code}`）行业周期独立说明书",
                    f"\n> **专属 Agent Skill**：`{sw.slug}` ｜ **研究所分组**：`{sw.institute_group}` ｜ **右脑 Wiki 节点**：`03-industries/{sw.wiki_file}`\n",
                    "## 一、核心供需驱动与大小周期结构",
                    f"- **核心驱动变量**：{sw.core_drivers}",
                    f"- **大周期（产能/技术/制度）**：{sw.big_cycle}",
                    f"- **小周期（库存/价格/盈利）**：{sw.small_cycle}",
                    "\n## 二、股价领先现货/景气拐点月数实证",
                    f"- {sw.lead_lag_months}",
                    "\n## 三、联动逻辑模块活图表与数据仓锚点",
                    *[f"- `{m}`" for m in sw.live_chart_modules],
                    "\n## 四、分阶段选股排序框架",
                    f"- {sw.stage_stock_selection}",
                    "\n## 五、核心逻辑证伪红线清单",
                    *[f"{i}. {c}" for i, c in enumerate(sw.falsification_checklist, start=1)],
                    "\n## 六、最新 PIT 行情与成分快照",
                    f"- **数据截至**：`{st.get('as_of', '--')}` ｜ **申万成分股数**：`{mem_cnt}` ｜ **近 20 日涨跌**：`{ret20_str}` ｜ **近 60 日涨跌**：`{ret60_str}` ｜ **站上 MA60**：`{ma60_str}`",
                ]
            )
            + "\n"
        )

        doc_path = output_dir / fname
        doc_path.write_text(doc_md, encoding="utf-8")
        written_docs.append(str(doc_path))

        index_lines.append(
            f"| `{sw.index_code}` | {sw.name} | `{sw.institute_group}` | `{sw.slug}` | {sw.lead_lag_months} | {mem_cnt} | {ret20_str} | {ma60_str} | [{sw.name}说明书]({fname}) |"
        )

        # Optionally enrich WorkDisk research-wiki 03-industries file idempotently
        if wiki_industries_dir is not None:
            verify_workdisk_identity(wiki_industries_dir)
            wiki_industries_dir.mkdir(parents=True, exist_ok=True)
            wpath = wiki_industries_dir / sw.wiki_file
            marker_start = "<!-- track-d-sw31-cycle:start -->"
            marker_end = "<!-- track-d-sw31-cycle:end -->"
            block = "\n".join(
                [
                    marker_start,
                    f"\n## Track D 行业周期说明书摘要（{now[:10]}）",
                    f"- **专属 Skill**：`{sw.slug}` ｜ **指数代码**：`{sw.index_code}`",
                    f"- **核心驱动**：{sw.core_drivers}",
                    f"- **大小周期**：大周期={sw.big_cycle}；小周期={sw.small_cycle}",
                    f"- **股价领先现货**：{sw.lead_lag_months}",
                    f"- **联动活图表**：{', '.join(sw.live_chart_modules)}",
                    f"- **阶段选股**：{sw.stage_stock_selection}",
                    f"- **证伪红线**：{'；'.join(sw.falsification_checklist)}",
                    marker_end,
                ]
            )
            if wpath.is_file():
                existing = wpath.read_text(encoding="utf-8")
                if marker_start in existing and marker_end in existing:
                    pre = existing.split(marker_start, 1)[0]
                    post = existing.split(marker_end, 1)[1]
                    wpath.write_text(pre + block + post, encoding="utf-8")
                else:
                    wpath.write_text(existing.rstrip() + "\n\n" + block + "\n", encoding="utf-8")
            else:
                wpath.write_text(f"# {sw.name}（{sw.index_code}）\n\n{block}\n", encoding="utf-8")
            wiki_updated += 1

    readme_path = output_dir / "README.md"
    readme_path.write_text("\n".join(index_lines) + "\n", encoding="utf-8")
    written_docs.append(str(readme_path))

    return {
        "sw1_count": len(SW31_INDUSTRY_SPECS),
        "docs_written": len(written_docs),
        "wiki_files_enriched": wiki_updated,
        "index_path": str(readme_path),
        "updated_at": now,
    }
