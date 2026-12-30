/**
 * Unified DataHub tool controller for the Asset single-stock workspace.
 * Routes quote, K-line, company profile, financials, capital/margin,
 * holders, announcements, news, and research reports through
 * `/api/research/data/tools/{tool}/execute` via `datahub-client.mjs`.
 */

import { barCurrency, comparableIndexBars, comparablePreviousClose, exchangeDay, reportedNumber, hasMixedCurrencies, overseasMarket } from './asset-format.mjs';
import { finite } from './asset-indicators.mjs';
import { executeDataTool } from './datahub-client.mjs';
import { safeLog } from './core.mjs';

export const DEFAULT_ASSET_SYMBOL = '600519.SH';
export const BENCHMARK_OVERLAY_PRESETS = Object.freeze([
  { symbol: '', label: '叠加对比' },
  { symbol: '000300.SH', label: '沪深300' },
  { symbol: '000001.SH', label: '上证指数' },
  { symbol: '399006.SZ', label: '创业板指' },
  { symbol: '000688.SH', label: '科创50' },
]);

function randomRequestId(prefix = 'asset') {
  const suffix = globalThis.crypto?.randomUUID?.()?.replace(/-/g, '').slice(0, 12)
    || Math.random().toString(36).slice(2, 14);
  return `${prefix}-${suffix}`;
}

function formatDateYmd(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

const EARLIEST_MARKET_DATE = '1990-12-19';
const HISTORY_CHUNK_DAYS = 1095;
const DEFAULT_KLINE_ADJUSTMENT = 'qfq';
const VALID_ADJUSTMENTS = new Set(['none', 'qfq', 'hfq']);

function shiftYmd(ymd, deltaDays) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(ymd || ''));
  if (!m) return daysAgoYmd(-deltaDays);
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + deltaDays));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
}

// Daily index bars are date-sorted. A partial history cannot establish a full-window extreme.
export function indexAnnualHistory(rows, asOf, quote = null) {
  const date = String(asOf || '').slice(0, 10);
  const empty = { weeks52: [], year: [], previousClose: null };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || shiftYmd(date, 0) !== date) return empty;
  const priorYear = Number(date.slice(0, 4)) - 1;
  const yearStart = `${priorYear}${date.endsWith('-02-29') ? '-02-28' : date.slice(4)}`;
  const weekStart = shiftYmd(date, -52 * 7);
  const bars = comparableIndexBars(rows, date, quote).filter(bar => /^\d{4}-\d{2}-\d{2}$/.test(bar?.date) && bar.date <= date && toNum(bar.close) > 0);
  const windowAfter = start => {
    if (!bars.length || bars[0].date > start) return [];
    const window = bars.filter(bar => bar.date > start);
    // Reject sparse snapshots and gaps longer than a two-week market closure.
    if (new Set(window.map(bar => bar.date)).size < 220) return [];
    let previous = start;
    for (const bar of window) {
      if (bar.date > shiftYmd(previous, 14)) return [];
      previous = bar.date;
    }
    return date <= shiftYmd(previous, 14) ? window : [];
  };
  const window52 = windowAfter(weekStart);
  const weeks52 = window52.every(b => toNum(b.high) > 0 && toNum(b.low) > 0) ? window52 : [];
  if (weeks52.length && quote && weeks52.at(-1).date !== date) {
    weeks52.push({ date, high: toNum(quote.high ?? quote['最高']), low: toNum(quote.low ?? quote['最低']) });
  }
  return {
    weeks52,
    year: windowAfter(yearStart),
    previousClose: bars.findLast(bar => bar.date >= `${priorYear}-12-25` && bar.date <= `${priorYear}-12-31`)?.close ?? null,
  };
}

function mergeKlineBars(existing = [], incoming = []) {
  const byDate = new Map();
  for (const row of existing) {
    if (row?.date) byDate.set(row.date, row);
  }
  for (const row of incoming) {
    if (row?.date && !byDate.has(row.date)) byDate.set(row.date, row);
  }
  return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

function daysAgoYmd(days) {
  const now = new Date();
  now.setDate(now.getDate() - days);
  return formatDateYmd(now);
}

/** Normalize user-entered asset codes across stocks, indices, ETFs, funds, bonds, futures & commodities. */
export const GLOBAL_INDEX_IDS = Object.freeze([
  'SSE',
  'CHINEXT',
  'CSI300',
  'HSI',
  'HSTECH',
  'HSCEI',
  'DJI',
  'NASDAQ',
  'NDX.GI',
  'SP500',
]);
const GLOBAL_INDEX_SET = new Set(GLOBAL_INDEX_IDS);

export const MULTI_ASSET_CATALOG = Object.freeze([
  // Major A-share & global indices
  { asset: '000001.SH', name: '上证指数', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'sz sZZs sh000001 sse 上证综指 大盘' },
  { asset: '399001.SZ', name: '深证成指', asset_type: 'index', exchange: 'SZ', tag: '指数', aliases: 'szcz sz399001 深成指' },
  { asset: '399006.SZ', name: '创业板指', asset_type: 'index', exchange: 'SZ', tag: '指数', aliases: 'cyb cybz chinext 创业板' },
  { asset: '000300.SH', name: '沪深300', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'hs300 csi300 沪深300指数' },
  { asset: '000688.SH', name: '科创50', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'kc50 star50 科创板50' },
  { asset: '000905.SH', name: '中证500', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'zz500 csi500' },
  { asset: '000852.SH', name: '中证1000', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'zz1000 csi1000' },
  { asset: '000016.SH', name: '上证50', asset_type: 'index', exchange: 'SH', tag: '指数', aliases: 'sz50 sse50' },
  { asset: '899050.BJ', name: '北证50', asset_type: 'index', exchange: 'BJ', tag: '指数', aliases: 'bz50 bj899050' },
  // Core CSI official total-return & broad indices (synced to local WorkDisk lake)
  { asset: 'H00922.CSI', name: '中证红利全收益指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: 'h00922 zzhlqsy 红利全收益 中证红利全收益 中证红利' },
  { asset: '000922.CSI', name: '中证红利指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: '000922 zzhl csidividend 中证红利' },
  { asset: 'H00300.CSI', name: '沪深300全收益指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: 'h00300 hs300qsy 沪深300全收益' },
  { asset: 'H00905.CSI', name: '中证小盘500全收益指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: 'h00905 zz500qsy 中证500全收益' },
  { asset: 'H00852.CSI', name: '中证1000全收益指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: 'h00852 zz1000qsy 中证1000全收益' },
  { asset: 'H00016.CSI', name: '上证50全收益指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: 'h00016 sz50qsy 上证50全收益' },
  { asset: 'H30269.CSI', name: '中证红利低波动指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: 'h30269 hldb 红利低波 红利低波全收益' },
  { asset: '000510.CSI', name: '中证A500指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: '000510 zza500 a500 中证a500' },
  { asset: '932000.CSI', name: '中证2000指数', asset_type: 'index', exchange: 'CSI', tag: '指数', aliases: '932000 zz2000 csi2000 中证2000' },
  // 31 Shenwan SW1 industry indices (synced to local WorkDisk lake)
  { asset: '801010.SI', name: '农林牧渔', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'nlmy sw1 申万农林牧渔 农业' },
  { asset: '801030.SI', name: '基础化工', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'jchg sw1 申万基础化工 化工' },
  { asset: '801040.SI', name: '钢铁', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'gt sw1 申万钢铁' },
  { asset: '801050.SI', name: '有色金属', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'ysjs sw1 申万有色金属 有色' },
  { asset: '801080.SI', name: '电子', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'dz sw1 申万电子' },
  { asset: '801110.SI', name: '家用电器', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'jydq sw1 申万家用电器 家电' },
  { asset: '801120.SI', name: '食品饮料', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'spyl sw1 申万食品饮料 消费' },
  { asset: '801130.SI', name: '纺织服饰', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'fzfs sw1 申万纺织服饰' },
  { asset: '801140.SI', name: '轻工制造', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'qgzz sw1 申万轻工制造' },
  { asset: '801150.SI', name: '医药生物', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'yysw sw1 申万医药生物 医药' },
  { asset: '801160.SI', name: '公用事业', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'gysy sw1 申万公用事业' },
  { asset: '801170.SI', name: '交通运输', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'jtys sw1 申万交通运输 交运' },
  { asset: '801180.SI', name: '房地产', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'fdc sw1 申万房地产 地产' },
  { asset: '801200.SI', name: '商贸零售', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'smls sw1 申万商贸零售' },
  { asset: '801210.SI', name: '社会服务', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'shfw sw1 申万社会服务' },
  { asset: '801230.SI', name: '综合', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'zh sw1 申万综合' },
  { asset: '801710.SI', name: '建筑材料', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'jzcl sw1 申万建筑材料 建材' },
  { asset: '801720.SI', name: '建筑装饰', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'jzzs sw1 申万建筑装饰' },
  { asset: '801730.SI', name: '电力设备', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'dlsb sw1 申万电力设备 电新' },
  { asset: '801740.SI', name: '国防军工', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'gfjg sw1 申万国防军工 军工' },
  { asset: '801750.SI', name: '计算机', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'jsj sw1 申万计算机' },
  { asset: '801760.SI', name: '传媒', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'cm sw1 申万传媒' },
  { asset: '801770.SI', name: '通信', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'tx sw1 申万通信' },
  { asset: '801780.SI', name: '银行', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'yh sw1 申万银行' },
  { asset: '801790.SI', name: '非银金融', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'fyjr sw1 申万非银金融 非银 券商' },
  { asset: '801880.SI', name: '汽车', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'qc sw1 申万汽车' },
  { asset: '801890.SI', name: '机械设备', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'jxsb sw1 申万机械设备 机械' },
  { asset: '801950.SI', name: '煤炭', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'mt sw1 申万煤炭' },
  { asset: '801960.SI', name: '石油石化', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'sysh sw1 申万石油石化' },
  { asset: '801970.SI', name: '环保', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'hb sw1 申万环保' },
  { asset: '801980.SI', name: '美容护理', asset_type: 'index', exchange: 'SI', tag: '指数', aliases: 'mrhl sw1 申万美容护理 美护' },
  { asset: 'HSI', name: '恒生指数', asset_type: 'index', exchange: 'HK', tag: '港指', aliases: 'hz hszs 恒指 hang seng' },
  { asset: 'HSTECH', name: '恒生科技', asset_type: 'index', exchange: 'HK', tag: '港指', aliases: 'hk hskj 恒科 恒生科技指数' },
  { asset: 'HSCEI', name: '恒生国企', asset_type: 'index', exchange: 'HK', tag: '港指', aliases: 'gq hsgq 国企指数 恒生国企指数' },
  { asset: 'DJI', name: '道琼斯工业平均指数', asset_type: 'index', exchange: 'US', tag: '美指', aliases: 'dz dqs 道指 dow djia' },
  { asset: 'NASDAQ', name: '纳斯达克综合指数', asset_type: 'index', exchange: 'US', tag: '美指', aliases: 'nz nsdk 纳指 ixic us.ixic nasdaqcomposite' },
  { asset: 'NDX.GI', name: '纳斯达克100指数', asset_type: 'index', exchange: 'US', tag: '美指', aliases: '纳指100 nasdaq100 us.ndx' },
  { asset: 'SP500', name: '标普500', asset_type: 'index', exchange: 'US', tag: '美指', aliases: 'bp bp500 spx 标普 标普500指数 s&p500' },
  // Popular ETFs
  { asset: '510300.SH', name: '沪深300ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'hs300etf 华泰柏瑞沪深300' },
  { asset: '510500.SH', name: '中证500ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'zz500etf 南方中证500' },
  { asset: '510050.SH', name: '上证50ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'sz50etf 华夏上证50' },
  { asset: '588000.SH', name: '科创50ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'kc50etf 华夏科创50' },
  { asset: '159915.SZ', name: '创业板ETF', asset_type: 'etf', exchange: 'SZ', tag: 'ETF', aliases: 'cybetf 易方达创业板' },
  { asset: '513100.SH', name: '纳指ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'nzetf 国泰纳斯达克100' },
  { asset: '513050.SH', name: '中概互联ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'zghletf 中概互联网' },
  { asset: '518880.SH', name: '黄金ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'hjetf 华安黄金' },
  { asset: '512880.SH', name: '证券ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'zqetf 券商etf' },
  { asset: '512480.SH', name: '半导体ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'bdtetf 芯片etf' },
  { asset: '512010.SH', name: '医药ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'yyetf 易方达沪深300医药' },
  { asset: '511090.SH', name: '30年国债ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'gzetf 国债etf 债券etf' },
  { asset: '512890.SH', name: '红利低波ETF', asset_type: 'etf', exchange: 'SH', tag: 'ETF', aliases: 'hldbetf 红利etf' },
  // Popular public funds
  { asset: '110011.OF', name: '易方达优质精选混合', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'yfdyzjx 易方达中小盘' },
  { asset: '005827.OF', name: '易方达蓝筹精选混合', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'yfdlcjx 蓝筹精选' },
  { asset: '161725.OF', name: '招商中证白酒指数', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'zsbj 白酒基金' },
  { asset: '000001.OF', name: '华夏成长混合', asset_type: 'fund', exchange: 'OF', tag: '基金', aliases: 'hxcz 华夏成长' },
  // Representative active convertible bonds
  { asset: '113052.SH', name: '兴业转债', asset_type: 'bond', exchange: 'SH', tag: '债券', aliases: 'xyzz 可转债' },
  { asset: '113042.SH', name: '上银转债', asset_type: 'bond', exchange: 'SH', tag: '债券', aliases: 'syzz 可转债' },
  { asset: '127045.SZ', name: '牧原转债', asset_type: 'bond', exchange: 'SZ', tag: '债券', aliases: 'myzz 可转债' },
  { asset: '118034.SH', name: '晶科转债', asset_type: 'bond', exchange: 'SH', tag: '债券', aliases: 'jkzz 可转债' },
  // Global spot precious metals & commodities
  { asset: 'XAUUSD', name: '伦敦金现 (XAU/USD)', asset_type: 'commodity', exchange: 'LBMA', tag: '商品', aliases: 'xau xau/usd gold spotgold ldj 伦敦金 伦敦金现 现货黄金 国际金价 黄金现货' },
  { asset: 'XAGUSD', name: '伦敦银现 (XAG/USD)', asset_type: 'commodity', exchange: 'LBMA', tag: '商品', aliases: 'xag xag/usd silver spotsilver ldy 伦敦银 伦敦银现 现货白银 国际银价' },
  { asset: 'WTI', name: 'WTI 纽约原油', asset_type: 'commodity', exchange: 'NYMEX', tag: '商品', aliases: 'cl usoil crude 纽约原油 美原油 原油' },
  { asset: 'BRENT', name: '布伦特原油', asset_type: 'commodity', exchange: 'ICE', tag: '商品', aliases: 'oil ukoil 布伦特 布伦特原油 原油' },
  { asset: 'LMECU', name: 'LME 伦铜', asset_type: 'commodity', exchange: 'LME', tag: '商品', aliases: 'cad copper 伦铜 lme铜 国际铜' },
  { asset: 'COMEXGC', name: 'COMEX 黄金', asset_type: 'commodity', exchange: 'COMEX', tag: '商品', aliases: 'gc 纽约黄金 comex金' },
  { asset: 'COMEXSI', name: 'COMEX 白银', asset_type: 'commodity', exchange: 'COMEX', tag: '商品', aliases: 'si 纽约白银 comex银' },
  { asset: 'COMEXHG', name: 'COMEX 美铜', asset_type: 'commodity', exchange: 'COMEX', tag: '商品', aliases: 'hg 美铜 comex铜' },
  // SGE domestic precious-metal spots
  { asset: 'AU9999', name: '黄金现货 AU9999', asset_type: 'commodity', exchange: 'SGE', tag: '商品', aliases: 'hjxh sgeau9999 上金所黄金 黄金 现货黄金' },
  { asset: 'AUTD', name: '黄金延期 Au(T+D)', asset_type: 'commodity', exchange: 'SGE', tag: '商品', aliases: 'au(t+d) sgeau(t+d) 黄金td 黄金延期' },
  { asset: 'SHAU', name: '上海金 SHAU', asset_type: 'commodity', exchange: 'SGE', tag: '商品', aliases: 'sgeshau 上海金 基准金价' },
  { asset: 'PT9995', name: '铂金现货 PT9995', asset_type: 'commodity', exchange: 'SGE', tag: '商品', aliases: 'sgept9995 铂金 现货铂金' },
  { asset: 'IAU9999', name: '国际板黄金 iAu9999', asset_type: 'commodity', exchange: 'SGE', tag: '商品', aliases: 'sgeiau9999 国际板黄金' },
  // Domestic continuous main futures
  { asset: 'AU0', name: '沪金主连 AU0', asset_type: 'futures', exchange: 'SHFE', tag: '期货', aliases: 'hj shfau 黄金期货 沪金 沪金主力' },
  { asset: 'AG0', name: '沪银主连 AG0', asset_type: 'futures', exchange: 'SHFE', tag: '期货', aliases: 'hy shfag 白银期货 沪银 沪银主力' },
  { asset: 'CU0', name: '沪铜主连 CU0', asset_type: 'futures', exchange: 'SHFE', tag: '期货', aliases: 'ht shfcu 铜期货 沪铜 沪铜主力' },
  { asset: 'SC0', name: '原油主连 SC0', asset_type: 'futures', exchange: 'INE', tag: '期货', aliases: 'yy inesc 上海原油 原油期货 原油主力' },
  { asset: 'RB0', name: '螺纹钢主连 RB0', asset_type: 'futures', exchange: 'SHFE', tag: '期货', aliases: 'lwg shfrb 螺纹钢 螺纹主力' },
  { asset: 'I0', name: '铁矿石主连 I0', asset_type: 'futures', exchange: 'DCE', tag: '期货', aliases: 'tks dcei 铁矿石 铁矿主力' },
  { asset: 'M0', name: '豆粕主连 M0', asset_type: 'futures', exchange: 'DCE', tag: '期货', aliases: 'dp dcem 豆粕 豆粕主力' },
  { asset: 'LC0', name: '碳酸锂主连 LC0', asset_type: 'futures', exchange: 'GFEX', tag: '期货', aliases: 'tsl gfelc 碳酸锂 碳酸锂主力' },
  { asset: 'IF0', name: '沪深300期指主连 IF0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'gzqh cfeif 股指期货 沪深300期货' },
  { asset: 'IH0', name: '上证50期指主连 IH0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'cfeih 上证50期货' },
  { asset: 'IC0', name: '中证500期指主连 IC0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'cfeic 中证500期货' },
  { asset: 'IM0', name: '中证1000期指主连 IM0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'cfeim 中证1000期货' },
  { asset: 'TL0', name: '30年期国债主连 TL0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'cfetl 国债期货 30年国债期货' },
  { asset: 'T0', name: '10年期国债主连 T0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'cfet 10年国债期货' },
  { asset: 'TF0', name: '5年期国债主连 TF0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'cfetf 5年国债期货' },
  { asset: 'TS0', name: '2年期国债主连 TS0', asset_type: 'futures', exchange: 'CFFEX', tag: '期货', aliases: 'cfets 2年国债期货' },
]);

const CATALOG_BY_ASSET = new Map(MULTI_ASSET_CATALOG.map((item) => [item.asset, item]));

export function lookupCatalogAsset(symbol) {
  return CATALOG_BY_ASSET.get(normalizeAssetSymbol(symbol)) || null;
}

/** Search curated indices, ETFs, funds, bonds & futures + synthesize direct 6-digit multi-asset candidates. */
export function searchMultiAssetCatalog(rawQuery, { limit = 6 } = {}) {
  const q = String(rawQuery || '').normalize('NFKC').trim().toLowerCase().replace(/\s/g, '');
  if (!q) return [];
  const scored = [];
  const seen = new Set();
  for (const item of MULTI_ASSET_CATALOG) {
    const assetLower = item.asset.toLowerCase();
    const codeLower = assetLower.split('.')[0];
    const nameLower = item.name.toLowerCase();
    const aliasTokens = String(item.aliases || '').toLowerCase().split(/\s+/).filter(Boolean);
    let score = -1;
    if (q === assetLower || q === codeLower || q === nameLower || aliasTokens.includes(q)) score = 320;
    else if (codeLower.startsWith(q) || assetLower.startsWith(q)) score = 260;
    else if (nameLower.startsWith(q) || aliasTokens.some((t) => t.startsWith(q))) score = 220;
    else if (nameLower.includes(q) || assetLower.includes(q) || aliasTokens.some((t) => t.includes(q))) score = 140;
    if (score >= 0) {
      seen.add(item.asset);
      scored.push({ score, item });
    }
  }
  const pushDirect = (asset, name, assetType, exchange, tag, score) => {
    if (seen.has(asset)) return;
    seen.add(asset);
    scored.push({ score, item: { asset, name, asset_type: assetType, exchange, tag } });
  };
  if (/^\d{6}$/.test(q)) {
    if (/^(51|56|58)\d{4}$/.test(q)) pushDirect(`${q}.SH`, `上交所 ETF ${q}`, 'etf', 'SH', 'ETF', 240);
    else if (/^159\d{3}$/.test(q)) pushDirect(`${q}.SZ`, `深交所 ETF ${q}`, 'etf', 'SZ', 'ETF', 240);
    else if (/^399\d{3}$/.test(q)) pushDirect(`${q}.SZ`, `深证指数 ${q}`, 'index', 'SZ', '指数', 240);
    else if (/^899\d{3}$/.test(q)) pushDirect(`${q}.BJ`, `北证指数 ${q}`, 'index', 'BJ', '指数', 240);
    else if (/^9[35]\d{4}$/.test(q)) pushDirect(`${q}.CSI`, `中证指数 ${q}`, 'index', 'CSI', '指数', 240);
    else if (/^(?:98|48|97|47|92)\d{4}$/.test(q)) pushDirect(`${q}.CNI`, `国证指数 ${q}`, 'index', 'CNI', '指数', 240);
    else if (/^99\d{4}$/.test(q)) pushDirect(`${q}.SSI`, `华证指数 ${q}`, 'index', 'SSI', '指数', 240);
    else if (/^801\d{3}$/.test(q)) pushDirect(`${q}.SI`, `申万行业指数 ${q}`, 'index', 'SI', '指数', 240);
    else if (/^000\d{3}$/.test(q)) pushDirect(`${q}.SH`, `上证/中证指数 ${q}`, 'index', 'SH', '指数', 210);
    else if (/^(113|118)\d{3}$/.test(q)) pushDirect(`${q}.SH`, `上交所债券 ${q}`, 'bond', 'SH', '债券', 230);
    else if (/^(123|127|128)\d{3}$/.test(q)) pushDirect(`${q}.SZ`, `深交所债券 ${q}`, 'bond', 'SZ', '债券', 230);
    if (/^(0[0-9]|1[016]|2[0-9]|3[0-9]|4[0-9]|5[0168])\d{4}$/.test(q)) {
      pushDirect(`${q}.OF`, `公募基金 ${q}`, 'fund', 'OF', '基金', 160);
    }
  } else {
    const qUpper = q.toUpperCase();
    const csiTrMatch = /^([HNL]\d{5})(?:\.CSI)?$/.exec(qUpper);
    if (csiTrMatch) {
      const code = csiTrMatch[1];
      pushDirect(`${code}.CSI`, `中证指数 ${code}`, 'index', 'CSI', '指数', 260);
    } else if (/^(?:000\d{3}|9[35]\d{4})\.CSI$/.test(qUpper)) {
      pushDirect(qUpper, `中证指数 ${qUpper.split('.')[0]}`, 'index', 'CSI', '指数', 260);
    } else if (/^((?:98|48|97|47|92)\d{4}|CN\d{4})(?:\.CNI)?$/.test(qUpper)) {
      const code = qUpper.split('.')[0];
      pushDirect(`${code}.CNI`, `国证指数 ${code}`, 'index', 'CNI', '指数', 260);
    } else if (/^(99\d{4}|T\d{5})(?:\.SSI)?$/.test(qUpper)) {
      const code = qUpper.split('.')[0];
      pushDirect(`${code}.SSI`, `华证指数 ${code}`, 'index', 'SSI', '指数', 260);
    } else if (/^801\d{3}\.SI$/.test(qUpper)) {
      pushDirect(qUpper, `申万行业指数 ${qUpper.split('.')[0]}`, 'index', 'SI', '指数', 260);
    }
  }
  scored.sort((a, b) => b.score - a.score || a.item.asset.localeCompare(b.item.asset));
  return scored.slice(0, limit).map(({ item }) => ({
    asset: item.asset,
    name: item.name,
    exchange: item.exchange,
    asset_type: item.asset_type,
    tag: item.tag,
  }));
}

// Mirrors REGIONAL_PRICES. Only these regional price versions have GJ quote aliases.
const regionalPrices = new Map([
  ['HSUST.HI', '03101.00'], ['HSUSB.HI', '03102.00'], ['SCCEA.HI', '02162.00'],
  ['HSSSHTS.HI', '02094.00'], ['HSCNE.HI', '03100.00'], ['AHXAH.HI', '01041.00'],
]);
const hsiPriceAliases = new Map([
  ...[...regionalPrices].map(([asset, code]) => [`HSI${code.replace('.', 'V')}.HSID`, asset]),
  ['HSI02033V00.HI', 'HSHYLV.HI'], ['HSI02053V00.HI', 'HSMCHYI.HI'],
  ['HSI02055V00.HI', 'HSSCHKY.HI'], ['HSI02222V00.HI', 'HSIT.HI'],
  ['HSI02223V00.HI', 'HSITI.HI'], ['HSI02238V00.HI', 'HSSEHDE.HI'],
  ['HSI02096V00.HI', 'HSTECH2L.HI'],
  ['HSI02284V00.HI', 'HSBIO2L.HI'], ['HSI02285V00.HI', 'HSBIOS.HI'],
  ['HSI02286V00.HI', 'HSB2SI.HI'], ['HSI02287V00.HI', 'HSB2LT.HI'],
  ['HSI02288V00.HI', 'HSCEISC.HI'], ['HSI02289V00.HI', 'HSTECHSC.HI'],
]);
const hsiPrices = new Set(hsiPriceAliases.values());
// Verified first complete Guojin candles after the close-only period (docs/overseas-indices.md).
const hsiOhlcStarts = new Map([
  ['HSBIO2L.HI', '2026-04-30'], ['HSBIOS.HI', '2026-04-30'],
  ['HSB2SI.HI', '2026-04-30'], ['HSB2LT.HI', '2026-04-30'],
  ['HSSEHDE.HI', '2024-01-30'], ['HSCEISC.HI', '2026-05-18'], ['HSTECHSC.HI', '2026-05-15'],
]);

export function indexCloseNotice(symbol, bars = []) {
  if (overseasMarket(symbol) !== 'HK' || !bars.some(b => b.open == null || b.high == null || b.low == null)) return undefined;
  const backfilled = ['HSBIO2L.HI', 'HSBIOS.HI', 'HSB2SI.HI', 'HSB2LT.HI'].includes(symbol)
    && bars[0].date < '2026-04-30';
  return '开高低价不完整，显示收盘线' + (backfilled ? ' · 2026-04-30 发布前为回溯数据' : '');
}

// Strict DataHub quality remains rejected. Only F5/F9 may display these verified daily closes.
function canDisplayIndexCloses(symbol, res, start, end, quote = false) {
  const { raw, rows } = res;
  const meta = raw?.provider_metadata;
  const optional = ['open', 'high', 'low'];
  const allowed = ['index_incomplete_ohlc', 'historical_pit_not_verified', 'index_volume_amount_units_unverified',
    'CSV公式样式文本前置单引号；原始JSON保留原值，合法数值不转义。'];
  if (quote) {
    allowed.push('daily_close_not_realtime');
    if (rows.length !== 1 || rows[0]?.realtime !== false || rows[0].quote_trade_date !== rows[0].date
        || !Array.isArray(raw?.limitations) || !raw.limitations.includes('daily_close_not_realtime')) return false;
  }
  if (!symbol.endsWith('.HI') || res.provider !== 'ext_gjresearch' || raw?.source !== res.provider
      || raw.status !== 'partial' || raw.data_success !== false || meta?.quality_accepted !== false
      || meta.asset !== symbol || !meta.source_symbol || raw.manifest?.pagination_complete !== true
      || !rows.length || rows.length !== raw.row_count || !Array.isArray(raw.limitations)
      || !raw.limitations.includes('index_incomplete_ohlc') || raw.limitations.some(code => !allowed.includes(code))
      || !Array.isArray(raw.missing) || !raw.missing.length || raw.missing.some(key => !optional.includes(key))) return false;
  const missing = new Set();
  let previous = '';
  for (const row of rows) {
    if (row?.asset !== symbol || row.INDEX_CODE !== meta.source_symbol || !matchesIndexBar(symbol, row)
        || !row.date || row.date !== row.trade_date || exchangeDay('HK', row.date) !== row.date
        || row.date < start || row.date > end || row.date <= previous || !Number.isFinite(row.close)
        || row.close <= 0 || row.price !== row.close || row.currency !== row.CURRENCY_CODE) return false;
    for (const key of optional) {
      if (row[key] === null) missing.add(key);
      else if (!Number.isFinite(row[key]) || row[key] <= 0) return false;
    }
    previous = row.date;
  }
  return missing.size === raw.missing.length && new Set(raw.missing).size === missing.size
    && raw.missing.every(key => missing.has(key));
}

function hsiRetryStart(symbol, res, start, end) {
  const day = hsiOhlcStarts.get(symbol);
  const { raw } = res;
  if (!day || start >= day || day > end || res.provider !== 'ext_gjresearch'
      || raw.source !== 'ext_gjresearch' || raw.provider_metadata?.asset !== symbol
      || raw.status !== 'failed' || raw.data_success !== false || raw.row_count !== 0 || res.rows.length
      || res.limitation !== 'missing_required_number') return '';
  return day;
}

function hsiRetryBars(symbol, res, start, end) {
  const { raw, rows } = res;
  if (res.provider !== 'ext_gjresearch' || raw.source !== 'ext_gjresearch' || raw.provider_metadata?.asset !== symbol
      || raw.status !== 'snapshot' || raw.data_success !== true || raw.quality_accepted === false || raw.provider_metadata.quality_accepted === false
      || !rows.length || rows.length !== raw.row_count) return [];
  // The ordinary chart normalizer permits close-only data. Never infer a candle on this retry.
  for (const row of rows) {
    if (row?.asset !== symbol || ![row.open, row.high, row.low, row.close].every(n => Number.isFinite(n) && n > 0)
        || row.high < Math.max(row.open, row.close) || row.low > Math.min(row.open, row.close)) return [];
  }
  const bars = normalizeKlineRows(rows, symbol);
  if (bars.length !== rows.length || bars[0].date < start || bars.at(-1).date > end
      || bars.some((bar, i) => i && bar.date === bars[i - 1].date)) return [];
  return bars;
}

export function hsiPriceSymbol(code) {
  const key = String(code || '').trim().toUpperCase();
  return hsiPriceAliases.get(key) || (hsiPrices.has(key) ? key : '');
}

export function normalizeAssetSymbol(raw) {
  const text = String(raw || '').normalize('NFKC').trim().toUpperCase();
  if (!text) return '';
  if (hsiPriceAliases.has(text)) return hsiPriceAliases.get(text);
  if (text === 'IXIC' || text === 'US.IXIC') return 'NASDAQ';
  if (text === 'US.NDX' || text === 'NDX') return 'NDX.GI';
  const hk = /^(\d{1,5})(?:\.HK)?$/.exec(text);
  if (hk) return `${hk[1].padStart(5, '0')}.HK`;
  if (GLOBAL_INDEX_SET.has(text)) return text;
  if (/^(?:000[0-9]{3}|9[35][0-9]{4}|[HNL][0-9]{5})\.CSI$/.test(text)) return text;
  if (/^[HNL][0-9]{5}$/.test(text)) return `${text}.CSI`;
  if (/^[A-Z0-9]{4,12}\.(?:CNI|SSI)$/.test(text)) return text;
  if (/^801[0-9]{3}\.SI$/.test(text)) return text;
  if (/^[0-9]{6}\.(SH|SZ|BJ|OF|IB)$/.test(text)) return text;
  const prefixed = text.match(/^(SH|SZ|BJ|OF)([0-9]{6})$/);
  if (prefixed) return `${prefixed[2]}.${prefixed[1]}`;
  if (/^[0-9]{6}$/.test(text)) {
    if (text.startsWith('6') || text.startsWith('5')) return `${text}.SH`;
    if (text.startsWith('8') || text.startsWith('4') || text.startsWith('92')) return `${text}.BJ`;
    return `${text}.SZ`;
  }
  return text;
}

export function watchlistSymbol(item) {
  const code = String(item?.asset || item?.symbol || '').trim().toUpperCase();
  if ((item?.asset_type || item?.assetType || item?.storedAssetType) !== 'index' && (code === 'NDX' || code === 'US.NDX' || hsiPriceSymbol(code))) return code;
  return normalizeAssetSymbol(code);
}

// Mirror _watchlist_asset in asset_workspace.py. Quote aliases are not interchangeable edit keys.
export function watchlistEditKey(item) {
  const key = String(item?.asset || item?.storedSymbol || item?.symbol || '').trim().toUpperCase();
  const type = item?.asset_type || item?.storedAssetType || item?.assetType;
  return type === 'index' && (key === 'NDX' || key === 'US.NDX') ? 'NDX.GI' : key;
}

// Projected index rows already carry NDX.GI. Bare non-index keys lack a verified market.
export function watchlistNavigationSymbol(item) {
  const symbol = watchlistSymbol(item);
  if (hsiPriceSymbol(symbol) && (item?.asset_type || item?.assetType || item?.storedAssetType) !== 'index') return '';
  return symbol === 'NDX' || symbol === 'US.NDX' ? '' : symbol;
}

export function isOverseasEquitySymbol(symbol) {
  return /^(?:(?!00000)\d{5}\.HK|(?=[A-Z0-9.-]{1,16}\.US$)[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*\.US)$/.test(symbol);
}

export function isCnEquitySymbol(symbol) {
  return /^[0-9]{6}\.(SH|SZ|BJ)$/.test(String(symbol || '').trim().toUpperCase());
}

/**
 * Strip legacy exchange padding spaces around CJK / fullwidth characters
 * (e.g. "五 粮 液" -> "五粮液", "万 科Ａ" -> "万科Ａ") while preserving
 * normal spaces inside English / ASCII names (e.g. "S&P 500", "Apple Inc.").
 */
export function cleanSecurityName(raw) {
  const text = String(raw ?? '').trim().replace(/\s+/g, ' ');
  if (!text) return '';
  return text.replace(
    /(?<=[\u3400-\u9fff\uf900-\ufaff\uff01-\uff5e])\s+|\s+(?=[\u3400-\u9fff\uf900-\ufaff\uff01-\uff5e])/g,
    '',
  );
}

function normalizeQuoteRecord(row) {
  if (!row || typeof row !== 'object') return row;
  const next = { ...row };
  if (typeof next['简称'] === 'string') next['简称'] = cleanSecurityName(next['简称']);
  if (typeof next.name === 'string') next.name = cleanSecurityName(next.name);
  return next;
}

/** Detect canonical asset type from symbol & optional explicit hint. */
export const isRegionalIndex = (symbol) => /^HSI\d{5}V\d{2}\.HSID$/.test(symbol);
const isDirectoryIndex = (symbol) => isRegionalIndex(symbol) || /^[A-Z0-9_-]{1,48}\.(HI|GI)$/.test(symbol);

const COMMODITY_SPOT_SYMBOLS = new Set([
  'XAUUSD', 'XAGUSD', 'WTI', 'BRENT', 'LMECU', 'COMEXGC', 'COMEXSI', 'COMEXHG',
  'AU9999', 'AUTD', 'AGTD', 'MAUTD', 'SHAU', 'PT9995', 'IAU9999', 'AU9995',
]);
const CONTINUOUS_FUTURES_RE = /^(?:AU|AG|CU|AL|ZN|NI|SN|RB|HC|FU|BU|RU|SC|EC|I|J|JM|M|Y|P|C|LH|PP|V|EG|EB|TA|MA|FG|SA|SR|CF|LC|SI|PS|IF|IH|IC|IM|TL|T|TF|TS)0$/;

export function detectAssetType(symbol, explicitType = '') {
  const upper = String(symbol || '').trim().toUpperCase();
  const explicit = String(explicitType || '').trim().toLowerCase();
  if (!upper) return explicit || 'stock';
  if (isDirectoryIndex(upper) || GLOBAL_INDEX_SET.has(normalizeAssetSymbol(upper))) return 'index';
  if (isOverseasEquitySymbol(upper) && (!explicit || explicit === 'stock')) return 'stock';
  if (['index', 'etf', 'fund', 'bond', 'futures', 'commodity'].includes(explicit)) return explicit;
  if (/^[0-9]{6}\.OF$/.test(upper)) return 'fund';
  if (/^(?:000\d{3}\.SH|93\d{4}\.SH|399\d{3}\.SZ|899\d{3}\.BJ|(?:000\d{3}|9[35]\d{4}|[HNL]\d{5})\.CSI|[A-Z0-9]{4,12}\.(?:CNI|SSI)|801\d{3}\.SI)$/.test(upper)) return 'index';
  if (/^(5[168]\d{4}\.SH|159\d{3}\.SZ)$/.test(upper)) return 'etf';
  if (/^(11\d{4}\.SH|12\d{4}\.SZ|[0-9]{6}\.IB)$/.test(upper)) return 'bond';
  if (COMMODITY_SPOT_SYMBOLS.has(upper) || (/^(AU|AG|PT)\d{4}$/.test(upper) && (upper.endsWith('9999') || upper.endsWith('9995')))) return 'commodity';
  if (CONTINUOUS_FUTURES_RE.test(upper) || /^[A-Z]{1,3}\d{3,4}(?:\.[A-Z]{2,5})?$/.test(upper)) return 'futures';
  return explicit || 'stock';
}

export function isSupportedAssetSymbol(symbol, assetType = 'stock') {
  const upper = String(symbol || '').trim().toUpperCase();
  if (!upper) return false;
  const resolved = detectAssetType(upper, assetType);
  if (isOverseasEquitySymbol(upper)) return resolved === 'stock';
  if (resolved === 'stock') return isCnEquitySymbol(upper);
  if (resolved === 'index') return isDirectoryIndex(upper) || GLOBAL_INDEX_SET.has(normalizeAssetSymbol(upper)) || /^(?:[0-9]{6}\.(?:SH|SZ|BJ)|(?:000[0-9]{3}|9[35][0-9]{4}|[HNL][0-9]{5})\.CSI|[A-Z0-9]{4,12}\.(?:CNI|SSI)|801[0-9]{3}\.SI)$/.test(upper);
  if (resolved === 'etf' || resolved === 'fund') return /^[0-9]{6}(?:\.(SH|SZ|BJ|OF))?$/.test(upper);
  if (resolved === 'bond') return /^[0-9]{6}(?:\.(SH|SZ|IB))?$/.test(upper);
  if (resolved === 'futures' || resolved === 'commodity') return /^[A-Z0-9._-]{2,20}$/.test(upper);
  return false;
}

/** Read recently viewed asset symbols from browser storage without coupling app.mjs to storage globals. */
export function recentAssetSymbol(row) {
  const type = row?.assetType || row?.asset_type;
  return type ? watchlistNavigationSymbol(row) : normalizeAssetSymbol(row?.symbol || row?.asset);
}

export function readRecentAssetSymbols(accountId = 'single-user') {
  try {
    const storage = globalThis.localStorage;
    if (!storage || typeof storage.getItem !== 'function') return [];
    const raw = storage.getItem(`rwb.asset.recent.v1:${String(accountId || 'single-user')}`);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.map(recentAssetSymbol).filter(Boolean) : [];
  } catch {
    return [];
  }
}

function extractRows(result) {
  if (!result || typeof result !== 'object') return [];
  if (Array.isArray(result.rows)) return result.rows;
  if (Array.isArray(result.sample_rows)) return result.sample_rows;
  if (Array.isArray(result.items)) return result.items;
  return [];
}

function indexMemberPage(result) {
  const raw = result?.raw?.result ?? result?.raw;
  // Web may return only manifest.sample when the full page file is unavailable.
  const rows = (result?.rows ?? []).filter(row => row && !row.truncated);
  const count = raw?.row_count ?? raw?.manifest?.row_count ?? result?.rows.length;
  const incomplete = count != null && count !== rows.length;
  const complete = raw?.manifest?.pagination_complete ?? raw?.pagination_complete;
  const more = raw?.provider_metadata?.has_more ?? raw?.metadata?.has_more
    ?? (complete == null ? rows.length === 500 : !complete);
  return { rows, incomplete, more: !incomplete && more };
}

function regionalHistoryMessage(res) {
  const flags = new Set(Array.isArray(res.raw?.limitations) ? res.raw.limitations : []);
  flags.add(res.limitation);
  if (flags.has('missing_required_number')) return '指数日线数据不完整，暂无法显示';
  if (flags.has('gjresearch_index_unknown') || flags.has('gjresearch_index_ambiguous')) {
    return '无法核实指数身份，暂无法显示日线';
  }
  if (res.status === 'empty' || res.ok) return '暂无指数日线行情';
  const message = overseasReportMessage(res, '暂无指数日线行情');
  return message === '数据请求失败，请稍后重试' ? '指数日线读取失败，请稍后重试' : message;
}

function overseasReportMessage(res, emptyText) {
  if (res.ok) return emptyText;
  const flags = new Set(Array.isArray(res.raw?.limitations) ? res.raw.limitations : []);
  flags.add(res.raw?.error?.code);
  flags.add(res.code);
  if (flags.has('gjresearch_security_inactive_or_unsupported')) {
    return '国金暂不支持该证券的公司资料和财报，请核对证券类型及上市状态';
  }
  if (flags.has('vendor_permission_denied')) return '当前账号没有此项数据权限';
  if (flags.has('vendor_auth_failed')) return '数据源认证失败，请检查登录状态';
  if (flags.has('datahub_busy') || flags.has('provider_busy') || res.message === 'busy') {
    return '数据源繁忙，请稍后重试';
  }
  if (flags.has('provider_timeout') || flags.has('deadline')) return '数据请求超时，请稍后重试';
  if (flags.has('vendor_unreachable')) return '暂时无法连接数据源，请稍后重试';
  return '数据请求失败，请稍后重试';
}

function extractLimitation(result) {
  if (!result || typeof result !== 'object') return '';
  if (Array.isArray(result.limitations) && result.limitations.length) {
    if (result.limitations.includes('datahub_busy')) return '数据源繁忙，请稍后重试';
    return String(result.limitations[0]);
  }
  if (result.error?.message) return String(result.error.message);
  if (result.status && result.status !== 'complete' && result.status !== 'snapshot') {
    return String(result.status);
  }
  return '';
}

function toNum(value) {
  if (value === null || value === undefined || value === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function indexProvider(provider, source) {
  return ['tencent', 'yahoo'].includes(source?.provider) ? source.provider : provider;
}

function indexRetirement(row) {
  if (row.discontinued !== true && row.status !== 'discontinued') return {};
  return { discontinued: true, ...(row.end_date ? { end_date: row.end_date } : {}) };
}

// Guojin publishes compact termination dates in both directory and basic-info rows.
function indexExpiry(symbol, row, provider) {
  if (!symbol.endsWith('.HI') || row?.asset !== symbol || provider !== 'ext_gjresearch') return {};
  const code = symbol.slice(0, -3);
  if ((row.provider_code ?? row.INDEX_CODE) !== `hi${code}` || (row.code ?? row.SYMBOL_CODE) !== code) return {};
  const day = raw => typeof raw === 'string' && /^\d{8}$/.test(raw)
    ? exchangeDay('HK', `${raw.slice(0, 4)}-${raw.slice(4, 6)}-${raw.slice(6)}`) : '';
  const end = day(row.expire_date ?? row.EXPIRE_DATE);
  const start = row.listed_date ?? row.LIST_DATE;
  if (!end || (start && (!day(start) || end < day(start))) || end >= exchangeDay('HK', new Date().toISOString())) return {};
  return { discontinued: true, end_date: end };
}

// Partial sessions belong to the quote only, never to the closed history.
function indexSessionFields(symbol, row, date) {
  if (!overseasMarket(symbol)) return {};
  if (!date) return {};
  const partial = row.partial_daily_bar;
  const bar = partial?.date === date && matchesIndexBar(symbol, partial) && !hasMixedCurrencies([row, partial]) ? partial : null;
  const own = (!row.date || row.date === date) && !row.mixedCurrency ? row : null;
  const fields = {};
  for (const key of ['open', 'high', 'low', 'volume', 'amount']) {
    const value = toNum(own?.[key]) ?? toNum(bar?.[key]);
    if (value !== null) fields[key] = value;
  }
  // A verified intraday bar constrains comparisons without declaring the quote's currency.
  if (!barCurrency(row) && barCurrency(bar)) fields.sessionCurrency = barCurrency(bar);
  if (row.currencyBreak || bar?.currencyBreak) fields.currencyBreak = true;
  if (row.mixedCurrency) fields.mixedCurrency = true;
  return fields;
}

function indexQuoteFields(symbol, row) {
  const market = overseasMarket(symbol);
  const date = exchangeDay(market, row.quote_trade_date || row.trade_date || (market && (row.date || row['时间'])) || row.as_of);
  const change = market ? reportedNumber(row.change) : row.change;
  const previous = market ? reportedNumber(row.previous_close) : row.previous_close;
  const price = toNum(row.price);
  return {
    ...indexSessionFields(symbol, row, date),
    price: row.price,
    close: row.price,
    yclose: previous ?? (price !== null && toNum(change) !== null ? price - toNum(change) : null),
    change,
    change_pct: market ? reportedNumber(row.change_pct, row.pct_chg) : row.change_pct ?? row.pct_chg,
    date,
  };
}

const isIdentityOnlyIndex = (symbol) => isRegionalIndex(symbol) || symbol.endsWith('.GI') || /^HSI\d{5}V\d{2}\.HI$/.test(symbol);

// Never mix the price index with a different index or return series.
const strictIndexSeries = new Set(['NASDAQ', 'NDX.GI', 'XNDX.GI', ...hsiPrices]);
function indexRowKeys(row) {
  if ([row?.asset_type, row?.assetType].some(type => type && String(type).trim().toLowerCase() !== 'index')) return [];
  const keys = [row?.index_id, row?.asset, row?.code, row?.symbol].map(normalizeAssetSymbol).filter(Boolean);
  if (keys.some(key => strictIndexSeries.has(key)) && new Set(keys).size > 1) return [];
  return keys;
}

function matchesIndexBar(symbol, row) {
  const identified = [row.index_id, row.asset, row.code, row.symbol].some(value => String(value ?? '').trim());
  if (!identified && !row.asset_type && !row.assetType) return true;
  if (!identified) return [row.asset_type, row.assetType].every(type => !type || String(type).trim().toLowerCase() === 'index');
  return indexRowKeys(row).includes(symbol);
}

/** Normalize get_stock_kline (history or sina_recent) rows into asset-chart OHLCV bars. */
export function normalizeKlineRows(rawRows = [], symbol = '', provider = null) {
  symbol = normalizeAssetSymbol(symbol);
  const guojinHK = provider === 'ext_gjresearch' && symbol.endsWith('.HK');
  const out = [];
  const indexMarket = detectAssetType(symbol) === 'index' && overseasMarket(symbol);
  for (const row of Array.isArray(rawRows) ? rawRows : []) {
    if (!row || typeof row !== 'object') continue;
    if (strictIndexSeries.has(symbol) && !matchesIndexBar(symbol, row)) continue;
    if (guojinHK && row.asset && row.asset !== symbol) continue;
    const rawDate = row.date || row.day || row['时间'] || row['日期'] || '';
    // Daily bars already carry the exchange day. Validate without shifting its timezone.
    const date = exchangeDay(indexMarket, String(rawDate).slice(0, 10));
    const close = toNum(row.close ?? row['收盘']);
    if (!date || close === null) continue;
    const preserveMissing = indexMarket === 'HK';
    const open = toNum(row.open ?? row['开盘']) ?? (preserveMissing ? null : close);
    const high = toNum(row.high ?? row['最高']) ?? (preserveMissing ? null : Math.max(open, close));
    const low = toNum(row.low ?? row['最低']) ?? (preserveMissing ? null : Math.min(open, close));
    const volume = toNum(row.volume ?? row.vol ?? row['成交量']) ?? (indexMarket ? null : 0);
    const reference = guojinHK || preserveMissing ? finite(row.pre_close) : null;
    const sessionChange = preserveMissing ? finite(row.change) : null;
    const sessionChangePct = preserveMissing ? finite(row.change_pct) : null;
    const amount = toNum(row.amount ?? row.turnover ?? row['成交额']) ?? null;
    out.push({
      asset: strictIndexSeries.has(symbol) ? symbol : row.asset || symbol,
      date,
      open,
      high,
      low,
      close,
      volume,
      ...(reference > 0 ? { sessionReferenceClose: reference } : {}),
      ...(sessionChange !== null ? { sessionChange } : {}),
      ...(sessionChangePct !== null ? { sessionChangePct } : {}),
      ...(row.currency ? { currency: row.currency } : {}),
      ...(row.currencyBreak ? { currencyBreak: true } : {}),
      ...(row.mixedCurrency ? { mixedCurrency: true } : {}),
      ...(amount !== null ? { amount, turnover: amount } : {}),
      ...(row.turnover_rate_pct != null ? { turnover_rate_pct: toNum(row.turnover_rate_pct) } : {}),
    });
  }
  out.sort((a, b) => a.date.localeCompare(b.date));
  return out;
}

/** Normalize fund NAV rows (`get_fund_detail(dataset=nav)`) into line-series bars. */
export function normalizeNavRows(rawRows = [], symbol = '') {
  const out = [];
  for (const row of Array.isArray(rawRows) ? rawRows : []) {
    if (!row || typeof row !== 'object') continue;
    const rawDate = row.date || row['净值日期'] || row['日期'] || '';
    const date = String(rawDate).slice(0, 10);
    const nav = toNum(row.unit_nav ?? row.nav ?? row.close ?? row['单位净值']);
    if (!date || nav === null || nav <= 0) continue;
    const cumNav = toNum(row.cumulative_nav ?? row['累计净值']);
    const dailyPct = toNum(row.daily_change_pct ?? row.change_pct ?? row['日增长率']);
    out.push({
      asset: symbol,
      date,
      open: nav,
      high: nav,
      low: nav,
      close: nav,
      volume: 0,
      lineOnly: true,
      ...(cumNav !== null ? { cumulative_nav: cumNav } : {}),
      ...(dailyPct !== null ? { daily_change_pct: dailyPct } : {}),
      ...(row.distribution_text ? { distribution_text: String(row.distribution_text).trim() } : {}),
    });
  }
  out.sort((a, b) => a.date.localeCompare(b.date));
  return out;
}

export const INTRADAY_PERIODS = Object.freeze(['timeshare', 'multiday', '1m', '5m', '15m', '30m', '60m', '120m']);
const MINUTE_BAR_PERIODS = new Set(['1m', '5m', '15m', '30m', '60m', '120m']);
const MINUTE_LOOKBACK_DAYS = Object.freeze({
  '1m': 7,
  '5m': 25,
  '15m': 45,
  '30m': 90,
  '60m': 150,
  '120m': 260,
});

function formatMinuteIso(raw) {
  const s = String(raw || '').trim();
  const m = /^(\d{4})[-/](\d{2})[-/](\d{2})[T ](\d{2}):(\d{2})/.exec(s);
  if (!m) return '';
  return `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}:00+08:00`;
}

/**
 * Normalize intraday / minute K-line rows into strict `+08:00` timestamped bars for ECharts & indicators.
 * Merges TinySoft's standalone `09:25` call-auction bar into the same trading day's first regular-session
 * bar (preserving true open/high/low and conserving total daily volume/amount — Wind/TDX convention).
 */
export function normalizeMinuteBars(rawRows = [], symbol = '', { mergeCallAuction = true } = {}) {
  const byTs = new Map();
  for (const row of Array.isArray(rawRows) ? rawRows : []) {
    if (!row || typeof row !== 'object') continue;
    const rawTs = row['时间'] ?? row.datetime ?? row.time ?? row.date ?? row.trade_time ?? '';
    const ts = formatMinuteIso(rawTs);
    if (!ts) continue;
    const close = toNum(row.close ?? row.price ?? row['收盘'] ?? row['最新价']);
    if (close === null || close <= 0) continue;
    const open = toNum(row.open ?? row['开盘']) ?? close;
    const high = toNum(row.high ?? row['最高']) ?? Math.max(open, close);
    const low = toNum(row.low ?? row['最低']) ?? Math.min(open, close);
    if (open <= 0 || low <= 0) continue;
    const adjHigh = Math.max(high, open, close);
    const adjLow = Math.min(low, open, close);
    const volume = Math.max(0, toNum(row.vol ?? row.volume ?? row['成交量']) ?? 0);
    const amount = toNum(row.amount ?? row.turnover ?? row['成交额']);
    let vwap = toNum(row.vwap ?? row.avg_price);
    if (vwap === null && amount !== null && volume > 0) {
      const candidate = amount / volume;
      if (candidate >= adjLow * 0.92 && candidate <= adjHigh * 1.08) vwap = candidate;
    }
    byTs.set(ts, {
      asset: symbol || String(row.asset || ''),
      date: ts,
      open,
      high: adjHigh,
      low: adjLow,
      close,
      volume,
      ...(amount !== null && amount >= 0 ? { amount } : {}),
      ...(vwap !== null ? { vwap } : {}),
    });
  }
  const sorted = [...byTs.values()].sort((a, b) => a.date.localeCompare(b.date));
  if (!mergeCallAuction || sorted.length < 2) return sorted;

  const merged = [];
  for (let i = 0; i < sorted.length; i += 1) {
    const cur = sorted[i];
    const curDay = cur.date.slice(0, 10);
    const curTime = cur.date.slice(11, 16);
    const next = sorted[i + 1];
    if (
      curTime >= '09:15' &&
      curTime < '09:30' &&
      next &&
      next.date.slice(0, 10) === curDay &&
      next.date.slice(11, 16) >= '09:30'
    ) {
      const nextHigh = Math.max(cur.high, next.high);
      const nextLow = Math.min(cur.low, next.low);
      const nextVol = (cur.volume || 0) + (next.volume || 0);
      const hasAmt = cur.amount !== undefined || next.amount !== undefined;
      const nextAmt = hasAmt ? (cur.amount || 0) + (next.amount || 0) : undefined;
      let nextVwap = next.vwap;
      if (nextAmt !== undefined && nextVol > 0) {
        const cand = nextAmt / nextVol;
        if (cand >= nextLow * 0.92 && cand <= nextHigh * 1.08) nextVwap = cand;
      }
      sorted[i + 1] = {
        ...next,
        open: cur.open,
        high: nextHigh,
        low: nextLow,
        volume: nextVol,
        ...(nextAmt !== undefined ? { amount: nextAmt } : {}),
        ...(nextVwap !== undefined ? { vwap: nextVwap } : {}),
      };
      continue;
    }
    merged.push(cur);
  }
  return merged;
}

function generateTradingDaySlots() {
  const slots = ['09:30'];
  for (let mins = 9 * 60 + 31; mins <= 11 * 60 + 30; mins += 1) {
    slots.push(`${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(mins % 60).padStart(2, '0')}`);
  }
  for (let mins = 13 * 60 + 1; mins <= 15 * 60; mins += 1) {
    slots.push(`${String(Math.floor(mins / 60)).padStart(2, '0')}:${String(mins % 60).padStart(2, '0')}`);
  }
  return slots;
}
const FULL_DAY_MINUTE_SLOTS = Object.freeze(generateTradingDaySlots()); // 241 slots: 09:30 open + 120 morning + 120 afternoon

/**
 * Build Wind-style intraday time-sharing timeline (single-day 242-slot or N-day equal-width 2..10 days)
 * with cumulative VWAP average line (reset per day), per-minute volume direction, and reference prevClose.
 */
export function buildIntradayTimeline(rawBars = [], { prevClose = null, multiDay = false, days = 5 } = {}) {
  const bars = Array.isArray(rawBars) ? rawBars : [];
  const requestedDays = multiDay ? Math.max(2, Math.min(10, Math.round(Number(days) || 5))) : 1;
  if (!bars.length) {
    return {
      multiDay: Boolean(multiDay),
      days: requestedDays,
      dates: [],
      labels: [],
      points: [],
      prevClose: toNum(prevClose),
      dayStarts: [],
      dayRanges: [],
      tradeDays: [],
      lastValidIndex: -1,
    };
  }

  const byDay = new Map();
  for (const bar of bars) {
    const day = String(bar?.date || '').slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) continue;
    if (!byDay.has(day)) byDay.set(day, []);
    byDay.get(day).push(bar);
  }
  const allDays = [...byDay.keys()].sort();
  if (!allDays.length) {
    return {
      multiDay: Boolean(multiDay),
      days: requestedDays,
      dates: [],
      labels: [],
      points: [],
      prevClose: toNum(prevClose),
      dayStarts: [],
      dayRanges: [],
      tradeDays: [],
      lastValidIndex: -1,
    };
  }

  /** Build one equal-width 241-slot trading day (`09:30`, `09:31..11:30`, `13:01..15:00`) with fresh daily VWAP. */
  const buildSingleDaySlots = (day, dayBars, seedPrevPrice, fillToEnd = false) => {
    const slotMap = new Map();
    let callAuction = null;
    for (const b of dayBars) {
      const hhmm = String(b.date || '').slice(11, 16);
      if (hhmm === '09:25') {
        callAuction = b;
      } else if (hhmm === '13:00') {
        // Fold any rare 13:00 tick into 13:01 slot if 13:01 is absent
        if (!slotMap.has('13:01')) slotMap.set('13:01', b);
      } else if (hhmm >= '09:30' && hhmm <= '15:00') {
        slotMap.set(hhmm, b);
      }
    }
    if (callAuction && !slotMap.has('09:30')) {
      slotMap.set('09:30', { ...callAuction, date: `${day}T09:30:00+08:00` });
    }
    // TinySoft 1m bars start at 09:31 (after merging 09:25 open into 09:31); seed 09:30 with true opening price so no day starts with a null gap.
    if (!slotMap.has('09:30') && dayBars.length) {
      const openPrice = toNum(dayBars[0]?.open) ?? toNum(dayBars[0]?.close);
      if (openPrice !== null) {
        slotMap.set('09:30', {
          date: `${day}T09:30:00+08:00`,
          open: openPrice,
          high: openPrice,
          low: openPrice,
          close: openPrice,
          volume: 0,
          amount: 0,
        });
      }
    }
    const dayLabels = [...FULL_DAY_MINUTE_SLOTS];
    const dayDates = dayLabels.map((hhmm) => `${day}T${hhmm}:00+08:00`);
    const dayPoints = new Array(dayLabels.length).fill(null);
    const dayPrevClose = seedPrevPrice ?? toNum(dayBars[0]?.open) ?? toNum(dayBars[0]?.close);

    let lastSlotIdx = -1;
    for (let i = 0; i < dayLabels.length; i += 1) {
      if (slotMap.has(dayLabels[i])) lastSlotIdx = i;
    }
    const effectiveEnd = fillToEnd && lastSlotIdx >= 0 ? dayLabels.length - 1 : lastSlotIdx;

    let cumVol = 0;
    let cumAmt = 0;
    let cumWeighted = 0;
    let prevPrice = dayPrevClose;
    let lastObservedPrice = prevPrice;
    for (let i = 0; i <= effectiveEnd; i += 1) {
      const hhmm = dayLabels[i];
      const bar = slotMap.get(hhmm);
      if (!bar) {
        if (lastObservedPrice !== null && i > 0 && dayPoints[i - 1]) {
          dayPoints[i] = {
            date: dayDates[i],
            time: multiDay ? `${day.slice(5)} ${hhmm}` : hhmm,
            hhmm,
            day,
            dayPrevClose,
            close: lastObservedPrice,
            avg: dayPoints[i - 1].avg,
            volume: 0,
            amount: 0,
            dir: 0,
          };
        }
        continue;
      }
      const close = toNum(bar.close);
      const vol = Math.max(0, toNum(bar.volume) ?? 0);
      const amt = toNum(bar.amount);
      if (close !== null) {
        cumVol += vol;
        if (amt !== null && amt > 0) cumAmt += amt;
        cumWeighted += close * (vol > 0 ? vol : 1);
      }
      let avg = null;
      if (cumAmt > 0 && cumVol > 0) {
        const cand = cumAmt / cumVol;
        if (close !== null && cand >= close * 0.7 && cand <= close * 1.3) avg = cand;
      }
      if (avg === null) {
        const denom = cumVol > 0 ? cumVol : i + 1;
        avg = denom > 0 ? cumWeighted / denom : close;
      }
      const dir = close !== null && prevPrice !== null ? (close >= prevPrice ? 1 : -1) : 0;
      dayPoints[i] = {
        date: dayDates[i],
        time: multiDay ? `${day.slice(5)} ${hhmm}` : hhmm,
        hhmm,
        day,
        dayPrevClose,
        close,
        open: toNum(bar.open) ?? close,
        high: toNum(bar.high) ?? close,
        low: toNum(bar.low) ?? close,
        avg: avg !== null ? Number(avg.toFixed(4)) : close,
        volume: vol,
        amount: amt ?? (close !== null ? close * vol : 0),
        dir,
      };
      if (close !== null) {
        prevPrice = close;
        lastObservedPrice = close;
      }
    }
    return {
      dayDates,
      dayLabels: multiDay ? dayLabels.map((hhmm) => `${day.slice(5)} ${hhmm}`) : dayLabels,
      dayPoints,
      lastSlotIdx: effectiveEnd,
      endPrice: lastObservedPrice,
    };
  };

  if (!multiDay) {
    const targetDay = allDays.at(-1);
    const dayBars = byDay.get(targetDay) || [];
    const refPrevClose =
      toNum(prevClose) ??
      (allDays.length >= 2 ? toNum(byDay.get(allDays.at(-2))?.at(-1)?.close) : null) ??
      toNum(dayBars[0]?.open) ??
      toNum(dayBars[0]?.close);
    const built = buildSingleDaySlots(targetDay, dayBars, refPrevClose, false);
    return {
      multiDay: false,
      days: 1,
      dates: built.dayDates,
      labels: built.dayLabels,
      points: built.dayPoints,
      prevClose: refPrevClose,
      dayStarts: [{ index: 0, day: targetDay, label: targetDay.slice(5) }],
      dayRanges: [{ start: 0, end: built.dayPoints.length - 1, day: targetDay }],
      tradeDays: [targetDay],
      lastValidIndex: built.lastSlotIdx,
    };
  }

  // Multi-day (2..10 trading days): every day gets an equal 242-slot width,
  // and the latest trading day preserves empty afternoon space just like Wind.
  const selectedDays = allDays.slice(-requestedDays);
  const priorDayIndex = allDays.length - selectedDays.length - 1;
  const refPrevClose =
    (priorDayIndex >= 0 ? toNum(byDay.get(allDays[priorDayIndex])?.at(-1)?.close) : null) ??
    toNum(byDay.get(selectedDays[0])?.[0]?.open) ??
    toNum(prevClose);

  const dates = [];
  const labels = [];
  const points = [];
  const dayStarts = [];
  const dayRanges = [];
  let runningPrevPrice = refPrevClose;
  let lastValidIndex = -1;

  for (let dIdx = 0; dIdx < selectedDays.length; dIdx += 1) {
    const day = selectedDays[dIdx];
    const isLastDay = dIdx === selectedDays.length - 1;
    const dayBars = byDay.get(day) || [];
    if (!dayBars.length) continue;
    const startOffset = points.length;
    dayStarts.push({ index: startOffset, day, label: day.slice(5) });
    const built = buildSingleDaySlots(day, dayBars, runningPrevPrice, !isLastDay);
    for (let i = 0; i < built.dayPoints.length; i += 1) {
      dates.push(built.dayDates[i]);
      labels.push(built.dayLabels[i]);
      points.push(built.dayPoints[i]);
    }
    dayRanges.push({ start: startOffset, end: startOffset + built.dayPoints.length - 1, day });
    if (built.lastSlotIdx >= 0) {
      lastValidIndex = startOffset + built.lastSlotIdx;
    }
    if (built.endPrice !== null) runningPrevPrice = built.endPrice;
  }

  return {
    multiDay: true,
    days: selectedDays.length,
    dates,
    labels,
    points,
    prevClose: refPrevClose,
    dayStarts,
    dayRanges,
    tradeDays: selectedDays,
    lastValidIndex,
  };
}

/**
 * Return true during A-share live trading windows in Asia/Shanghai time:
 * Mon–Fri 09:15–11:32 (call auction + morning) and 12:58–15:02 (afternoon).
 */
export function isAShareTradingSession(now = new Date()) {
  const dt = now instanceof Date ? now : new Date(now);
  if (Number.isNaN(dt.getTime())) return false;
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Shanghai',
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(dt);
    const weekday = parts.find((p) => p.type === 'weekday')?.value || '';
    if (weekday === 'Sat' || weekday === 'Sun') return false;
    const rawHour = Number(parts.find((p) => p.type === 'hour')?.value);
    const minute = Number(parts.find((p) => p.type === 'minute')?.value);
    if (!Number.isFinite(rawHour) || !Number.isFinite(minute)) return false;
    const hour = rawHour === 24 ? 0 : rawHour;
    const mins = hour * 60 + minute;
    return (mins >= 9 * 60 + 15 && mins <= 11 * 60 + 32) || (mins >= 12 * 60 + 58 && mins <= 15 * 60 + 2);
  } catch {
    return false;
  }
}

/** Merge a raw single-stock or market-snapshot quote row into a normalized quote object. */
export function parseSinaFiveLevelOrderBook(rawText = '') {
  const match = /"([^"]+)"/.exec(String(rawText || ''));
  if (!match) return null;
  const f = match[1].split(',');
  if (f.length < 32) return null;
  const yclose = toNum(f[2]);
  const price = toNum(f[3]);
  const bids = [];
  const asks = [];
  let totalBidLots = 0;
  let totalAskLots = 0;
  let maxLots = 0;
  for (let i = 0; i < 5; i += 1) {
    const bShares = toNum(f[10 + i * 2]) ?? 0;
    const bPrice = toNum(f[11 + i * 2]);
    const bLots = Math.round(bShares / 100);
    if (bPrice !== null && bPrice > 0) {
      bids.push({ level: i + 1, price: bPrice, shares: bShares, lots: bLots, amount: Number((bPrice * bShares).toFixed(2)) });
      totalBidLots += bLots;
      if (bLots > maxLots) maxLots = bLots;
    }
    const aShares = toNum(f[20 + i * 2]) ?? 0;
    const aPrice = toNum(f[21 + i * 2]);
    const aLots = Math.round(aShares / 100);
    if (aPrice !== null && aPrice > 0) {
      asks.push({ level: i + 1, price: aPrice, shares: aShares, lots: aLots, amount: Number((aPrice * aShares).toFixed(2)) });
      totalAskLots += aLots;
      if (aLots > maxLots) maxLots = aLots;
    }
  }
  if (!bids.length && !asks.length) return null;
  const totalLots = totalBidLots + totalAskLots;
  const committeeDiffLots = totalBidLots - totalAskLots;
  const committeeRatioPct = totalLots > 0 ? Number(((committeeDiffLots / totalLots) * 100).toFixed(2)) : null;
  return {
    name: cleanSecurityName(f[0]),
    yclose,
    price,
    date: String(f[30] || '').trim(),
    time: String(f[31] || '').trim(),
    bids,
    asks,
    totalBidLots,
    totalAskLots,
    committeeDiffLots,
    committeeRatioPct,
    maxLots: Math.max(1, maxLots),
  };
}

export function normalizeLiveQuotePatch(row, prev = {}, provider = '') {
  if (!row || typeof row !== 'object') return prev || {};
  const close = toNum(row.close ?? row.price ?? row['收盘']) ?? toNum(prev.close ?? prev.price);
  const open = toNum(row.open ?? row['开盘']) ?? toNum(prev.open);
  const high = toNum(row.high ?? row['最高']) ?? toNum(prev.high);
  const low = toNum(row.low ?? row['最低']) ?? toNum(prev.low);
  const rawChange = toNum(row.change);
  const yclose =
    toNum(row.yclose ?? row.prev_close ?? row['昨收']) ??
    (close !== null && rawChange !== null ? Number((close - rawChange).toFixed(4)) : null) ??
    toNum(prev.yclose ?? prev.prev_close);
  const change =
    rawChange ?? (close !== null && yclose !== null && yclose > 0 ? Number((close - yclose).toFixed(4)) : toNum(prev.change));
  const change_pct =
    toNum(row.change_pct) ??
    (change !== null && yclose !== null && yclose > 0 ? Number(((change / yclose) * 100).toFixed(2)) : toNum(prev.change_pct));
  const amplitude_pct =
    toNum(row.amplitude_pct) ??
    (high !== null && low !== null && yclose !== null && yclose > 0
      ? Number((((high - low) / yclose) * 100).toFixed(2))
      : toNum(prev.amplitude_pct));
  const vol = toNum(row.vol ?? row.volume ?? row['成交量']) ?? toNum(prev.vol ?? prev.volume);
  const amount = toNum(row.amount ?? row.turnover ?? row['成交额']) ?? toNum(prev.amount);
  const dateStr =
    String(row['时间'] || row.date || row.trade_date || prev['时间'] || prev.date || '').slice(0, 10) || daysAgoYmd(0);
  const cleanName = cleanSecurityName(row.name || row['简称'] || prev.name || prev['简称'] || '');
  return {
    ...prev,
    ...row,
    ...(cleanName ? { name: cleanName, '简称': cleanName } : {}),
    ...(close !== null ? { close, price: close } : {}),
    ...(open !== null ? { open } : {}),
    ...(high !== null ? { high } : {}),
    ...(low !== null ? { low } : {}),
    ...(yclose !== null ? { yclose } : {}),
    ...(change !== null ? { change } : {}),
    ...(change_pct !== null ? { change_pct } : {}),
    ...(amplitude_pct !== null ? { amplitude_pct } : {}),
    ...(vol !== null ? { vol, volume: vol } : {}),
    ...(amount !== null ? { amount } : {}),
    date: dateStr,
    '时间': dateStr,
    ...(provider ? { _provider: provider } : {}),
  };
}

/**
 * Stitch today's live intraday quote onto the right end of preview daily bars
 * so the 60-day mini chart and its high/low stay consistent with live intraday price.
 */
export function appendLivePreviewBar(bars = [], quote = null, symbol = '') {
  if (!Array.isArray(bars) || !bars.length || !quote || typeof quote !== 'object') {
    return Array.isArray(bars) ? bars : [];
  }
  const rawDate = String(
    quote['时间'] || quote.date || quote.trade_date || quote.quote_trade_date || quote.as_of || '',
  ).slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(rawDate)) return bars;
  const last = bars.at(-1);
  const lastDate = String(last?.date || '').slice(0, 10);
  if (!lastDate || rawDate < lastDate) return bars;
  const close = toNum(quote.close ?? quote.price ?? quote['收盘']);
  if (close === null || close <= 0) return bars;
  const open = toNum(quote.open ?? quote['开盘']) ?? close;
  const high = toNum(quote.high ?? quote['最高']) ?? Math.max(open, close);
  const low = toNum(quote.low ?? quote['最低']) ?? Math.min(open, close);
  if (open <= 0 || low <= 0) return bars;
  const liveBar = {
    asset: symbol || last?.asset || '',
    date: rawDate,
    open,
    high: Math.max(high, open, close),
    low: Math.min(low, open, close),
    close,
    volume: Math.max(0, toNum(quote.vol ?? quote.volume ?? quote['成交量']) ?? 0),
  };
  if (rawDate === lastDate) {
    return [...bars.slice(0, -1), { ...last, ...liveBar }];
  }
  return [...bars, liveBar].slice(-60);
}

/**
 * Filter out false-positive stock news hits from full-text code search (e.g. `600000.SH`
 * matching "回购股份600000股" in another company's announcement) and rank by relevance + recency.
 */
export function filterAndRankStockNews(rows = [], { symbol = '', name = '' } = {}) {
  if (!Array.isArray(rows) || !rows.length) return [];
  const sym = normalizeAssetSymbol(symbol);
  const code = sym ? sym.split('.')[0] : '';
  const cleanName = String(name || '')
    .trim()
    .replace(/^(?:\*?ST|N|C|XD|XR|DR)/i, '')
    .replace(/-[UW]$/i, '')
    .trim();
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const isSixDigit = /^\d{6}$/.test(code);
  const codeWithOptionalComma = isSixDigit ? `${code.slice(0, 3)},?${code.slice(3)}` : esc(code);
  const qtyRe = isSixDigit
    ? new RegExp(
        `(?<!\\d)${codeWithOptionalComma}\\s*(?:万|亿)?(?:股|份|手|元|美元|港元|吨|台|辆|套|件|个|名|人|次|家|米|平方米|㎡|公里|千瓦|兆瓦|%|％)`,
        'g',
      )
    : null;
  const qualRe = isSixDigit
    ? new RegExp(`(?:${esc(sym)}|[（(]\\s*${esc(code)}(?:\\.[A-Z]{2})?\\s*[）)]|(?:SH|SZ|BJ)${esc(code)})`, 'i')
    : null;
  const bareRe = isSixDigit ? new RegExp(`(?<!\\d)${esc(code)}(?!\\d)`) : null;
  const otherCompanyPrefixRe = /^([\u4e00-\u9fa5A-Za-z0-9*]{2,8})[：:]/;

  const scored = [];
  for (const row of rows) {
    if (!row || typeof row !== 'object') continue;
    const title = String(row.title || '');
    const summary = String(row.summary || '');
    const text = `${title} ${summary}`;
    const inTitle = Boolean(cleanName.length >= 2 && title.includes(cleanName));
    const inSummary = Boolean(cleanName.length >= 2 && summary.includes(cleanName));
    const hasQual = Boolean(qualRe && qualRe.test(text));

    let tier = 1;
    if (inTitle) {
      tier = 3;
    } else if (inSummary || hasQual) {
      tier = 2;
    } else if (qtyRe && bareRe) {
      qtyRe.lastIndex = 0;
      const hasQty = qtyRe.test(text);
      qtyRe.lastIndex = 0;
      const stripped = hasQty ? text.replace(qtyRe, '') : text;
      const hasBareAfter = bareRe.test(stripped);
      if (hasQty && !hasBareAfter) continue;
      const prefixMatch = otherCompanyPrefixRe.exec(title.trim());
      if (
        prefixMatch &&
        cleanName.length >= 2 &&
        !cleanName.includes(prefixMatch[1]) &&
        !prefixMatch[1].includes(cleanName) &&
        !hasBareAfter
      ) {
        continue;
      }
      tier = 1;
    }

    scored.push({
      row,
      tier,
      publishedAt: String(row.published_at || row.date || ''),
    });
  }

  scored.sort((a, b) => {
    if (b.tier !== a.tier) return b.tier - a.tier;
    return b.publishedAt.localeCompare(a.publishedAt);
  });
  return scored.map((item) => item.row);
}

function createEmptySnapshot(symbol = '', assetType = 'stock') {
  const resolvedType = detectAssetType(symbol, assetType);
  return {
    symbol,
    assetType: resolvedType,
    chartMode: resolvedType === 'fund' || resolvedType === 'etf' || resolvedType === 'bond' || resolvedType === 'commodity' ? 'line' : 'kline',
    quote: null,
    quoteMeta: null,
    orderBook: null,
    klineRows: [],
    klineMeta: null,
    klineAdjustment: resolvedType === 'stock' && !isOverseasEquitySymbol(symbol) ? DEFAULT_KLINE_ADJUSTMENT : 'none',
    klineByAdjustment: {},
    activePeriod: 'day',
    multidayCount: 1,
    intradayByPeriod: {},
    intradayLoading: false,
    intradayError: '',
    activeMinuteRows: [],
    activeTimeshareTimeline: null,
    profile: null,
    profileMeta: null,
    operations: [],
    operationsMeta: null,
    consensusExpect: null,
    consensusRating: [],
    consensusInvestor: [],
    consensusInteraction: [],
    consensusMeta: null,
    consensusQuietHours: false,
    fundProfile: [],
    fundHoldings: [],
    fundHoldingsMeta: null,
    fundDistributions: [],
    fundDistributionsMeta: null,
    bondInfo: null,
    derivativesInfo: [],
    financials: [],
    financialsMeta: null,
    margin: [],
    marginMeta: null,
    marginDaysLoaded: 0,
    marginLoadingMore: false,
    fundFlow: [],
    fundFlowMeta: null,
    billboard: [],
    billboardMeta: null,
    holdersSummary: null,
    holdersDetails: [],
    holdersMeta: null,
    news: [],
    newsMeta: null,
    announcements: [],
    announcementsMeta: null,
    announcementsPage: 0,
    announcementsHasMore: false,
    announcementsLoadingMore: false,
    research: [],
    researchMeta: null,
    researchDaysLoaded: 0,
    researchLoadingMore: false,
    loadedCore: false,
    loadedTopics: {},
    errors: {},
  };
}

function normalizeDisclosureRows(rows = [], symbol = '') {
  const code6 = String(symbol || '').split('.')[0];
  return (Array.isArray(rows) ? rows : []).map((row) => {
    const artCode = String(row?.art_code || '').trim();
    const title = String(row?.title_ch || row?.title || '公司公告').trim();
    const colName = Array.isArray(row?.columns) && row.columns[0]?.column_name
      ? String(row.columns[0].column_name).trim()
      : '';
    const dateRaw = String(row?.notice_date || row?.display_time || row?.eiTime || '').slice(0, 10);
    const url = artCode && /^\d{6}$/.test(code6)
      ? `https://data.eastmoney.com/notices/detail/${code6}/${encodeURIComponent(artCode)}.html`
      : String(row?.url || '');
    return {
      id: artCode || `${title}:${dateRaw}`,
      art_code: artCode,
      title,
      publisher: colName || '东方财富公告',
      document_date: dateRaw,
      published_at: String(row?.display_time || row?.notice_date || dateRaw),
      notice_date: dateRaw,
      summary: '',
      url,
    };
  });
}

function mergeUniqueAnnouncements(existing = [], incoming = []) {
  const seen = new Set();
  const merged = [];
  for (const row of [...(Array.isArray(existing) ? existing : []), ...(Array.isArray(incoming) ? incoming : [])]) {
    const key = String(row?.art_code || `${row?.title || ''}|${String(row?.document_date || row?.notice_date || row?.published_at || '').slice(0, 10)}`);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    merged.push(row);
  }
  return merged;
}

function mergeUniqueMarginRows(existing = [], incoming = []) {
  const byDate = new Map();
  for (const row of [...(Array.isArray(existing) ? existing : []), ...(Array.isArray(incoming) ? incoming : [])]) {
    const d = String(row?.date || '').slice(0, 10);
    if (!d) continue;
    byDate.set(d, { ...row, date: d });
  }
  return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
}

function mergeUniqueResearch(existing = [], incoming = []) {
  const seen = new Set();
  const merged = [];
  for (const row of [...(Array.isArray(existing) ? existing : []), ...(Array.isArray(incoming) ? incoming : [])]) {
    const dt = String(row?.published_at || row?.publish_date || '').slice(0, 10);
    const key = String(row?.report_id || row?.id || `${row?.title || ''}|${dt}`);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    merged.push(row);
  }
  return merged.sort((a, b) =>
    String(b?.published_at || b?.publish_date || '').localeCompare(String(a?.published_at || a?.publish_date || '')),
  );
}

const isBusyLimitation = (text) => /provider_busy|busy/i.test(String(text || ''));
const delayMs = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export function createAssetDataHubController({ api, onChange = () => {}, retryDelaysMs = [350, 750, 1300] } = {}) {
  const cache = new Map();
  // Directory, quote and basic info resolve independently. Replace each source atomically.
  const indexProfiles = new WeakMap();
  function updateIndexProfile(entry, patch) {
    const parts = { ...indexProfiles.get(entry), ...patch };
    indexProfiles.set(entry, parts);
    const { directory, basic, quote } = parts;
    const profile = { ...directory, ...basic, ...quote, ...parts.regional };
    const dates = new Set([directory, basic, quote].map(row => row?.end_date).filter(Boolean));
    if (dates.size > 1) {
      delete profile.end_date;
      delete profile.EXPIRE_DATE;
    }
    entry.profile = Object.keys(profile).length ? profile : null;
  }
  const topicInflight = new Map();
  // OpenBB accepts one request at a time, including the F9 overview.
  let usFinancialQueue = Promise.resolve();
  const watchlistQuoteCache = new Map();
  const previewKlineCache = new Map();
  const previewAttemptTs = new Map();
  const previewTimeshareCache = new Map();
  let previewTsGen = 0;
  let previewTsInflightSym = '';
  let previewTsInflightPromise = null;
  let previewGen = 0;
  let previewInflightSym = '';
  let previewInflightPromise = null;
  let abortController = null;
  let watchlistAbort = null;
  let watchlistGen = 0;
  let generation = 0;

  const state = {
    symbol: '',
    assetType: 'stock',
    activeTopic: 'overview',
    loading: false,
    topicLoading: false,
    error: null,
    topicError: null,
    data: createEmptySnapshot(),
    watchlistQuotes: {},
    watchlistExtended: {},
    watchlistPreviewIntel: {},
    watchlistLoading: false,
    previewSymbol: '',
    previewBars: [],
    previewTimeshareSymbol: '',
    previewTimeshareTimeline: null,
    previewTimeshareLoading: false,
    benchmarkSymbol: '',
    benchmarkName: '',
    benchmarkBars: [],
    benchmarkLoading: false,
    benchmarkError: '',
  };
  const benchmarkKlineCache = new Map();
  let benchmarkGen = 0;
  let marketSnapshotMap = new Map();
  let marketSnapshotTs = 0;
  let marketSnapshotInflight = null;
  const boardCatalogCache = new Map();
  const boardCatalogInflight = new Map();
  const boardMembersCache = new Map();
  const boardMembersInflight = new Map();
  const extendedSparklineCache = new Map();
  const extendedProfileCache = new Map();
  const extendedMarginCache = new Map();
  const previewIntelCache = new Map();
  const extendedInflight = new Set();
  let extendedNotifyTimer = null;

  function notifyExtendedCoalesced() {
    if (typeof globalThis.setTimeout !== 'function') {
      onChange();
      return;
    }
    if (extendedNotifyTimer !== null) return;
    extendedNotifyTimer = globalThis.setTimeout(() => {
      extendedNotifyTimer = null;
      onChange();
    }, 65);
  }

  function getOrCreateCache(symbol, assetType) {
    const key = `${assetType}:${symbol}`;
    if (!cache.has(key)) {
      if (cache.size >= 16) {
        const oldest = cache.keys().next().value;
        if (oldest !== undefined) cache.delete(oldest);
      }
      cache.set(key, createEmptySnapshot(symbol, assetType));
    }
    return cache.get(key);
  }

  function syncSnapshot(entry) {
    if (entry.symbol !== state.symbol || entry.assetType !== state.assetType) return;
    state.data = { ...entry, loadedTopics: { ...entry.loadedTopics }, errors: { ...entry.errors } };
    onChange();
  }

  function cancel() {
    generation += 1;
    abortController?.abort();
    abortController = null;
    topicInflight.clear();
    watchlistGen += 1;
    watchlistAbort?.abort();
    watchlistAbort = null;
    state.loading = false;
    state.topicLoading = false;
    state.watchlistLoading = false;
  }

  const marketQueueHigh = [];
  const marketQueueLow = [];
  let marketLaneActive = false;

  const isCnEtfSymbol = (sym) => /^(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)$/i.test(String(sym || '').trim());

  const isTinysoftMarketCall = (toolName, args) =>
    toolName === 'get_stock_kline'
    || toolName === 'get_index_kline'
    || (toolName === 'get_stock_quote' && args?.exchange !== 'ALL' && args?.view !== 'sina_source')
    || (toolName === 'get_index_quote' && Boolean(args?.begin))
    || (toolName === 'get_fund_quote' && Boolean(args?.begin))
    || (toolName === 'get_fund_kline' && Boolean(args?.period));

  const supportsIntradayFor = (sym, type) =>
    (type === 'stock' && isCnEquitySymbol(sym))
    || (type === 'index' && /\.(SH|SZ|BJ)$/i.test(String(sym || '')))
    || (type === 'etf' && isCnEtfSymbol(sym));

  const isProviderBusyResult = (res) => {
    if (!res || res.ok) return false;
    const lims = Array.isArray(res.raw?.limitations) ? res.raw.limitations : [];
    return lims.some((item) => /provider_busy/i.test(String(item || ''))) || /provider_busy|busy|繁忙/i.test(String(res.limitation || ''));
  };

  function sleepWithSignal(ms, signal) {
    if (!(ms > 0)) return Promise.resolve();
    return new Promise((resolve, reject) => {
      if (signal?.aborted) {
        reject(signal.reason || new DOMException('Aborted', 'AbortError'));
        return;
      }
      const onAbort = () => {
        clearTimeout(timer);
        reject(signal.reason || new DOMException('Aborted', 'AbortError'));
      };
      const timer = setTimeout(() => {
        signal?.removeEventListener?.('abort', onAbort);
        resolve();
      }, ms);
      signal?.addEventListener?.('abort', onAbort, { once: true });
    });
  }

  function pumpMarketLane() {
    if (marketLaneActive) return;
    const next = marketQueueHigh.shift() || marketQueueLow.shift();
    if (!next) return;
    if (next.signal?.aborted) {
      next.reject(next.signal.reason || new DOMException('Aborted', 'AbortError'));
      pumpMarketLane();
      return;
    }
    marketLaneActive = true;
    Promise.resolve()
      .then(() => next.fn())
      .then(
        (val) => {
          marketLaneActive = false;
          next.resolve(val);
          pumpMarketLane();
        },
        (err) => {
          marketLaneActive = false;
          next.reject(err);
          pumpMarketLane();
        },
      );
  }

  function runInMarketLane(fn, { priority = 'high', skipIfBusy = false, signal } = {}) {
    if (skipIfBusy && (marketLaneActive || marketQueueHigh.length > 0)) {
      return Promise.resolve({ ok: false, rows: [], provider: 'tinysoft', status: 'skipped_busy', limitation: 'provider_busy', raw: { limitations: ['provider_busy'] }, skipped: true });
    }
    return new Promise((resolve, reject) => {
      const item = { fn, resolve, reject, signal };
      if (priority === 'low') marketQueueLow.push(item);
      else marketQueueHigh.push(item);
      pumpMarketLane();
    });
  }

  async function callToolOnce(toolName, args, { scope = 'market', refresh = false, signal } = {}) {
    const response = await executeDataTool(
      api,
      toolName,
      { request_id: randomRequestId(toolName), ...args },
      { scope, refresh, signal },
    );
    const rows = extractRows(response);
    const ok = response?.data_success !== false && response?.status !== 'failed';
    return {
      ok,
      rows,
      provider: response?.provider || response?.source || null,
      asOf: response?.as_of || response?.retrieved_at || null,
      status: response?.status || (ok ? 'complete' : 'failed'),
      limitation: extractLimitation(response),
      raw: response,
    };
  }

  async function callTool(toolName, args, { scope = 'market', refresh = false, signal, priority = 'high', skipIfBusy = false, retries = null } = {}) {
    if (toolName === 'get_stock_financials' && args.asset?.endsWith('.US')) {
      const pending = usFinancialQueue.then(() => {
        signal?.throwIfAborted();
        return callToolOnce(toolName, args, { scope, refresh, signal });
      });
      // Each caller handles its own errors. A rejection must not poison the queue.
      usFinancialQueue = pending.then(() => undefined, () => undefined);
      return pending;
    }
    if (!isTinysoftMarketCall(toolName, args)) {
      return callToolOnce(toolName, args, { scope, refresh, signal });
    }
    const maxRetries = retries !== null ? retries : (priority === 'low' ? 0 : retryDelaysMs.length);
    let lastRes = null;
    for (let attempt = 0; attempt <= maxRetries; attempt += 1) {
      if (signal?.aborted) throw signal.reason || new DOMException('Aborted', 'AbortError');
      const res = await runInMarketLane(
        () => callToolOnce(toolName, args, { scope, refresh, signal }),
        { priority, skipIfBusy: attempt === 0 && skipIfBusy, signal },
      );
      lastRes = res;
      if (!isProviderBusyResult(res) || res.skipped || attempt >= maxRetries) {
        return res;
      }
      const delay = retryDelaysMs[attempt] ?? retryDelaysMs.at(-1) ?? 500;
      await sleepWithSignal(delay, signal);
    }
    return lastRes;
  }

  function parseFundProfileMap(rows = []) {
    const map = {};
    for (const row of Array.isArray(rows) ? rows : []) {
      const k = String(row?.field || '').trim();
      const v = String(row?.value ?? row?.original_value ?? '').trim();
      if (k && v) map[k] = v;
    }
    return map;
  }

  async function lookupIndexIdentity(symbol, { identityOnly, signal, ticket }) {
    // Match the search panel warm-up window without delaying chart-capable indices.
    const deadline = Date.now() + 60000;
    do {
      const directory = await api?.searchAssets?.(symbol, { limit: 8, signal });
      if (ticket !== generation || signal?.aborted) return null;
      const match = directory?.items?.find(item => item.asset_type === 'index'
        && normalizeAssetSymbol(item.asset) === symbol && item.name?.trim());
      if (match || !identityOnly || !['loading', 'stale'].includes(directory?.status)) return match;
      const remaining = deadline - Date.now();
      if (remaining <= 0) break;
      await sleepWithSignal(Math.min(500, remaining), signal);
    } while (ticket === generation && !signal?.aborted && Date.now() < deadline);
    return null;
  }

  async function loadIndexCore(entry, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const today = daysAgoYmd(0);
    const identityOnly = isIdentityOnlyIndex(symbol);
    if (isRegionalIndex(symbol)) entry.profile = null;
    const regionalCode = regionalPrices.get(symbol);
    if (regionalCode) {
      updateIndexProfile(entry, { regional: { official_code: regionalCode, region_id: 'cross', index_type: 'PI',
        directoryDetails: { 官方代码: regionalCode, 指数区域: '跨市场', 指数版本: '价格' },
        directoryLabel: `跨市场 · 价格 · ${regionalCode}` } });
    }
    if (identityOnly || isDirectoryIndex(symbol)) {
      try {
        const match = await lookupIndexIdentity(symbol, { identityOnly, signal, ticket });
        if (ticket !== generation || signal?.aborted) return;
        if (match && isRegionalIndex(symbol)) {
          const region = { cross: '跨市场', overseas: '海外' }[match.region_id];
          const version = { PI: '价格', TRI_Grs: '全收益', TRI_Net: '净全收益' }[match.index_type];
          const matchesCode = `HSI${String(match.official_code).replace('.', 'V')}.HSID` === symbol;
          if (matchesCode && region && version && match.provider === 'hang_seng_indexes' && match.directory_only) {
            entry.profile = {
              SECURITY_NAME_ABBR: match.name, official_code: match.official_code,
              region_id: match.region_id, index_type: match.index_type,
              directoryDetails: { 官方代码: match.official_code, 指数区域: region, 指数版本: version },
              directoryLabel: `${region} · ${version} · ${match.official_code}`,
            };
          }
        } else if (match && (!regionalCode || (match.asset === symbol && match.official_code === regionalCode
          && match.region_id === 'cross' && match.index_type === 'PI'
          && ['hang_seng_indexes', 'ext_gjresearch'].includes(match.provider)))) {
          const directory = { SECURITY_NAME_ABBR: match.name, TRADE_MARKET: match.market, official_code: match.official_code,
            ...indexExpiry(symbol, match, match.provider), ...indexRetirement(match) };
          if (symbol.endsWith('.HI')) updateIndexProfile(entry, { directory });
          else entry.profile = { ...entry.profile, ...directory };
        }
      } catch (err) {
        if (ticket !== generation || signal?.aborted) return;
        safeLog('asset_index_directory_failed', { status: err?.code || 'failed' });
      }
      if (identityOnly) {
        entry.quote = { name: entry.profile?.SECURITY_NAME_ABBR || lookupCatalogAsset(symbol)?.name || symbol };
        const resolved = Boolean(entry.profile?.SECURITY_NAME_ABBR);
        entry.errors.kline = entry.errors.quote = resolved
          ? '仅有指数目录，暂无已核验的行情'
          : '仅有指数目录，暂无已核验的行情。未获取指数名称，请稍后刷新重试。';
        entry.loadedCore = resolved;
        entry.klineDegraded = true;
        syncSnapshot(entry);
        return;
      }
    }
    const isGlobal = GLOBAL_INDEX_SET.has(symbol);
    const startHistory = daysAgoYmd(isGlobal ? 180 : HISTORY_CHUNK_DAYS);
    const isCurrent = () => ticket === generation && !signal?.aborted;
    const catalogHit = lookupCatalogAsset(symbol);
    entry.chartMode = 'kline';
    entry.klineAdjustment = 'none';

    let retryStart = '';
    let fallbackDailyBars = [];
    let fallbackProvider;
    function markHistoryFailure(message) {
      entry.klineDegraded = true;
      entry.errors.kline = message === 'historical_pit_not_verified' || message === 'index_incomplete_ohlc'
        ? '指数日线数据不完整，暂无法显示' : message;
      if (hsiOhlcStarts.has(symbol) && entry.klineRows.length) {
        const label = entry.klineMeta?.olderUnavailable ? '上次部分日线' : '上次日线';
        entry.errors.kline = `刷新失败，保留${label}`;
        entry.klineMeta = { ...entry.klineMeta, degraded: true,
          historyNotice: `${entry.errors.kline} · ${entry.klineRows[0].date} 起` };
      }
    }
    const tasks = [
      (async () => {
        try {
          let res = await callTool(
            'get_index_kline',
            { index: symbol, start_date: startHistory, end_date: today },
            { scope: 'market', refresh, signal },
          );
          let displayOnly = canDisplayIndexCloses(symbol, res, startHistory, today);
          let bars = res.ok || displayOnly ? normalizeKlineRows(res.rows, symbol) : [];
          if (!bars.length && isCurrent()) {
            retryStart = hsiRetryStart(symbol, res, startHistory, today);
            res = await callTool(
              'get_index_kline',
              { index: symbol, start_date: retryStart || startHistory, end_date: today },
              { scope: 'market', refresh: true, signal },
            );
            displayOnly = !retryStart && canDisplayIndexCloses(symbol, res, startHistory, today);
            bars = retryStart ? hsiRetryBars(symbol, res, retryStart, today) : res.ok || displayOnly ? normalizeKlineRows(res.rows, symbol) : [];
          }
          if (!isCurrent()) return;
          if (bars.length) {
            const firstBar = res.rows?.[0] || {};
            if (!entry.quote && !entry.profile?.SECURITY_NAME_ABBR && firstBar['简称']) {
              entry.profile = { ...(entry.profile || {}), SECURITY_NAME_ABBR: cleanSecurityName(firstBar['简称']) };
            }
            const meta = {
              provider: overseasMarket(symbol) ? indexProvider(res.provider, res.raw?.metadata?.source) : res.provider,
              asOf: res.asOf || bars.at(-1)?.date || today,
              status: retryStart ? 'partial' : res.status,
              ...(displayOnly ? { quality_accepted: false, data_success: false } : {}),
              historyNotice: indexCloseNotice(symbol, bars),
              ...(retryStart ? { historyNotice: `部分日线 · ${bars[0].date} 起`, olderUnavailable: true } : {}),
              rowCount: bars.length,
              degraded: false,
              adjustment: 'none',
              loadedStartDate: isGlobal || retryStart ? bars[0].date : startHistory,
              fullHistory: isGlobal,
              olderLoading: false,
            };
            entry.klineRows = bars;
            entry.klineDegraded = false;
            entry.klineMeta = meta;
            delete entry.errors.kline;
          } else {
            markHistoryFailure(regionalCode ? regionalHistoryMessage(res)
              : retryStart || (hsiOhlcStarts.has(symbol) && res.limitation === 'missing_required_number')
              ? '指数日线数据不完整，暂无法显示' : res.limitation || '暂无指数日线行情');
          }
        } catch (err) {
          if (!isCurrent()) return;
          markHistoryFailure(retryStart || regionalCode ? '指数日线读取失败' : err?.message || '指数日线读取失败');
          safeLog('asset_datahub_tool_failed', { tool: 'get_index_kline', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        // CSI (.CSI), CNI (.CNI), Huazheng (.SSI), and Shenwan SW1 (.SI) are EOD series served by get_index_kline;
        // their quote header is populated directly from the trailing daily bars below.
        if (/^(?:(?:000\d{3}|9[35]\d{4}|[HNL]\d{5})\.CSI|[A-Z0-9]{4,12}\.(?:CNI|SSI)|801\d{3}\.SI)$/i.test(symbol)) return;
        try {
          const quoteArgs = isDirectoryIndex(symbol) ? { index: symbol } : { index_set: isGlobal ? 'global-v1' : 'core-v1' };
          let res = await callTool('get_index_quote', quoteArgs, { scope: 'market', refresh, signal });
          const displayQuote = result => canDisplayIndexCloses(symbol, result, shiftYmd(today, -22), today, true);
          if ((!res.ok || !res.rows.length) && !displayQuote(res) && isCurrent()) {
            res = await callTool('get_index_quote', quoteArgs, { scope: 'market', refresh: true, signal });
          }
          if (!isCurrent()) return;
          const displayOnly = displayQuote(res);
          if (symbol.endsWith('.HI') && !res.ok && !displayOnly) return;
          const match = (res.rows || []).find((r) => indexRowKeys(r).includes(symbol));
          if (match) {
            const overseas = overseasMarket(symbol);
            const retirement = indexRetirement(match);
            if (overseas && retirement.discontinued) {
              if (symbol.endsWith('.HI')) updateIndexProfile(entry, { quote: retirement });
              else entry.profile = { ...entry.profile, ...retirement };
            }
            const provider = overseas ? indexProvider(res.provider, match.source) : res.provider;
            if (Array.isArray(match.daily_bars) && match.daily_bars.length) {
              fallbackDailyBars = normalizeKlineRows(match.daily_bars, symbol);
              fallbackProvider = provider;
            }
            if (toNum(match.price) !== null) {
              entry.quote = {
                name: entry.profile?.SECURITY_NAME_ABBR || catalogHit?.name || match.name || symbol,
                ...indexQuoteFields(symbol, match),
                ...(overseas ? { delay_minutes: match.delay_minutes } : {}),
                market: match.market || catalogHit?.exchange || '',
                currency: match.currency || (overseas ? null : 'CNY'),
                publisher: match.publisher || '',
              };
              // Keep an invalid explicit day from becoming an absent day with a valid fallback timestamp.
              if (overseas && entry.quote.date) entry.quote.as_of = match.as_of;
              const daily = match.frequency === 'daily' || res.raw?.metadata?.frequency === 'daily'
                || (provider === 'ext_gjresearch' && match.realtime === false);
              entry.quoteMeta = {
                provider, asOf: match.as_of || (overseas ? entry.quote.date : res.asOf), status: res.status,
                ...(displayOnly ? { quality_accepted: false, data_success: false } : {}),
                ...(overseas && daily ? { frequency: 'daily' } : {}),
              };
              delete entry.errors.quote;
            }
          }
        } catch (err) {
          if (!isCurrent()) return;
          safeLog('asset_datahub_tool_failed', { tool: 'get_index_quote', status: err?.code || 'failed' });
        }
      })(),
    ];

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    if (!retryStart && !entry.klineRows.length && fallbackDailyBars.length) {
      entry.klineRows = fallbackDailyBars;
      entry.klineDegraded = false;
      entry.klineMeta = {
        provider: fallbackProvider || 'global_indices',
        asOf: fallbackDailyBars.at(-1)?.date || today,
        status: 'complete',
        rowCount: fallbackDailyBars.length,
        degraded: false,
        adjustment: 'none',
        loadedStartDate: fallbackDailyBars[0].date,
        fullHistory: true,
        olderLoading: false,
      };
      delete entry.errors.kline;
    }
    if (!entry.quote && entry.klineRows.length) {
      const last = entry.klineRows.at(-1);
      const prev = entry.klineRows.length > 1 ? entry.klineRows.at(-2) : null;
      const previousClose = last.sessionReferenceClose ?? comparablePreviousClose(last, prev) ?? null;
      const change = last.sessionChange ?? (previousClose === null ? null : last.close - previousClose);
      const changePct = last.sessionChangePct ?? (previousClose ? (change / previousClose) * 100 : null);
      entry.quote = {
        name: entry.profile?.SECURITY_NAME_ABBR || catalogHit?.name || symbol,
        close: last.close,
        price: last.close,
        open: last.open,
        high: last.high,
        low: last.low,
        yclose: previousClose,
        volume: last.volume,
        amount: last.amount ?? null,
        change,
        change_pct: changePct,
        date: last.date,
        ...(last.currency ? { currency: last.currency } : {}),
      };
      entry.quoteMeta = { ...entry.klineMeta, frequency: 'daily', asOf: last.date };
      delete entry.errors.quote;
    } else if (!entry.quote && catalogHit) {
      entry.quote = { name: catalogHit.name, date: '' };
    }
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  async function loadFundCore(entry, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const code6 = symbol.split('.')[0];
    const today = daysAgoYmd(0);
    const startHistory = daysAgoYmd(HISTORY_CHUNK_DAYS);
    const isCurrent = () => ticket === generation && !signal?.aborted;
    const catalogHit = lookupCatalogAsset(symbol);
    entry.chartMode = 'line';
    entry.klineAdjustment = 'none';

    const tasks = [
      (async () => {
        try {
          let res = await callTool(
            'get_fund_detail',
            { code: code6, dataset: 'nav', start_date: startHistory, end_date: today },
            { scope: 'market', refresh, signal },
          );
          let bars = res.ok ? normalizeNavRows(res.rows, symbol) : [];
          if (!bars.length && isCurrent()) {
            res = await callTool(
              'get_fund_detail',
              { code: code6, dataset: 'nav', start_date: startHistory, end_date: today },
              { scope: 'market', refresh: true, signal },
            );
            bars = res.ok ? normalizeNavRows(res.rows, symbol) : [];
          }
          if (!isCurrent()) return;
          if (bars.length) {
            const meta = {
              provider: res.provider,
              asOf: res.asOf || bars.at(-1)?.date || today,
              status: res.status,
              rowCount: bars.length,
              degraded: false,
              adjustment: 'none',
              loadedStartDate: startHistory,
              fullHistory: false,
              olderLoading: false,
            };
            entry.klineRows = bars;
            entry.klineDegraded = false;
            entry.klineMeta = meta;
            delete entry.errors.kline;
          } else {
            entry.klineDegraded = true;
            entry.errors.kline = res.limitation || '暂无基金净值历史';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.klineDegraded = true;
          entry.errors.kline = err?.message || '基金净值读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_fund_detail', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const res = await callTool('get_fund_detail', { asset: symbol, dataset: 'profile' }, { scope: 'market', refresh, signal });
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.fundProfile = res.rows;
            const pmap = parseFundProfileMap(res.rows);
            entry.profile = {
              SECURITY_NAME_ABBR: pmap['基金简称'] || catalogHit?.name || symbol,
              ORG_NAME: pmap['基金全称'] || pmap['基金简称'] || '',
              TRADE_MARKET: pmap['基金类型'] || (entry.assetType === 'etf' ? 'ETF 指数基金' : '开放式基金'),
              EM2016: pmap['跟踪标的'] && !/无跟踪标的/.test(pmap['跟踪标的']) ? pmap['跟踪标的'] : pmap['基金类型'] || '',
              CHAIRMAN: pmap['基金经理人'] || pmap['基金经理'] || '',
              ORG_PROFILE: pmap['业绩比较基准'] ? `业绩比较基准：${pmap['业绩比较基准']}` : '',
              ...pmap,
            };
            entry.profileMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.profile;
          } else {
            entry.errors.profile = res.limitation || '暂无基金档案';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.profile = err?.message || '基金档案读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_fund_detail', status: err?.code || 'failed' });
        }
      })(),
    ];

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    const last = entry.klineRows.at(-1) || null;
    const prev = entry.klineRows.length > 1 ? entry.klineRows.at(-2) : null;
    const displayName = entry.profile?.SECURITY_NAME_ABBR || catalogHit?.name || symbol;
    if (last) {
      const change = prev ? last.close - prev.close : null;
      const changePct =
        last.daily_change_pct != null
          ? last.daily_change_pct
          : prev && prev.close
            ? ((last.close - prev.close) / prev.close) * 100
            : null;
      entry.quote = {
        name: displayName,
        close: last.close,
        price: last.close,
        yclose: prev?.close ?? null,
        change,
        change_pct: changePct,
        cumulative_nav: last.cumulative_nav ?? null,
        date: last.date,
      };
      entry.quoteMeta = entry.klineMeta;
      delete entry.errors.quote;
    } else {
      entry.quote = { name: displayName, date: '' };
    }
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  async function loadBondOrDerivativesCore(entry, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const type = entry.assetType;
    const today = daysAgoYmd(0);
    const startHistory = daysAgoYmd(180);
    const isCurrent = () => ticket === generation && !signal?.aborted;
    const catalogHit = lookupCatalogAsset(symbol);
    entry.klineAdjustment = 'none';

    const toolName =
      type === 'bond'
        ? 'get_bond_market_data'
        : type === 'commodity'
          ? 'get_commodity_spot'
          : 'get_futures_kline';
    let rawLastRow = null;
    const tasks = [
      (async () => {
        try {
          const res = await callTool(
            toolName,
            { asset: symbol, start_date: startHistory, end_date: today },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            const bars = normalizeKlineRows(res.rows, symbol);
            if (bars.length) {
              rawLastRow = res.rows.at(-1) || null;
              const firstName = cleanSecurityName(res.rows?.[0]?.['简称'] || res.rows?.[0]?.name || '');
              if (firstName && !entry.profile?.SECURITY_NAME_ABBR) {
                entry.profile = { ...(entry.profile || {}), SECURITY_NAME_ABBR: firstName };
              }
              const hasOhlcSpread = bars.some((b) => b.high !== b.low || b.open !== b.close);
              entry.chartMode = hasOhlcSpread ? 'kline' : 'line';
              entry.klineRows = bars;
              entry.klineMeta = {
                provider: res.provider,
                asOf: res.asOf || bars.at(-1)?.date || today,
                status: res.status,
                rowCount: bars.length,
                degraded: false,
                adjustment: 'none',
                loadedStartDate: bars[0].date,
                fullHistory: false,
                olderLoading: false,
              };
              delete entry.errors.kline;
              return;
            }
          }
          entry.klineDegraded = true;
          entry.errors.kline = res.limitation || '上游数据源暂未返回该品种行情';
        } catch (err) {
          if (!isCurrent()) return;
          entry.klineDegraded = true;
          entry.errors.kline = err?.message || '行情读取失败';
          safeLog('asset_datahub_tool_failed', { tool: toolName, status: err?.code || 'failed' });
        }
      })(),
    ];

    if (type === 'bond') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool('get_bond_basicinfo', { asset: symbol }, { scope: 'market', refresh, signal });
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.bondInfo = res.rows[0];
              entry.profile = res.rows[0];
              entry.profileMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.profile;
            } else {
              entry.errors.profile = res.limitation || '暂无债券基本资料';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.profile = err?.message || '债券资料读取失败';
          }
        })(),
      );
    }

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    const last = entry.klineRows.at(-1) || null;
    const prev = entry.klineRows.length > 1 ? entry.klineRows.at(-2) : null;
    const displayName = entry.bondInfo?.name || entry.bondInfo?.['简称'] || rawLastRow?.name || catalogHit?.name || symbol;
    const yclose = toNum(rawLastRow?.pre_close ?? rawLastRow?.pre_settle_price) ?? prev?.close ?? null;
    const change = toNum(rawLastRow?.change) ?? (last && yclose != null ? last.close - yclose : null);
    const changePct = toNum(rawLastRow?.change_pct) ?? (last && yclose ? ((last.close - yclose) / yclose) * 100 : null);
    entry.quote = last
      ? {
          name: displayName,
          open: last.open ?? null,
          high: last.high ?? null,
          low: last.low ?? null,
          close: last.close,
          price: last.close,
          yclose,
          change,
          change_pct: changePct,
          volume: last.volume ?? null,
          amount: last.amount ?? null,
          currency: last.currency || rawLastRow?.currency || (catalogHit?.exchange && ['LBMA', 'NYMEX', 'ICE', 'LME', 'COMEX'].includes(catalogHit.exchange) ? 'USD' : 'CNY'),
          unit: rawLastRow?.unit || null,
          realtime: Boolean(rawLastRow?.realtime),
          quote_time: rawLastRow?.quote_time || null,
          date: last.date,
        }
      : { name: displayName, date: '' };
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  // Overseas listings have daily history only. Keep the trading date separate
  // from retrieval time and never retry through mainland-only quote providers.
  function overseasDailyArgs(asset, start_date) {
    const timeZone = asset.endsWith('.HK') ? 'Asia/Hong_Kong' : 'America/New_York';
    const now = new Date();
    const today = new Intl.DateTimeFormat('sv-SE', { timeZone }).format(now);
    // The history contract excludes the current exchange-local day, even after close.
    return { asset, view: 'history', start_date, end_date: shiftYmd(today, -1), frequency: 'daily', adjustment: 'none' };
  }

  async function readOverseasDaily(sym, start, options) {
    const res = await callTool('get_stock_kline', overseasDailyArgs(sym, start), options);
    const bars = res.ok ? normalizeKlineRows(res.rows, sym, res.provider) : [];
    const last = bars.at(-1);
    if (!last) return { res, bars, quote: null };
    const yclose = last.sessionReferenceClose ?? comparablePreviousClose(last, bars.at(-2)) ?? null;
    const market = sym.endsWith('.HK') ? 'HK' : 'US';
    const row = res.rows.find((item) => (!item?.asset || item.asset === sym) && (item?.name || item?.['简称']));
    const quote = {
      ...last, asset: sym, market, currency: last.currency || null,
      volumeUnit: market === 'HK' && res.provider === 'ext_gjresearch' ? '股' : null,
      name: row?.name || row?.['简称'] || state.watchlistQuotes[sym]?.name || '',
      price: last.close, yclose,
      change: yclose !== null ? last.close - yclose : null,
      change_pct: yclose ? ((last.close - yclose) / yclose) * 100 : null,
      _provider: res.provider, frequency: 'daily',
    };
    return { res, bars, quote };
  }

  async function loadOverseasCore(entry, { refresh, signal, ticket }) {
    const start = daysAgoYmd(HISTORY_CHUNK_DAYS);
    const sym = entry.symbol;
    entry.profile = { ...entry.profile, TRADE_MARKET: sym.endsWith('.HK') ? '港股 · 日线' : '美股 · 日线' };
    const loadName = async () => {
      if (typeof api?.searchAssets !== 'function' || entry.profile.SECURITY_NAME_ABBR) return;
      try {
        const directory = await api.searchAssets(sym, { limit: 8, signal });
        if (ticket !== generation || signal.aborted) return;
        const hit = directory?.items?.find((item) => item.asset === sym && item.asset_type === 'stock');
        if (hit?.name) {
          entry.profile.SECURITY_NAME_ABBR = cleanSecurityName(hit.name);
          syncSnapshot(entry);
        }
      } catch (err) {
        if (ticket !== generation || signal.aborted) return;
        safeLog('asset_directory_lookup_failed', { status: err?.code || 'failed' });
      }
    };
    const nameTask = loadName();
    try {
      const { res, bars, quote } = await readOverseasDaily(entry.symbol, start, { refresh, signal });
      if (ticket !== generation || signal.aborted) return;
      if (quote) {
        entry.quote = quote;
        entry.profile.TRADE_MARKET = `${quote.market === 'HK' ? '港股' : '美股'} · ${quote.currency || '币种待核'} · 日线`;
        entry.quoteMeta = { provider: res.provider, asOf: quote.date, status: res.status, frequency: 'daily' };
        entry.klineRows = bars;
        entry.klineMeta = { ...entry.quoteMeta, rowCount: bars.length, adjustment: 'none', loadedStartDate: start, olderLoading: false };
        entry.klineDegraded = false;
        delete entry.errors.kline;
      } else {
        entry.klineDegraded = true;
        entry.errors.kline = res.limitation || '暂无该证券日线行情';
      }
    } catch (err) {
      if (ticket !== generation || signal.aborted) return;
      entry.klineDegraded = true;
      entry.errors.kline = err?.message || '日线读取失败';
      safeLog('asset_datahub_tool_failed', { tool: 'get_stock_kline', status: err?.code || 'failed' });
    }
    entry.loadedCore = true;
    syncSnapshot(entry);
    await nameTask;
  }

  async function loadCore(entry, { refresh = false, signal, ticket }) {
    if (isOverseasEquitySymbol(entry.symbol)) return loadOverseasCore(entry, { refresh, signal, ticket });
    if (entry.assetType === 'index') return loadIndexCore(entry, { refresh, signal, ticket });
    if (entry.assetType === 'etf' || entry.assetType === 'fund') return loadFundCore(entry, { refresh, signal, ticket });
    if (['bond', 'futures', 'commodity'].includes(entry.assetType)) {
      return loadBondOrDerivativesCore(entry, { refresh, signal, ticket });
    }
    const symbol = entry.symbol;
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const startHistory = daysAgoYmd(HISTORY_CHUNK_DAYS);
    const isCurrent = () => ticket === generation && !signal?.aborted;

    const tasks = [
      (async () => {
        try {
          const res = await callTool('get_stock_quote', { assets: [symbol] }, { scope: 'market', refresh, signal });
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.quote = normalizeQuoteRecord(res.rows[0]);
            entry.quoteMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.quote;
          } else {
            entry.errors.quote = res.limitation || '暂无最新报价';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.quote = err?.message || '报价读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_quote', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const adj =
            !entry.klineDegraded && VALID_ADJUSTMENTS.has(entry.klineAdjustment)
              ? entry.klineAdjustment
              : DEFAULT_KLINE_ADJUSTMENT;
          const historyArgs = {
            asset: symbol,
            view: 'history',
            start_date: startHistory,
            end_date: yesterday,
            frequency: 'daily',
            adjustment: adj,
          };
          let res = { ok: false, rows: [] };
          let bars = [];
          try {
            res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh, signal });
            bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
          } catch (firstErr) {
            if (signal?.aborted) throw firstErr;
            res = { ok: false, rows: [], limitation: firstErr?.message || '' };
          }
          if (!bars.length && isCurrent()) {
            try {
              res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh: true, signal });
              bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
            } catch (retryErr) {
              if (signal?.aborted) throw retryErr;
              res = { ok: false, rows: [], limitation: retryErr?.message || '' };
            }
          }
          let degraded = false;
          let resolvedAdj = adj;
          if (!bars.length && isCurrent()) {
            if (adj === 'qfq') {
              try {
                res = await callTool(
                  'get_stock_kline',
                  { asset: symbol, view: 'tencent_qfq_recent' },
                  { scope: 'market', refresh, signal },
                );
                bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
              } catch (qfqErr) {
                if (signal?.aborted) throw qfqErr;
                bars = [];
              }
            }
            if (!bars.length && isCurrent()) {
              res = await callTool(
                'get_stock_kline',
                { asset: symbol, view: 'sina_recent' },
                { scope: 'market', refresh, signal },
              );
              bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
              resolvedAdj = 'none';
            }
            degraded = bars.length > 0 && bars.length < 30;
          }
          if (!isCurrent()) return;
          if (bars.length) {
            const meta = {
              provider: res.provider,
              asOf: res.asOf || bars.at(-1)?.date || today,
              status: res.status,
              rowCount: bars.length,
              degraded,
              adjustment: resolvedAdj,
              loadedStartDate: degraded ? bars[0].date : startHistory,
              fullHistory: false,
              olderLoading: false,
            };
            entry.klineRows = bars;
            entry.klineDegraded = degraded;
            entry.klineAdjustment = resolvedAdj;
            entry.klineMeta = meta;
            entry.klineByAdjustment = { ...(entry.klineByAdjustment || {}), [resolvedAdj]: { rows: bars, meta, degraded } };
            delete entry.errors.kline;
          } else {
            entry.klineDegraded = true;
            entry.errors.kline = res.limitation || '暂无日线行情';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.klineDegraded = true;
          entry.errors.kline = err?.message || '日线行情读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_kline', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const res = await callTool(
            'get_stock_profile',
            { asset: symbol, dataset: 'profile' },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            const prof = { ...res.rows[0] };
            if (typeof prof.SECURITY_NAME_ABBR === 'string') {
              prof.SECURITY_NAME_ABBR = cleanSecurityName(prof.SECURITY_NAME_ABBR);
            }
            entry.profile = prof;
            entry.profileMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.profile;
          } else {
            entry.errors.profile = res.limitation || '暂无公司资料';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.profile = err?.message || '公司资料读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_profile', status: err?.code || 'failed' });
        }
      })(),
      (async () => {
        try {
          const res = await callTool(
            'get_stock_profile',
            { asset: symbol, dataset: 'operations' },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && Array.isArray(res.rows)) {
            const validOps = res.rows.filter(
              (r) => r && typeof r === 'object' && (r.MAINPOINT_CONTENT || r.KEY_CLASSIF || r.KEYWORD),
            );
            if (validOps.length) {
              entry.operations = validOps;
              entry.operationsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            }
          }
        } catch {
          /* Non-fatal: F10 operating highlights are supplemental */
        }
      })(),
      ...(symbol.endsWith('.SH') || symbol.endsWith('.SZ') || symbol.endsWith('.BJ')
        ? [
            (async () => {
              try {
                const res = await callTool(
                  'get_stock_consensus',
                  { asset: symbol, view: 'expect' },
                  { scope: 'intel', refresh, signal },
                );
                if (!isCurrent()) return;
                if (res.ok && Array.isArray(res.rows) && res.rows.length) {
                  entry.consensusExpect = res.rows[0];
                  entry.consensusMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
                  entry.consensusQuietHours = false;
                }
              } catch (err) {
                if (!isCurrent()) return;
                const code = String(err?.code || err?.message || '').toLowerCase();
                if (code.includes('quiet') || err?.status === 500 || code === 'internal_error') {
                  entry.consensusQuietHours = true;
                }
              }
            })(),
          ]
        : []),
      ...(symbol.endsWith('.SH') || symbol.endsWith('.SZ')
        ? [
            (async () => {
              try {
                const res = await callTool(
                  'get_stock_quote',
                  { assets: [symbol], view: 'sina_source' },
                  { scope: 'market', refresh, signal },
                );
                if (!isCurrent()) return;
                const text = res.ok && res.rows?.length ? res.rows[0]?.text || '' : '';
                const parsed = parseSinaFiveLevelOrderBook(text);
                if (parsed) entry.orderBook = parsed;
              } catch { /* Non-fatal: five-level order book is supplemental */ }
            })(),
          ]
        : []),
      (async () => {
        try {
          const res = await callTool(
            'get_stock_financials',
            { asset: symbol, dataset: 'financial_highlights' },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.financials = res.rows;
            entry.financialsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.financials;
          } else {
            entry.errors.financials = res.limitation || '暂无财务指标';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.financials = err?.message || '财务指标读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_financials', status: err?.code || 'failed' });
        }
      })(),
    ];

    await Promise.allSettled(tasks);
    if (!isCurrent()) return;
    entry.loadedCore = true;
    syncSnapshot(entry);
  }

  async function loadTopic(entry, topic, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const today = daysAgoYmd(0);
    const start30 = daysAgoYmd(30);
    const isCurrent = () => ticket === generation && !signal?.aborted;

    if (entry.assetType === 'etf' || entry.assetType === 'fund') {
      const code6 = symbol.split('.')[0];
      const fundTasks = [];
      if (topic === 'overview' || topic === 'holdings') {
        if (refresh || !entry.fundHoldings.length) {
          fundTasks.push(
            (async () => {
              try {
                const res = await callTool('get_fund_detail', { asset: symbol, dataset: 'holdings' }, { scope: 'market', refresh, signal });
                if (!isCurrent()) return;
                if (res.ok && res.rows.length) {
                  entry.fundHoldings = res.rows;
                  entry.fundHoldingsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
                  delete entry.errors.fundHoldings;
                } else {
                  entry.errors.fundHoldings = res.limitation || '暂无基金重仓股明细';
                }
              } catch (err) {
                if (!isCurrent()) return;
                entry.errors.fundHoldings = err?.message || '基金持仓读取失败';
                safeLog('asset_datahub_tool_failed', { tool: 'get_fund_detail', status: err?.code || 'failed' });
              }
            })(),
          );
        }
      }
      if (topic === 'distributions') {
        if (refresh || !entry.fundDistributions.length) {
          fundTasks.push(
            (async () => {
              try {
                const res = await callTool(
                  'get_fund_detail',
                  { code: code6, dataset: 'distributions' },
                  { scope: 'market', refresh, signal },
                );
                if (!isCurrent()) return;
                if (res.ok && res.rows.length) {
                  entry.fundDistributions = res.rows;
                  entry.fundDistributionsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
                  delete entry.errors.fundDistributions;
                } else {
                  entry.errors.fundDistributions = res.limitation || '暂无历年分红记录';
                }
              } catch (err) {
                if (!isCurrent()) return;
                entry.errors.fundDistributions = err?.message || '分红记录读取失败';
                safeLog('asset_datahub_tool_failed', { tool: 'get_fund_detail', status: err?.code || 'failed' });
              }
            })(),
          );
        }
      }
      if (fundTasks.length) await Promise.allSettled(fundTasks);
      if (!isCurrent()) return;
      entry.loadedTopics[topic] = true;
      syncSnapshot(entry);
      return;
    }

    if (topic === 'materials' && entry.assetType === 'index' && ((symbol.endsWith('.HI') && !/^HSI\d{5}V\d{2}\.HI$/.test(symbol)) || ['HSI','HSTECH','HSCEI'].includes(symbol))) {
      const options = { scope: 'market', refresh, signal };
      const [profile, members] = await Promise.allSettled([
        callTool('get_index_profile', { index: symbol, dataset: 'basicinfo' }, options),
        callTool('get_index_constituents', { index: symbol, page: 1, page_size: 500 }, options),
      ]);
      if (!isCurrent()) return;
      const row = profile.status === 'fulfilled' && profile.value.ok && profile.value.rows.length === 1
        ? profile.value.rows[0] : null;
      if (symbol.endsWith('.HI')) {
        const code = symbol.slice(0, -3);
        const verified = row?.asset === symbol && profile.value.provider === 'ext_gjresearch'
          && row.INDEX_CODE === `hi${code}` && row.SYMBOL_CODE === code;
        if (row && !verified) safeLog('asset_index_profile_identity_mismatch', { status: 'rejected', method: 'get_index_profile' });
        updateIndexProfile(entry, { basic: verified ? { ...row, ...indexExpiry(symbol, row, profile.value.provider) } : null });
      } else if (row) entry.profile = { ...entry.profile, ...row };
      const first = members.status === 'fulfilled' ? members.value : null;
      const firstPage = indexMemberPage(first);
      entry.indexMembers = first?.ok ? firstPage.rows : [];
      const incomplete = '成分数据不完整，以下为部分结果';
      if (entry.indexMembers.length) {
        if (firstPage.incomplete) entry.errors.indexMembers = incomplete;
        else delete entry.errors.indexMembers;
      } else if (firstPage.incomplete || firstPage.more || (!first?.ok && first?.status !== 'empty')) {
        entry.errors.indexMembers = '成分查询失败，请稍后重试';
        safeLog('asset_index_members_failed', { page: 1, status: 'failed' });
      } else entry.errors.indexMembers = '当前来源未提供可核验的成分';
      // The provider bounds the complete result at 3,000 constituents.
      const seen = new Set(entry.indexMembers.map(row => row.source_asset));
      let more = entry.indexMembers.length > 0 && firstPage.more;
      for (let page = 2; page <= 6 && more; page++) {
        try {
          const next = await callTool('get_index_constituents', { index: symbol, page, page_size: 500 }, options);
          if (!isCurrent()) return;
          const result = indexMemberPage(next);
          if (!next.ok || !result.rows.length) throw new Error('index_page_inconsistent');
          for (const row of result.rows) {
            if (seen.has(row.source_asset)) throw new Error('index_page_inconsistent');
            seen.add(row.source_asset);
          }
          more = result.more;
          if (result.incomplete) entry.errors.indexMembers = incomplete;
          if (page === 6 && more) entry.errors.indexMembers = '成分超过查询上限，以下为部分结果';
          entry.indexMembers = entry.indexMembers.concat(result.rows);
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.indexMembers = '后续成分页未能核实，以下为部分结果';
          safeLog('asset_index_members_failed', { page, status: err?.code || 'failed' });
          break;
        }
      }
    }
    if (entry.assetType !== 'stock') {
      entry.loadedTopics[topic] = true;
      syncSnapshot(entry);
      return;
    }

    const overseas = isOverseasEquitySymbol(symbol);
    const applyFinancials = (res) => {
      entry.financials = overseas ? res.rows.map((r) => ({
        overseasAnnual: true,
        ...r, report_date: r.report_date || r.report_period || r.period_ending || r.date,
        revenue: r.revenue ?? r.TOT_OPER_REV ?? r.total_revenue,
        net_profit: r.net_profit ?? r.NP_BELONGTO_COMMONSH ?? r.net_income,
      })).filter((row, index, all) => !row.report_date || all.findIndex((other) => other.report_date === row.report_date) === index) : res.rows;
      entry.financialsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
      delete entry.errors.financials;
    };

    const loadFinancials = async () => {
      if (!refresh && entry.financials.length) return;
      // A successful annual detail may replace the summary while this request is pending.
      const previous = entry.financials;
      try {
        const res = await callTool(
          'get_stock_financials',
          overseas ? { asset: symbol, dataset: 'income_statement', period: 'annual', periods: 5 } : { asset: symbol, dataset: 'financial_highlights' },
          { scope: 'market', refresh, signal },
        );
        if (!isCurrent() || (overseas && previous !== entry.financials)) return;
        if (res.ok && res.rows.length) {
          applyFinancials(res);
        } else {
          entry.errors.financials = overseas
            ? overseasReportMessage(res, '暂无财务指标')
            : res.limitation || '暂无财务指标';
        }
      } catch (err) {
        if (!isCurrent() || (overseas && previous !== entry.financials)) return;
        entry.errors.financials = overseas ? overseasReportMessage(err || {}) : err?.message || '财务指标读取失败';
        safeLog('asset_datahub_tool_failed', { tool: 'get_stock_financials', status: err?.code || 'failed' });
      }
    };

    if (overseas) {
      if (topic.startsWith('statement:')) {
        const [, dataset, period] = topic.split(':');
        entry.statements ||= {};
        delete entry.errors[topic];
        try {
          const res = await callTool('get_stock_financials', { asset: symbol, dataset, period, periods: 5 }, { scope: 'market', refresh, signal });
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.statements[topic] = { rows: res.rows, provider: res.provider };
            if (topic === 'statement:income_statement:annual') applyFinancials(res);
          } else entry.errors[topic] = overseasReportMessage(res, '来源没有提供该报表');
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors[topic] = overseasReportMessage(err || {});
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_financials', dataset, status: err?.code || 'failed' });
        }
      } else if (topic === 'overview' || topic === 'financials') await loadFinancials();
      else if (topic === 'materials') {
        try {
          const res = await callTool('get_stock_profile', { asset: symbol }, { scope: 'market', refresh, signal });
          if (!isCurrent()) return;
          const row = res.ok && res.rows[0];
          if (row && row.asset === symbol) {
            entry.profile = { ...entry.profile, ...row, ORG_NAME: row.FULL_NAME || row.EngName || row.name, LISTING_DATE: row.listed_date };
            delete entry.errors.profile;
          } else entry.errors.profile = overseasReportMessage(res, '暂无公司档案');
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.profile = overseasReportMessage(err || {});
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_profile', status: err?.code || 'failed' });
        }
      } else entry.errors[topic] = '该市场暂未接入此专题。';
      if (!isCurrent()) return;
      entry.loadedTopics[topic] = true;
      syncSnapshot(entry);
      return;
    }

    const tasks = [];
    let transientBusy = false;
    if (topic === 'overview' || topic === 'financials') {
      tasks.push(loadFinancials());
    } else if (topic === 'capital') {
      tasks.push(
        (async () => {
          const callMarginChunk = async (startDate, endDate) => {
            let res = await callTool(
              'get_stock_flow_margin',
              { asset: symbol, dataset: 'margin_trading', start_date: startDate, end_date: endDate },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return null;
            if (!res.ok && isBusyLimitation(res.limitation)) {
              await delayMs(450);
              if (!isCurrent()) return null;
              res = await callTool(
                'get_stock_flow_margin',
                { asset: symbol, dataset: 'margin_trading', start_date: startDate, end_date: endDate },
                { scope: 'market', refresh, signal },
              );
            }
            return res;
          };

          // Fetch sequentially: 2 chunks (~116 calendar days, respecting <60d cap per call) then fund flow.
          try {
            const c1 = await callMarginChunk(daysAgoYmd(58), today);
            if (!c1 || !isCurrent()) return;
            if (c1.ok && c1.rows.length) {
              entry.margin = mergeUniqueMarginRows([], c1.rows);
              entry.marginMeta = { provider: c1.provider, asOf: c1.asOf, status: c1.status };
              entry.marginDaysLoaded = 58;
              delete entry.errors.margin;
              syncSnapshot(entry);
              const c2 = await callMarginChunk(daysAgoYmd(116), daysAgoYmd(59));
              if (c2 && isCurrent() && c2.ok && c2.rows.length) {
                entry.margin = mergeUniqueMarginRows(entry.margin, c2.rows);
                entry.marginDaysLoaded = 116;
                syncSnapshot(entry);
              }
            } else {
              if (isBusyLimitation(c1.limitation)) transientBusy = true;
              entry.errors.margin = c1.limitation || '暂无两融数据';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (isBusyLimitation(err?.message)) transientBusy = true;
            entry.errors.margin = err?.message || '两融数据读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_flow_margin', status: err?.code || 'failed' });
          }

          try {
            const res = await callTool(
              'get_stock_flow_margin',
              { asset: symbol, dataset: 'fund_flow', start_date: start30, end_date: today },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.fundFlow = res.rows;
              entry.fundFlowMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.fundFlow;
            } else {
              entry.errors.fundFlow = res.limitation || '上游资金流暂不可用';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.fundFlow = err?.message || '资金流读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_flow_margin', status: err?.code || 'failed' });
          }

          try {
            const bb = await callTool(
              'get_stock_board',
              { asset: symbol, dataset: 'billboard', page: 1 },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return;
            if (bb.ok && bb.rows.length) {
              entry.billboard = bb.rows;
              entry.billboardMeta = { provider: bb.provider, asOf: bb.asOf, status: bb.status };
              delete entry.errors.billboard;
              syncSnapshot(entry);
            } else {
              entry.billboard = [];
              entry.errors.billboard = bb.limitation || '近期无龙虎榜上榜记录';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.billboard = err?.message || '龙虎榜数据读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_board', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'holders') {
      tasks.push(
        (async () => {
          const callWithBusyRetry = async (dataset) => {
            let res = await callTool(
              'get_stock_holders_events',
              { asset: symbol, dataset },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return null;
            if (!res.ok && isBusyLimitation(res.limitation)) {
              await delayMs(450);
              if (!isCurrent()) return null;
              res = await callTool(
                'get_stock_holders_events',
                { asset: symbol, dataset },
                { scope: 'market', refresh, signal },
              );
            }
            return res;
          };

          // Run sequentially to respect Tinysoft's single-session concurrency limit.
          try {
            const res = await callWithBusyRetry('latest_top10_summary');
            if (!res || !isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.holdersSummary = res.rows[0];
              entry.holdersMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.holdersSummary;
            } else {
              if (isBusyLimitation(res.limitation)) transientBusy = true;
              entry.errors.holdersSummary = res.limitation || '暂无前十汇总';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (isBusyLimitation(err?.message)) transientBusy = true;
            entry.errors.holdersSummary = err?.message || '前十汇总读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_holders_events', status: err?.code || 'failed' });
          }

          try {
            const res = await callWithBusyRetry('latest_top10_details');
            if (!res || !isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.holdersDetails = res.rows;
              entry.holdersMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.holdersDetails;
            } else {
              if (isBusyLimitation(res.limitation)) transientBusy = true;
              entry.errors.holdersDetails = res.limitation || '暂无十大股东明细';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (isBusyLimitation(err?.message)) transientBusy = true;
            entry.errors.holdersDetails = err?.message || '十大股东明细读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_holders_events', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'news') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool(
              'get_financial_news',
              { asset: symbol, limit: 50 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              const stockName =
                entry.quote?.name ||
                entry.profile?.SECURITY_NAME_ABBR ||
                entry.profile?.ORG_NAME_CN ||
                state.watchlistQuotes[symbol]?.name ||
                marketSnapshotMap?.get(symbol)?.name ||
                lookupCatalogAsset(symbol)?.name ||
                '';
              const filteredNews = filterAndRankStockNews(res.rows, { symbol, name: stockName });
              entry.news = filteredNews;
              entry.newsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              if (filteredNews.length) delete entry.errors.news;
              else entry.errors.news = '暂无直接关联个股资讯';
            } else {
              entry.errors.news = res.limitation || '暂无个股资讯';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.news = err?.message || '个股资讯读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_financial_news', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'announcements') {
      tasks.push(
        (async () => {
          // Prefer paginated EastMoney disclosures (20/page, no 31-day cap); fallback to gangtise view.
          try {
            const disc = await callTool(
              'search_announcements',
              { asset: symbol, view: 'disclosure_list', page: 1 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (disc.ok && disc.rows.length) {
              const normalized = normalizeDisclosureRows(disc.rows, symbol);
              entry.announcements = normalized;
              entry.announcementsMeta = { provider: disc.provider, asOf: disc.asOf, status: disc.status };
              entry.announcementsPage = 1;
              entry.announcementsHasMore = disc.rows.length >= 15;
              delete entry.errors.announcements;
              return;
            }
          } catch {
            // Fall through to gangtise view.
          }
          try {
            const res = await callTool(
              'search_announcements',
              { asset: symbol, view: 'gangtise', start_date: start30, end_date: today, limit: 50 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.announcements = res.rows;
              entry.announcementsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              entry.announcementsPage = 1;
              entry.announcementsHasMore = false;
              delete entry.errors.announcements;
            } else {
              entry.announcementsHasMore = false;
              entry.errors.announcements = res.limitation || '近 30 日暂无公告';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.announcementsHasMore = false;
            entry.errors.announcements = err?.message || '公司公告读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'search_announcements', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'research') {
      tasks.push(
        (async () => {
          const fetchWindow = async (startDate, endDate) => {
            try {
              const res = await callTool(
                'search_research_reports',
                { asset: symbol, start_date: startDate, end_date: endDate, limit: 30 },
                { scope: 'intel', refresh, signal },
              );
              if (res.ok && res.rows.length) return res;
            } catch (err) {
              if (signal?.aborted) throw err;
            }
            if (!isCurrent()) return { ok: false, rows: [] };
            return callTool(
              'search_research_reports',
              { asset: symbol, source: 'gangtise', start_date: startDate, end_date: endDate, limit: 30 },
              { scope: 'intel', refresh, signal },
            );
          };
          try {
            const w1 = await fetchWindow(daysAgoYmd(29), today);
            if (!isCurrent()) return;
            if (w1.ok && w1.rows.length) {
              entry.research = mergeUniqueResearch([], w1.rows);
              entry.researchMeta = { provider: w1.provider, asOf: w1.asOf, status: w1.status };
              entry.researchDaysLoaded = 30;
              delete entry.errors.research;
              syncSnapshot(entry);
            } else {
              entry.researchDaysLoaded = 30;
            }
            const w2 = await fetchWindow(daysAgoYmd(59), daysAgoYmd(30));
            if (!isCurrent()) return;
            entry.researchDaysLoaded = 60;
            if (w2.ok && w2.rows.length) {
              entry.research = mergeUniqueResearch(entry.research, w2.rows);
              entry.researchMeta = { provider: w2.provider, asOf: w2.asOf, status: w2.status };
              delete entry.errors.research;
            }
            if (!entry.research.length) {
              entry.errors.research = w1.limitation || w2.limitation || '近 60 日暂无研报';
            }
          } catch (err) {
            if (!isCurrent()) return;
            if (!entry.research.length) {
              entry.errors.research = err?.message || '个股研报读取失败';
            }
            safeLog('asset_datahub_tool_failed', { tool: 'search_research_reports', status: err?.code || 'failed' });
          }
        })(),
        (async () => {
          const loadConsensusView = async (view, extra = {}) => {
            try {
              const res = await callTool(
                'get_stock_consensus',
                { asset: symbol, view, ...extra },
                { scope: 'intel', refresh, signal },
              );
              if (!isCurrent()) return null;
              if (res.ok && Array.isArray(res.rows)) {
                entry.consensusQuietHours = false;
                if (res.rows.length) {
                  entry.consensusMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
                }
                return res.rows;
              }
              return null;
            } catch (err) {
              if (!isCurrent()) return null;
              const code = String(err?.code || err?.message || '').toLowerCase();
              if (code.includes('quiet') || err?.status === 500 || code === 'internal_error') {
                entry.consensusQuietHours = true;
              }
              return null;
            }
          };
          const [expRows, ratingRows, investorRows, interRows] = await Promise.all([
            entry.consensusExpect && !refresh ? Promise.resolve([entry.consensusExpect]) : loadConsensusView('expect'),
            loadConsensusView('rating', { limit: 12 }),
            loadConsensusView('investor', { limit: 10 }),
            loadConsensusView('interaction', { limit: 10 }),
          ]);
          if (!isCurrent()) return;
          if (expRows?.length) entry.consensusExpect = expRows[0];
          if (ratingRows?.length) entry.consensusRating = ratingRows;
          if (investorRows?.length) entry.consensusInvestor = investorRows;
          if (interRows?.length) entry.consensusInteraction = interRows;
        })(),
      );
    }

    if (tasks.length) {
      await Promise.allSettled(tasks);
    }
    if (!isCurrent()) return;
    if (!transientBusy) {
      entry.loadedTopics[topic] = true;
    }
    syncSnapshot(entry);
  }

  async function activate(route = {}, { fallbackSymbol = '', refresh = false } = {}) {
    const rawSymbol = route?.asset || fallbackSymbol || DEFAULT_ASSET_SYMBOL;
    const symbol = normalizeAssetSymbol(rawSymbol);
    const assetType = detectAssetType(symbol, route?.assetType || 'stock');
    const topic = String(route?.assetView || 'overview');
    // Cached and invalid targets must also retire the previous activation.
    cancel();

    if (!symbol || !isSupportedAssetSymbol(symbol, assetType)) {
      state.symbol = symbol;
      state.assetType = assetType;
      state.activeTopic = topic;
      state.loading = false;
      state.topicLoading = false;
      state.error = '证券代码无效或暂不支持该资产类型。';
      state.topicError = null;
      state.data = createEmptySnapshot(symbol, assetType);
      onChange();
      return state.data;
    }

    const entry = getOrCreateCache(symbol, assetType);
    const needsCore = refresh || !entry.loadedCore || Boolean(entry.klineDegraded);
    if (needsCore && assetType === 'index' && symbol.endsWith('.HI')) {
      if (refresh) delete entry.loadedTopics.materials;
      updateIndexProfile(entry, { directory: null, quote: null, ...(refresh && { basic: null }) });
    }
    const needsTopic = refresh || !entry.loadedTopics[topic];

    state.symbol = symbol;
    state.assetType = assetType;
    state.activeTopic = topic;
    state.error = null;
    state.topicError = null;
    state.data = { ...entry, loadedTopics: { ...entry.loadedTopics }, errors: { ...entry.errors } };

    if (!needsCore && !needsTopic) {
      state.loading = false;
      state.topicLoading = false;
      onChange();
      return state.data;
    }

    const ticket = generation;
    abortController = new AbortController();
    const signal = abortController.signal;

    state.loading = needsCore && !entry.quote && !entry.klineRows.length;
    state.topicLoading = needsTopic && !state.loading;
    onChange();

    try {
      const jobs = [];
      if (needsCore) jobs.push(loadCore(entry, { refresh, signal, ticket }));
      if (needsTopic) jobs.push(loadTopic(entry, topic, { refresh, signal, ticket }));
      await Promise.all(jobs);
    } finally {
      if (ticket === generation) {
        state.loading = false;
        state.topicLoading = false;
        syncSnapshot(entry);
      }
    }
    return state.data;
  }

  /** Sequentially fetch real-time quotes for multi-asset watchlist symbols. */
  async function ensureMarketSnapshot({ refresh = false } = {}) {
    const now = Date.now();
    if (!refresh && marketSnapshotMap.size && now - marketSnapshotTs <= 90000) {
      return marketSnapshotMap;
    }
    if (!marketSnapshotInflight) {
      marketSnapshotInflight = callTool(
        'get_stock_quote',
        { exchange: 'ALL' },
        { scope: 'market', refresh },
      )
        .then((res) => {
          if (res.ok && Array.isArray(res.rows) && res.rows.length) {
            const nextMap = new Map();
            for (const row of res.rows) {
              const key = normalizeAssetSymbol(row?.asset || row?.symbol || '');
              if (key) nextMap.set(key, row);
            }
            if (nextMap.size) {
              marketSnapshotMap = nextMap;
              marketSnapshotTs = Date.now();
            }
          }
          return marketSnapshotMap;
        })
        .catch(() => {
          safeLog('watchlist_extended_snapshot_failed');
          return marketSnapshotMap;
        })
        .finally(() => {
          marketSnapshotInflight = null;
        });
    }
    await marketSnapshotInflight;
    return marketSnapshotMap;
  }

  function snapshotRowToBoardMember(hit, fallbackSymbol = '', fallbackName = '') {
    const sym = normalizeAssetSymbol(hit?.asset || hit?.symbol || fallbackSymbol);
    const price = toNum(hit?.price ?? hit?.close);
    const change = toNum(hit?.change);
    const derivedYclose =
      toNum(hit?.yclose ?? hit?.prev_close) ??
      (price !== null && change !== null ? Number((price - change).toFixed(4)) : null);
    return {
      symbol: sym,
      code: sym.split('.')[0] || String(hit?.code || ''),
      name: cleanSecurityName(hit?.name || fallbackName || sym),
      price,
      change,
      change_pct: toNum(hit?.change_pct),
      amplitude_pct: toNum(hit?.amplitude_pct),
      open: toNum(hit?.open),
      high: toNum(hit?.high),
      low: toNum(hit?.low),
      yclose: derivedYclose,
      volume: toNum(hit?.volume),
      amount: toNum(hit?.amount),
      turnover_rate_pct: toNum(hit?.turnover_rate_pct),
      volume_ratio: toNum(hit?.volume_ratio),
      change_5m_pct: toNum(hit?.change_5m_pct),
      change_60d_pct: toNum(hit?.change_60d_pct),
      change_ytd_pct: toNum(hit?.change_ytd_pct),
      float_market_cap: toNum(hit?.float_market_cap),
      total_market_cap: toNum(hit?.total_market_cap),
      pe_dynamic: toNum(hit?.pe_dynamic ?? hit?.pe_ttm),
      pb: toNum(hit?.pb ?? hit?.pb_mrq),
      limit_up_price: toNum(hit?.limit_up_price),
      limit_down_price: toNum(hit?.limit_down_price),
      board: hit?.board || null,
      exchange: hit?.exchange || sym.split('.')[1] || null,
      listing_date: hit?.listing_date || null,
      trade_status: hit?.trade_status || null,
    };
  }

  function getMarketSegmentStats() {
    const acc = {};
    for (const hit of marketSnapshotMap.values()) {
      const seg = String(hit?.board || '').toLowerCase();
      if (!seg) continue;
      if (!acc[seg]) acc[seg] = { sumPct: 0, cntPct: 0, amount: 0, count: 0 };
      acc[seg].count += 1;
      const pct = toNum(hit?.change_pct);
      if (pct !== null) {
        acc[seg].sumPct += pct;
        acc[seg].cntPct += 1;
      }
      const amt = toNum(hit?.amount);
      if (amt !== null) acc[seg].amount += amt;
    }
    const out = {};
    for (const [seg, s] of Object.entries(acc)) {
      out[`market:${seg}`] = {
        change_pct: s.cntPct ? Number((s.sumPct / s.cntPct).toFixed(2)) : null,
        amount: s.amount || null,
        count: s.count,
      };
    }
    return out;
  }

  async function loadPredefinedBoardCatalog(kind = 'industry', { refresh = false } = {}) {
    const normalizedKind = kind === 'concept' ? 'concept' : 'industry';
    const cached = boardCatalogCache.get(normalizedKind);
    if (!refresh && cached && Date.now() - cached.ts < 300000) {
      return cached.rows;
    }
    if (!refresh && boardCatalogInflight.has(normalizedKind)) {
      return boardCatalogInflight.get(normalizedKind);
    }
    const task = (async () => {
      try {
        const res = await callTool(
          'get_index_profile',
          { kind: normalizedKind },
          { scope: 'market', refresh },
        );
        const rows = (res.ok && Array.isArray(res.rows) ? res.rows : [])
          .filter((r) => r && r.board_id && r.name)
          .map((r) => ({
            id: String(r.board_id).trim(),
            board_id: String(r.board_id).trim(),
            name: String(r.name).trim(),
            kind: normalizedKind,
            change_pct: toNum(r.change_pct),
            amount: toNum(r.amount),
            total_market_cap: toNum(r.total_market_cap),
            up_count: toNum(r.up_count),
            down_count: toNum(r.down_count),
            leader_name: r.leader_name ? String(r.leader_name).trim() : '',
            leader_change_pct: toNum(r.leader_change_pct),
            as_of: r.as_of || null,
          }));
        if (rows.length) {
          boardCatalogCache.set(normalizedKind, { rows, ts: Date.now() });
        }
        return rows;
      } catch (err) {
        safeLog('watchlist_board_catalog_failed', { kind: normalizedKind, status: err?.code || 'failed' });
        return cached?.rows || [];
      } finally {
        boardCatalogInflight.delete(normalizedKind);
      }
    })();
    boardCatalogInflight.set(normalizedKind, task);
    return task;
  }

  async function loadPredefinedBoardMembers(board, { refresh = false } = {}) {
    if (!board || typeof board !== 'object') return { rows: [], asOf: null, error: '无效板块' };
    const id = String(board.id || board.board_id || '').trim();
    if (!id) return { rows: [], asOf: null, error: '无效板块代码' };

    const cached = boardMembersCache.get(id);
    if (!refresh && cached && Date.now() - cached.ts < 90000) {
      return cached.data;
    }
    if (!refresh && boardMembersInflight.has(id)) {
      return boardMembersInflight.get(id);
    }

    const task = (async () => {
      try {
        // 1. Market-segment boards (科创板/创业板/北交所/沪深主板) filter directly from the full-market snapshot.
        if (id.startsWith('market:')) {
          const segment = id.slice('market:'.length);
          const snap = await ensureMarketSnapshot({ refresh });
          const rows = [];
          for (const hit of snap.values()) {
            if (!hit) continue;
            if (segment === 'all' || String(hit.board || '').toLowerCase() === segment) {
              rows.push(snapshotRowToBoardMember(hit));
            }
          }
          const data = { rows, asOf: rows[0]?.as_of || null, provider: 'eastmoney', error: '' };
          if (rows.length) boardMembersCache.set(id, { data, ts: Date.now() });
          return data;
        }

        // 1b. Multi-asset curated pools (ETF / Bond / Commodity / Futures)
        if (Array.isArray(board.items) && board.items.length) {
          const sourceKind = String(board.sourceKind || 'fund_nav');
          const today = daysAgoYmd(0);
          const startNav = daysAgoYmd(95);
          const rows = [];
          const extPatch = {};
          let providerName = '';
          let failedCount = 0;

          const fetchOne = async (item) => {
            const sym = normalizeAssetSymbol(item.symbol || item.asset || '');
            const code6 = sym.split('.')[0];
            const baseRow = {
              symbol: sym,
              code: code6 || sym,
              name: String(item.name || sym).trim(),
              asset_type: item.asset_type || board.assetType || 'etf',
              price: null,
              change: null,
              change_pct: null,
              amplitude_pct: null,
              open: null,
              high: null,
              low: null,
              yclose: null,
              volume: null,
              amount: null,
              turnover_rate_pct: null,
              volume_ratio: null,
              change_5m_pct: null,
              change_60d_pct: null,
              change_ytd_pct: null,
              float_market_cap: null,
              total_market_cap: null,
              pe_dynamic: null,
              pb: null,
              limit_up_price: null,
              limit_down_price: null,
              board: item.tag || board.badge || null,
              exchange: sym.includes('.') ? sym.split('.')[1] : (item.exchange || null),
              listing_date: null,
              trade_status: null,
            };

            try {
              if (sourceKind === 'fund_nav') {
                const res = await callTool(
                  'get_fund_detail',
                  { code: code6, dataset: 'nav', start_date: startNav, end_date: today },
                  { scope: 'market', refresh },
                );
                if (res.ok && Array.isArray(res.rows) && res.rows.length) {
                  providerName = providerName || res.provider || 'eastmoney_fund';
                  const bars = normalizeNavRows(res.rows, sym);
                  const last = bars.at(-1);
                  const prev = bars.length >= 2 ? bars.at(-2) : null;
                  const first = bars[0];
                  const rawLast = res.rows.at(-1) || {};
                  const price = toNum(last?.close ?? rawLast.unit_nav);
                  const yclose = toNum(prev?.close);
                  const change = price !== null && yclose !== null ? Number((price - yclose).toFixed(4)) : null;
                  const changePct =
                    toNum(rawLast.daily_change_pct) ??
                    (price !== null && yclose !== null && yclose > 0 ? Number((((price - yclose) / yclose) * 100).toFixed(2)) : null);
                  const change60d =
                    price !== null && first?.close > 0 ? Number((((price - first.close) / first.close) * 100).toFixed(2)) : null;
                  const sparkPoints = bars.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
                  baseRow.price = price;
                  baseRow.yclose = yclose;
                  baseRow.change = change;
                  baseRow.change_pct = changePct;
                  baseRow.change_60d_pct = change60d;
                  baseRow.as_of = last?.date || rawLast.date || null;
                  if (bars.length >= 2) {
                    previewKlineCache.set(sym, bars.slice(-60));
                  }
                  if (sparkPoints.length >= 2) {
                    extendedSparklineCache.set(sym, { points: sparkPoints, ts: Date.now() });
                    extPatch[sym] = {
                      ...(state.watchlistExtended[sym] || {}),
                      sparkline: sparkPoints,
                      change_60d_pct: change60d,
                      yclose,
                      board: baseRow.board,
                    };
                  }
                  return baseRow;
                }
                failedCount += 1;
                return baseRow;
              }

              const toolName =
                sourceKind === 'bond'
                  ? 'get_bond_market_data'
                  : sourceKind === 'commodity'
                    ? 'get_commodity_spot'
                    : 'get_futures_kline';
              const res = await callTool(
                toolName,
                { asset: sym, start_date: daysAgoYmd(90), end_date: today },
                { scope: 'market', refresh },
              );
              if (res.ok && Array.isArray(res.rows) && res.rows.length) {
                providerName = providerName || res.provider || '';
                const bars = normalizeKlineRows(res.rows, sym);
                const last = bars.at(-1);
                const prev = bars.length >= 2 ? bars.at(-2) : null;
                const first = bars[0];
                const rawLast = res.rows.at(-1) || null;
                if (last) {
                  const price = toNum(last.close);
                  const yclose = toNum(rawLast?.pre_close ?? rawLast?.pre_settle_price) ?? toNum(prev?.close);
                  const change =
                    toNum(rawLast?.change) ??
                    (price !== null && yclose !== null ? Number((price - yclose).toFixed(4)) : null);
                  const changePct =
                    toNum(rawLast?.change_pct) ??
                    (price !== null && yclose !== null && yclose > 0
                      ? Number((((price - yclose) / yclose) * 100).toFixed(2))
                      : null);
                  const change60d =
                    price !== null && first?.close > 0 ? Number((((price - first.close) / first.close) * 100).toFixed(2)) : null;
                  const sparkPoints = bars.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
                  baseRow.price = price;
                  baseRow.open = toNum(last.open);
                  baseRow.high = toNum(last.high);
                  baseRow.low = toNum(last.low);
                  baseRow.yclose = yclose;
                  baseRow.change = change;
                  baseRow.change_pct = changePct;
                  baseRow.volume = toNum(last.volume);
                  baseRow.amount = toNum(last.amount);
                  baseRow.change_60d_pct = change60d;
                  baseRow.as_of = last.date || null;
                  if (bars.length >= 2) previewKlineCache.set(sym, bars.slice(-60));
                  if (sparkPoints.length >= 2) {
                    extendedSparklineCache.set(sym, { points: sparkPoints, ts: Date.now() });
                    extPatch[sym] = {
                      ...(state.watchlistExtended[sym] || {}),
                      sparkline: sparkPoints,
                      change_60d_pct: change60d,
                      yclose,
                      board: baseRow.board,
                    };
                  }
                  return baseRow;
                }
              }
              failedCount += 1;
              return baseRow;
            } catch {
              failedCount += 1;
              return baseRow;
            }
          };

          // Run in bounded concurrency batches of 6 to stay fast without overwhelming DataHub
          const batchSize = 6;
          for (let i = 0; i < board.items.length; i += batchSize) {
            const chunk = board.items.slice(i, i + batchSize);
            const settled = await Promise.all(chunk.map(fetchOne));
            rows.push(...settled);
          }

          if (Object.keys(extPatch).length) {
            state.watchlistExtended = { ...state.watchlistExtended, ...extPatch };
            onChange();
          }
          const anyPriced = rows.some((r) => r.price !== null);
          const sourceHint =
            !anyPriced && failedCount > 0
              ? sourceKind === 'bond'
                ? '债券行情数据源待配置（需配置外部债券源）'
                : sourceKind === 'commodity'
                  ? '商品现货行情暂不可用（请检查网络或商品数据源配置）'
                  : sourceKind === 'futures'
                    ? '期货行情数据源待配置（需配置外部衍生品源）'
                    : '部分标的净值暂不可用'
              : '';
          const data = {
            rows,
            asOf: rows.find((r) => r.as_of)?.as_of || null,
            provider: providerName || null,
            notice: sourceHint,
            error: '',
          };
          if (rows.length && anyPriced) {
            boardMembersCache.set(id, { data, ts: Date.now() });
          }
          return data;
        }

        // 2. Eastmoney BK* boards (core index / industry / concept) fetch constituents + merge snapshot in parallel.
        const kind = board.kind === 'industry' ? 'industry' : 'concept';
        const boardId = String(board.board_id || id).trim();
        const [membersRes, snap] = await Promise.all([
          callTool('get_index_profile', { kind, board_id: boardId }, { scope: 'market', refresh }),
          ensureMarketSnapshot({ refresh }),
        ]);

        const rawMembers = membersRes.ok && Array.isArray(membersRes.rows) ? membersRes.rows : [];
        const rows = [];
        const seen = new Set();
        const extPatch = {};
        for (const item of rawMembers) {
          const code = String(item?.code || '').trim();
          if (!code) continue;
          const mkt = item?.market === 1 ? 'SH' : item?.market === 0 ? 'SZ' : '';
          const sym = normalizeAssetSymbol(item?.asset || (mkt ? `${code}.${mkt}` : code));
          if (!sym || seen.has(sym)) continue;
          seen.add(sym);
          const hit = snap.get(sym);
          const merged = snapshotRowToBoardMember(hit, sym, item?.name || '');
          rows.push(merged);
          if (hit) {
            extPatch[sym] = {
              ...(state.watchlistExtended[sym] || {}),
              turnover_rate_pct: merged.turnover_rate_pct,
              volume_ratio: merged.volume_ratio,
              change_5m_pct: merged.change_5m_pct,
              change_60d_pct: merged.change_60d_pct,
              change_ytd_pct: merged.change_ytd_pct,
              float_market_cap: merged.float_market_cap,
              total_market_cap: merged.total_market_cap,
              pe_dynamic: merged.pe_dynamic,
              pb: merged.pb,
              limit_up_price: merged.limit_up_price,
              limit_down_price: merged.limit_down_price,
              board: merged.board,
              exchange: merged.exchange,
              listing_date: merged.listing_date,
              yclose: merged.yclose,
            };
          }
        }
        if (Object.keys(extPatch).length) {
          state.watchlistExtended = { ...state.watchlistExtended, ...extPatch };
        }
        const data = {
          rows,
          asOf: membersRes.asOf || null,
          provider: membersRes.provider || 'eastmoney',
          error: rows.length ? '' : '暂未获取到该板块成分股',
        };
        if (rows.length) {
          boardMembersCache.set(id, { data, ts: Date.now() });
        }
        return data;
      } catch (err) {
        safeLog('watchlist_board_members_failed', { board: id, status: err?.code || 'failed' });
        return cached?.data || { rows: [], asOf: null, error: err?.message || '成分股读取失败' };
      } finally {
        boardMembersInflight.delete(id);
      }
    })();

    boardMembersInflight.set(id, task);
    return task;
  }

  async function loadWatchlistQuotes(rawSymbols = [], { refresh = false } = {}) {
    const unique = [];
    const seen = new Set();
    for (const raw of Array.isArray(rawSymbols) ? rawSymbols : []) {
      const sym = normalizeAssetSymbol(raw);
      const type = detectAssetType(sym);
      if (sym && !isIdentityOnlyIndex(sym) && isSupportedAssetSymbol(sym, type) && !seen.has(sym)) {
        seen.add(sym);
        unique.push({ sym, type });
      }
      if (unique.length >= 30) break;
    }
    watchlistGen += 1;
    watchlistAbort?.abort();
    watchlistAbort = null;
    if (!unique.length) {
      state.watchlistLoading = false;
      return;
    }
    const ticket = watchlistGen;
    const controller = new AbortController();
    watchlistAbort = controller;
    const now = Date.now();
    const toFetch = unique.filter(({ sym }) => {
      if (refresh) return true;
      const cached = watchlistQuoteCache.get(sym);
      return !cached || now - cached.ts > 60000;
    });
    if (!toFetch.length) {
      state.watchlistLoading = false;
      onChange();
      return;
    }
    state.watchlistLoading = true;
    onChange();
    const indexMap = new Map();
    const hasIndex = toFetch.some((item) => item.type === 'index');
    try {
      if (hasIndex) {
        for (const indexSet of ['global-v1', 'core-v1']) {
          if (ticket !== watchlistGen || controller.signal.aborted) return;
          try {
            const res = await callTool('get_index_quote', { index_set: indexSet }, { scope: 'market', refresh, signal: controller.signal });
            if (res.ok) {
              for (const r of res.rows) {
                for (const key of indexRowKeys(r)) {
                  if (key && !indexMap.has(key)) indexMap.set(key, { row: r, provider: res.provider });
                }
              }
            }
          } catch {
            // Ignore index batch failure and fall back per item.
          }
        }
      }
      for (const { sym, type } of toFetch) {
        if (ticket !== watchlistGen || controller.signal.aborted) return;
        try {
          if (type === 'index') {
            let hit = indexMap.get(sym);
            if (!hit && isDirectoryIndex(sym)) {
              const res = await callTool('get_index_quote', { index: sym }, { scope: 'market', refresh, signal: controller.signal });
              if (ticket !== watchlistGen || controller.signal.aborted) return;
              const row = res.ok && res.rows.find((r) => indexRowKeys(r).includes(sym));
              if (row) hit = { row, provider: res.provider };
            }
            if (hit?.row) {
              const r = hit.row;
              const row = {
                name: lookupCatalogAsset(sym)?.name || (r.name !== sym ? r.name : null),
                currency: r.currency || null,
                ...indexQuoteFields(sym, r),
                _provider: hit.provider,
              };
              watchlistQuoteCache.set(sym, { row, provider: hit.provider, ts: Date.now() });
              state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: row };
              onChange();
            }
            continue;
          }
          if (type === 'etf' || type === 'fund') {
            const code6 = sym.split('.')[0];
            const res = await callTool(
              'get_fund_detail',
              { code: code6, dataset: 'nav', start_date: daysAgoYmd(20), end_date: daysAgoYmd(0) },
              { scope: 'market', refresh, signal: controller.signal },
            );
            if (ticket !== watchlistGen || controller.signal.aborted) return;
            const bars = res.ok ? normalizeNavRows(res.rows, sym) : [];
            const last = bars.at(-1);
            const prev = bars.length > 1 ? bars.at(-2) : null;
            if (last) {
              const row = {
                name: lookupCatalogAsset(sym)?.name || sym,
                close: last.close,
                price: last.close,
                yclose: prev?.close ?? null,
                change: prev ? last.close - prev.close : null,
                change_pct: last.daily_change_pct ?? (prev && prev.close ? ((last.close - prev.close) / prev.close) * 100 : null),
                date: last.date,
                _provider: res.provider,
              };
              watchlistQuoteCache.set(sym, { row, provider: res.provider, ts: Date.now() });
              state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: row };
              onChange();
            }
            continue;
          }
          if (type === 'commodity' || type === 'futures' || type === 'bond') {
            const toolName =
              type === 'bond'
                ? 'get_bond_market_data'
                : type === 'commodity'
                  ? 'get_commodity_spot'
                  : 'get_futures_kline';
            const res = await callTool(
              toolName,
              { asset: sym, start_date: daysAgoYmd(30), end_date: daysAgoYmd(0) },
              { scope: 'market', refresh, signal: controller.signal },
            );
            if (ticket !== watchlistGen || controller.signal.aborted) return;
            const bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
            const last = bars.at(-1);
            const prev = bars.length > 1 ? bars.at(-2) : null;
            const rawLast = res.ok && res.rows.length ? res.rows.at(-1) : null;
            if (last) {
              const yclose = toNum(rawLast?.pre_close ?? rawLast?.pre_settle_price) ?? prev?.close ?? null;
              const change = toNum(rawLast?.change) ?? (yclose !== null ? last.close - yclose : null);
              const changePct = toNum(rawLast?.change_pct) ?? (yclose && yclose > 0 ? ((last.close - yclose) / yclose) * 100 : null);
              const row = {
                name: lookupCatalogAsset(sym)?.name || rawLast?.name || sym,
                open: last.open,
                high: last.high,
                low: last.low,
                close: last.close,
                price: last.close,
                yclose,
                change,
                change_pct: changePct,
                volume: last.volume ?? null,
                amount: last.amount ?? null,
                currency: rawLast?.currency || null,
                unit: rawLast?.unit || null,
                realtime: Boolean(rawLast?.realtime),
                quote_time: rawLast?.quote_time || null,
                date: last.date,
                _provider: res.provider,
              };
              watchlistQuoteCache.set(sym, { row, provider: res.provider, ts: Date.now() });
              state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: row };
              if (bars.length >= 2) previewKlineCache.set(sym, bars.slice(-60));
              onChange();
            }
            continue;
          }
          if (type !== 'stock') continue;
          if (isOverseasEquitySymbol(sym)) {
            const { quote, res } = await readOverseasDaily(sym, daysAgoYmd(30), { refresh, signal: controller.signal });
            if (ticket !== watchlistGen || controller.signal.aborted) return;
            if (quote) {
              watchlistQuoteCache.set(sym, { row: quote, provider: res.provider, ts: Date.now() });
              state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: quote };
              onChange();
            }
            continue;
          }
          const res = await callTool(
            'get_stock_quote',
            { assets: [sym] },
            { scope: 'market', refresh, signal: controller.signal },
          );
          if (ticket !== watchlistGen || controller.signal.aborted) return;
          if (res.ok && res.rows.length) {
            const row = normalizeQuoteRecord(res.rows[0]);
            watchlistQuoteCache.set(sym, { row, provider: res.provider, ts: Date.now() });
            state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: { ...row, _provider: res.provider } };
            if (state.previewSymbol === sym && state.previewBars.length) {
              const stitched = appendLivePreviewBar(state.previewBars, row, sym);
              if (stitched !== state.previewBars) {
                state.previewBars = stitched;
                previewKlineCache.set(sym, stitched);
              }
            }
            onChange();
          }
        } catch (err) {
          if (ticket !== watchlistGen || controller.signal.aborted) return;
          safeLog('asset_watchlist_quote_failed', { symbol: sym, status: err?.code || 'failed' });
        }
      }
    } finally {
      if (ticket === watchlistGen) {
        state.watchlistLoading = false;
        if (watchlistAbort === controller) watchlistAbort = null;
        onChange();
      }
    }
  }

  async function loadWatchlistExtendedMetrics(
    rawSymbols = [],
    {
      needMarketSnapshot = false,
      needSparkline = false,
      needProfile = false,
      needMargin = false,
      refresh = false,
    } = {},
  ) {
    const symbols = [];
    const stocks = [];
    const seen = new Set();
    for (const raw of rawSymbols || []) {
      const sym = normalizeAssetSymbol(raw);
      if (!sym || isIdentityOnlyIndex(sym) || seen.has(sym)) continue;
      const type = detectAssetType(sym);
      seen.add(sym);
      symbols.push({ sym, type });
      if (type === 'stock' && isCnEquitySymbol(sym)) stocks.push(sym);
    }
    if (!symbols.length) return state.watchlistExtended;

    const mergeExt = (sym, patch) => {
      const prev = state.watchlistExtended[sym] || {};
      state.watchlistExtended = {
        ...state.watchlistExtended,
        [sym]: { ...prev, ...patch },
      };
    };

    const now = Date.now();
    let changed = false;

    // 1. Single cached full-market snapshot brings turnover, volume ratio, 60d/YTD, mcap, PE/PB, limit prices, board.
    if (needMarketSnapshot) {
      try {
        await ensureMarketSnapshot({ refresh });
        for (const sym of stocks) {
          const hit = marketSnapshotMap.get(sym);
          if (!hit) continue;
          mergeExt(sym, {
            turnover_rate_pct: toNum(hit.turnover_rate_pct),
            volume_ratio: toNum(hit.volume_ratio),
            change_5m_pct: toNum(hit.change_5m_pct),
            change_60d_pct: toNum(hit.change_60d_pct),
            change_ytd_pct: toNum(hit.change_ytd_pct),
            float_market_cap: toNum(hit.float_market_cap),
            total_market_cap: toNum(hit.total_market_cap),
            pe_dynamic: toNum(hit.pe_dynamic ?? hit.pe_ttm),
            pb: toNum(hit.pb ?? hit.pb_mrq),
            limit_up_price: toNum(hit.limit_up_price),
            limit_down_price: toNum(hit.limit_down_price),
            board: hit.board || null,
            exchange: hit.exchange || null,
            listing_date: hit.listing_date || null,
            yclose: toNum(hit.yclose ?? hit.prev_close),
          });
          changed = true;
        }
        if (changed) onChange();
      } catch {
        safeLog('watchlist_extended_snapshot_failed');
      }
    }

    // 2. Lazy per-symbol sparklines (recent 20 closes; reuses previewKlineCache, supports stock/etf/fund/index).
    if (needSparkline) {
      for (const { sym, type } of symbols) {
        const cached = extendedSparklineCache.get(sym);
        if (!refresh && cached && Date.now() - cached.ts < 300000) {
          if (!state.watchlistExtended[sym]?.sparkline?.length) {
            mergeExt(sym, { sparkline: cached.points });
            changed = true;
          }
          continue;
        }
        const previewBars = previewKlineCache.get(sym) || cache.get(`${type}:${sym}`)?.klineRows;
        if (!refresh && Array.isArray(previewBars) && previewBars.length >= 2) {
          const pts = previewBars.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
          if (pts.length >= 2) {
            extendedSparklineCache.set(sym, { points: pts, ts: Date.now() });
            mergeExt(sym, { sparkline: pts });
            changed = true;
            continue;
          }
        }
        const key = `spark:${sym}`;
        if (extendedInflight.has(key)) continue;
        extendedInflight.add(key);
        void (async () => {
          try {
            let bars = [];
            if (type === 'index') {
              const res = await callTool(
                'get_index_kline',
                { index: sym, start_date: daysAgoYmd(60), end_date: daysAgoYmd(0) },
                { scope: 'market', refresh: false },
              );
              bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
            } else if (type === 'etf' || type === 'fund') {
              const res = await callTool(
                'get_fund_detail',
                { code: sym.split('.')[0], dataset: 'nav', start_date: daysAgoYmd(60), end_date: daysAgoYmd(0) },
                { scope: 'market', refresh: false },
              );
              bars = res.ok ? normalizeNavRows(res.rows, sym) : [];
            } else if (isOverseasEquitySymbol(sym)) {
              ({ bars } = await readOverseasDaily(sym, daysAgoYmd(60), { refresh: false }));
            } else if (type === 'stock') {
              const args = {
                asset: sym,
                view: 'history',
                start_date: daysAgoYmd(60),
                end_date: daysAgoYmd(1),
                frequency: 'daily',
                adjustment: DEFAULT_KLINE_ADJUSTMENT,
              };
              try {
                const res = await callTool('get_stock_kline', args, { scope: 'market', refresh: false });
                bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
              } catch {
                bars = [];
              }
              if (!bars.length) {
                try {
                  const res = await callTool('get_stock_kline', { asset: sym, view: 'tencent_qfq_recent' }, { scope: 'market', refresh: false });
                  bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
                } catch {
                  bars = [];
                }
              }
              if (!bars.length) {
                const res = await callTool('get_stock_kline', { asset: sym, view: 'sina_recent' }, { scope: 'market', refresh: false });
                bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
              }
            }
            const points = bars.map((r) => toNum(r?.close)).filter((v) => v !== null).slice(-20);
            if (points.length >= 2) {
              extendedSparklineCache.set(sym, { points, ts: Date.now() });
              if (bars.length) {
                const recent =
                  type === 'stock'
                    ? appendLivePreviewBar(
                        bars.slice(-60),
                        state.watchlistQuotes[sym] || marketSnapshotMap?.get(sym) || null,
                        sym,
                      )
                    : bars.slice(-60);
                if (!previewKlineCache.has(sym)) {
                  previewKlineCache.set(sym, recent);
                }
                if (state.previewSymbol === sym && (!Array.isArray(state.previewBars) || state.previewBars.length < 2)) {
                  state.previewBars = recent;
                }
              }
              mergeExt(sym, { sparkline: points });
              notifyExtendedCoalesced();
            }
          } catch {
            safeLog('watchlist_sparkline_failed', { symbol: sym });
          } finally {
            extendedInflight.delete(key);
          }
        })();
      }
      if (changed) onChange();
    }

    // 3. Lazy per-symbol company profile industry (cached 15 min).
    if (needProfile) {
      for (const sym of stocks) {
        const cached = extendedProfileCache.get(sym);
        if (!refresh && cached && Date.now() - cached.ts < 900000) {
          mergeExt(sym, { industry: cached.industry });
          continue;
        }
        const key = `prof:${sym}`;
        if (extendedInflight.has(key)) continue;
        extendedInflight.add(key);
        void callTool('get_stock_profile', { asset: sym, dataset: 'profile' }, { scope: 'market', refresh: false })
          .then((res) => {
            const row = res.ok && Array.isArray(res.rows) ? res.rows[0] : null;
            const industry = String(
              row?.EM2016 || row?.INDUSTRY || row?.industry || row?.sw_industry || row?.sector || '',
            ).trim();
            if (industry) {
              extendedProfileCache.set(sym, { industry, ts: Date.now() });
              mergeExt(sym, { industry });
              notifyExtendedCoalesced();
            }
          })
          .catch(() => {
            safeLog('watchlist_profile_failed', { symbol: sym });
          })
          .finally(() => {
            extendedInflight.delete(key);
          });
      }
    }

    // 4. Lazy per-symbol margin balance (融资余额 / 融券余额, cached 5 min).
    if (needMargin) {
      for (const sym of stocks) {
        const cached = extendedMarginCache.get(sym);
        if (!refresh && cached && Date.now() - cached.ts < 300000) {
          mergeExt(sym, cached.data);
          continue;
        }
        const key = `margin:${sym}`;
        if (extendedInflight.has(key)) continue;
        extendedInflight.add(key);
        void callTool(
          'get_stock_flow_margin',
          { asset: sym, dataset: 'margin_trading', start_date: daysAgoYmd(20), end_date: daysAgoYmd(0) },
          { scope: 'market', refresh: false },
        )
          .then((res) => {
            const rows = res.ok && Array.isArray(res.rows) ? res.rows : [];
            const latest = rows.at(-1);
            if (!latest) return;
            const data = {
              margin_buy_balance: toNum(latest.rzye ?? latest.margin_buy_balance ?? latest.fin_balance),
              margin_sell_balance: toNum(latest.rqye ?? latest.margin_sell_balance ?? latest.sec_balance),
            };
            extendedMarginCache.set(sym, { data, ts: Date.now() });
            mergeExt(sym, data);
            notifyExtendedCoalesced();
          })
          .catch(() => {
            safeLog('watchlist_margin_failed', { symbol: sym });
          })
          .finally(() => {
            extendedInflight.delete(key);
          });
      }
    }

    return state.watchlistExtended;
  }

  async function loadWatchlistPreviewIntel(rawSymbol, tab = 'news', { refresh = false } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol);
    const type = detectAssetType(sym);
    if (!isCnEquitySymbol(sym) || type !== 'stock') return null;

    const mode = ['news', 'announcements', 'fundFlow'].includes(tab) ? tab : 'news';
    const cacheKey = `${sym}:${mode}`;
    const existing = state.watchlistPreviewIntel[sym] || {};
    const updateIntel = (patch) => {
      state.watchlistPreviewIntel = {
        ...state.watchlistPreviewIntel,
        [sym]: { ...(state.watchlistPreviewIntel[sym] || {}), ...patch },
      };
      onChange();
    };

    const cached = previewIntelCache.get(cacheKey);
    if (!refresh && cached && Date.now() - cached.ts < 180000) {
      if (!existing[`${mode}Loaded`]) {
        updateIntel({ [mode]: cached.rows, [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
      }
      return cached.rows;
    }

    // Reuse already-loaded stock detail snapshot if available (zero network request).
    const stockEntry = cache.get(`stock:${sym}`);
    if (!refresh && stockEntry) {
      const reused =
        mode === 'news'
          ? stockEntry.news
          : mode === 'announcements'
            ? stockEntry.announcements
            : stockEntry.fundFlow;
      if (Array.isArray(reused) && reused.length) {
        previewIntelCache.set(cacheKey, { rows: reused, ts: Date.now() });
        updateIntel({ [mode]: reused, [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
        return reused;
      }
    }

    const inflightKey = `previewIntel:${cacheKey}`;
    if (extendedInflight.has(inflightKey)) return null;
    extendedInflight.add(inflightKey);
    updateIntel({ [`${mode}Loading`]: true });

    try {
      let rows = [];
      if (mode === 'news') {
        const res = await callTool('get_financial_news', { asset: sym, limit: 20 }, { scope: 'intel', refresh });
        if (res.ok && Array.isArray(res.rows)) {
          const stockName =
            state.watchlistQuotes[sym]?.name ||
            marketSnapshotMap?.get(sym)?.name ||
            stockEntry?.quote?.name ||
            stockEntry?.profile?.SECURITY_NAME_ABBR ||
            lookupCatalogAsset(sym)?.name ||
            '';
          rows = filterAndRankStockNews(res.rows, { symbol: sym, name: stockName });
        }
      } else if (mode === 'announcements') {
        try {
          const disc = await callTool(
            'search_announcements',
            { asset: sym, view: 'disclosure_list', page: 1 },
            { scope: 'intel', refresh },
          );
          if (disc.ok && Array.isArray(disc.rows) && disc.rows.length) {
            rows = normalizeDisclosureRows(disc.rows, sym);
          }
        } catch {
          rows = [];
        }
        if (!rows.length) {
          const fallback = await callTool(
            'search_announcements',
            { asset: sym, view: 'gangtise', start_date: daysAgoYmd(30), end_date: daysAgoYmd(0), limit: 8 },
            { scope: 'intel', refresh },
          );
          if (fallback.ok && Array.isArray(fallback.rows)) rows = fallback.rows;
        }
      } else if (mode === 'fundFlow') {
        const res = await callTool(
          'get_stock_flow_margin',
          { asset: sym, dataset: 'fund_flow', start_date: daysAgoYmd(25), end_date: daysAgoYmd(0) },
          { scope: 'market', refresh },
        );
        if (res.ok && Array.isArray(res.rows)) rows = res.rows;
      }
      previewIntelCache.set(cacheKey, { rows, ts: Date.now() });
      updateIntel({ [mode]: rows, [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
      return rows;
    } catch {
      safeLog('watchlist_preview_intel_failed', { symbol: sym, mode });
      updateIntel({ [`${mode}Loaded`]: true, [`${mode}Loading`]: false });
      return [];
    } finally {
      extendedInflight.delete(inflightKey);
    }
  }

  async function loadPreviewKline(rawSymbol, explicitType = '') {
    const sym = normalizeAssetSymbol(rawSymbol);
    const type = detectAssetType(sym, explicitType);
    if (!sym || !isSupportedAssetSymbol(sym, type)) return;
    if (previewInflightSym === sym && previewInflightPromise) {
      // A cached selection can change the target while this request is pending.
      const pending = previewInflightPromise;
      if (state.previewSymbol !== sym) {
        state.previewSymbol = sym;
        state.previewBars = [];
        onChange();
      }
      return pending;
    }
    const liveQuoteFor = (targetSym) =>
      state.watchlistQuotes[targetSym] || marketSnapshotMap?.get(targetSym) || null;
    if (isIdentityOnlyIndex(sym)) {
      ++previewGen;
      previewInflightSym = '';
      previewInflightPromise = null;
      const changed = state.previewSymbol !== sym || state.previewBars.length;
      state.previewSymbol = sym;
      state.previewBars = [];
      if (changed) onChange();
      return;
    }
    const cachedPreview = previewKlineCache.get(sym);
    if (cachedPreview?.length) {
      const mergedCached = type === 'stock' && isCnEquitySymbol(sym) ? appendLivePreviewBar(cachedPreview, liveQuoteFor(sym), sym) : cachedPreview;
      if (mergedCached !== cachedPreview) previewKlineCache.set(sym, mergedCached);
      if (state.previewSymbol !== sym || state.previewBars !== mergedCached) {
        state.previewSymbol = sym;
        state.previewBars = mergedCached;
        onChange();
      }
      return;
    }
    const cachedEntry = cache.get(`${type}:${sym}`);
    if (cachedEntry?.klineRows?.length) {
      const baseRecent = cachedEntry.klineRows.slice(-60);
      const recent = type === 'stock' && isCnEquitySymbol(sym) ? appendLivePreviewBar(baseRecent, liveQuoteFor(sym), sym) : baseRecent;
      previewKlineCache.set(sym, recent);
      if (state.previewSymbol !== sym || state.previewBars !== recent) {
        state.previewSymbol = sym;
        state.previewBars = recent;
        onChange();
      }
      return;
    }
    const lastAttempt = previewAttemptTs.get(sym) || 0;
    if (state.previewSymbol === sym && Date.now() - lastAttempt < 15000) {
      return;
    }
    const prevSym = state.previewSymbol;
    const hadBars = state.previewBars.length > 0;
    const ticket = ++previewGen;
    previewInflightSym = sym;
    previewAttemptTs.set(sym, Date.now());
    state.previewSymbol = sym;
    state.previewBars = [];
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const startPreview = daysAgoYmd(400);
    const task = (async () => {
      try {
        let res = { ok: false, rows: [] };
        let bars = [];
        if (type === 'index') {
          res = await callTool('get_index_kline', { index: sym, start_date: startPreview, end_date: today }, { scope: 'market', refresh: false });
          bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
        } else if (type === 'etf' || type === 'fund') {
          res = await callTool('get_fund_detail', { code: sym.split('.')[0], dataset: 'nav', start_date: startPreview, end_date: today }, { scope: 'market', refresh: false });
          bars = res.ok ? normalizeNavRows(res.rows, sym) : [];
        } else if (isOverseasEquitySymbol(sym)) {
          ({ bars } = await readOverseasDaily(sym, startPreview, { refresh: false }));
        } else if (type === 'stock') {
          const previewArgs = {
            asset: sym,
            view: 'history',
            start_date: startPreview,
            end_date: yesterday,
            frequency: 'daily',
            adjustment: DEFAULT_KLINE_ADJUSTMENT,
          };
          try {
            res = await callTool('get_stock_kline', previewArgs, { scope: 'market', refresh: false });
            bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
          } catch {
            bars = [];
          }
          if (!bars.length) {
            try {
              res = await callTool('get_stock_kline', previewArgs, { scope: 'market', refresh: true });
              bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
            } catch {
              bars = [];
            }
          }
          if (!bars.length) {
            try {
              res = await callTool('get_stock_kline', { asset: sym, view: 'tencent_qfq_recent' }, { scope: 'market', refresh: false });
              bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
            } catch {
              bars = [];
            }
          }
          if (!bars.length) {
            res = await callTool('get_stock_kline', { asset: sym, view: 'sina_recent' }, { scope: 'market', refresh: false });
            bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
          }
        }
        if (bars.length) {
          const baseRecent = bars.slice(-60);
          const recent = type === 'stock' && isCnEquitySymbol(sym) ? appendLivePreviewBar(baseRecent, liveQuoteFor(sym), sym) : baseRecent;
          previewKlineCache.set(sym, recent);
          const sparkPoints = recent.map((b) => toNum(b?.close)).filter((v) => v !== null).slice(-20);
          if (sparkPoints.length >= 2) {
            extendedSparklineCache.set(sym, { points: sparkPoints, ts: Date.now() });
            state.watchlistExtended = {
              ...state.watchlistExtended,
              [sym]: { ...(state.watchlistExtended[sym] || {}), sparkline: sparkPoints },
            };
          }
          if (ticket === previewGen && state.previewSymbol === sym) {
            state.previewBars = recent;
            onChange();
          }
        }
      } catch (err) {
        safeLog('asset_preview_kline_failed', { symbol: sym, status: err?.code || 'failed' });
      } finally {
        if (previewInflightSym === sym && previewInflightPromise === task) {
          previewInflightSym = '';
          previewInflightPromise = null;
        }
      }
    })();
    previewInflightPromise = task;
    if (prevSym !== sym || hadBars) {
      onChange();
    }
    return task;
  }

  /** Fetch today's intraday timeshare timeline for the right-side preview mini-chart (stocks & CN indices). */
  async function loadPreviewTimeshare(rawSymbol, { assetType = '', refresh = false } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol);
    if (!sym) return null;
    const type = detectAssetType(sym, assetType || 'stock');
    if (!supportsIntradayFor(sym, type)) return null;
    if (!refresh && previewTsInflightSym === sym && previewTsInflightPromise) {
      return previewTsInflightPromise;
    }
    const cached = previewTimeshareCache.get(sym);
    const liveQ = state.watchlistQuotes?.[sym] || marketSnapshotMap?.get?.(sym) || cache.get(`${type}:${sym}`)?.quote || null;
    const prevCloseRef =
      toNum(liveQ?.yclose ?? liveQ?.prev_close ?? liveQ?.['昨收'])
      ?? toNum(previewKlineCache.get(sym)?.at(-1)?.close)
      ?? toNum(cache.get(`${type}:${sym}`)?.klineRows?.at(-1)?.close);
    if (!refresh && cached?.timeline && Date.now() - cached.ts <= 25000) {
      if (state.previewTimeshareSymbol !== sym || state.previewTimeshareTimeline !== cached.timeline || state.previewTimeshareLoading) {
        state.previewTimeshareSymbol = sym;
        state.previewTimeshareTimeline = cached.timeline;
        state.previewTimeshareLoading = false;
        onChange();
      }
      return cached.timeline;
    }
    const ticket = ++previewTsGen;
    previewTsInflightSym = sym;
    state.previewTimeshareSymbol = sym;
    state.previewTimeshareTimeline = cached?.timeline || null;
    state.previewTimeshareLoading = !cached?.timeline;
    onChange();

    const today = daysAgoYmd(0);
    const isIndex = type === 'index';
    const isEtf = type === 'etf';
    const quoteTool = isIndex ? 'get_index_quote' : isEtf ? 'get_fund_quote' : 'get_stock_quote';
    const klineTool = isIndex ? 'get_index_kline' : isEtf ? 'get_fund_kline' : 'get_stock_kline';
    const quoteArgs = isIndex
      ? { index: sym, begin: `${today} 09:25:00`, end: `${today} 15:00:00` }
      : isEtf
        ? { windcode: sym, begin: `${today} 09:25:00`, end: `${today} 15:00:00` }
        : { assets: [sym], begin: `${today} 09:25:00`, end: `${today} 15:00:00` };
    const klineArgs1m = isIndex
      ? { index: sym, start_date: daysAgoYmd(7), end_date: today, period: '1m' }
      : isEtf
        ? { windcode: sym, start_date: daysAgoYmd(7), end_date: today, period: '1m' }
        : { asset: sym, start_date: daysAgoYmd(7), end_date: today, period: '1m' };
    const task = (async () => {
      try {
        let rows = [];
        try {
          const res = await callTool(quoteTool, quoteArgs, { scope: 'market', refresh, priority: 'high' });
          if (res.ok && res.rows.length) rows = normalizeMinuteBars(res.rows, sym);
        } catch {
          rows = [];
        }
        if (!rows.length && ticket === previewTsGen) {
          const res = await callTool(klineTool, klineArgs1m, { scope: 'market', refresh: false, priority: 'high' });
          if (res.ok && res.rows.length) rows = normalizeMinuteBars(res.rows, sym);
        }
        const timeline = rows.length ? buildIntradayTimeline(rows, { prevClose: prevCloseRef, multiDay: false, days: 1 }) : null;
        if (timeline) previewTimeshareCache.set(sym, { timeline, ts: Date.now() });
        if (ticket === previewTsGen && state.previewTimeshareSymbol === sym) {
          state.previewTimeshareTimeline = timeline || cached?.timeline || null;
          state.previewTimeshareLoading = false;
          onChange();
        }
        return timeline;
      } catch (err) {
        if (ticket === previewTsGen && state.previewTimeshareSymbol === sym) {
          state.previewTimeshareLoading = false;
          onChange();
        }
        safeLog('asset_preview_timeshare_failed', { symbol: sym, status: err?.code || 'failed' });
        return null;
      } finally {
        if (previewTsInflightSym === sym && previewTsInflightPromise === task) {
          previewTsInflightSym = '';
          previewTsInflightPromise = null;
        }
      }
    })();
    previewTsInflightPromise = task;
    return task;
  }

  async function loadOlderKline(rawSymbol, { assetType = state.assetType || 'stock' } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol || state.symbol);
    if (!sym) return false;
    const resolvedType = detectAssetType(sym, assetType);
    const entry = cache.get(`${resolvedType}:${sym}`);
    if (!entry || !entry.klineRows.length) return false;
    if (entry.klineMeta?.olderUnavailable || entry.klineMeta?.olderLoading || entry.klineMeta?.fullHistory) return false;
    const anchor = entry.klineMeta?.loadedStartDate || entry.klineRows[0]?.date || daysAgoYmd(HISTORY_CHUNK_DAYS);
    if (anchor <= EARLIEST_MARKET_DATE) {
      entry.klineMeta = { ...(entry.klineMeta || {}), fullHistory: true, olderLoading: false };
      if (state.symbol === sym) syncSnapshot(entry);
      return false;
    }
    const chunkEnd = shiftYmd(anchor, -1);
    const rawStart = shiftYmd(chunkEnd, -HISTORY_CHUNK_DAYS);
    const chunkStart = rawStart < EARLIEST_MARKET_DATE ? EARLIEST_MARKET_DATE : rawStart;
    if (chunkStart > chunkEnd) {
      entry.klineMeta = { ...(entry.klineMeta || {}), fullHistory: true, olderLoading: false };
      if (state.symbol === sym) syncSnapshot(entry);
      return false;
    }
    const ticket = generation;
    const signal = abortController?.signal;
    const adj = resolvedType === 'stock' && VALID_ADJUSTMENTS.has(entry.klineAdjustment) ? entry.klineAdjustment : 'none';
    entry.klineMeta = { ...(entry.klineMeta || {}), olderLoading: true };
    if (state.symbol === sym) syncSnapshot(entry);
    try {
      let res = { ok: false, rows: [] };
      let incoming = [];
      let displayOnly = false;
      if (resolvedType === 'index') {
        res = await callTool('get_index_kline', { index: sym, start_date: chunkStart, end_date: chunkEnd }, { scope: 'market', refresh: false, signal });
        displayOnly = canDisplayIndexCloses(sym, res, chunkStart, chunkEnd);
        if (!displayOnly && (!res.ok || !res.rows.length) && ticket === generation && !signal?.aborted) {
          res = await callTool('get_index_kline', { index: sym, start_date: chunkStart, end_date: chunkEnd }, { scope: 'market', refresh: true, signal });
        }
        displayOnly = canDisplayIndexCloses(sym, res, chunkStart, chunkEnd);
        incoming = res.ok || displayOnly ? normalizeKlineRows(res.rows, sym) : [];
      } else if (resolvedType === 'etf' || resolvedType === 'fund') {
        const code6 = sym.split('.')[0];
        res = await callTool('get_fund_detail', { code: code6, dataset: 'nav', start_date: chunkStart, end_date: chunkEnd }, { scope: 'market', refresh: false, signal });
        incoming = res.ok ? normalizeNavRows(res.rows, sym) : [];
      } else {
        const olderArgs = {
          asset: sym,
          view: 'history',
          start_date: chunkStart,
          end_date: chunkEnd,
          frequency: 'daily',
          adjustment: adj,
        };
        try {
          res = await callTool('get_stock_kline', olderArgs, { scope: 'market', refresh: false, signal });
        } catch {
          res = { ok: false, rows: [] };
        }
        if ((!res.ok || !res.rows.length) && ticket === generation && !signal?.aborted) {
          res = await callTool('get_stock_kline', olderArgs, { scope: 'market', refresh: true, signal });
        }
        incoming = res.ok ? normalizeKlineRows(res.rows, sym, res.provider) : [];
      }
      if (ticket !== generation || signal?.aborted) {
        entry.klineMeta = { ...(entry.klineMeta || {}), olderLoading: false };
        return false;
      }
      const previousCount = entry.klineRows.length;
      const merged = incoming.length ? mergeKlineBars(entry.klineRows, incoming) : entry.klineRows;
      const added = merged.length - previousCount;
      const reachedEnd = (res.ok && added === 0) || chunkStart <= EARLIEST_MARKET_DATE;
      const nextMeta = {
        ...(entry.klineMeta || {}),
        ...(res.provider ? { provider: res.provider } : {}),
        ...(displayOnly && added > 0 ? { status: 'partial', data_success: false, quality_accepted: false } : {}),
        ...(resolvedType === 'index' && added > 0 ? { historyNotice: indexCloseNotice(sym, merged) } : {}),
        rowCount: merged.length,
        adjustment: adj,
        loadedStartDate: res.ok || displayOnly ? chunkStart : anchor,
        fullHistory: reachedEnd,
        olderLoading: false,
      };
      entry.klineRows = merged;
      entry.klineMeta = nextMeta;
      entry.klineByAdjustment = { ...(entry.klineByAdjustment || {}), [adj]: { rows: merged, meta: nextMeta, degraded: entry.klineDegraded } };
      if (state.symbol === sym) syncSnapshot(entry);
      return res.ok || (displayOnly && added > 0);
    } catch (err) {
      entry.klineMeta = { ...(entry.klineMeta || {}), olderLoading: false };
      safeLog('asset_datahub_older_kline_failed', { symbol: sym, status: err?.code || 'failed' });
      if (state.symbol === sym) syncSnapshot(entry);
      return false;
    }
  }

  async function switchKlineAdjustment(rawSymbol, nextAdjustment, { assetType = state.assetType || 'stock' } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol || state.symbol);
    const adj = VALID_ADJUSTMENTS.has(nextAdjustment) ? nextAdjustment : null;
    if (!sym || !adj || (isOverseasEquitySymbol(sym) && adj !== 'none')) return false;
    const entry = cache.get(`${assetType}:${sym}`);
    if (!entry) return false;
    if (entry.klineAdjustment === adj && entry.klineRows.length) return true;
    const cached = entry.klineByAdjustment?.[adj];
    if (cached?.rows?.length) {
      entry.klineRows = cached.rows;
      entry.klineMeta = cached.meta;
      entry.klineDegraded = Boolean(cached.degraded);
      entry.klineAdjustment = adj;
      if (state.symbol === sym) syncSnapshot(entry);
      return true;
    }
    const ticket = generation;
    const signal = abortController?.signal;
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const startHistory = daysAgoYmd(HISTORY_CHUNK_DAYS);
    try {
      const historyArgs = {
        asset: sym,
        view: 'history',
        start_date: startHistory,
        end_date: yesterday,
        frequency: 'daily',
        adjustment: adj,
      };
      let res = { ok: false, rows: [] };
      let bars = [];
      try {
        res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh: false, signal });
        bars = res.ok ? normalizeKlineRows(res.rows, sym, res.provider) : [];
      } catch (firstErr) {
        if (signal?.aborted) throw firstErr;
        bars = [];
      }
      if (!bars.length && ticket === generation && !signal?.aborted) {
        res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh: true, signal });
        bars = res.ok ? normalizeKlineRows(res.rows, sym, res.provider) : [];
      }
      if (ticket !== generation || signal?.aborted || !bars.length) return false;
      const meta = {
        provider: res.provider,
        asOf: res.asOf || bars.at(-1)?.date || today,
        status: res.status,
        rowCount: bars.length,
        degraded: false,
        adjustment: adj,
        loadedStartDate: startHistory,
        fullHistory: false,
        olderLoading: false,
      };
      entry.klineRows = bars;
      entry.klineDegraded = false;
      entry.klineAdjustment = adj;
      entry.klineMeta = meta;
      entry.klineByAdjustment = { ...(entry.klineByAdjustment || {}), [adj]: { rows: bars, meta, degraded: false } };
      delete entry.errors.kline;
      if (state.symbol === sym) syncSnapshot(entry);
      if (MINUTE_BAR_PERIODS.has(entry.activePeriod)) {
        void switchPeriod(sym, entry.activePeriod, { assetType, refresh: false });
      }
      return true;
    } catch (err) {
      safeLog('asset_datahub_switch_adjustment_failed', { symbol: sym, adjustment: adj, status: err?.code || 'failed' });
      return false;
    }
  }

  let periodReqSerial = 0;

  /**
   * Switch active chart period for a stock (`timeshare` / `multiday` / `1m`..`120m` / `day` / `week` / `month`).
   * Daily/weekly/monthly reuse `entry.klineRows`; intraday & minute bars fetch on demand and cache per period+adjustment.
   */
  async function switchPeriod(rawSymbol, nextPeriod, { assetType = state.assetType || 'stock', refresh = false, days = null, background = false } = {}) {
    const sym = normalizeAssetSymbol(rawSymbol || state.symbol);
    let period = String(nextPeriod || 'day').trim();
    let multidayDays = days !== null && days !== undefined ? Math.round(Number(days)) : null;
    const multiMatch = /^multiday-(\d+)$/.exec(period);
    if (multiMatch) {
      multidayDays = Number(multiMatch[1]);
      period = multidayDays <= 1 ? 'timeshare' : 'multiday';
    }
    if (!sym) return false;
    const entry = cache.get(`${assetType}:${sym}`);
    if (!entry) return false;

    if (['day', 'week', 'month'].includes(period)) {
      entry.activePeriod = period;
      entry.intradayLoading = false;
      entry.intradayError = '';
      entry.activeMinuteRows = [];
      entry.activeTimeshareTimeline = null;
      if (state.symbol === sym) syncSnapshot(entry);
      return true;
    }

    if (!supportsIntradayFor(sym, assetType) || !INTRADAY_PERIODS.includes(period)) return false;
    const isIndex = assetType === 'index';
    const isEtf = assetType === 'etf';

    if (period === 'multiday') {
      entry.multidayCount = Math.max(2, Math.min(10, multidayDays || (entry.multidayCount >= 2 ? entry.multidayCount : 5)));
    } else if (multiMatch && multidayDays === 1) {
      entry.multidayCount = 1;
    }
    const resolvedDays = period === 'multiday' ? entry.multidayCount : 1;

    const adj = entry.klineAdjustment || DEFAULT_KLINE_ADJUSTMENT;
    const cacheKey = MINUTE_BAR_PERIODS.has(period) ? `${period}:${adj}` : period;
    const cached = entry.intradayByPeriod?.[cacheKey];
    const cacheTtlMs = period === 'timeshare' ? 12000 : period === 'multiday' || period === '1m' ? 30000 : 60000;
    const prevCloseRef =
      toNum(entry.quote?.yclose ?? entry.quote?.prev_close ?? entry.quote?.['昨收']) ??
      toNum(entry.klineRows?.at(-1)?.close);

    entry.activePeriod = period;
    entry.intradayError = '';

    if (!refresh && cached?.rows?.length && Date.now() - cached.ts <= cacheTtlMs) {
      entry.intradayLoading = false;
      if (period === 'timeshare' || period === 'multiday') {
        entry.activeMinuteRows = [];
        entry.activeTimeshareTimeline = buildIntradayTimeline(cached.rows, {
          prevClose: prevCloseRef,
          multiDay: period === 'multiday',
          days: resolvedDays,
        });
      } else {
        entry.activeMinuteRows = cached.rows;
        entry.activeTimeshareTimeline = null;
      }
      if (state.symbol === sym) syncSnapshot(entry);
      return true;
    }

    if (background && (entry.intradayLoading || marketLaneActive || marketQueueHigh.length > 0)) {
      return false;
    }

    // Show cached bars immediately while silently refreshing in background; otherwise show loading status
    if (cached?.rows?.length) {
      if (period === 'timeshare' || period === 'multiday') {
        entry.activeMinuteRows = [];
        entry.activeTimeshareTimeline = buildIntradayTimeline(cached.rows, {
          prevClose: prevCloseRef,
          multiDay: period === 'multiday',
          days: resolvedDays,
        });
      } else {
        entry.activeMinuteRows = cached.rows;
        entry.activeTimeshareTimeline = null;
      }
    }
    if (!background) {
      entry.intradayLoading = !cached?.rows?.length;
      if (state.symbol === sym) syncSnapshot(entry);
    }

    const reqId = background ? periodReqSerial : ++periodReqSerial;
    const ticket = generation;
    const signal = abortController?.signal;
    const today = daysAgoYmd(0);
    const callOpts = { scope: 'market', refresh, signal, priority: background ? 'low' : 'high', skipIfBusy: background };

    try {
      let rows = [];
      let provider = 'tinysoft';
      let lastBusy = false;
      const quoteTool = isIndex ? 'get_index_quote' : isEtf ? 'get_fund_quote' : 'get_stock_quote';
      const klineTool = isIndex ? 'get_index_kline' : isEtf ? 'get_fund_kline' : 'get_stock_kline';
      if (period === 'timeshare') {
        try {
          const res = await callTool(
            quoteTool,
            isIndex
              ? { index: sym, begin: `${today} 09:25:00`, end: `${today} 15:00:00` }
              : isEtf
                ? { windcode: sym, begin: `${today} 09:25:00`, end: `${today} 15:00:00` }
                : { assets: [sym], begin: `${today} 09:25:00`, end: `${today} 15:00:00` },
            callOpts,
          );
          if (res.skipped) return false;
          if (isProviderBusyResult(res)) lastBusy = true;
          if (res.ok && res.rows.length) {
            rows = normalizeMinuteBars(res.rows, sym);
            provider = res.provider || provider;
            lastBusy = false;
          }
        } catch (err) {
          if (signal?.aborted) throw err;
        }
        // Fallback on weekends / pre-open / holidays: fetch recent 1m bars and display latest trading day
        if (!rows.length && !background && ticket === generation && !signal?.aborted) {
          const res = await callTool(
            klineTool,
            isIndex
              ? { index: sym, start_date: daysAgoYmd(7), end_date: today, period: '1m' }
              : isEtf
                ? { windcode: sym, start_date: daysAgoYmd(7), end_date: today, period: '1m' }
                : { asset: sym, start_date: daysAgoYmd(7), end_date: today, period: '1m' },
            { scope: 'market', refresh: false, signal, priority: 'high' },
          );
          if (isProviderBusyResult(res)) lastBusy = true;
          if (res.ok && res.rows.length) {
            rows = normalizeMinuteBars(res.rows, sym);
            provider = res.provider || provider;
            lastBusy = false;
          }
        }
      } else if (period === 'multiday') {
        // Fetch ~22 calendar days once (~14+ trading days) so switching 2日..10日 is instant from memory cache.
        const res = await callTool(
          klineTool,
          isIndex
            ? { index: sym, start_date: daysAgoYmd(22), end_date: today, period: '1m' }
            : isEtf
              ? { windcode: sym, start_date: daysAgoYmd(22), end_date: today, period: '1m' }
              : { asset: sym, start_date: daysAgoYmd(22), end_date: today, period: '1m' },
          callOpts,
        );
        if (res.skipped) return false;
        if (isProviderBusyResult(res)) lastBusy = true;
        if (res.ok && res.rows.length) {
          rows = normalizeMinuteBars(res.rows, sym);
          provider = res.provider || provider;
          lastBusy = false;
        }
      } else {
        const lookback = MINUTE_LOOKBACK_DAYS[period] || 30;
        const res = await callTool(
          klineTool,
          isIndex
            ? { index: sym, start_date: daysAgoYmd(lookback), end_date: today, period }
            : isEtf
              ? { windcode: sym, start_date: daysAgoYmd(lookback), end_date: today, period }
              : {
                  asset: sym,
                  start_date: daysAgoYmd(lookback),
                  end_date: today,
                  period,
                  ...(adj !== 'none' ? { adjustment: adj } : {}),
                },
          callOpts,
        );
        if (res.skipped) return false;
        if (isProviderBusyResult(res)) lastBusy = true;
        if (res.ok && res.rows.length) {
          rows = normalizeMinuteBars(res.rows, sym);
          provider = res.provider || provider;
          lastBusy = false;
        }
      }

      if (reqId !== periodReqSerial || ticket !== generation || signal?.aborted) return false;
      if (entry.activePeriod !== period) return false;

      if (!background) entry.intradayLoading = false;
      if (rows.length) {
        entry.intradayByPeriod = {
          ...(entry.intradayByPeriod || {}),
          [cacheKey]: { rows, provider, ts: Date.now() },
        };
        if (period === 'timeshare' || period === 'multiday') {
          entry.activeMinuteRows = [];
          entry.activeTimeshareTimeline = buildIntradayTimeline(rows, {
            prevClose: prevCloseRef,
            multiDay: period === 'multiday',
            days: resolvedDays,
          });
        } else {
          entry.activeMinuteRows = rows;
          entry.activeTimeshareTimeline = null;
        }
        entry.intradayError = '';
      } else if (!cached?.rows?.length) {
        entry.intradayError = lastBusy ? '行情通道繁忙，点击当前周期重试' : '暂无该周期分钟行情数据';
      }
      if (state.symbol === sym) syncSnapshot(entry);
      return rows.length > 0;
    } catch (err) {
      if (!background && reqId === periodReqSerial && ticket === generation && entry.activePeriod === period) {
        entry.intradayLoading = false;
        if (!cached?.rows?.length) entry.intradayError = err?.message || '分钟行情读取失败';
        if (state.symbol === sym) syncSnapshot(entry);
      }
      safeLog('asset_datahub_intraday_failed', { symbol: sym, period, status: err?.code || 'failed' });
      return false;
    }
  }

  /** Silently refresh active intraday/minute view during live trading sessions. */
  async function refreshActiveIntraday() {
    if (!state.symbol || !supportsIntradayFor(state.symbol, state.assetType)) return false;
    const entry = cache.get(`${state.assetType}:${state.symbol}`);
    if (!entry || !INTRADAY_PERIODS.includes(entry.activePeriod)) return false;
    return switchPeriod(state.symbol, entry.activePeriod, { assetType: state.assetType, refresh: true, background: true });
  }

  const SUPPORTED_TOPICS = new Set([
    ...['income_statement', 'balance_sheet', 'cash_flow', 'indicators'].flatMap(dataset =>
      ['annual', 'quarter'].map(period => `statement:${dataset}:${period}`)),
    'overview',
    'financials',
    'capital',
    'holders',
    'news',
    'announcements',
    'materials',
    'research',
    'holdings',
    'distributions',
  ]);

  /** Load an additional DataHub topic for the active (or specified) symbol without aborting sibling loads. */
  async function loadTopicByName(topic, { symbol = '', assetType = '', refresh = false } = {}) {
    const topicName = String(topic || '').trim();
    if (!SUPPORTED_TOPICS.has(topicName)) return state.data;
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = detectAssetType(sym, assetType || state.assetType || 'stock');
    if (!sym || !isSupportedAssetSymbol(sym, type)) return state.data;

    if (topicName.startsWith('statement:') && !isOverseasEquitySymbol(sym)) return state.data;
    const entry = getOrCreateCache(sym, type);
    if (!refresh && entry.loadedTopics[topicName]) {
      return state.data;
    }

    const inflightKey = `${type}:${sym}:${topicName}`;
    if (!refresh && topicInflight.has(inflightKey)) {
      return topicInflight.get(inflightKey);
    }

    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;

    const promise = (async () => {
      try {
        await loadTopic(entry, topicName, { refresh, signal, ticket });
      } finally {
        if (topicInflight.get(inflightKey) === promise) {
          topicInflight.delete(inflightKey);
        }
      }
      return state.data;
    })();

    topicInflight.set(inflightKey, promise);
    return promise;
  }

  async function loadMoreAnnouncements({ symbol = '', assetType = '' } = {}) {
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = String(assetType || state.assetType || 'stock');
    if (!sym || !isCnEquitySymbol(sym)) return false;
    const entry = getOrCreateCache(sym, type);
    if (entry.announcementsLoadingMore || !entry.announcementsHasMore) return false;
    const nextPage = Math.max(2, (entry.announcementsPage || 1) + 1);
    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;
    entry.announcementsLoadingMore = true;
    syncSnapshot(entry);
    try {
      const disc = await callTool(
        'search_announcements',
        { asset: sym, view: 'disclosure_list', page: nextPage },
        { scope: 'intel', refresh: false, signal },
      );
      if (ticket !== generation || signal?.aborted) return false;
      if (disc.ok && disc.rows.length) {
        const normalized = normalizeDisclosureRows(disc.rows, sym);
        const before = entry.announcements.length;
        entry.announcements = mergeUniqueAnnouncements(entry.announcements, normalized);
        entry.announcementsPage = nextPage;
        entry.announcementsHasMore = disc.rows.length >= 15 && entry.announcements.length > before;
        delete entry.errors.announcements;
        return true;
      }
      entry.announcementsHasMore = false;
      return false;
    } catch (err) {
      safeLog('asset_datahub_tool_failed', { tool: 'search_announcements', status: err?.code || 'failed' });
      return false;
    } finally {
      entry.announcementsLoadingMore = false;
      if (ticket === generation) syncSnapshot(entry);
    }
  }

  async function loadMoreMargin({ symbol = '', assetType = '' } = {}) {
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = String(assetType || state.assetType || 'stock');
    if (!sym || !isCnEquitySymbol(sym)) return false;
    const entry = getOrCreateCache(sym, type);
    if (entry.marginLoadingMore) return false;
    const loadedDays = Math.max(58, entry.marginDaysLoaded || 58);
    if (loadedDays >= 365) return false;
    const nextStart = daysAgoYmd(loadedDays + 58);
    const nextEnd = daysAgoYmd(loadedDays + 1);
    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;
    entry.marginLoadingMore = true;
    syncSnapshot(entry);
    try {
      const res = await callTool(
        'get_stock_flow_margin',
        { asset: sym, dataset: 'margin_trading', start_date: nextStart, end_date: nextEnd },
        { scope: 'market', refresh: false, signal },
      );
      if (ticket !== generation || signal?.aborted) return false;
      entry.marginDaysLoaded = loadedDays + 58;
      if (res.ok && res.rows.length) {
        entry.margin = mergeUniqueMarginRows(entry.margin, res.rows);
        delete entry.errors.margin;
        return true;
      }
      return false;
    } catch (err) {
      safeLog('asset_datahub_tool_failed', { tool: 'get_stock_flow_margin', status: err?.code || 'failed' });
      return false;
    } finally {
      entry.marginLoadingMore = false;
      if (ticket === generation) syncSnapshot(entry);
    }
  }

  async function loadMoreResearch({ symbol = '', assetType = '' } = {}) {
    const sym = normalizeAssetSymbol(symbol || state.symbol);
    const type = String(assetType || state.assetType || 'stock');
    if (!sym || !isCnEquitySymbol(sym)) return false;
    const entry = getOrCreateCache(sym, type);
    if (entry.researchLoadingMore) return false;
    const loadedDays = Math.max(30, entry.researchDaysLoaded || 30);
    if (loadedDays >= 360) return false;
    const nextStart = daysAgoYmd(loadedDays + 29);
    const nextEnd = daysAgoYmd(loadedDays);
    if (!abortController || abortController.signal.aborted) {
      abortController = new AbortController();
    }
    const signal = abortController.signal;
    const ticket = generation;
    entry.researchLoadingMore = true;
    syncSnapshot(entry);
    try {
      let res = { ok: false, rows: [] };
      try {
        res = await callTool(
          'search_research_reports',
          { asset: sym, start_date: nextStart, end_date: nextEnd, limit: 30 },
          { scope: 'intel', refresh: false, signal },
        );
      } catch (firstErr) {
        if (signal?.aborted) throw firstErr;
      }
      if ((!res.ok || !res.rows.length) && ticket === generation && !signal?.aborted) {
        res = await callTool(
          'search_research_reports',
          { asset: sym, source: 'gangtise', start_date: nextStart, end_date: nextEnd, limit: 30 },
          { scope: 'intel', refresh: false, signal },
        );
      }
      if (ticket !== generation || signal?.aborted) return false;
      entry.researchDaysLoaded = loadedDays + 30;
      if (res.ok && res.rows.length) {
        entry.research = mergeUniqueResearch(entry.research, res.rows);
        entry.researchMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
        delete entry.errors.research;
        return true;
      }
      return false;
    } catch (err) {
      safeLog('asset_datahub_tool_failed', { tool: 'search_research_reports', status: err?.code || 'failed' });
      return false;
    } finally {
      entry.researchLoadingMore = false;
      if (ticket === generation) syncSnapshot(entry);
    }
  }

  const singleQuoteInflight = new Set();

  /** Silently refresh a single A-share stock quote (used by 5s live intraday polling). */
  async function refreshSingleLiveQuote(rawSymbol) {
    const sym = normalizeAssetSymbol(rawSymbol);
    if (!isCnEquitySymbol(sym) || detectAssetType(sym) !== 'stock') return null;
    if (singleQuoteInflight.has(sym)) return null;
    singleQuoteInflight.add(sym);
    try {
      const res = await callTool('get_stock_quote', { assets: [sym] }, { scope: 'market', refresh: true, priority: 'low', skipIfBusy: true });
      if (!res.ok || !res.rows.length) return null;
      const merged = normalizeLiveQuotePatch(res.rows[0], state.watchlistQuotes[sym] || {}, res.provider || 'tinysoft');
      watchlistQuoteCache.set(sym, { row: merged, provider: res.provider, ts: Date.now() });
      state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: merged };
      if (state.previewSymbol === sym && state.previewBars.length) {
        const stitched = appendLivePreviewBar(state.previewBars, merged, sym);
        if (stitched !== state.previewBars) {
          state.previewBars = stitched;
          previewKlineCache.set(sym, stitched);
        }
      }
      const stockEntry = cache.get(`stock:${sym}`);
      if (stockEntry) {
        stockEntry.quote = normalizeLiveQuotePatch(res.rows[0], stockEntry.quote || {}, res.provider || 'tinysoft');
        stockEntry.quoteMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
        if (state.symbol === sym && state.assetType === 'stock') {
          if (sym.endsWith('.SH') || sym.endsWith('.SZ')) {
            callTool('get_stock_quote', { assets: [sym], view: 'sina_source' }, { scope: 'market', refresh: true })
              .then((obRes) => {
                const parsed = obRes?.ok && obRes.rows?.length ? parseSinaFiveLevelOrderBook(obRes.rows[0]?.text || '') : null;
                if (parsed && state.symbol === sym && state.assetType === 'stock') {
                  stockEntry.orderBook = parsed;
                  syncSnapshot(stockEntry);
                }
              })
              .catch(() => {});
          }
          syncSnapshot(stockEntry);
          return merged;
        }
      }
      onChange();
      return merged;
    } catch {
      return null;
    } finally {
      singleQuoteInflight.delete(sym);
    }
  }

  /**
   * Silently refresh all 5,500+ A-share market snapshot quotes in a single call
   * (used by 15s live intraday polling for Watchlist & Stock Boards).
   */
  async function refreshLiveMarketSnapshot() {
    const snap = await ensureMarketSnapshot({ refresh: true });
    if (!snap || !snap.size) return snap;
    let changedQuotes = false;
    let changedExt = false;
    const nextQuotes = { ...state.watchlistQuotes };
    const nextExt = { ...state.watchlistExtended };
    const todayStr = daysAgoYmd(0);

    for (const sym of Object.keys(nextQuotes)) {
      if (detectAssetType(sym) !== 'stock') continue;
      const hit = snap.get(sym);
      if (!hit) continue;
      const patched = normalizeLiveQuotePatch(
        { ...hit, date: todayStr, '时间': todayStr },
        nextQuotes[sym],
        'eastmoney_market',
      );
      nextQuotes[sym] = patched;
      watchlistQuoteCache.set(sym, { row: patched, provider: 'eastmoney_market', ts: Date.now() });
      changedQuotes = true;
    }

    for (const sym of Object.keys(nextExt)) {
      if (detectAssetType(sym) !== 'stock') continue;
      const hit = snap.get(sym);
      if (!hit) continue;
      nextExt[sym] = {
        ...nextExt[sym],
        turnover_rate_pct: toNum(hit.turnover_rate_pct) ?? nextExt[sym].turnover_rate_pct,
        volume_ratio: toNum(hit.volume_ratio) ?? nextExt[sym].volume_ratio,
        change_5m_pct: toNum(hit.change_5m_pct) ?? nextExt[sym].change_5m_pct,
        change_60d_pct: toNum(hit.change_60d_pct) ?? nextExt[sym].change_60d_pct,
        change_ytd_pct: toNum(hit.change_ytd_pct) ?? nextExt[sym].change_ytd_pct,
        pe_dynamic: toNum(hit.pe_dynamic) ?? nextExt[sym].pe_dynamic,
        pb: toNum(hit.pb) ?? nextExt[sym].pb,
        float_market_cap: toNum(hit.float_market_cap) ?? nextExt[sym].float_market_cap,
        total_market_cap: toNum(hit.total_market_cap) ?? nextExt[sym].total_market_cap,
      };
      changedExt = true;
    }

    if (changedQuotes) state.watchlistQuotes = nextQuotes;
    if (changedExt) state.watchlistExtended = nextExt;
    if (state.previewSymbol && state.previewBars.length && snap.has(state.previewSymbol)) {
      const hit = snap.get(state.previewSymbol);
      const stitched = appendLivePreviewBar(
        state.previewBars,
        normalizeLiveQuotePatch({ ...hit, date: todayStr, '时间': todayStr }, state.watchlistQuotes[state.previewSymbol] || {}),
        state.previewSymbol,
      );
      if (stitched !== state.previewBars) {
        state.previewBars = stitched;
        previewKlineCache.set(state.previewSymbol, stitched);
        changedQuotes = true;
      }
    }
    if (state.benchmarkSymbol && state.benchmarkBars.length && snap.has(state.benchmarkSymbol)) {
      const hit = snap.get(state.benchmarkSymbol);
      const stitched = appendLivePreviewBar(
        state.benchmarkBars,
        normalizeLiveQuotePatch({ ...hit, date: todayStr, '时间': todayStr }, state.watchlistQuotes[state.benchmarkSymbol] || {}),
        state.benchmarkSymbol,
      );
      if (stitched !== state.benchmarkBars) {
        state.benchmarkBars = stitched;
        const prevCache = benchmarkKlineCache.get(state.benchmarkSymbol);
        if (prevCache) benchmarkKlineCache.set(state.benchmarkSymbol, { ...prevCache, bars: stitched });
        changedQuotes = true;
      }
    }
    if (changedQuotes || changedExt) onChange();
    return snap;
  }

  async function setBenchmarkOverlay(rawSymbol = '', customLabel = '') {
    const sym = normalizeAssetSymbol(rawSymbol);
    const ticket = ++benchmarkGen;
    if (!sym) {
      if (state.benchmarkSymbol || state.benchmarkBars.length || state.benchmarkLoading || state.benchmarkError) {
        state.benchmarkSymbol = '';
        state.benchmarkName = '';
        state.benchmarkBars = [];
        state.benchmarkLoading = false;
        state.benchmarkError = '';
        onChange();
      }
      return true;
    }
    const preset = BENCHMARK_OVERLAY_PRESETS.find((p) => p.symbol === sym);
    const cleanCustom = cleanSecurityName(customLabel);
    const label = cleanCustom || preset?.label || lookupCatalogAsset(sym)?.name || sym;
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const defaultStart = daysAgoYmd(HISTORY_CHUNK_DAYS);
    const activeEarliest = String(state.data?.klineRows?.[0]?.date || '').slice(0, 10);
    const start = /^\d{4}-\d{2}-\d{2}$/.test(activeEarliest) && activeEarliest < defaultStart
      ? activeEarliest
      : defaultStart;
    if (isIdentityOnlyIndex(sym)) {
      state.benchmarkSymbol = sym;
      state.benchmarkName = label;
      state.benchmarkBars = [];
      state.benchmarkLoading = false;
      state.benchmarkError = '仅有指数目录，暂无已核验的行情';
      onChange();
      return false;
    }
    const cached = benchmarkKlineCache.get(sym);
    if (cached?.bars?.length && Date.now() - cached.ts <= 300000 && (!cached.startDate || cached.startDate <= start)) {
      state.benchmarkSymbol = sym;
      state.benchmarkName = label;
      state.benchmarkBars = cached.bars;
      state.benchmarkLoading = false;
      state.benchmarkError = '';
      onChange();
      return true;
    }
    state.benchmarkSymbol = sym;
    state.benchmarkName = label;
    state.benchmarkBars = cached?.bars || [];
    state.benchmarkLoading = true;
    state.benchmarkError = '';
    onChange();
    try {
      const assetType = detectAssetType(sym);
      let bars = [];
      let lastErr = '';
      const runFetch = async (tool, args, normalizer = normalizeKlineRows, allowRefreshRetry = true) => {
        try {
          const res = await callTool(tool, args, { scope: 'market', refresh: false, priority: 'high' });
          let rows = res.ok ? normalizer(res.rows, sym) : [];
          if (!rows.length && allowRefreshRetry && ticket === benchmarkGen) {
            const retryRes = await callTool(tool, args, { scope: 'market', refresh: true, priority: 'high' });
            rows = retryRes.ok ? normalizer(retryRes.rows, sym) : [];
            if (!rows.length && retryRes.limitation) lastErr = String(retryRes.limitation);
          } else if (!rows.length && res.limitation) {
            lastErr = String(res.limitation);
          }
          return rows;
        } catch (err) {
          lastErr = err?.message || err?.code || 'failed';
          return [];
        }
      };
      if (assetType === 'index') {
        bars = await runFetch('get_index_kline', { index: sym, start_date: start, end_date: today });
      } else if (isCnEtfSymbol(sym)) {
        bars = await runFetch('get_fund_kline', { windcode: sym, start_date: start, end_date: today, period: 'day' });
      } else if (assetType === 'fund') {
        bars = await runFetch(
          'get_fund_detail',
          { code: sym.split('.')[0], dataset: 'nav', start_date: start, end_date: today },
          normalizeNavRows,
        );
      } else if (assetType === 'bond') {
        bars = await runFetch('get_bond_market_data', { asset: sym, start_date: start, end_date: today });
      } else if (isOverseasEquitySymbol(sym)) {
        bars = await runFetch('get_stock_kline', overseasDailyArgs(sym, start));
      } else {
        // Stock history view requires end_date <= yesterday (StockKline schema rejects today).
        bars = await runFetch('get_stock_kline', {
          asset: sym,
          view: 'history',
          start_date: start,
          end_date: yesterday,
          frequency: 'daily',
          adjustment: 'qfq',
        });
        if (!bars.length && ticket === benchmarkGen) {
          bars = await runFetch('get_stock_kline', { asset: sym, view: 'tencent_qfq_recent' }, normalizeKlineRows, false);
        }
        if (!bars.length && ticket === benchmarkGen) {
          bars = await runFetch('get_stock_kline', { asset: sym, view: 'sina_recent' }, normalizeKlineRows, false);
        }
      }
      if (ticket !== benchmarkGen) return false;
      if (bars.length) {
        const liveHit = marketSnapshotMap.get(sym) || state.watchlistQuotes[sym];
        // Overseas watchlist quotes may be prior closes, never intraday ticks.
        if (liveHit && !isOverseasEquitySymbol(sym) && !isDirectoryIndex(sym) && !GLOBAL_INDEX_SET.has(sym)) {
          bars = appendLivePreviewBar(
            bars,
            normalizeLiveQuotePatch({ ...liveHit, date: today, '时间': today }, state.watchlistQuotes[sym] || {}),
            sym,
          );
        }
        benchmarkKlineCache.set(sym, { bars, ts: Date.now(), startDate: start });
        state.benchmarkBars = bars;
        state.benchmarkError = '';
      } else {
        state.benchmarkBars = [];
        state.benchmarkError = lastErr || '暂无可叠加日线数据';
      }
      state.benchmarkLoading = false;
      onChange();
      return bars.length > 0;
    } catch (err) {
      if (ticket === benchmarkGen) {
        state.benchmarkBars = [];
        state.benchmarkError = err?.message || '叠加数据加载失败';
        state.benchmarkLoading = false;
        onChange();
      }
      safeLog('asset_benchmark_overlay_failed', { symbol: sym, status: err?.code || 'failed' });
      return false;
    }
  }

  return {
    state,
    activate,
    setBenchmarkOverlay,
    loadTopic: loadTopicByName,
    loadMoreAnnouncements,
    loadMoreMargin,
    loadMoreResearch,
    loadWatchlistQuotes,
    loadWatchlistExtendedMetrics,
    loadWatchlistPreviewIntel,
    loadPredefinedBoardCatalog,
    loadPredefinedBoardMembers,
    getMarketSegmentStats,
    getMarketSnapshotMap: () => marketSnapshotMap,
    refreshSingleLiveQuote,
    refreshLiveMarketSnapshot,
    loadPreviewKline,
    loadPreviewTimeshare,
    loadOlderKline,
    switchKlineAdjustment,
    switchPeriod,
    refreshActiveIntraday,
    cancel,
    clearActive() {
      generation += 1;
      abortController?.abort();
      abortController = null;
      topicInflight.clear();
      state.loading = false;
      state.topicLoading = false;
      state.symbol = '';
      state.assetType = 'stock';
      state.activeTopic = 'overview';
      state.error = null;
      state.topicError = null;
      state.data = createEmptySnapshot('', 'stock');
    },
    clearCache() {
      cache.clear();
      topicInflight.clear();
      watchlistQuoteCache.clear();
      previewKlineCache.clear();
      previewTimeshareCache.clear();
      previewAttemptTs.clear();
      previewGen += 1;
      previewTsGen += 1;
      previewInflightSym = '';
      previewInflightPromise = null;
      previewTsInflightSym = '';
      previewTsInflightPromise = null;
      state.watchlistQuotes = {};
      state.watchlistExtended = {};
      state.watchlistPreviewIntel = {};
      marketSnapshotMap.clear();
      marketSnapshotTs = 0;
      boardCatalogCache.clear();
      boardCatalogInflight.clear();
      boardMembersCache.clear();
      boardMembersInflight.clear();
      extendedSparklineCache.clear();
      extendedProfileCache.clear();
      extendedMarginCache.clear();
      previewIntelCache.clear();
      state.previewSymbol = '';
      state.previewBars = [];
      state.previewTimeshareSymbol = '';
      state.previewTimeshareTimeline = null;
      state.previewTimeshareLoading = false;
      benchmarkKlineCache.clear();
      state.benchmarkSymbol = '';
      state.benchmarkName = '';
      state.benchmarkBars = [];
      state.benchmarkLoading = false;
      state.benchmarkError = '';
    },
  };
}
