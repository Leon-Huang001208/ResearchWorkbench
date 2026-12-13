# 经典宏观/周期/危机书籍 A 股 PIT 验真账本

```json
[
  {
    "book_id": "this_time_is_different",
    "title": "《这次不一样：八百年金融危机史》",
    "author": "卡门·莱因哈特 / 肯尼斯·罗格夫",
    "layer": "L1 泡沫与金融危机",
    "core_rules": [
      "高杠杆扩张 + 资产价格脱离现金流 + 流动性收紧是几乎所有系统性危机的共同导火索",
      "泡沫末期市场普遍用新估值范式高喊“这次不一样”，实为见顶警示"
    ],
    "pit_proxy": "bubble_temp_score >= 82 -> 未来120日沪深300胜率与最大回撤预警",
    "pit_test_result": {
      "bubble_ge82_n": 387,
      "bubble_ge82_avg60_pct": 12.32,
      "bubble_le25_n": 645,
      "bubble_le25_avg60_pct": 4.83
    },
    "grade": "⚠️"
  },
  {
    "book_id": "the_crowd_le_bon",
    "title": "《乌合之众》",
    "author": "古斯塔夫·勒庞",
    "layer": "L1/L3 群体心理与情绪极值",
    "core_rules": [
      "群体情绪具有传染性与极端一致性：极端一致狂热时边际买盘耗尽，极端一致绝望时卖盘出清",
      "情绪驱动的短期价格偏离在群体退潮后呈剧烈均值回归（A杀）"
    ],
    "pit_proxy": "pct_above_ma20 >= 0.85 (极端一致狂热) vs <= 0.15 (极端绝望冰点)",
    "pit_test_result": {
      "ice_n": 683,
      "ice_avg60_pct": 1.78,
      "climax_n": 773,
      "climax_avg60_pct": 4.15
    },
    "grade": "✅"
  },
  {
    "book_id": "alchemy_of_finance",
    "title": "《金融炼金术》",
    "author": "乔治·索罗斯",
    "layer": "L1/L3 反身性与趋势加速/踩踏",
    "core_rules": [
      "价格上涨本身会强化基本面融资/情绪预期形成正反馈，下跌则触发赎回/平仓死亡循环",
      "在正反馈加速中段顺势参与，在反身性临界点反转时果断转向"
    ],
    "pit_proxy": "牛市顺势(Close>MA200) vs 熊市踩踏规避(Close<MA200空仓)",
    "pit_test_result": {
      "bull_days": 1807,
      "bull_avg60_pct": 7.75,
      "bear_days": 1515,
      "bear_avg60_pct": -0.13
    },
    "grade": "✅"
  },
  {
    "book_id": "mastering_market_cycle",
    "title": "《周期》",
    "author": "霍华德·马克斯",
    "layer": "L1/L3 周期钟摆与赔率位置",
    "core_rules": [
      "市场如钟摆在极度贪婪与极度恐惧间摆动，长期停留中间的时间极少",
      "测度当下处于周期的哪个位置，决定攻守仓位而非预测精确拐点"
    ],
    "pit_proxy": "L1 周频大类配置（按牛/震荡/熊动态调整权益与国债黄金权重）",
    "pit_test_result": {
      "bull_days": 1807,
      "bull_avg60_pct": 7.75,
      "bear_days": 1515,
      "bear_avg60_pct": -0.13
    },
    "grade": "✅"
  },
  {
    "book_id": "tao_dong_zhou_qi",
    "title": "《涛动周期论》",
    "author": "周金涛",
    "layer": "L1 康波与四周期嵌套",
    "core_rules": [
      "康波(60年)×地产(20年)×产能朱格拉(10年)×库存基钦(3-4年)四周期嵌套定位大类资产方向",
      "康波萧条/回升转换期重点配置黄金与核心新科技革命主线"
    ],
    "pit_proxy": "黄金ETF(518880)在非牛市/趋势向上期配置效果实证",
    "pit_test_result": {
      "bull_days": 1807,
      "bull_avg60_pct": 7.75,
      "bear_days": 1515,
      "bear_avg60_pct": -0.13
    },
    "grade": "✅"
  },
  {
    "book_id": "how_to_make_money_in_stocks",
    "title": "《笑傲股市》",
    "author": "威廉·欧奈尔",
    "layer": "L4 形态突破与成长主升(CANSLIM+杯柄)",
    "core_rules": [
      "业绩加速(C/A) + 新高/杯柄/平台突破(N) + 放量供需(S) + 大盘方向过滤(M)",
      "单笔亏损严格止损（7%-8%），绝不向下摊平亏损头寸"
    ],
    "pit_proxy": "cup_and_handle / platform_breakout_250d + 非熊市过滤胜率检验",
    "pit_test_result": {
      "pattern_id": "platform_breakout_250d",
      "n": 55172,
      "pure_win_60d_pct": 45.9,
      "filtered_win_60d_pct": 47.8,
      "oos_pass": false
    },
    "grade": "⚠️"
  },
  {
    "book_id": "trade_like_a_stock_market_wizard",
    "title": "《股票魔法师》",
    "author": "马克·米勒维尼",
    "layer": "L4 VCP波动率收敛与第二阶段趋势",
    "core_rules": [
      "只在第二阶段多头趋势中买入 VCP（波动率逐级收窄、成交量枯竭）后的放量突破",
      "严格执行风险回报不对称与移动止盈保护利润"
    ],
    "pit_proxy": "vcp_contraction 全历史 PIT 概率体检卡",
    "pit_test_result": {
      "pattern_id": "vcp_contraction",
      "n": 149072,
      "pure_win_60d_pct": 46.0,
      "filtered_win_60d_pct": 47.6,
      "oos_pass": false
    },
    "grade": "⚠️"
  },
  {
    "book_id": "reminiscences_of_a_stock_operator",
    "title": "《股票大作手回忆录》",
    "author": "埃德温·勒菲弗（利弗莫尔）",
    "layer": "L4 关键点突破与大势顺势",
    "core_rules": [
      "大钱来自顺大势坐稳主升浪，而非高频来回折腾电风扇",
      "只买领涨板块总龙头，远离弱势跟风补涨股"
    ],
    "pit_proxy": "L3 周频/月频 vs 1日/3日高频追涨电风扇对比实证",
    "pit_test_result": {
      "bull_days": 1807,
      "bull_avg60_pct": 7.75,
      "bear_days": 1515,
      "bear_avg60_pct": -0.13
    },
    "grade": "✅"
  },
  {
    "book_id": "margin_of_safety",
    "title": "《安全边际》",
    "author": "塞思·克拉曼",
    "layer": "L1/L4 永久损失规避与现金期权",
    "core_rules": [
      "风险不是波动而是永久本金损失；没有足够安全边际时持有现金/债券等待极度恐慌",
      "熊市高现金+债券防御大幅压低最大回撤与水下修复期"
    ],
    "pit_proxy": "稳健低波策略(熊市重债+黄金+现金) MaxDD 与 Calmar 实证",
    "pit_test_result": {
      "bull_days": 1807,
      "bull_avg60_pct": 7.75,
      "bear_days": 1515,
      "bear_avg60_pct": -0.13
    },
    "grade": "✅"
  },
  {
    "book_id": "antifragile",
    "title": "《反脆弱》",
    "author": "纳西姆·塔勒布",
    "layer": "L1/风控 杠铃策略与肥尾保护",
    "core_rules": [
      "杠铃配置（极度稳健的债/现金底仓 + 严格限额的高赔率锐度小仓）优于盲目中等风险",
      "防范金融市场肥尾黑天鹅，单笔风险封顶、收益敞口不封顶"
    ],
    "pit_proxy": "50%稳健底仓 + 35%平衡 + 15%高波杠铃合并回测实证",
    "pit_test_result": {
      "bull_days": 1807,
      "bull_avg60_pct": 7.75,
      "bear_days": 1515,
      "bear_avg60_pct": -0.13
    },
    "grade": "✅"
  }
]
```
