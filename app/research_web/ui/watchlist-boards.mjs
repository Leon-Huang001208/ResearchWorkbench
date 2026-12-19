/**
 * Predefined Index / Industry / Theme Boards Subpage (`自选 | 指数板块 | 搜索`).
 *
 * Runtime progressive module (works directly without `build-ui` and without mutating React fibers):
 * - Injects an "指数板块" tab (`#/assets?tab=boards`) into `.asset-subnav-links` right between "自选" and "搜索"
 * - On "自选" (`#/assets`): keeps React's custom watchlist sidebar, table, and preview 100% pure and uncluttered
 * - On "指数板块" (`#/assets?tab=boards`): dedicates the full left sidebar to browsing all 1,000+ real boards:
 *     - 4 segments: 常用 (pinned) | 指数 (16 core indices & market boards) | 行业 (496) | 主题 (567)
 *     - Built-in live sidebar search + sort toggle (涨跌幅 / 成交额) + hover pin/unpin (★/☆)
 * - Displays all constituent stocks in the center Wind-grade table sharing column config, sticky freeze,
 *   sorting, TSV copy, single-stock "★ 加入自选", "存为自选", and right-side 4-module live preview.
 */

import { escapeHTML as e } from './markdown.mjs';
import { icon } from './icons.mjs';
import {
  BUILTIN_COLUMN_MAP,
  INDICATOR_BY_ID,
  buildSparklineSVG,
  formatExtendedValue,
} from './watchlist-columns.mjs';
import { buildHorizontalCandleHTML } from './watchlist-preview.mjs';

export const CURATED_INDEX_BOARDS = Object.freeze([
  { id: 'BK0500', board_id: 'BK0500', name: '沪深300', kind: 'concept', category: 'index', badge: '指数', desc: '沪深核心 300 蓝筹样本' },
  { id: 'BK0701', board_id: 'BK0701', name: '中证500', kind: 'concept', category: 'index', badge: '指数', desc: '中盘成长 500 样本' },
  { id: 'BK0611', board_id: 'BK0611', name: '上证50', kind: 'concept', category: 'index', badge: '指数', desc: '上交所核心 50 龙头' },
  { id: 'BK0743', board_id: 'BK0743', name: '深证100', kind: 'concept', category: 'index', badge: '指数', desc: '深市核心 100 龙头' },
  { id: 'BK0612', board_id: 'BK0612', name: '上证180', kind: 'concept', category: 'index', badge: '指数', desc: '沪市代表性 180 样本' },
  { id: 'BK0705', board_id: 'BK0705', name: '上证380', kind: 'concept', category: 'index', badge: '指数', desc: '沪市新兴中盘 380 样本' },
  { id: 'BK0568', board_id: 'BK0568', name: '深成500', kind: 'concept', category: 'index', badge: '指数', desc: '深证成指 500 样本' },
  { id: 'BK0742', board_id: 'BK0742', name: '创业板综', kind: 'concept', category: 'index', badge: '指数', desc: '创业板综合全样本' },
  { id: 'market:star', board_id: 'market:star', name: '科创板', kind: 'market', category: 'index', badge: '板块', desc: '上交所科创板全部个股' },
  { id: 'market:chinext', board_id: 'market:chinext', name: '创业板', kind: 'market', category: 'index', badge: '板块', desc: '深交所创业板全部个股' },
  { id: 'market:beijing', board_id: 'market:beijing', name: '北交所', kind: 'market', category: 'index', badge: '板块', desc: '北交所全部上市个股' },
  { id: 'BK0821', board_id: 'BK0821', name: 'MSCI中国', kind: 'concept', category: 'index', badge: '指数', desc: 'MSCI 中国 A 股纳入标的' },
  { id: 'BK0867', board_id: 'BK0867', name: '富时罗素', kind: 'concept', category: 'index', badge: '指数', desc: 'FTSE Russell 纳入标的' },
  { id: 'BK1641', board_id: 'BK1641', name: '红利股', kind: 'concept', category: 'index', badge: '风格', desc: '高股息红利核心标的' },
  { id: 'BK0999', board_id: 'BK0999', name: '茅指数', kind: 'concept', category: 'index', badge: '风格', desc: 'A 股核心消费科技龙头' },
  { id: 'BK0610', board_id: 'BK0610', name: '央视50', kind: 'concept', category: 'index', badge: '指数', desc: '央视财经 50 指数样本' },
]);

export const CURATED_ETF_BOARDS = Object.freeze([
  {
    id: 'etf:broad',
    board_id: 'etf:broad',
    name: '宽基 ETF',
    kind: 'etf',
    category: 'etf',
    badge: 'ETF',
    sourceKind: 'fund_nav',
    assetType: 'etf',
    desc: '沪深300 / 中证500 / 科创50 / 创业板等核心宽基',
    items: [
      { symbol: '510300.SH', name: '沪深300ETF', asset_type: 'etf', tag: '宽基' },
      { symbol: '510500.SH', name: '中证500ETF', asset_type: 'etf', tag: '宽基' },
      { symbol: '510050.SH', name: '上证50ETF', asset_type: 'etf', tag: '宽基' },
      { symbol: '588000.SH', name: '科创50ETF', asset_type: 'etf', tag: '宽基' },
      { symbol: '159915.SZ', name: '创业板ETF', asset_type: 'etf', tag: '宽基' },
      { symbol: '512100.SH', name: '中证1000ETF', asset_type: 'etf', tag: '宽基' },
      { symbol: '159901.SZ', name: '深证100ETF', asset_type: 'etf', tag: '宽基' },
      { symbol: '560530.SH', name: '中证A500ETF', asset_type: 'etf', tag: '宽基' },
    ],
  },
  {
    id: 'etf:sector',
    board_id: 'etf:sector',
    name: '行业主题 ETF',
    kind: 'etf',
    category: 'etf',
    badge: 'ETF',
    sourceKind: 'fund_nav',
    assetType: 'etf',
    desc: '半导体 / 芯片 / AI / 证券 / 医药 / 新能源等赛道',
    items: [
      { symbol: '512480.SH', name: '半导体ETF', asset_type: 'etf', tag: '科技' },
      { symbol: '159995.SZ', name: '芯片ETF', asset_type: 'etf', tag: '科技' },
      { symbol: '159819.SZ', name: '人工智能ETF', asset_type: 'etf', tag: '科技' },
      { symbol: '515880.SH', name: '通信ETF', asset_type: 'etf', tag: '科技' },
      { symbol: '512880.SH', name: '证券ETF', asset_type: 'etf', tag: '金融' },
      { symbol: '512800.SH', name: '银行ETF', asset_type: 'etf', tag: '金融' },
      { symbol: '512010.SH', name: '医药ETF', asset_type: 'etf', tag: '医药' },
      { symbol: '512690.SH', name: '酒ETF', asset_type: 'etf', tag: '消费' },
      { symbol: '515030.SH', name: '新能源车ETF', asset_type: 'etf', tag: '制造' },
      { symbol: '512660.SH', name: '军工ETF', asset_type: 'etf', tag: '制造' },
    ],
  },
  {
    id: 'etf:crossborder',
    board_id: 'etf:crossborder',
    name: '跨境港美 ETF',
    kind: 'etf',
    category: 'etf',
    badge: 'ETF',
    sourceKind: 'fund_nav',
    assetType: 'etf',
    desc: '纳指 / 标普 / 恒生科技 / 中概互联 / 日经',
    items: [
      { symbol: '513100.SH', name: '纳指ETF', asset_type: 'etf', tag: '美股' },
      { symbol: '513500.SH', name: '标普500ETF', asset_type: 'etf', tag: '美股' },
      { symbol: '513180.SH', name: '恒生科技ETF', asset_type: 'etf', tag: '港股' },
      { symbol: '513330.SH', name: '恒生互联网ETF', asset_type: 'etf', tag: '港股' },
      { symbol: '513050.SH', name: '中概互联ETF', asset_type: 'etf', tag: '中概' },
      { symbol: '513520.SH', name: '日经ETF', asset_type: 'etf', tag: '亚太' },
    ],
  },
  {
    id: 'etf:dividend',
    board_id: 'etf:dividend',
    name: '红利策略 ETF',
    kind: 'etf',
    category: 'etf',
    badge: 'ETF',
    sourceKind: 'fund_nav',
    assetType: 'etf',
    desc: '高股息 / 红利低波 / 央企红利 / 港股通红利',
    items: [
      { symbol: '510880.SH', name: '红利ETF', asset_type: 'etf', tag: '红利' },
      { symbol: '512890.SH', name: '红利低波ETF', asset_type: 'etf', tag: '红利' },
      { symbol: '515080.SH', name: '中证红利ETF', asset_type: 'etf', tag: '红利' },
      { symbol: '561580.SH', name: '央企红利ETF', asset_type: 'etf', tag: '红利' },
      { symbol: '513530.SH', name: '港股通红利ETF', asset_type: 'etf', tag: '红利' },
    ],
  },
  {
    id: 'etf:bond',
    board_id: 'etf:bond',
    name: '债券 ETF',
    kind: 'etf',
    category: 'etf',
    badge: 'ETF',
    sourceKind: 'fund_nav',
    assetType: 'etf',
    desc: '30年国债 / 10年国债 / 政金债 / 可转债 / 短融',
    items: [
      { symbol: '511090.SH', name: '30年国债ETF', asset_type: 'etf', tag: '利率债' },
      { symbol: '511260.SH', name: '十年国债ETF', asset_type: 'etf', tag: '利率债' },
      { symbol: '511010.SH', name: '国债ETF', asset_type: 'etf', tag: '利率债' },
      { symbol: '511520.SH', name: '政金债ETF', asset_type: 'etf', tag: '政金债' },
      { symbol: '511380.SH', name: '可转债ETF', asset_type: 'etf', tag: '转债' },
      { symbol: '511220.SH', name: '城投债ETF', asset_type: 'etf', tag: '信用债' },
      { symbol: '511360.SH', name: '短融ETF', asset_type: 'etf', tag: '短久期' },
    ],
  },
  {
    id: 'etf:commodity',
    board_id: 'etf:commodity',
    name: '商品 ETF',
    kind: 'etf',
    category: 'etf',
    badge: 'ETF',
    sourceKind: 'fund_nav',
    assetType: 'etf',
    desc: '黄金 / 上海金 / 豆粕 / 有色金属 / 能源化工',
    items: [
      { symbol: '518880.SH', name: '黄金ETF', asset_type: 'etf', tag: '贵金属' },
      { symbol: '159934.SZ', name: '易方达黄金ETF', asset_type: 'etf', tag: '贵金属' },
      { symbol: '518600.SH', name: '上海金ETF', asset_type: 'etf', tag: '贵金属' },
      { symbol: '159985.SZ', name: '豆粕ETF', asset_type: 'etf', tag: '农产品' },
      { symbol: '159980.SZ', name: '有色ETF', asset_type: 'etf', tag: '有色' },
      { symbol: '159981.SZ', name: '能源化工ETF', asset_type: 'etf', tag: '能化' },
    ],
  },
]);

export const CURATED_BOND_BOARDS = Object.freeze([
  {
    id: 'bond:convertible',
    board_id: 'bond:convertible',
    name: '代表可转债',
    kind: 'bond',
    category: 'bond',
    badge: '转债',
    sourceKind: 'bond',
    assetType: 'bond',
    desc: '高流动性大盘在市可转债代表池（债券 ETF 统一归属「基金」页签）',
    items: [
      { symbol: '113052.SH', name: '兴业转债', asset_type: 'bond', tag: '银行转债' },
      { symbol: '113042.SH', name: '上银转债', asset_type: 'bond', tag: '银行转债' },
      { symbol: '118034.SH', name: '晶科转债', asset_type: 'bond', tag: '光伏转债' },
      { symbol: '110085.SH', name: '通22转债', asset_type: 'bond', tag: '光伏转债' },
      { symbol: '113056.SH', name: '重银转债', asset_type: 'bond', tag: '银行转债' },
      { symbol: '127045.SZ', name: '牧原转债', asset_type: 'bond', tag: '农牧转债' },
      { symbol: '113062.SH', name: '常银转债', asset_type: 'bond', tag: '银行转债' },
      { symbol: '127085.SZ', name: '韵达转债', asset_type: 'bond', tag: '物流转债' },
    ],
  },
  {
    id: 'bond:convertible_industry',
    board_id: 'bond:convertible_industry',
    name: '成长与行业转债',
    kind: 'bond',
    category: 'bond',
    badge: '行业',
    sourceKind: 'bond',
    assetType: 'bond',
    desc: '医药、数字经济、新能源与消费物流代表可转债',
    items: [
      { symbol: '113682.SH', name: '益丰转债', asset_type: 'bond', tag: '医药转债' },
      { symbol: '113066.SH', name: '科数转债', asset_type: 'bond', tag: '科技转债' },
      { symbol: '113059.SH', name: '福莱转债', asset_type: 'bond', tag: '光伏转债' },
      { symbol: '118034.SH', name: '晶科转债', asset_type: 'bond', tag: '光伏转债' },
      { symbol: '110085.SH', name: '通22转债', asset_type: 'bond', tag: '新能源' },
      { symbol: '127085.SZ', name: '韵达转债', asset_type: 'bond', tag: '物流转债' },
    ],
  },
]);

export const CURATED_COMMODITY_BOARDS = Object.freeze([
  {
    id: 'commodity:global_spot',
    board_id: 'commodity:global_spot',
    name: '国际贵金属与大宗商品',
    kind: 'commodity',
    category: 'commodity',
    badge: '国际',
    sourceKind: 'commodity',
    assetType: 'commodity',
    desc: '伦敦金/银现货、WTI/布伦特原油、LME 铜与 COMEX 基准（商品 ETF 归属「基金」页签）',
    items: [
      { symbol: 'XAUUSD', name: '伦敦金现 (XAU/USD)', asset_type: 'commodity', exchange: 'LBMA', tag: '贵金属' },
      { symbol: 'XAGUSD', name: '伦敦银现 (XAG/USD)', asset_type: 'commodity', exchange: 'LBMA', tag: '贵金属' },
      { symbol: 'WTI', name: 'WTI 纽约原油', asset_type: 'commodity', exchange: 'NYMEX', tag: '能源' },
      { symbol: 'BRENT', name: '布伦特原油', asset_type: 'commodity', exchange: 'ICE', tag: '能源' },
      { symbol: 'LMECU', name: 'LME 伦铜', asset_type: 'commodity', exchange: 'LME', tag: '有色' },
      { symbol: 'COMEXGC', name: 'COMEX 黄金', asset_type: 'commodity', exchange: 'COMEX', tag: '贵金属' },
      { symbol: 'COMEXSI', name: 'COMEX 白银', asset_type: 'commodity', exchange: 'COMEX', tag: '贵金属' },
      { symbol: 'COMEXHG', name: 'COMEX 美铜', asset_type: 'commodity', exchange: 'COMEX', tag: '有色' },
    ],
  },
  {
    id: 'commodity:spot',
    board_id: 'commodity:spot',
    name: '上金所贵金属现货',
    kind: 'commodity',
    category: 'commodity',
    badge: '上金所',
    sourceKind: 'commodity',
    assetType: 'commodity',
    desc: '上海黄金交易所现货与延期合约（人民币元/克）',
    items: [
      { symbol: 'AU9999', name: '黄金现货 AU9999', asset_type: 'commodity', exchange: 'SGE', tag: '贵金属' },
      { symbol: 'AUTD', name: '黄金延期 Au(T+D)', asset_type: 'commodity', exchange: 'SGE', tag: '贵金属' },
      { symbol: 'SHAU', name: '上海金 SHAU', asset_type: 'commodity', exchange: 'SGE', tag: '贵金属' },
      { symbol: 'PT9995', name: '铂金现货 PT9995', asset_type: 'commodity', exchange: 'SGE', tag: '贵金属' },
      { symbol: 'IAU9999', name: '国际板黄金 iAu9999', asset_type: 'commodity', exchange: 'SGE', tag: '贵金属' },
    ],
  },
  {
    id: 'commodity:futures',
    board_id: 'commodity:futures',
    name: '商品期货主力',
    kind: 'commodity',
    category: 'commodity',
    badge: '主连',
    sourceKind: 'futures',
    assetType: 'futures',
    desc: '国内商品期货主力连续合约（贵金属 / 有色 / 能源 / 黑色 / 农产品 / 新能源）',
    items: [
      { symbol: 'AU0', name: '沪金主连 AU0', asset_type: 'futures', exchange: 'SHFE', tag: '贵金属' },
      { symbol: 'AG0', name: '沪银主连 AG0', asset_type: 'futures', exchange: 'SHFE', tag: '贵金属' },
      { symbol: 'CU0', name: '沪铜主连 CU0', asset_type: 'futures', exchange: 'SHFE', tag: '有色' },
      { symbol: 'SC0', name: '原油主连 SC0', asset_type: 'futures', exchange: 'INE', tag: '能源' },
      { symbol: 'RB0', name: '螺纹钢主连 RB0', asset_type: 'futures', exchange: 'SHFE', tag: '黑色' },
      { symbol: 'I0', name: '铁矿石主连 I0', asset_type: 'futures', exchange: 'DCE', tag: '黑色' },
      { symbol: 'M0', name: '豆粕主连 M0', asset_type: 'futures', exchange: 'DCE', tag: '农产品' },
      { symbol: 'LC0', name: '碳酸锂主连 LC0', asset_type: 'futures', exchange: 'GFEX', tag: '新能源' },
    ],
  },
]);

export const CURATED_DERIVATIVES_BOARDS = Object.freeze([
  {
    id: 'derivatives:equity_index',
    board_id: 'derivatives:equity_index',
    name: '股指期货',
    kind: 'derivatives',
    category: 'derivatives',
    badge: '股指',
    sourceKind: 'futures',
    assetType: 'futures',
    desc: '中金所沪深300 / 上证50 / 中证500 / 中证1000 股指主力连续',
    items: [
      { symbol: 'IF0', name: '沪深300期指主连 IF0', asset_type: 'futures', exchange: 'CFFEX', tag: '股指' },
      { symbol: 'IH0', name: '上证50期指主连 IH0', asset_type: 'futures', exchange: 'CFFEX', tag: '股指' },
      { symbol: 'IC0', name: '中证500期指主连 IC0', asset_type: 'futures', exchange: 'CFFEX', tag: '股指' },
      { symbol: 'IM0', name: '中证1000期指主连 IM0', asset_type: 'futures', exchange: 'CFFEX', tag: '股指' },
    ],
  },
  {
    id: 'derivatives:treasury',
    board_id: 'derivatives:treasury',
    name: '国债期货',
    kind: 'derivatives',
    category: 'derivatives',
    badge: '国债',
    sourceKind: 'futures',
    assetType: 'futures',
    desc: '中金所 30Y / 10Y / 5Y / 2Y 国债期货主力连续',
    items: [
      { symbol: 'TL0', name: '30年期国债主连 TL0', asset_type: 'futures', exchange: 'CFFEX', tag: '利率' },
      { symbol: 'T0', name: '10年期国债主连 T0', asset_type: 'futures', exchange: 'CFFEX', tag: '利率' },
      { symbol: 'TF0', name: '5年期国债主连 TF0', asset_type: 'futures', exchange: 'CFFEX', tag: '利率' },
      { symbol: 'TS0', name: '2年期国债主连 TS0', asset_type: 'futures', exchange: 'CFFEX', tag: '利率' },
    ],
  },
]);

export const ALL_CURATED_BOARDS = Object.freeze([
  ...CURATED_INDEX_BOARDS,
  ...CURATED_ETF_BOARDS,
  ...CURATED_BOND_BOARDS,
  ...CURATED_COMMODITY_BOARDS,
  ...CURATED_DERIVATIVES_BOARDS,
]);

export const DEFAULT_PINNED_BOARDS = Object.freeze([
  CURATED_INDEX_BOARDS[0], // 沪深300
  CURATED_INDEX_BOARDS[1], // 中证500
  CURATED_INDEX_BOARDS[2], // 上证50
  CURATED_INDEX_BOARDS[3], // 深证100
  CURATED_INDEX_BOARDS[8], // 科创板
  { id: 'BK1036', board_id: 'BK1036', name: '半导体', kind: 'industry', category: 'industry', badge: '行业' },
  { id: 'BK0800', board_id: 'BK0800', name: '人工智能', kind: 'concept', category: 'concept', badge: '主题' },
  CURATED_INDEX_BOARDS[13], // 红利股
]);

const CURATED_BY_ID = new Map(ALL_CURATED_BOARDS.map((b) => [b.id, b]));
const MAX_PINNED_BOARDS = 24;
const PAGE_STEP = 100;
const DIR_PAGE_STEP = 80;
const SPARKLINE_HYDRATE_LIMIT = 24;
const MAX_SAVE_WATCHLIST_SIZE = 100;

function toFinite(val) {
  if (val === null || val === undefined || val === '') return null;
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

function fmtPrice(v, assetType = '') {
  const n = toFinite(v);
  if (n === null) return '—';
  if ((assetType === 'etf' || assetType === 'fund') && Math.abs(n) < 20) return n.toFixed(4);
  return n.toFixed(2);
}

function fmtSigned(v, suffix = '') {
  const n = toFinite(v);
  if (n === null) return { text: '—', tone: '' };
  const sign = n > 0 ? '+' : '';
  const tone = n > 0 ? 'tone-up' : n < 0 ? 'tone-down' : '';
  return { text: `${sign}${n.toFixed(2)}${suffix}`, tone };
}

function fmtVolume(v) {
  const n = toFinite(v);
  if (n === null) return '—';
  const lots = n / 100;
  if (lots >= 1e8) return `${(lots / 1e8).toFixed(2)}亿手`;
  if (lots >= 1e4) return `${(lots / 1e4).toFixed(2)}万手`;
  return `${Math.round(lots)}手`;
}

function fmtMoney(v) {
  const n = toFinite(v);
  if (n === null) return '—';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${(n / 1e8).toFixed(abs >= 1e10 ? 0 : 2)}亿`;
  if (abs >= 1e4) return `${(n / 1e4).toFixed(1)}万`;
  return n.toFixed(0);
}

export function cleanBoardName(raw) {
  return String(raw || '').trim().replace(/_+$/, '') || '未命名板块';
}

export function boardBadgeLabel(board) {
  if (board?.badge) return board.badge;
  if (board?.kind === 'industry' || board?.category === 'industry') return '行业';
  if (board?.kind === 'market') return '板块';
  if (board?.kind === 'etf' || board?.category === 'etf') return 'ETF';
  if (board?.kind === 'bond' || board?.category === 'bond') return '债券';
  if (board?.kind === 'commodity' || board?.category === 'commodity') return '商品';
  if (board?.kind === 'derivatives' || board?.category === 'derivatives' || board?.kind === 'futures') return '衍生品';
  if (board?.category === 'index') return '指数';
  return '主题';
}

export const ASSET_CLASS_TABS = Object.freeze([
  { id: 'stocks', label: '股票', href: '#/assets?tab=stocks', title: '股票与指数板块' },
  { id: 'funds', label: '基金', href: '#/assets?tab=funds', title: '沪深 ETF · 基金' },
  { id: 'bonds', label: '债券', href: '#/assets?tab=bonds', title: '债券市场' },
  { id: 'commodities', label: '商品', href: '#/assets?tab=commodities', title: '大宗商品' },
  { id: 'derivatives', label: '衍生品', href: '#/assets?tab=derivatives', title: '金融衍生品' },
]);

const ASSET_CLASS_SET = new Set(ASSET_CLASS_TABS.map((t) => t.id));
const ASSET_CLASS_BY_ID = new Map(ASSET_CLASS_TABS.map((t) => [t.id, t]));

export function parseBoardsClassFromHash(hash = '') {
  const raw = String(hash || '');
  if (!/^#\/?assets(?:\?|$)/i.test(raw)) return '';
  const match = raw.match(/[?&]tab=([a-z0-9_-]+)/i);
  if (!match) return '';
  const tab = match[1].toLowerCase();
  if (tab === 'boards') return 'stocks';
  return ASSET_CLASS_SET.has(tab) ? tab : '';
}

export function isBoardsRouteHash(hash = '') {
  return Boolean(parseBoardsClassFromHash(hash));
}

export function normalizePinnedBoards(raw) {
  if (!Array.isArray(raw) || !raw.length) return DEFAULT_PINNED_BOARDS.map((b) => ({ ...b }));
  const seen = new Set();
  const out = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const id = String(item.id || item.board_id || '').trim();
    if (!id || seen.has(id)) continue;
    const curated = CURATED_BY_ID.get(id);
    if (curated) {
      seen.add(id);
      out.push({ ...curated });
      if (out.length >= MAX_PINNED_BOARDS) break;
      continue;
    }
    const kind = item.kind === 'industry' ? 'industry' : item.kind === 'market' ? 'market' : 'concept';
    const category = kind === 'industry' ? 'industry' : kind === 'market' ? 'index' : 'concept';
    const name = cleanBoardName(item.name || id);
    seen.add(id);
    out.push({
      id,
      board_id: String(item.board_id || id),
      name,
      kind,
      category,
      badge: item.badge || boardBadgeLabel({ kind, category }),
    });
    if (out.length >= MAX_PINNED_BOARDS) break;
  }
  return out.length ? out : DEFAULT_PINNED_BOARDS.map((b) => ({ ...b }));
}

function sortValueForColumn(row, colId, quotes, extended) {
  const sym = row.symbol;
  const q = quotes?.[sym] || {};
  const ext = extended?.[sym] || {};
  if (colId === 'code' || colId === 'symbol') return { kind: 'text', value: row.symbol || '' };
  if (colId === 'name') return { kind: 'text', value: row.name || '' };
  if (colId === 'board') return { kind: 'text', value: String(ext.board ?? row.board ?? '') };
  if (colId === 'industry') return { kind: 'text', value: String(ext.industry ?? '') };
  if (colId === 'listing_date') return { kind: 'text', value: String(ext.listing_date ?? row.listing_date ?? '') };

  const numericMap = {
    price: q.close ?? q.price ?? row.price,
    change: q.change ?? row.change,
    changePct: q.change_pct ?? row.change_pct,
    amplitude: q.amplitude_pct ?? row.amplitude_pct,
    open: q.open ?? row.open,
    high: q.high ?? row.high,
    low: q.low ?? row.low,
    yclose: q.yclose ?? q.prev_close ?? row.yclose,
    volume: q.volume ?? row.volume,
    amount: q.amount ?? row.amount,
    volume_ratio: ext.volume_ratio ?? row.volume_ratio,
    turnover_rate_pct: ext.turnover_rate_pct ?? row.turnover_rate_pct,
    change_5m_pct: ext.change_5m_pct ?? row.change_5m_pct,
    change_60d_pct: ext.change_60d_pct ?? row.change_60d_pct,
    change_ytd_pct: ext.change_ytd_pct ?? row.change_ytd_pct,
    float_market_cap: ext.float_market_cap ?? row.float_market_cap,
    total_market_cap: ext.total_market_cap ?? row.total_market_cap,
    pe_dynamic: ext.pe_dynamic ?? row.pe_dynamic,
    pb: ext.pb ?? row.pb,
    limit_up_price: ext.limit_up_price ?? row.limit_up_price,
    limit_down_price: ext.limit_down_price ?? row.limit_down_price,
    margin_buy_balance: ext.margin_buy_balance,
    margin_sell_balance: ext.margin_sell_balance,
  };
  const n = toFinite(numericMap[colId]);
  return n === null ? { kind: 'empty', value: null } : { kind: 'number', value: n };
}

export function filterAndSortBoardMembers(
  rows = [],
  { filter = '', sortCol = 'changePct', sortDir = 'descending', quotes = {}, extended = {} } = {},
) {
  const needle = String(filter || '').trim().toLowerCase();
  const filtered = needle
    ? rows.filter((r) => `${r.symbol || ''} ${r.code || ''} ${r.name || ''}`.toLowerCase().includes(needle))
    : rows;

  if (!sortCol || sortDir === 'none' || sortCol === 'idx') return [...filtered];
  const factor = sortDir === 'ascending' ? 1 : -1;
  return filtered
    .map((row, idx) => ({ row, idx, val: sortValueForColumn(row, sortCol, quotes, extended) }))
    .sort((a, b) => {
      if (a.val.kind === 'empty' && b.val.kind === 'empty') return a.idx - b.idx;
      if (a.val.kind === 'empty') return 1;
      if (b.val.kind === 'empty') return -1;
      if (a.val.kind === 'number' && b.val.kind === 'number') {
        if (a.val.value !== b.val.value) return (a.val.value - b.val.value) * factor;
        return a.idx - b.idx;
      }
      const cmp = String(a.val.value).localeCompare(String(b.val.value), 'zh-CN');
      return cmp !== 0 ? cmp * factor : a.idx - b.idx;
    })
    .map((item) => item.row);
}

function buildMiniKlineSVG(bars = [], tone = '') {
  if (!Array.isArray(bars) || bars.length < 2) {
    return '<div class="asset-wl-chart-empty rwb-inline-skel-chart" role="status" aria-label="正在加载近期日线走势"><div class="rwb-skel-bar is-chart"></div></div>';
  }
  const recent = bars.slice(-60);
  const closes = recent.map((b) => toFinite(b?.close)).filter((v) => v !== null);
  if (closes.length < 2) {
    return '<div class="asset-wl-chart-empty">暂无日线走势数据</div>';
  }
  const highs = recent.map((b) => toFinite(b?.high ?? b?.close)).filter((v) => v !== null);
  const lows = recent.map((b) => toFinite(b?.low ?? b?.close)).filter((v) => v !== null);
  const minP = Math.min(...lows);
  const maxP = Math.max(...highs);
  const span = maxP - minP || 1;
  const w = 320;
  const h = 112;
  const padX = 4;
  const padTop = 8;
  const plotH = 74;
  const volTop = 88;
  const volH = 22;
  const stepX = (w - padX * 2) / Math.max(1, recent.length - 1);

  const pts = recent.map((b, i) => {
    const c = toFinite(b?.close) ?? closes[0];
    const x = padX + i * stepX;
    const y = padTop + plotH - ((c - minP) / span) * plotH;
    return { x, y, b };
  });
  const linePath = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
  const areaPath = `${linePath} L${pts.at(-1).x.toFixed(1)},${(padTop + plotH).toFixed(1)} L${pts[0].x.toFixed(1)},${(padTop + plotH).toFixed(1)} Z`;

  const maPts = pts.map((p, i) => {
    const start = Math.max(0, i - 4);
    let sum = 0;
    let cnt = 0;
    for (let j = start; j <= i; j += 1) {
      const c = toFinite(recent[j]?.close);
      if (c !== null) {
        sum += c;
        cnt += 1;
      }
    }
    const avg = cnt ? sum / cnt : closes[0];
    const y = padTop + plotH - ((avg - minP) / span) * plotH;
    return `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');

  const vols = recent.map((b) => toFinite(b?.volume) ?? 0);
  const maxVol = Math.max(...vols, 1);
  const barW = Math.max(1.5, Math.min(5, stepX * 0.62));
  const volBars = recent
    .map((b, i) => {
      const v = vols[i];
      const bh = Math.max(1, (v / maxVol) * volH);
      const x = padX + i * stepX - barW / 2;
      const y = volTop + volH - bh;
      const up = (toFinite(b?.close) ?? 0) >= (toFinite(b?.open) ?? toFinite(b?.close) ?? 0);
      return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" class="${up ? 'is-up' : 'is-down'}" rx="0.8"/>`;
    })
    .join('');

  const startDate = String(recent[0]?.date || '').slice(5, 10);
  const endDate = String(recent.at(-1)?.date || '').slice(5, 10);
  const strokeTone = tone === 'up' ? 'tone-up' : tone === 'down' ? 'tone-down' : '';
  const allHighs = recent.map((b) => toFinite(b?.high ?? b?.close)).filter((v) => v !== null);
  const allLows = recent.map((b) => toFinite(b?.low ?? b?.close)).filter((v) => v !== null);
  const rangeHi = allHighs.length ? Math.max(...allHighs) : maxP;
  const rangeLo = allLows.length ? Math.min(...allLows) : minP;
  const latestClose = closes.at(-1);
  const pctBadge =
    rangeHi > rangeLo && latestClose !== undefined
      ? ` · 分位 ${Math.max(0, Math.min(100, Math.round(((latestClose - rangeLo) / (rangeHi - rangeLo)) * 100)))}%`
      : '';

  return `
    <div class="rwb-wlb-minichart ${strokeTone}">
      <div class="rwb-wlp-chart-legend">
        <span class="rwb-wlp-chart-title">近${recent.length}日线${e(pctBadge)}</span>
        <span class="rwb-wlp-chart-keys">
          <span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-ma" aria-hidden="true"></i>MA5</span>
          <span class="rwb-wlp-chart-key"><i class="rwb-wlp-leg-vol" aria-hidden="true"></i>成交量</span>
        </span>
      </div>
      <div class="rwb-wlb-minichart-meta">
        <span>高 ${e(rangeHi.toFixed(2))}</span>
        <span>${e(startDate)} ~ ${e(endDate)}</span>
        <span>低 ${e(rangeLo.toFixed(2))}</span>
      </div>
      <svg class="rwb-wlb-minichart-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-label="近${recent.length}日收盘价与MA5走势图">
        <path class="rwb-wlb-area" d="${areaPath}"/>
        <path class="rwb-wlb-ma" d="${maPts}"/>
        <path class="rwb-wlb-line" d="${linePath}"/>
        <g class="rwb-wlb-vols">${volBars}</g>
      </svg>
    </div>
  `;
}

function buildDayRangeHTML(row, q) {
  return buildHorizontalCandleHTML({
    low: q?.low ?? row?.low,
    high: q?.high ?? row?.high,
    open: q?.open ?? row?.open,
    price: q?.close ?? q?.price ?? row?.price,
  });
}

export function createWatchlistBoardsController({
  doc = globalThis.document,
  win = globalThis.window,
  storage = globalThis.localStorage,
  getAccountId = () => globalThis.__RWB_USER_ID__ || 'single-user',
  getColumnConfig = () => ({ columns: ['sparkline', 'price', 'change', 'changePct', 'amplitude', 'volume', 'amount'], freezeCount: 3 }),
  openColumnDialog = () => {},
  getQuotes = () => ({}),
  getExtended = () => ({}),
  getPreviewBars = () => ({ symbol: '', bars: [] }),
  getUserWatchlistSymbols = () => new Set(),
  loadBoardCatalog = async () => [],
  loadBoardMembers = async () => ({ rows: [], error: '' }),
  getMarketSegmentStats = () => ({}),
  isLiveTrading = () => false,
  requestQuote = async () => {},
  requestExtended = async () => {},
  requestPreviewKline = async () => {},
  onAddWatchlistSymbol = async () => ({ ok: false }),
  onSaveBoardAsWatchlist = async () => ({ ok: false }),
  onOpenStock = () => {},
  onPreviewSync = () => {},
  onToast = () => {},
} = {}) {
  let activeClass = parseBoardsClassFromHash(win?.location?.hash || ''); // '' | 'stocks' | 'funds' | 'bonds' | 'commodities' | 'derivatives'
  let activeBoard = null;
  const lastBoardByClass = new Map();
  const boardAvgPctCache = new Map();
  let boardMembers = [];
  let boardLoading = false;
  let boardError = '';
  let boardNotice = '';
  let filterQuery = '';
  let sortCol = 'changePct';
  let sortDir = 'descending';
  let displayLimit = PAGE_STEP;
  let selectedSymbol = '';
  const previewHealTs = new Map();
  let loadGeneration = 0;
  let lastSparkReqKey = '';
  let lastSortedRows = [];
  let scrollHydrateTimer = 0;
  let lastRoot = null;

  // Stock sub-directory state (used inside the `股票` top tab)
  let dirTab = 'pinned'; // 'pinned' | 'index' | 'industry' | 'concept'
  let dirSearch = '';
  let dirSort = 'change_pct'; // 'change_pct' | 'amount'
  let dirLimit = DIR_PAGE_STEP;

  let pinnedCache = null;
  let pinnedAccount = '';
  const catalogCache = { industry: null, concept: null };
  const catalogLoading = { industry: false, concept: false };
  const boundNavs = new WeakSet();

  function defaultBoardForClass(cls) {
    if (cls === 'funds') return CURATED_ETF_BOARDS[0];
    if (cls === 'bonds') return CURATED_BOND_BOARDS[0];
    if (cls === 'commodities') return CURATED_COMMODITY_BOARDS[0];
    if (cls === 'derivatives') return CURATED_DERIVATIVES_BOARDS[0];
    return loadPinnedBoards()[0] || CURATED_INDEX_BOARDS[0];
  }

  function classForBoard(board) {
    if (!board) return 'stocks';
    const k = board.category || board.kind || '';
    if (k === 'etf') return 'funds';
    if (k === 'bond') return 'bonds';
    if (k === 'commodity') return 'commodities';
    if (k === 'derivatives' || k === 'futures') return 'derivatives';
    return 'stocks';
  }

  const isOverlayHash = (hash = '') => /^#\/?(?:settings|account)(?:\/|\?|$)/i.test(String(hash || ''));

  const onHashChange = () => {
    const rawHash = win?.location?.hash || '';
    // Settings / Account open as a modal overlay over the live background workspace;
    // keep the active asset-class board intact so toggling appearance never flashes back to 自选.
    if (isOverlayHash(rawHash)) return;
    const nextClass = parseBoardsClassFromHash(rawHash);
    if (nextClass !== activeClass) {
      setAssetClass(nextClass, { updateHash: false });
    }
  };
  win?.addEventListener?.('hashchange', onHashChange);

  function storageKey() {
    const id = String(getAccountId() || 'single-user').trim() || 'single-user';
    return `rwb.watchlist.boards.v1:${id}`;
  }

  function loadPinnedBoards() {
    const key = storageKey();
    if (pinnedCache && pinnedAccount === key) return pinnedCache;
    try {
      const raw = storage?.getItem?.(key);
      pinnedCache = normalizePinnedBoards(raw ? JSON.parse(raw) : null);
    } catch {
      pinnedCache = normalizePinnedBoards(null);
    }
    pinnedAccount = key;
    return pinnedCache;
  }

  function savePinnedBoards(next) {
    pinnedCache = normalizePinnedBoards(next);
    pinnedAccount = storageKey();
    try {
      storage?.setItem?.(pinnedAccount, JSON.stringify(pinnedCache));
    } catch {
      /* Ignore storage quota errors */
    }
    return pinnedCache;
  }

  function ensureCatalogLoaded(kind) {
    if (kind !== 'industry' && kind !== 'concept') return;
    if (catalogCache[kind] || catalogLoading[kind]) return;
    catalogLoading[kind] = true;
    void loadBoardCatalog(kind).then((rows) => {
      catalogLoading[kind] = false;
      catalogCache[kind] = Array.isArray(rows) ? rows : [];
      if (activeClass === 'stocks' && lastRoot) {
        const terminal = getTerminal(lastRoot);
        if (terminal) renderBoardsSidebar(terminal);
      }
    });
  }

  function togglePinBoard(board) {
    const current = loadPinnedBoards();
    const exists = current.some((b) => b.id === board.id);
    if (exists) {
      if (current.length <= 1) {
        onToast('至少保留 1 个常用板块', { tone: 'info' });
        return false;
      }
      savePinnedBoards(current.filter((b) => b.id !== board.id));
      onToast(`已从常用移除「${cleanBoardName(board.name)}」`, { tone: 'info' });
    } else {
      const nextItem = {
        id: board.id || board.board_id,
        board_id: board.board_id || board.id,
        name: cleanBoardName(board.name),
        kind: board.kind || 'concept',
        category: board.category || (board.kind === 'industry' ? 'industry' : board.kind === 'market' ? 'index' : 'concept'),
        badge: boardBadgeLabel(board),
      };
      savePinnedBoards([...current, nextItem]);
      onToast(`已将「${nextItem.name}」加入常用`, { tone: 'success' });
    }
    if (lastRoot) syncAll(lastRoot);
    return !exists;
  }

  function getTerminal(root = lastRoot || doc) {
    return root?.querySelector?.('section.asset-wl-terminal') || null;
  }

  function setAssetClass(nextClass, { updateHash = true } = {}) {
    const normalizedClass = ASSET_CLASS_SET.has(nextClass) ? nextClass : '';
    const changed = normalizedClass !== activeClass;
    activeClass = normalizedClass;
    if (updateHash && win?.location) {
      const targetHash = normalizedClass ? `#/assets?tab=${normalizedClass}` : '#/assets';
      if (win.location.hash !== targetHash) {
        win.location.hash = targetHash;
      }
    }
    if (normalizedClass) {
      if (changed) dirSearch = '';
      if (normalizedClass === 'stocks') {
        ensureCatalogLoaded('concept');
        ensureCatalogLoaded('industry');
      }
      const targetBoard =
        (activeBoard && classForBoard(activeBoard) === normalizedClass ? activeBoard : null) ||
        lastBoardByClass.get(normalizedClass) ||
        defaultBoardForClass(normalizedClass);
      if (targetBoard) {
        void selectBoard(targetBoard);
        return;
      }
    }
    if (lastRoot) syncAll(lastRoot);
    if (!normalizedClass && changed) {
      const terminal = getTerminal();
      const nativeCode = String(
        terminal?.querySelector?.('.asset-wl-preview .asset-wl-preview-head .asset-recent-code')?.textContent || '',
      )
        .trim()
        .toUpperCase();
      if (/^[0-9A-Z._-]{4,16}$/.test(nativeCode)) {
        void requestPreviewKline(nativeCode);
      }
    }
  }

  function setBoardsMode(next, opts = {}) {
    setAssetClass(next ? (activeClass || 'stocks') : '', opts);
  }

  function selectStock(sym) {
    if (!sym) return;
    selectedSymbol = sym;
    previewHealTs.set(sym, Date.now());
    const terminal = getTerminal();
    if (terminal) {
      const tbody = terminal.querySelector?.('.rwb-wlb-table tbody');
      if (tbody) {
        for (const tr of tbody.querySelectorAll?.('tr[data-symbol]') || []) {
          tr.classList?.toggle?.('is-selected', tr.dataset.symbol === sym);
        }
      }
      renderBoardPreview(terminal);
    }
    void requestQuote([sym]);
    void requestPreviewKline(sym);
  }

  async function selectBoard(board, { forceRefresh = false } = {}) {
    if (!board || !board.id) return;
    const rawId = String(board.id || board.board_id).trim();
    const curated = CURATED_BY_ID.get(rawId);
    const normalized = curated
      ? { ...curated }
      : {
          id: rawId,
          board_id: String(board.board_id || rawId).trim(),
          name: cleanBoardName(board.name),
          kind: board.kind || 'concept',
          category: board.category || (board.kind === 'industry' ? 'industry' : board.kind === 'market' ? 'index' : 'concept'),
          badge: boardBadgeLabel(board),
          ...(Array.isArray(board.items) ? { items: board.items, sourceKind: board.sourceKind, assetType: board.assetType } : {}),
        };
    const isSame = activeBoard?.id === normalized.id && !forceRefresh && boardMembers.length > 0;
    const boardClass = classForBoard(normalized);
    activeClass = boardClass;
    activeBoard = normalized;
    lastBoardByClass.set(boardClass, normalized);
    if (!isSame) {
      filterQuery = '';
      displayLimit = PAGE_STEP;
      selectedSymbol = '';
      lastSparkReqKey = '';
      boardMembers = [];
      boardError = '';
      boardNotice = '';
      boardLoading = true;
    }
    const ticket = ++loadGeneration;
    if (lastRoot) syncAll(lastRoot);
    if (isSame) return;

    const res = await loadBoardMembers(normalized, { refresh: forceRefresh });
    if (ticket !== loadGeneration || activeBoard?.id !== normalized.id) return;
    boardLoading = false;
    boardMembers = Array.isArray(res?.rows) ? res.rows : [];
    boardError = res?.error || '';
    boardNotice = res?.notice || '';
    // Cache live equal-weighted avg change_pct for curated ETF/multi-asset boards so sidebar displays live %.
    const pctNums = boardMembers.map((r) => toFinite(r?.change_pct)).filter((v) => v !== null);
    if (pctNums.length) {
      const avg = pctNums.reduce((a, b) => a + b, 0) / pctNums.length;
      boardAvgPctCache.set(normalized.id, Number(avg.toFixed(2)));
    }
    if (boardMembers.length) {
      const sorted = filterAndSortBoardMembers(boardMembers, {
        filter: filterQuery,
        sortCol,
        sortDir,
        quotes: getQuotes(),
        extended: getExtended(),
      });
      if (sorted[0]?.symbol) {
        selectedSymbol = sorted[0].symbol;
        if (!normalized.sourceKind || normalized.sourceKind === 'stock') {
          void requestQuote([selectedSymbol]);
        }
        previewHealTs.set(selectedSymbol, Date.now());
        void requestPreviewKline(selectedSymbol);
      }
    }
    if (lastRoot) syncAll(lastRoot);
  }

  function clearActiveBoard() {
    setAssetClass('', { updateHash: true });
  }

  /** Inject Wind-aligned asset-class tabs (`股票 | 基金 | 债券 | 商品 | 衍生品`) between `自选` and `搜索`. */
  function syncSubnavTabs(root = lastRoot || doc) {
    if (!root?.querySelectorAll) return;
    const hasTerminal = Boolean(getTerminal(root));
    for (const nav of root.querySelectorAll('.asset-subnav-links')) {
      const searchLink = [...(nav.querySelectorAll?.('a') || [])].find((a) =>
        String(a.getAttribute?.('href') || '').includes('/assets/search'),
      );
      for (const spec of ASSET_CLASS_TABS) {
        let tab = nav.querySelector?.(`[data-wlb-nav-tab="${spec.id}"]`);
        if (!tab) {
          tab = doc.createElement('a');
          tab.className = 'asset-subnav-tab';
          tab.setAttribute('href', spec.href);
          tab.setAttribute('data-wlb-nav-tab', spec.id);
          tab.textContent = spec.label;
          if (searchLink && nav.insertBefore) nav.insertBefore(tab, searchLink);
          else nav.appendChild(tab);
        }
        tab.classList?.toggle?.('is-active', hasTerminal && activeClass === spec.id);
      }

      if (!boundNavs.has(nav)) {
        boundNavs.add(nav);
        nav.addEventListener?.('click', (event) => {
          const link = event.target?.closest?.('a');
          if (!link) return;
          const href = String(link.getAttribute?.('href') || '');
          const navClass = link.dataset?.wlbNavTab || '';
          if (navClass && ASSET_CLASS_SET.has(navClass)) {
            if (getTerminal(lastRoot || doc)) {
              event.preventDefault?.();
              setAssetClass(navClass, { updateHash: true });
            } else {
              activeClass = navClass;
            }
            return;
          }
          if (href === '#/assets') {
            if (activeClass) {
              event.preventDefault?.();
              setAssetClass('', { updateHash: true });
            }
            return;
          }
          if (href.includes('/assets/search')) {
            activeClass = '';
          }
        });
      }

      nav.classList?.toggle?.('is-boards-active', hasTerminal && Boolean(activeClass));
    }

    // Also mirror the 5 Wind asset-class tabs on single-stock detail top bar alongside `自选` & `搜索`
    for (const wlLink of root.querySelectorAll('a.asset-topic-tab[href="#/assets"]')) {
      const parent = wlLink.parentNode;
      if (!parent) continue;
      const insertAnchor =
        parent.querySelector?.('a.asset-topic-tab[href="#/assets/search"]') ||
        parent.querySelector?.('a.asset-topic-tab[href="#/assets/indexes"]');
      for (const spec of ASSET_CLASS_TABS) {
        if (parent.querySelector?.(`[data-wlb-nav-tab="${spec.id}"]`)) continue;
        const tab = doc.createElement('a');
        tab.className = 'asset-topic-tab';
        tab.setAttribute('href', spec.href);
        tab.setAttribute('data-wlb-nav-tab', spec.id);
        tab.textContent = spec.label;
        if (insertAnchor && parent.insertBefore) parent.insertBefore(tab, insertAnchor);
        else parent.appendChild(tab);
      }
    }
  }

  function getDirectoryItems() {
    const needle = dirSearch.trim().toLowerCase();

    // Dedicated non-stock asset classes (`基金` / `债券` / `商品` / `衍生品`) show their own focused boards directly.
    if (activeClass && activeClass !== 'stocks') {
      const poolByClass = {
        funds: CURATED_ETF_BOARDS,
        bonds: CURATED_BOND_BOARDS,
        commodities: CURATED_COMMODITY_BOARDS,
        derivatives: CURATED_DERIVATIVES_BOARDS,
      };
      let items = (poolByClass[activeClass] || []).map((b) => ({
        ...b,
        change_pct: boardAvgPctCache.has(b.id) ? boardAvgPctCache.get(b.id) : null,
      }));
      if (needle) {
        items = items.filter((b) =>
          `${b.name} ${b.desc || ''} ${(b.items || []).map((x) => `${x.symbol} ${x.name}`).join(' ')}`
            .toLowerCase()
            .includes(needle),
        );
      }
      return items;
    }

    const pinned = loadPinnedBoards();
    const pinnedIds = new Set(pinned.map((b) => b.id));
    const conceptMap = new Map((catalogCache.concept || []).map((r) => [r.board_id, r]));
    const industryMap = new Map((catalogCache.industry || []).map((r) => [r.board_id, r]));
    const segmentStats = getMarketSegmentStats() || {};

    const enrich = (b) => {
      const live =
        b.kind === 'market'
          ? segmentStats[b.id]
          : b.kind === 'industry'
            ? industryMap.get(b.board_id)
            : conceptMap.get(b.board_id);
      return {
        ...b,
        change_pct: live?.change_pct ?? b.change_pct ?? null,
        amount: live?.amount ?? b.amount ?? null,
        pinned: pinnedIds.has(b.id),
      };
    };

    // Searching while on "常用" automatically searches across all indices + 496 industries + 567 themes.
    if (dirTab === 'pinned' && needle) {
      const seen = new Set();
      const all = [];
      const pushUnique = (item) => {
        if (!item?.id || seen.has(item.id)) return;
        seen.add(item.id);
        all.push(item);
      };
      for (const b of CURATED_INDEX_BOARDS) pushUnique(enrich(b));
      for (const r of catalogCache.industry || []) {
        pushUnique({ ...r, id: r.board_id, name: cleanBoardName(r.name), category: 'industry', badge: '行业', pinned: pinnedIds.has(r.board_id) });
      }
      for (const r of catalogCache.concept || []) {
        pushUnique({ ...r, id: r.board_id, name: cleanBoardName(r.name), category: 'concept', badge: '主题', pinned: pinnedIds.has(r.board_id) });
      }
      return all
        .filter((b) => `${b.name} ${b.board_id || ''} ${b.desc || ''}`.toLowerCase().includes(needle))
        .sort((a, b) => Number(b.pinned) - Number(a.pinned) || (toFinite(b.change_pct) ?? -Infinity) - (toFinite(a.change_pct) ?? -Infinity));
    }

    if (dirTab === 'pinned') {
      const list = pinned.map(enrich);
      if (activeBoard && classForBoard(activeBoard) === 'stocks' && !pinnedIds.has(activeBoard.id)) {
        list.unshift({ ...enrich(activeBoard), ephemeral: true });
      }
      return list;
    }

    if (dirTab === 'index') {
      let items = CURATED_INDEX_BOARDS.map(enrich);
      if (needle) {
        items = items.filter((b) => `${b.name} ${b.board_id || ''} ${b.desc || ''}`.toLowerCase().includes(needle));
      }
      return items;
    }

    const raw = catalogCache[dirTab] || [];
    let items = raw.map((r) => ({
      ...r,
      id: r.board_id,
      name: cleanBoardName(r.name),
      category: dirTab,
      badge: dirTab === 'industry' ? '行业' : '主题',
      pinned: pinnedIds.has(r.board_id),
    }));
    if (needle) {
      items = items.filter((b) => `${b.name} ${b.board_id || ''} ${b.leader_name || ''}`.toLowerCase().includes(needle));
    }
    if (dirSort === 'amount') {
      items.sort((a, b) => (toFinite(b.amount) ?? -Infinity) - (toFinite(a.amount) ?? -Infinity));
    } else {
      items.sort((a, b) => (toFinite(b.change_pct) ?? -Infinity) - (toFinite(a.change_pct) ?? -Infinity));
    }
    return items;
  }

  function renderBoardsSidebar(terminal) {
    const sidebar = terminal.querySelector?.('aside.asset-wl-sidebar');
    if (!sidebar) return;

    let view = sidebar.querySelector?.(':scope > .rwb-wlb-sidebar-view');
    if (!activeClass) {
      if (view) view.hidden = true;
      sidebar.classList?.remove?.('is-boards-mode');
      for (const child of sidebar.children || []) {
        if (child.dataset?.rwbBoardHidden === '1') {
          child.hidden = false;
          delete child.dataset.rwbBoardHidden;
        }
      }
      return;
    }

    sidebar.classList?.add?.('is-boards-mode');
    for (const child of sidebar.children || []) {
      if (child.classList?.contains?.('rwb-wlb-sidebar-view')) continue;
      if (!child.hidden) {
        child.hidden = true;
        child.dataset.rwbBoardHidden = '1';
      }
    }

    if (!view) {
      view = doc.createElement('div');
      view.className = 'rwb-wlb-sidebar-view';
      view.innerHTML = `
        <div class="rwb-wlb-class-head" hidden></div>
        <div class="rwb-wlb-dir-tabs" role="tablist" aria-label="股票板块分类">
          <button type="button" role="tab" data-wlb-dir-tab="pinned">常用</button>
          <button type="button" role="tab" data-wlb-dir-tab="index">指数</button>
          <button type="button" role="tab" data-wlb-dir-tab="industry">行业</button>
          <button type="button" role="tab" data-wlb-dir-tab="concept">主题</button>
        </div>
        <div class="rwb-wlb-dir-controls">
          <input type="search" class="rwb-wlb-dir-search" placeholder="搜索指数 / 行业 / 主题…" aria-label="搜索预定义板块" />
          <div class="rwb-wlb-dir-sort" role="group" aria-label="板块排序">
            <button type="button" data-wlb-dir-sort="change_pct">涨幅</button>
            <button type="button" data-wlb-dir-sort="amount">成交</button>
          </div>
        </div>
        <nav class="rwb-wlb-dir-list" aria-label="预定义板块列表"></nav>
      `;

      const searchEl = view.querySelector?.('.rwb-wlb-dir-search');
      searchEl?.addEventListener?.('input', (event) => {
        dirSearch = String(event.target?.value || '');
        dirLimit = DIR_PAGE_STEP;
        if (activeClass === 'stocks') {
          ensureCatalogLoaded('industry');
          ensureCatalogLoaded('concept');
        }
        renderDirectoryList(view);
      });

      view.addEventListener?.('click', (event) => {
        const tabBtn = event.target?.closest?.('[data-wlb-dir-tab]');
        if (tabBtn) {
          event.preventDefault?.();
          event.stopPropagation?.();
          dirTab = tabBtn.dataset.wlbDirTab;
          dirLimit = DIR_PAGE_STEP;
          if (dirTab === 'industry' || dirTab === 'concept') ensureCatalogLoaded(dirTab);
          if (dirTab === 'index' || dirTab === 'pinned') ensureCatalogLoaded('concept');
          renderDirectoryList(view);
          return;
        }
        const sortBtn = event.target?.closest?.('[data-wlb-dir-sort]');
        if (sortBtn) {
          event.preventDefault?.();
          event.stopPropagation?.();
          dirSort = sortBtn.dataset.wlbDirSort;
          renderDirectoryList(view);
          return;
        }
        const moreBtn = event.target?.closest?.('[data-wlb-dir-more]');
        if (moreBtn) {
          event.preventDefault?.();
          event.stopPropagation?.();
          dirLimit = 9999;
          renderDirectoryList(view);
          return;
        }
        const pinBtn = event.target?.closest?.('[data-wlb-dir-pin]');
        if (pinBtn) {
          event.preventDefault?.();
          event.stopPropagation?.();
          const bid = pinBtn.dataset.wlbDirPin;
          const hit = getDirectoryItems().find((b) => b.id === bid);
          if (hit) togglePinBoard(hit);
          return;
        }
        const boardBtn = event.target?.closest?.('[data-wlb-board]');
        if (boardBtn) {
          event.preventDefault?.();
          event.stopPropagation?.();
          const bid = boardBtn.dataset.wlbBoard;
          const hit = getDirectoryItems().find((b) => b.id === bid) || CURATED_BY_ID.get(bid) || loadPinnedBoards().find((b) => b.id === bid);
          if (hit) void selectBoard(hit);
        }
      });

      sidebar.appendChild(view);
    }

    view.hidden = false;
    const isStocks = activeClass === 'stocks';
    const classHead = view.querySelector?.('.rwb-wlb-class-head');
    const dirTabsEl = view.querySelector?.('.rwb-wlb-dir-tabs');
    if (classHead) {
      classHead.hidden = isStocks;
      const spec = ASSET_CLASS_BY_ID.get(activeClass);
      if (!isStocks && spec) {
        const titleHtml = `<span>${e(spec.title)}</span>`;
        if (classHead.innerHTML !== titleHtml) classHead.innerHTML = titleHtml;
      }
    }
    if (dirTabsEl) dirTabsEl.hidden = !isStocks;

    const searchEl = view.querySelector?.('.rwb-wlb-dir-search');
    if (searchEl) {
      if (searchEl.value !== dirSearch) searchEl.value = dirSearch;
      const ph = isStocks ? '搜索指数 / 行业 / 主题…' : `筛选${ASSET_CLASS_BY_ID.get(activeClass)?.label || ''}板块或代码…`;
      if (searchEl.getAttribute?.('placeholder') !== ph) searchEl.setAttribute?.('placeholder', ph);
    }
    renderDirectoryList(view);
  }

  function renderDirectoryList(view) {
    if (!view) return;
    const isStocks = activeClass === 'stocks';
    for (const btn of view.querySelectorAll?.('[data-wlb-dir-tab]') || []) {
      btn.setAttribute('aria-selected', String(btn.dataset.wlbDirTab === dirTab));
    }
    const sortBar = view.querySelector?.('.rwb-wlb-dir-sort');
    const showSort = isStocks && (dirTab === 'industry' || dirTab === 'concept');
    if (sortBar) sortBar.hidden = !showSort;
    for (const btn of view.querySelectorAll?.('[data-wlb-dir-sort]') || []) {
      btn.classList?.toggle?.('is-active', btn.dataset.wlbDirSort === dirSort);
    }

    const listEl = view.querySelector?.('.rwb-wlb-dir-list');
    if (!listEl) return;

    if (isStocks && (dirTab === 'industry' || dirTab === 'concept') && catalogLoading[dirTab] && !catalogCache[dirTab]) {
      const label = `正在加载全部${dirTab === 'industry' ? '行业' : '主题'}板块`;
      const widths = ['66%', '52%', '74%', '58%', '70%', '48%', '64%'];
      listEl.innerHTML = `<div class="rwb-inline-skel-rows rwb-wlb-dir-skel" role="status" aria-label="${label}">${widths
        .map(
          (w) =>
            `<div class="rwb-wlb-dir-skel-row"><span class="rwb-skel-bar" style="width:${w}"></span><span class="rwb-skel-bar is-badge-sm"></span></div>`,
        )
        .join('')}</div>`;
      return;
    }

    const items = getDirectoryItems();
    if (!items.length) {
      listEl.innerHTML = `<div class="rwb-wlb-dir-empty">${dirSearch ? '未找到匹配板块' : '暂无板块数据'}</div>`;
      return;
    }

    const shown = items.slice(0, dirLimit);
    const prevScroll = listEl.scrollTop || 0;
    const remaining = items.length - shown.length;

    const html = `
      ${shown
        .map((b) => {
          const isActive = activeBoard?.id === b.id;
          const chg = fmtSigned(b.change_pct, '%');
          const rightText =
            chg.text !== '—'
              ? chg.text
              : Array.isArray(b.items)
                ? `${b.items.length}`
                : boardBadgeLabel(b);
          const rightCls = chg.text !== '—' ? `rwb-wlb-dir-pct ${chg.tone}` : 'rwb-wlb-badge';
          const pinHtml = isStocks
            ? `<button type="button" class="asset-wl-group-del rwb-wlb-pin-btn${b.pinned ? ' is-pinned' : ''}" data-wlb-dir-pin="${e(b.id)}" aria-label="${b.pinned ? '从常用移除' : '加入常用'} ${e(b.name)}" data-tooltip="${b.pinned ? '从常用移除' : '加入常用'}">${b.pinned ? '★' : '☆'}</button>`
            : '';
          return `
            <div class="asset-wl-group-item rwb-wlb-item${isActive ? ' is-active' : ''}${pinHtml ? ' has-pin' : ''}">
              <button type="button" class="asset-wl-group-btn${isActive ? ' is-active' : ''}" data-wlb-board="${e(b.id)}" data-tooltip="${e(b.name)}${b.desc ? ` · ${e(b.desc)}` : ''}">
                <span class="asset-wl-group-label">${e(b.name)}</span>
                <span class="${rightCls}">${e(rightText)}</span>
              </button>
              ${pinHtml}
            </div>
          `;
        })
        .join('')}
      ${
        remaining > 0
          ? `<button type="button" class="rwb-wlb-dir-more" data-wlb-dir-more="">展开全部 (${items.length})</button>`
          : ''
      }
    `;

    if (listEl.innerHTML !== html) {
      listEl.innerHTML = html;
      if (prevScroll) listEl.scrollTop = prevScroll;
    }
  }

  function applyBoardStickyFreeze(table, orderedIds, freezeCount) {
    const thead = table?.querySelector?.('thead');
    const tbody = table?.querySelector?.('tbody');
    if (!thead || !tbody) return;
    const headerRow = thead.querySelector?.('tr');
    if (!headerRow) return;

    const visibleIds = ['idx', 'code', 'name', ...orderedIds];
    const frozenCount = Math.min(Math.max(0, Number(freezeCount) || 0), visibleIds.length);
    const frozenIds = new Set(visibleIds.slice(0, frozenCount));
    const edgeId = frozenCount > 0 ? visibleIds[frozenCount - 1] : '';
    const defaultWidthById = new Map(BUILTIN_COLUMN_MAP.map((c) => [c.id, c.width]));

    const leftOffsetById = new Map();
    let offset = 0;
    for (let i = 0; i < frozenCount; i += 1) {
      const id = visibleIds[i];
      leftOffsetById.set(id, offset);
      const th = headerRow.querySelector?.(`[data-wlb-col="${id}"]`);
      const measured = th?.getBoundingClientRect?.()?.width || th?.offsetWidth || defaultWidthById.get(id) || 88;
      offset += Math.round(measured);
    }

    const applyRow = (row) => {
      for (const cell of row.children || []) {
        const id = cell.dataset?.wlbCol || '';
        const isFrozen = Boolean(id && frozenIds.has(id));
        cell.classList?.toggle?.('rwb-wl-frozen', isFrozen);
        cell.classList?.toggle?.('rwb-wl-frozen-edge', isFrozen && id === edgeId);
        if (isFrozen) cell.style.left = `${leftOffsetById.get(id) || 0}px`;
        else if (cell.style?.left) cell.style.left = '';
      }
    };
    applyRow(headerRow);
    for (const tr of tbody.children || []) {
      if (tr.dataset?.symbol) applyRow(tr);
    }
  }

  function renderCellHTML(row, colId, quotes, extended, barMaxByCol) {
    const sym = row.symbol;
    const q = quotes[sym] || {};
    const ext = extended[sym] || {};
    const def = INDICATOR_BY_ID.get(colId);
    if (!def) return '<td data-wlb-col="" class="col-num">—</td>';

    const alignCls = def.align === 'left' ? 'col-text' : def.align === 'center' ? 'col-center' : 'col-num';
    const pct = toFinite(q.change_pct ?? row.change_pct);
    const priceTone = pct === null ? '' : pct > 0 ? 'tone-up' : pct < 0 ? 'tone-down' : '';

    if (colId === 'price') return `<td data-wlb-col="price" class="${alignCls} ${priceTone}">${e(fmtPrice(q.close ?? q.price ?? row.price, row.asset_type))}</td>`;
    if (colId === 'change') {
      const s = fmtSigned(q.change ?? row.change);
      return `<td data-wlb-col="change" class="${alignCls} ${s.tone}">${e(s.text)}</td>`;
    }
    if (colId === 'changePct') {
      const s = fmtSigned(q.change_pct ?? row.change_pct, '%');
      return `<td data-wlb-col="changePct" class="${alignCls} ${s.tone}">${e(s.text)}</td>`;
    }
    if (colId === 'amplitude') {
      const n = toFinite(q.amplitude_pct ?? row.amplitude_pct);
      return `<td data-wlb-col="amplitude" class="${alignCls}">${n === null ? '—' : `${n.toFixed(2)}%`}</td>`;
    }
    if (colId === 'open') return `<td data-wlb-col="open" class="${alignCls}">${e(fmtPrice(q.open ?? row.open))}</td>`;
    if (colId === 'high') return `<td data-wlb-col="high" class="${alignCls}">${e(fmtPrice(q.high ?? row.high))}</td>`;
    if (colId === 'low') return `<td data-wlb-col="low" class="${alignCls}">${e(fmtPrice(q.low ?? row.low))}</td>`;
    if (colId === 'volume') return `<td data-wlb-col="volume" class="${alignCls}">${e(fmtVolume(q.volume ?? row.volume))}</td>`;
    if (colId === 'amount') return `<td data-wlb-col="amount" class="${alignCls}">${e(fmtMoney(q.amount ?? row.amount))}</td>`;
    if (colId === 'sparkline') {
      return `<td data-wlb-col="sparkline" class="${alignCls} rwb-wl-spark-cell">${buildSparklineSVG(ext.sparkline)}</td>`;
    }

    const rawVal = colId === 'yclose' ? (q.yclose ?? q.prev_close ?? row.yclose) : (ext[colId] ?? row[colId] ?? q[colId]);
    const formatted = formatExtendedValue(def, rawVal);
    if (def.format === 'ratioBar' && formatted.num !== null && barMaxByCol.has(colId)) {
      const pctBar = Math.min(100, Math.max(6, Math.round((Math.abs(formatted.num) / barMaxByCol.get(colId)) * 100)));
      const barTone = formatted.num < 0 ? 'is-neg' : 'is-pos';
      return `<td data-wlb-col="${e(colId)}" class="${alignCls} rwb-wl-bar-cell ${formatted.tone}"><span class="rwb-wl-bar-track" aria-hidden="true"><span class="rwb-wl-bar-fill ${barTone}" style="width:${pctBar}%"></span></span><span class="rwb-wl-bar-val">${e(formatted.text)}</span></td>`;
    }
    return `<td data-wlb-col="${e(colId)}" class="${alignCls} ${formatted.tone}">${e(formatted.text)}</td>`;
  }

  function copyBoardTableTSV(rows, columns, quotes, extended) {
    const header = ['序号', '代码', '名称', ...columns.map((id) => INDICATOR_BY_ID.get(id)?.label || id)];
    const lines = [header.join('\t')];
    rows.forEach((row, idx) => {
      const sym = row.symbol;
      const q = quotes[sym] || {};
      const ext = extended[sym] || {};
      const cells = [String(idx + 1), sym, row.name || ''];
      for (const id of columns) {
        const def = INDICATOR_BY_ID.get(id);
        if (id === 'sparkline') cells.push('—');
        else if (id === 'price') cells.push(fmtPrice(q.close ?? q.price ?? row.price));
        else if (id === 'change') cells.push(fmtSigned(q.change ?? row.change).text);
        else if (id === 'changePct') cells.push(fmtSigned(q.change_pct ?? row.change_pct, '%').text);
        else if (id === 'amplitude') {
          const n = toFinite(q.amplitude_pct ?? row.amplitude_pct);
          cells.push(n === null ? '—' : `${n.toFixed(2)}%`);
        } else if (id === 'open') cells.push(fmtPrice(q.open ?? row.open));
        else if (id === 'high') cells.push(fmtPrice(q.high ?? row.high));
        else if (id === 'low') cells.push(fmtPrice(q.low ?? row.low));
        else if (id === 'volume') cells.push(fmtVolume(q.volume ?? row.volume));
        else if (id === 'amount') cells.push(fmtMoney(q.amount ?? row.amount));
        else if (def) {
          const rawVal = id === 'yclose' ? (q.yclose ?? q.prev_close ?? row.yclose) : (ext[id] ?? row[id] ?? q[id]);
          cells.push(formatExtendedValue(def, rawVal).text);
        } else cells.push('—');
      }
      lines.push(cells.join('\t'));
    });
    const tsv = lines.join('\n');
    if (globalThis.navigator?.clipboard?.writeText) {
      void globalThis.navigator.clipboard.writeText(tsv).then(
        () => onToast(`已复制 ${rows.length} 条成分股数据（TSV）`, { tone: 'success' }),
        () => onToast('复制失败，请检查剪贴板权限', { tone: 'error' }),
      );
    }
  }

  function renderBoardPane(terminal) {
    const main = terminal.querySelector?.('.asset-wl-main');
    if (!main) return;
    const reactToolbar = main.querySelector?.(':scope > .asset-wl-toolbar:not(.rwb-wlb-toolbar)');
    const reactWrap = main.querySelector?.(':scope > .asset-wl-table-wrap:not(.rwb-wlb-table-wrap)');
    let pane = main.querySelector?.(':scope > .rwb-wlb-pane');

    if (!activeClass) {
      if (reactToolbar) {
        reactToolbar.hidden = false;
        delete reactToolbar.dataset.rwbBoardHidden;
      }
      if (reactWrap) {
        reactWrap.hidden = false;
        delete reactWrap.dataset.rwbBoardHidden;
      }
      if (pane) pane.hidden = true;
      return;
    }

    if (reactToolbar) {
      reactToolbar.hidden = true;
      reactToolbar.dataset.rwbBoardHidden = '1';
    }
    if (reactWrap) {
      reactWrap.hidden = true;
      reactWrap.dataset.rwbBoardHidden = '1';
    }

    if (!pane) {
      pane = doc.createElement('div');
      pane.className = 'rwb-wlb-pane';
      pane.innerHTML = `
        <div class="asset-wl-toolbar rwb-wlb-toolbar">
          <div class="asset-wl-toolbar-title rwb-wlb-title-group"></div>
          <div class="rwb-wlb-toolbar-right">
            <label class="rwb-wlb-filter-wrap">
              ${icon('search')}
              <input type="search" class="rwb-wlb-filter" placeholder="筛选代码 / 名称…" aria-label="筛选板块成分股" />
            </label>
            <button type="button" class="rwb-wlb-act is-icon" data-wlb-refresh="" aria-label="刷新板块成分与实时行情" data-tooltip="刷新板块行情">${icon('refresh')}</button>
            <button type="button" class="rwb-wlb-act is-primary" data-wlb-save="" data-tooltip="将当前列表存为我的自定义板块">存为自选</button>
            <span class="rwb-wlb-sep" aria-hidden="true"></span>
            <button type="button" class="rwb-wlb-act" data-wlb-cols="" data-tooltip="自定义显示列、排序、冻结前 N 列与 Wind 模板">指标列</button>
            <button type="button" class="rwb-wlb-act" data-wlb-copy="" data-tooltip="复制当前表格（TSV，可直贴 Excel）">复制</button>
          </div>
        </div>
        <div class="asset-wl-table-wrap market-table-scroll rwb-wlb-table-wrap" tabIndex="0" role="region" aria-label="预定义板块成分股实时行情表"></div>
        <div class="rwb-wlb-footer" hidden></div>
      `;

      const wrapEl = pane.querySelector?.('.rwb-wlb-table-wrap');
      wrapEl?.addEventListener?.('scroll', () => {
        if (!activeBoard || !lastSortedRows.length) return;
        // 1. Auto-append next +100 rows smoothly when approaching the bottom
        if (
          displayLimit < lastSortedRows.length &&
          wrapEl.clientHeight > 0 &&
          wrapEl.scrollTop + wrapEl.clientHeight >= wrapEl.scrollHeight - 140
        ) {
          displayLimit = Math.min(lastSortedRows.length, displayLimit + PAGE_STEP);
          renderBoardTableContent(pane);
          return;
        }
        // 2. Debounced viewport-aware lazy hydration for sparkline / profile / margin
        if (scrollHydrateTimer) globalThis.clearTimeout?.(scrollHydrateTimer);
        scrollHydrateTimer = globalThis.setTimeout?.(() => {
          scrollHydrateTimer = 0;
          hydrateVisibleWindow(wrapEl);
        }, 160);
      });

      const filterInput = pane.querySelector?.('.rwb-wlb-filter');
      filterInput?.addEventListener?.('input', (event) => {
        filterQuery = String(event.target?.value || '');
        displayLimit = PAGE_STEP;
        renderBoardTableContent(pane);
      });

      pane.addEventListener?.('click', (event) => {
        if (event.target?.closest?.('[data-wlb-cols]')) {
          event.preventDefault?.();
          openColumnDialog();
          return;
        }
        if (event.target?.closest?.('[data-wlb-refresh]')) {
          event.preventDefault?.();
          if (activeBoard) void selectBoard(activeBoard, { forceRefresh: true });
          return;
        }
        if (event.target?.closest?.('[data-wlb-copy]')) {
          event.preventDefault?.();
          const cfg = getColumnConfig();
          const sorted = filterAndSortBoardMembers(boardMembers, {
            filter: filterQuery,
            sortCol,
            sortDir,
            quotes: getQuotes(),
            extended: getExtended(),
          });
          copyBoardTableTSV(sorted.slice(0, displayLimit), cfg.columns || [], getQuotes(), getExtended());
          return;
        }
        if (event.target?.closest?.('[data-wlb-save]')) {
          event.preventDefault?.();
          if (!activeBoard || !boardMembers.length) return;
          const sorted = filterAndSortBoardMembers(boardMembers, {
            filter: filterQuery,
            sortCol,
            sortDir,
            quotes: getQuotes(),
            extended: getExtended(),
          });
          const batch = sorted.slice(0, MAX_SAVE_WATCHLIST_SIZE).map((r) => ({ symbol: r.symbol, name: r.name }));
          const listName = filterQuery.trim()
            ? `${activeBoard.name}-${filterQuery.trim().slice(0, 12)}`
            : activeBoard.name;
          void onSaveBoardAsWatchlist({ name: listName, items: batch, totalCount: sorted.length });
          return;
        }
        const addBtn = event.target?.closest?.('[data-wlb-add-symbol]');
        if (addBtn) {
          event.preventDefault?.();
          event.stopPropagation?.();
          const sym = addBtn.dataset.wlbAddSymbol;
          const name = addBtn.dataset.wlbAddName || sym;
          void Promise.resolve(onAddWatchlistSymbol({ asset: sym, name })).then(() => {
            renderBoardTableContent(pane);
          });
          return;
        }
        const moreBtn = event.target?.closest?.('[data-wlb-more]');
        if (moreBtn) {
          event.preventDefault?.();
          const mode = moreBtn.dataset.wlbMore;
          displayLimit = mode === 'all' ? boardMembers.length : displayLimit + PAGE_STEP;
          renderBoardTableContent(pane);
          return;
        }
        const sortTh = event.target?.closest?.('th[data-wlb-sort]');
        if (sortTh) {
          event.preventDefault?.();
          const colId = sortTh.dataset.wlbSort;
          if (sortCol === colId) {
            sortDir = sortDir === 'descending' ? 'ascending' : sortDir === 'ascending' ? 'none' : 'descending';
          } else {
            sortCol = colId;
            sortDir = 'descending';
          }
          renderBoardTableContent(pane);
          return;
        }
        const rowEl = event.target?.closest?.('tr[data-symbol]');
        if (rowEl) {
          selectStock(rowEl.dataset.symbol);
        }
      });

      pane.addEventListener?.('dblclick', (event) => {
        const rowEl = event.target?.closest?.('tr[data-symbol]');
        if (rowEl && !event.target?.closest?.('button')) {
          onOpenStock(rowEl.dataset.symbol);
        }
      });

      main.appendChild(pane);
    }

    pane.hidden = false;
    const filterInput = pane.querySelector?.('.rwb-wlb-filter');
    if (filterInput && filterInput.value !== filterQuery) {
      filterInput.value = filterQuery;
    }
    renderBoardTableContent(pane);
  }

  function hydrateVisibleWindow(wrap) {
    if (!activeBoard || !lastSortedRows.length) return;
    if (wrap?.classList?.contains?.('rwb-matrix-hidden')) return;
    const cfg = getColumnConfig() || { columns: [] };
    const columns = Array.isArray(cfg.columns) ? cfg.columns : [];
    const needSparkline = columns.includes('sparkline');
    const needProfile = columns.includes('industry');
    const needMargin = columns.includes('margin_buy_balance') || columns.includes('margin_sell_balance');
    if (!needSparkline && !needProfile && !needMargin) return;

    const rowHeight = 36;
    const scrollTop = Math.max(0, Number(wrap?.scrollTop) || 0);
    const viewHeight = Math.max(rowHeight * 12, Number(wrap?.clientHeight) || 640);
    const startIdx = Math.max(0, Math.floor(scrollTop / rowHeight) - 2);
    const endIdx = Math.min(Math.min(displayLimit, lastSortedRows.length), Math.ceil((scrollTop + viewHeight) / rowHeight) + 4);
    const extended = getExtended() || {};
    const needed = [];
    for (let i = startIdx; i < endIdx && needed.length < SPARKLINE_HYDRATE_LIMIT; i += 1) {
      const sym = lastSortedRows[i]?.symbol;
      if (!sym) continue;
      const ext = extended[sym] || {};
      const missingSpark = needSparkline && !Array.isArray(ext.sparkline);
      const missingProfile = needProfile && !ext.industry;
      const missingMargin = needMargin && ext.margin_buy_balance === undefined && ext.margin_sell_balance === undefined;
      if (missingSpark || missingProfile || missingMargin) needed.push(sym);
    }
    if (!needed.length) return;
    const reqKey = `${activeBoard.id}|${needed.join(',')}|${Number(needSparkline)}${Number(needProfile)}${Number(needMargin)}`;
    if (reqKey === lastSparkReqKey) return;
    lastSparkReqKey = reqKey;
    void requestExtended(needed, {
      needMarketSnapshot: false,
      needSparkline,
      needProfile,
      needMargin,
    });
  }

  function renderBoardTableContent(pane) {
    if (!pane) return;
    const titleGroup = pane.querySelector?.('.rwb-wlb-title-group');
    const wrap = pane.querySelector?.('.rwb-wlb-table-wrap');
    const footerEl = pane.querySelector?.('.rwb-wlb-footer');
    if (!titleGroup || !wrap) return;

    if (!activeBoard) {
      lastSortedRows = [];
      titleGroup.innerHTML = '<strong>指数板块</strong>';
      wrap.innerHTML = '<div class="rwb-wlb-state">在左侧选择任意指数、行业或主题板块即可查看全部成分股实时行情。</div>';
      if (footerEl) footerEl.hidden = true;
      return;
    }

    const quotes = getQuotes() || {};
    const extended = getExtended() || {};
    const cfg = getColumnConfig() || { columns: [], freezeCount: 3 };
    const columns = Array.isArray(cfg.columns) && cfg.columns.length ? cfg.columns : ['price', 'change', 'changePct', 'amplitude', 'volume', 'amount'];

    let up = 0;
    let down = 0;
    let sumPct = 0;
    let cntPct = 0;
    for (const r of boardMembers) {
      const p = toFinite(quotes[r.symbol]?.change_pct ?? r.change_pct);
      if (p === null) continue;
      if (p > 0) up += 1;
      else if (p < 0) down += 1;
      sumPct += p;
      cntPct += 1;
    }
    const avgPct = cntPct ? fmtSigned(sumPct / cntPct, '%') : null;

    const liveBadge =
      activeClass === 'stocks' && !boardLoading && isLiveTrading()
        ? '<span class="rwb-wlb-live-pill" data-tooltip="A股交易时段自动刷新（单股 5s · 列表 15s）"><i class="rwb-wlb-live-dot" aria-hidden="true"></i>实时</span>'
        : '';
    titleGroup.innerHTML = `
      <strong>${e(activeBoard.name)}</strong>
      <span class="rwb-wlb-meta-tag">${e(boardBadgeLabel(activeBoard))} · ${boardMembers.length}</span>
      ${liveBadge}
      ${
        boardLoading
          ? '<span class="asset-wl-syncing">同步中…</span>'
          : boardNotice
            ? `<span class="rwb-wlb-sep" aria-hidden="true"></span><span class="rwb-wlb-notice">${e(boardNotice)}</span>`
            : cntPct
              ? `<span class="rwb-wlb-sep" aria-hidden="true"></span><span class="rwb-wlb-breadth"><em class="tone-up">涨 ${up}</em> / <em class="tone-down">跌 ${down}</em>${avgPct ? ` · 均 <strong class="${avgPct.tone}">${e(avgPct.text)}</strong>` : ''}</span>`
              : ''
      }
    `;

    const refreshBtn = pane.querySelector?.('[data-wlb-refresh]');
    if (refreshBtn) {
      refreshBtn.classList?.toggle?.('is-spinning', Boolean(boardLoading));
      refreshBtn.disabled = Boolean(boardLoading);
    }

    if (boardLoading && !boardMembers.length) {
      lastSortedRows = [];
      if (wrap.dataset) wrap.dataset.wlbTableHtml = '';
      const skelRows = Array.from(
        { length: 8 },
        (_, i) =>
          `<div class="rwb-skel-table-row"><span class="rwb-skel-bar is-col-sm"></span><span class="rwb-skel-bar is-col-md"></span><span class="rwb-skel-bar is-col-lg is-w${(i % 3) + 1}"></span><span class="rwb-skel-bar is-col-sm"></span></div>`,
      ).join('');
      wrap.innerHTML = `<div class="rwb-skel-table rwb-wlb-skel-table" role="status" aria-label="正在加载「${e(activeBoard.name)}」全部成分股与实时行情"><div class="rwb-skel-table-head"><span class="rwb-skel-bar is-col-sm"></span><span class="rwb-skel-bar is-col-md"></span><span class="rwb-skel-bar is-col-lg"></span><span class="rwb-skel-bar is-col-sm"></span></div>${skelRows}</div>`;
      if (footerEl) footerEl.hidden = true;
      return;
    }
    if (!boardMembers.length) {
      lastSortedRows = [];
      wrap.innerHTML = `<div class="rwb-wlb-state">${e(boardError || '暂无成分股数据，请稍后重试')}</div>`;
      if (footerEl) footerEl.hidden = true;
      return;
    }

    const sorted = filterAndSortBoardMembers(boardMembers, {
      filter: filterQuery,
      sortCol,
      sortDir,
      quotes,
      extended,
    });
    lastSortedRows = sorted;
    const visibleRows = sorted.slice(0, displayLimit);
    const userSymbols = getUserWatchlistSymbols() || new Set();

    const barMaxByCol = new Map();
    for (const id of columns) {
      const def = INDICATOR_BY_ID.get(id);
      if (!def || def.format !== 'ratioBar') continue;
      let maxAbs = 0;
      for (const r of visibleRows) {
        const n = toFinite(extended[r.symbol]?.[id] ?? r[id]);
        if (n !== null && Math.abs(n) > maxAbs) maxAbs = Math.abs(n);
      }
      if (maxAbs > 0) barMaxByCol.set(id, maxAbs);
    }

    const headCols = columns
      .map((id) => {
        const def = INDICATOR_BY_ID.get(id);
        if (!def) return '';
        const alignCls = def.align === 'left' ? 'col-text' : def.align === 'center' ? 'col-center' : 'col-num';
        const sortable = def.sortable !== false;
        const sortAttr = sortable
          ? `data-wlb-sort="${e(id)}" class="${alignCls} rwb-th-sortable" aria-sort="${sortCol === id ? sortDir : 'none'}"`
          : `class="${alignCls}"`;
        return `<th scope="col" data-wlb-col="${e(id)}" ${sortAttr}>${e(def.label)}</th>`;
      })
      .join('');

    const bodyRows = visibleRows
      .map((row, i) => {
        const isSel = selectedSymbol === row.symbol;
        const inUserWl = userSymbols.has(row.symbol);
        const cells = columns.map((id) => renderCellHTML(row, id, quotes, extended, barMaxByCol)).join('');
        return `
          <tr data-symbol="${e(row.symbol)}" class="${isSel ? 'is-selected' : ''}">
            <td data-wlb-col="idx" class="col-idx">${i + 1}</td>
            <td data-wlb-col="code" class="col-code">${e(row.symbol)}</td>
            <td data-wlb-col="name" class="col-name">${e(row.name)}</td>
            ${cells}
            <td data-wlb-col="act" class="col-act">
              <button type="button" class="rwb-wlb-star${inUserWl ? ' is-saved' : ''}" data-wlb-add-symbol="${e(row.symbol)}" data-wlb-add-name="${e(row.name)}" data-tooltip="${inUserWl ? '已在自选股中' : '加入我的自选'}" aria-label="${inUserWl ? '已在自选股' : '加入自选'} ${e(row.name)}">${inUserWl ? '★' : '☆'}</button>
            </td>
          </tr>
        `;
      })
      .join('');

    const remaining = sorted.length - visibleRows.length;
    const emptyState = sorted.length === 0
      ? `<div class="rwb-wlb-state">未找到匹配「${e(filterQuery)}」的成分股</div>`
      : '';

    const prevScrollTop = wrap.scrollTop || 0;
    const prevScrollLeft = wrap.scrollLeft || 0;
    const nextTableHtml = sorted.length
      ? `
      <table class="asset-wl-table rwb-wlb-table">
        <thead>
          <tr>
            <th scope="col" data-wlb-col="idx" class="col-idx">序号</th>
            <th scope="col" data-wlb-col="code" data-wlb-sort="code" class="col-code rwb-th-sortable" aria-sort="${sortCol === 'code' ? sortDir : 'none'}">代码</th>
            <th scope="col" data-wlb-col="name" data-wlb-sort="name" class="col-name rwb-th-sortable" aria-sort="${sortCol === 'name' ? sortDir : 'none'}">名称</th>
            ${headCols}
            <th scope="col" data-wlb-col="act" class="col-act">自选</th>
          </tr>
        </thead>
        <tbody>${bodyRows}</tbody>
      </table>
    `
      : emptyState;
    if (wrap.dataset?.wlbTableHtml !== nextTableHtml) {
      wrap.innerHTML = nextTableHtml;
      if (wrap.dataset) wrap.dataset.wlbTableHtml = nextTableHtml;
      if (prevScrollTop) wrap.scrollTop = prevScrollTop;
      if (prevScrollLeft) wrap.scrollLeft = prevScrollLeft;
    }

    if (footerEl) {
      if (sorted.length > 0 && remaining > 0) {
        footerEl.hidden = false;
        footerEl.innerHTML = `
          <span class="rwb-wlb-footer-info">已显示 <strong>${visibleRows.length}</strong> / ${sorted.length}</span>
          <div class="rwb-wlb-footer-actions">
            <button type="button" class="rwb-wlb-footer-btn" data-wlb-more="next">+${Math.min(PAGE_STEP, remaining)}</button>
            <button type="button" class="rwb-wlb-footer-btn is-accent" data-wlb-more="all">全部 (${sorted.length})</button>
          </div>
        `;
      } else {
        footerEl.hidden = true;
      }
    }

    const table = wrap.querySelector?.('table.rwb-wlb-table');
    if (table) {
      applyBoardStickyFreeze(table, columns, cfg.freezeCount ?? 3);
    }

    hydrateVisibleWindow(wrap);
  }

  function renderBoardPreview(terminal) {
    const aside = terminal.querySelector?.('aside.asset-wl-preview');
    if (!aside) return;

    const existingPane = aside.querySelector?.(':scope > .rwb-wlp-board-preview');
    if (!activeClass) {
      if (existingPane) existingPane.remove();
      for (const child of aside.children || []) {
        if (child.dataset?.rwbBoardHidden === '1') {
          child.hidden = false;
          delete child.dataset.rwbBoardHidden;
        }
      }
      onPreviewSync();
      return;
    }

    for (const child of aside.children || []) {
      if (child.classList?.contains?.('rwb-wlp-ext') || child.classList?.contains?.('rwb-wlp-board-preview')) continue;
      if (!child.hidden) {
        child.hidden = true;
        child.dataset.rwbBoardHidden = '1';
      }
    }

    let pane = existingPane;
    if (!pane) {
      pane = doc.createElement('div');
      pane.className = 'rwb-wlp-board-preview';
      pane.addEventListener?.('click', (event) => {
        const detailBtn = event.target?.closest?.('[data-wlb-detail]');
        if (detailBtn) {
          event.preventDefault?.();
          onOpenStock(detailBtn.dataset.wlbDetail);
        }
      });
      const extBox = aside.querySelector?.(':scope > .rwb-wlp-ext');
      if (extBox && aside.insertBefore) aside.insertBefore(pane, extBox);
      else aside.appendChild(pane);
    }

    const row = boardMembers.find((r) => r.symbol === selectedSymbol) || boardMembers[0] || null;
    if (!row) {
      const nextEmptyHtml = boardLoading
        ? `<div class="rwb-wlb-preview-skel" role="status" aria-label="正在加载板块成分股"><div class="rwb-skel-row"><span class="rwb-skel-bar is-title is-w2"></span><span class="rwb-skel-bar is-badge-sm"></span></div><div class="rwb-skel-bar is-hero-title"></div><div class="rwb-inline-skel-chart"><div class="rwb-skel-bar is-chart"></div></div><div class="rwb-inline-skel-rows"><span class="rwb-skel-bar" style="width:90%"></span><span class="rwb-skel-bar" style="width:74%"></span><span class="rwb-skel-bar" style="width:82%"></span></div></div>`
        : '<div class="asset-wl-preview-empty">点击任意成分股查看实时盘口、走势与深度快览。</div>';
      if (pane.dataset?.boardPreviewHtml !== nextEmptyHtml) {
        pane.innerHTML = nextEmptyHtml;
        if (pane.dataset) pane.dataset.boardPreviewHtml = nextEmptyHtml;
      }
      onPreviewSync();
      return;
    }

    const quotes = getQuotes() || {};
    const q = quotes[row.symbol] || {};
    const preview = getPreviewBars() || { symbol: '', bars: [] };
    const bars = preview.symbol === row.symbol && Array.isArray(preview.bars) ? preview.bars : [];
    if (bars.length < 2 && row.symbol) {
      const nowHeal = Date.now();
      const lastHeal = previewHealTs.get(row.symbol) || 0;
      if (nowHeal - lastHeal >= (preview.symbol !== row.symbol ? 1200 : 15000)) {
        previewHealTs.set(row.symbol, nowHeal);
        void requestPreviewKline(row.symbol);
      }
    }

    const price = fmtPrice(q.close ?? q.price ?? row.price, row.asset_type);
    const chg = fmtSigned(q.change ?? row.change);
    const pct = fmtSigned(q.change_pct ?? row.change_pct, '%');
    const tone = pct.tone === 'tone-up' ? 'up' : pct.tone === 'tone-down' ? 'down' : 'flat';
    const toneCls = tone !== 'flat' ? ` tone-${tone}` : '';
    const amp = toFinite(q.amplitude_pct ?? row.amplitude_pct);

    const dayRangeHtml = buildDayRangeHTML(row, q);
    const kvHtml = dayRangeHtml
      ? `
        <div class="asset-rail-kv-row"><span class="asset-rail-k">昨收</span><strong class="asset-rail-v">${e(fmtPrice(q.yclose ?? q.prev_close ?? row.yclose))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">振幅</span><strong class="asset-rail-v">${amp === null ? '—' : `${amp.toFixed(2)}%`}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">成交量</span><strong class="asset-rail-v">${e(fmtVolume(q.volume ?? row.volume))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">成交额</span><strong class="asset-rail-v">${e(fmtMoney(q.amount ?? row.amount))}</strong></div>
      `
      : `
        <div class="asset-rail-kv-row"><span class="asset-rail-k">今开</span><strong class="asset-rail-v">${e(fmtPrice(q.open ?? row.open))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">昨收</span><strong class="asset-rail-v">${e(fmtPrice(q.yclose ?? q.prev_close ?? row.yclose))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">最高</span><strong class="asset-rail-v">${e(fmtPrice(q.high ?? row.high))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">最低</span><strong class="asset-rail-v">${e(fmtPrice(q.low ?? row.low))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">成交量</span><strong class="asset-rail-v">${e(fmtVolume(q.volume ?? row.volume))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">成交额</span><strong class="asset-rail-v">${e(fmtMoney(q.amount ?? row.amount))}</strong></div>
        <div class="asset-rail-kv-row"><span class="asset-rail-k">振幅</span><strong class="asset-rail-v">${amp === null ? '—' : `${amp.toFixed(2)}%`}</strong></div>
      `;

    const html = `
      <div class="asset-wl-preview-head">
        <div>
          <strong>${e(row.name)}</strong>
          <span class="asset-recent-code">${e(row.symbol)}</span>
        </div>
        <button type="button" class="asset-rail-link" data-wlb-detail="${e(row.symbol)}" aria-label="进入 ${e(row.name)} 详情">详情 ↗</button>
      </div>
      <div class="asset-wl-preview-price">
        <strong class="asset-rail-price${toneCls}">${e(price)}</strong>
        <span class="asset-rail-delta${toneCls}">${e(chg.text)} ${e(pct.text)}</span>
      </div>
      ${dayRangeHtml}
      ${buildMiniKlineSVG(bars, tone)}
      <div class="asset-rail-kv asset-wl-preview-kv">${kvHtml}</div>
    `;
    if (pane.dataset?.boardPreviewHtml !== html) {
      pane.innerHTML = html;
      if (pane.dataset) pane.dataset.boardPreviewHtml = html;
    }
    onPreviewSync();
  }

  function syncAll(root = lastRoot || doc) {
    syncSubnavTabs(root);
    const terminal = getTerminal(root);
    if (!terminal) return false;
    if (activeClass && (!activeBoard || classForBoard(activeBoard) !== activeClass)) {
      if (activeClass === 'stocks') {
        ensureCatalogLoaded('concept');
        ensureCatalogLoaded('industry');
      }
      const nextBoard = lastBoardByClass.get(activeClass) || defaultBoardForClass(activeClass);
      if (nextBoard) void selectBoard(nextBoard);
    }
    renderBoardsSidebar(terminal);
    renderBoardPane(terminal);
    renderBoardPreview(terminal);
    return true;
  }

  function scan(root = doc) {
    lastRoot = root;
    if (win?.location?.hash !== undefined) {
      const rawHash = win.location.hash;
      if (!isOverlayHash(rawHash)) {
        const parsed = parseBoardsClassFromHash(rawHash);
        if (parsed) activeClass = parsed;
        else if (/^#\/?assets\/search/i.test(rawHash)) activeClass = '';
      }
    }
    return syncAll(root) ? 1 : 0;
  }

  function dispose() {
    if (scrollHydrateTimer) {
      globalThis.clearTimeout?.(scrollHydrateTimer);
      scrollHydrateTimer = 0;
    }
    win?.removeEventListener?.('hashchange', onHashChange);
    clearActiveBoard();
  }

  /** Merge fresh 5,500+ A-share market snapshot into active stock board members silently without resetting scroll. */
  function applyLiveSnapshot(snapshotMap) {
    if (activeClass !== 'stocks' || !boardMembers.length || !snapshotMap?.size) return false;
    let updated = 0;
    let sumPct = 0;
    let cntPct = 0;
    for (let i = 0; i < boardMembers.length; i += 1) {
      const row = boardMembers[i];
      const hit = snapshotMap.get(row.symbol);
      if (!hit) continue;
      const nextPrice = toFinite(hit.price ?? hit.close);
      const nextPct = toFinite(hit.change_pct);
      const nextVol = toFinite(hit.volume);
      if (nextPrice !== row.price || nextPct !== row.change_pct || nextVol !== row.volume) {
        const nextChange = toFinite(hit.change);
        const derivedYclose =
          toFinite(hit.yclose ?? hit.prev_close) ??
          (nextPrice !== null && nextChange !== null ? Number((nextPrice - nextChange).toFixed(4)) : row.yclose);
        boardMembers[i] = {
          ...row,
          ...(nextPrice !== null ? { price: nextPrice } : {}),
          ...(nextChange !== null ? { change: nextChange } : {}),
          ...(nextPct !== null ? { change_pct: nextPct } : {}),
          ...(toFinite(hit.amplitude_pct) !== null ? { amplitude_pct: toFinite(hit.amplitude_pct) } : {}),
          ...(toFinite(hit.open) !== null ? { open: toFinite(hit.open) } : {}),
          ...(toFinite(hit.high) !== null ? { high: toFinite(hit.high) } : {}),
          ...(toFinite(hit.low) !== null ? { low: toFinite(hit.low) } : {}),
          ...(derivedYclose !== null ? { yclose: derivedYclose } : {}),
          ...(nextVol !== null ? { volume: nextVol } : {}),
          ...(toFinite(hit.amount) !== null ? { amount: toFinite(hit.amount) } : {}),
          ...(toFinite(hit.turnover_rate_pct) !== null ? { turnover_rate_pct: toFinite(hit.turnover_rate_pct) } : {}),
          ...(toFinite(hit.volume_ratio) !== null ? { volume_ratio: toFinite(hit.volume_ratio) } : {}),
          ...(toFinite(hit.change_5m_pct) !== null ? { change_5m_pct: toFinite(hit.change_5m_pct) } : {}),
          ...(toFinite(hit.change_60d_pct) !== null ? { change_60d_pct: toFinite(hit.change_60d_pct) } : {}),
          ...(toFinite(hit.change_ytd_pct) !== null ? { change_ytd_pct: toFinite(hit.change_ytd_pct) } : {}),
          ...(toFinite(hit.pe_dynamic) !== null ? { pe_dynamic: toFinite(hit.pe_dynamic) } : {}),
          ...(toFinite(hit.pb) !== null ? { pb: toFinite(hit.pb) } : {}),
          ...(toFinite(hit.float_market_cap) !== null ? { float_market_cap: toFinite(hit.float_market_cap) } : {}),
          ...(toFinite(hit.total_market_cap) !== null ? { total_market_cap: toFinite(hit.total_market_cap) } : {}),
        };
        updated += 1;
      }
      const p = toFinite(boardMembers[i].change_pct);
      if (p !== null) {
        sumPct += p;
        cntPct += 1;
      }
    }
    if (activeBoard?.id && cntPct) {
      boardAvgPctCache.set(activeBoard.id, Number((sumPct / cntPct).toFixed(2)));
    }
    if (updated > 0 && lastRoot) syncAll(lastRoot);
    return updated > 0;
  }

  return {
    scan,
    setAssetClass,
    getAssetClass: () => activeClass,
    getSelectedSymbol: () => selectedSymbol,
    applyLiveSnapshot,
    setBoardsMode,
    isBoardsMode: () => Boolean(activeClass),
    selectBoard,
    clearActiveBoard,
    getActiveBoard: () => (activeClass ? activeBoard : null),
    getPinnedBoards: loadPinnedBoards,
    togglePinBoard,
    dispose,
  };
}
