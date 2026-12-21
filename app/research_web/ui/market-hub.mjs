/**
 * Market Hub — Data controller & React adapter for the Market Intelligence Workspace:
 * 1. dashboard : 市场全景
 * 2. ranking   : 综合排名
 * 3. sectors   : 板块与情绪
 * 4. macro     : 宏观与择时
 * 5. cockpit   : 投研指挥舱
 */
import { safeLog } from './core.mjs';
import { executeDataTool } from './datahub-client.mjs';
import { buildIntradayTimeline, cleanSecurityName, normalizeMinuteBars, watchlistSymbol } from './asset-datahub.mjs';

export const MARKET_HUB_VIEWS = Object.freeze([
  { id: 'dashboard', label: '市场全景', href: '#/market' },
  { id: 'ranking', label: '综合排名', href: '#/market?view=ranking' },
  { id: 'sectors', label: '板块与情绪', href: '#/market?view=sectors' },
]);

export const MARKET_COCKPIT_VIEW = Object.freeze({
  id: 'cockpit',
  label: '投研指挥舱',
  href: '#/simulation/cockpit',
});

export const SCALE_BAROMETER_INDICES = Object.freeze([
  { code: '000016.SH', shortCode: '000016', label: '上证50', slot: 1 },
  { code: '000300.SH', shortCode: '000300', label: '沪深300', slot: 2 },
  { code: '000905.SH', shortCode: '000905', label: '中证500', slot: 3 },
  { code: '000852.SH', shortCode: '000852', label: '中证1000', slot: 4 },
  { code: '399006.SZ', shortCode: '399006', label: '创业板指', slot: 5 },
  { code: '000688.SH', shortCode: '000688', label: '科创50', slot: 6 },
]);

export const CROSS_ASSET_ETFS = Object.freeze([
  { code: '518880.SH', label: '黄金ETF', tag: '避险' },
  { code: '511090.SH', label: '30年国债ETF', tag: '利率' },
  { code: '512400.SH', label: '有色ETF', tag: '周期' },
  { code: '159981.SZ', label: '能化ETF', tag: '大宗' },
  { code: '510880.SH', label: '红利ETF', tag: '防御' },
]);

const PERIOD_LABELS = Object.freeze({
  today: '今日',
  '5d': '5日',
  '10d': '10日',
});

function toNum(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function fmtPrice(v, digits = 2) {
  const n = toNum(v);
  if (n === null) return '—';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function fmtSignedPct(v, digits = 2) {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`;
}

function fmtSignedNum(v, digits = 2) {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}`;
}

function fmtMoney(v, { signed = false } = {}) {
  const n = toNum(v);
  if (n === null) return '—';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e12) return `${sign}${(abs / 1e12).toFixed(2)}万亿`;
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(abs >= 1e10 ? 1 : 2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1)}万`;
  return `${sign}${abs.toFixed(0)}`;
}

function fmtHmsInt(raw) {
  const n = toNum(raw);
  if (n === null || n <= 0) return '—';
  const padded = String(Math.round(n)).padStart(6, '0');
  return `${padded.slice(0, 2)}:${padded.slice(2, 4)}`;
}

function isStName(name) {
  return /^(?:\*?ST|S\*?ST|SST)/i.test(String(name || '').trim());
}

function beijingTodayYmd(offsetDays = 0) {
  const target = offsetDays ? new Date(Date.now() + offsetDays * 86400000) : new Date();
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(target);
  } catch {
    return target.toISOString().slice(0, 10);
  }
}

/** True during Beijing A-share matched trading hours (Mon-Fri 09:25-11:30 / 13:00-15:05). */
export function isMarketTradingSession(now = new Date()) {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: 'Asia/Shanghai',
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).formatToParts(now);
    const wd = parts.find((p) => p.type === 'weekday')?.value || '';
    if (wd === 'Sat' || wd === 'Sun') return false;
    const hh = Number(parts.find((p) => p.type === 'hour')?.value || 0);
    const mm = Number(parts.find((p) => p.type === 'minute')?.value || 0);
    const mins = hh * 60 + mm;
    return (mins >= 9 * 60 + 25 && mins <= 11 * 60 + 30) || (mins >= 13 * 60 && mins <= 15 * 60 + 5);
  } catch {
    return false;
  }
}

/** True when all-A quote rows look like pre-open cleared quotes (no valid price or zero turnover across all stocks). */
export function isPreOpenQuotes(rows = []) {
  if (!Array.isArray(rows) || !rows.length) return true;
  let hasPosAmount = false;
  let hasAmountKey = false;
  let hasValidPrice = false;
  let hasNonzeroPct = false;
  for (const r of rows) {
    if (!r || typeof r !== 'object') continue;
    const status = String(r.trade_status || '').toLowerCase();
    if (status === 'suspended' || status === 'unlisted' || status === 'delisted') continue;
    if (Object.hasOwn(r, 'amount')) {
      hasAmountKey = true;
      const amt = toNum(r.amount);
      if (amt !== null && amt > 0) hasPosAmount = true;
    }
    const px = toNum(r.price);
    if (px !== null && px > 0) hasValidPrice = true;
    const pct = toNum(r.change_pct);
    if (pct !== null && pct !== 0) hasNonzeroPct = true;
    if (hasPosAmount && hasValidPrice) return false;
  }
  if (!hasValidPrice) return true;
  if (hasAmountKey && !hasPosAmount) return true;
  return !hasPosAmount && !hasNonzeroPct;
}

/** True when sector flow rows have zero populated main_net values (e.g., pre-open before 09:30). */
export function isPreOpenFlows(rows = []) {
  if (!Array.isArray(rows) || !rows.length) return true;
  return !rows.some((r) => r && typeof r === 'object' && toNum(r.main_net) !== null);
}

function loadCachedFlows(kind) {
  try {
    const raw = globalThis.localStorage?.getItem(`rwb.market.lastValidFlows.${kind}.v1`);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && Array.isArray(parsed.rows) && parsed.rows.length && !isPreOpenFlows(parsed.rows)) {
      return parsed;
    }
  } catch {
    // ignore storage errors
  }
  return null;
}

function saveCachedFlows(kind, rows, tradeDate) {
  try {
    if (!Array.isArray(rows) || !rows.length || isPreOpenFlows(rows)) return;
    globalThis.localStorage?.setItem(
      `rwb.market.lastValidFlows.${kind}.v1`,
      JSON.stringify({ tradeDate: tradeDate || '', rows }),
    );
  } catch {
    // ignore storage errors
  }
}

export function resolveHubView(rawView = 'dashboard') {
  if (rawView === 'ranking' || rawView === 'sectors' || rawView === 'macro' || rawView === 'cockpit') return rawView;
  return 'dashboard';
}

/** Normalize A-share limit-up pool rows from EastMoney (`get_stock_board dataset=limit_up_pool`). */
export function normalizeLimitUpRows(rawRows = []) {
  const out = [];
  for (const r of Array.isArray(rawRows) ? rawRows : []) {
    if (!r || typeof r !== 'object') continue;
    const code6 = String(r.c || r.code || '').trim();
    if (!code6) continue;
    const mkt = r.m === 1 || code6.startsWith('6') ? 'SH' : code6.startsWith('8') || code6.startsWith('4') || code6.startsWith('92') ? 'BJ' : 'SZ';
    const symbol = code6.includes('.') ? code6.toUpperCase() : `${code6}.${mkt}`;
    const rawP = toNum(r.p ?? r.price);
    const price = rawP !== null ? (r.p !== undefined && rawP > 500 ? rawP / 1000 : rawP) : null;
    const zttj = r.zttj && typeof r.zttj === 'object' ? r.zttj : null;
    const days = toNum(zttj?.days);
    const ct = toNum(zttj?.ct);
    const name = cleanSecurityName(r.n || r.name || symbol);
    const firstSealRaw = toNum(r.fbt);
    const brokenCount = Math.max(0, toNum(r.zbc) ?? 0);
    const sealFund = toNum(r.fund);
    const floatMv = toNum(r.ltsz);
    const sealRatioPct = floatMv && floatMv > 0 && sealFund !== null ? (sealFund / floatMv) * 100 : null;
    out.push({
      symbol,
      code: code6,
      name,
      price,
      changePct: toNum(r.zdp ?? r.change_pct),
      amount: toNum(r.amount),
      floatMv,
      turnoverPct: toNum(r.hs),
      streak: Math.max(1, toNum(r.lbc) ?? 1),
      brokenCount,
      firstSealRaw,
      firstSeal: fmtHmsInt(r.fbt),
      lastSeal: fmtHmsInt(r.lbt),
      sealFund,
      sealRatioPct,
      isOneWord: Boolean(firstSealRaw !== null && firstSealRaw > 0 && firstSealRaw <= 92505 && brokenCount === 0),
      isSt: isStName(name),
      industry: String(r.hybk || '其他').trim() || '其他',
      streakDesc: days && ct && days > ct ? `${days}天${ct}板` : '',
    });
  }
  out.sort((a, b) => b.streak - a.streak || (b.sealFund || 0) - (a.sealFund || 0));
  return out;
}

/** Compute market-wide A-share breadth, median return, total turnover, histogram & gainers/losers. */
export function computeMarketBreadth(quoteRows = [], limitUpRows = []) {
  let up = 0;
  let down = 0;
  let flat = 0;
  let limitUp = 0;
  let limitDown = 0;
  let totalAmount = 0;
  const pcts = [];
  const validRows = [];
  const bins = [
    { label: '跌停', min: -Infinity, max: -9.85, count: 0, tone: 'down' },
    { label: '-7~-10', min: -9.85, max: -7, count: 0, tone: 'down' },
    { label: '-5~-7', min: -7, max: -5, count: 0, tone: 'down' },
    { label: '-3~-5', min: -5, max: -3, count: 0, tone: 'down' },
    { label: '-1~-3', min: -3, max: -1, count: 0, tone: 'down' },
    { label: '-1~0', min: -1, max: 0, count: 0, tone: 'down' },
    { label: '0~1', min: 0, max: 1, count: 0, tone: 'up' },
    { label: '1~3', min: 1, max: 3, count: 0, tone: 'up' },
    { label: '3~5', min: 3, max: 5, count: 0, tone: 'up' },
    { label: '5~7', min: 5, max: 7, count: 0, tone: 'up' },
    { label: '7~10', min: 7, max: 9.85, count: 0, tone: 'up' },
    { label: '涨停', min: 9.85, max: Infinity, count: 0, tone: 'up' },
  ];

  for (const r of Array.isArray(quoteRows) ? quoteRows : []) {
    if (!r || typeof r !== 'object') continue;
    const status = String(r.trade_status || '').toLowerCase();
    if (status === 'suspended' || status === 'unlisted' || status === 'delisted') continue;
    const amt = toNum(r.amount);
    if (amt !== null && amt > 0) totalAmount += amt;
    const px = toNum(r.price);
    const pct = toNum(r.change_pct);
    if (px === null || px <= 0 || pct === null) continue;
    pcts.push(pct);
    if (pct > 0) up += 1;
    else if (pct < 0) down += 1;
    else flat += 1;

    const lu = toNum(r.limit_up_price);
    const ld = toNum(r.limit_down_price);
    const isLu = (px !== null && lu !== null && lu > 0 && px >= lu - 0.005) || pct >= 9.85;
    const isLd = (px !== null && ld !== null && ld > 0 && px <= ld + 0.005) || pct <= -9.85;
    if (isLu) limitUp += 1;
    if (isLd) limitDown += 1;

    if (isLd) bins[0].count += 1;
    else if (isLu) bins[bins.length - 1].count += 1;
    else {
      for (let i = 1; i < bins.length - 1; i += 1) {
        if (pct >= bins[i].min && pct < bins[i].max) {
          bins[i].count += 1;
          break;
        }
      }
    }
    const sym = String(r.asset || r.symbol || r.code || '').trim();
    if (sym && px !== null && px > 0) {
      validRows.push({
        symbol: sym,
        name: cleanSecurityName(r.name || sym),
        price: px,
        changePct: pct,
        amount: amt,
        turnoverPct: toNum(r.turnover_rate_pct),
      });
    }
  }

  pcts.sort((a, b) => a - b);
  const medianPct = pcts.length ? pcts[Math.floor(pcts.length / 2)] : null;
  const totalValid = up + down + flat;
  const sortedByPct = [...validRows].sort((a, b) => b.changePct - a.changePct);
  const gainers = sortedByPct.slice(0, 10);
  const losers = sortedByPct.slice(-10).reverse();

  return {
    up,
    down,
    flat,
    totalValid,
    limitUp: Array.isArray(limitUpRows) && limitUpRows.length ? limitUpRows.length : limitUp,
    limitDown,
    totalAmount,
    medianPct,
    bins,
    gainers,
    losers,
  };
}

/** Build structured live market recap prompt for 1-click AI research handoff. */
export function buildMarketRecapPrompt(state = {}, breadth = null) {
  const lines = ['请基于以下当前实盘市场快照，撰写一份结构化的买方盘后复盘简报（包含：大盘与风格定性、资金主线与题材持续性判断、宏观与风险信号评估、明日重点跟踪方向）：', ''];
  const indices = Array.isArray(state.globalIndices) ? state.globalIndices : [];
  if (indices.length) {
    lines.push('【全球核心指数】');
    for (const idx of indices) {
      lines.push(`- ${cleanSecurityName(idx.name || idx.index_id)} (${idx.code || idx.index_id}): ${fmtPrice(idx.price)} (${fmtSignedPct(idx.change_pct)})`);
    }
    lines.push('');
  }
  if (breadth && breadth.totalValid) {
    const sessionTag = state.quotesPreviousSession && state.quotesTradeDate ? `（前一交易日 ${state.quotesTradeDate}）` : '';
    lines.push(`【A 股市场温度与广度${sessionTag}】`);
    lines.push(`- 上涨 ${breadth.up} / 下跌 ${breadth.down} / 平盘 ${breadth.flat}，涨停 ${breadth.limitUp} / 跌停 ${breadth.limitDown}`);
    lines.push(`- 全市场成交额 ${fmtMoney(breadth.totalAmount)}，涨跌幅中位数 ${fmtSignedPct(breadth.medianPct)}`);
    lines.push('');
  }
  const flows = [...(Array.isArray(state.industryFlows) ? state.industryFlows : [])]
    .filter((r) => toNum(r.main_net) !== null)
    .sort((a, b) => (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity))
    .slice(0, 6);
  if (flows.length) {
    lines.push('【今日行业主力净流入 Top 6】');
    for (const f of flows) {
      lines.push(`- ${f.name}: 涨跌 ${fmtSignedPct(f.change_pct)}，主力净流入 ${fmtMoney(f.main_net, { signed: true })}`);
    }
    lines.push('');
  }
  const lu = Array.isArray(state.limitUpRows) ? state.limitUpRows : [];
  if (lu.length) {
    lines.push(`【今日涨停情绪（共 ${lu.length} 只）】`);
    for (const r of lu.slice(0, 6)) {
      lines.push(`- ${r.name} (${r.symbol}): ${r.streak}连板，${r.industry}，封单 ${fmtMoney(r.sealFund)}`);
    }
    lines.push('');
  }
  const six = Array.isArray(state.macroSixCycle) && state.macroSixCycle.length ? state.macroSixCycle.at(-1) : null;
  const usd = Array.isArray(state.macroUsdLiquidity) && state.macroUsdLiquidity.length ? state.macroUsdLiquidity.at(-1) : null;
  const cds = Array.isArray(state.macroForeignSentiment) && state.macroForeignSentiment.length ? state.macroForeignSentiment.at(-1) : null;
  if (six || usd || cds) {
    lines.push('【宏观与跨资产信号】');
    if (six) lines.push(`- 宏观六周期: Stage ${six.stage} ${six.stage_name || ''}，推荐 ${six.recommend_assets || '—'}，DR007平滑 ${six.money_dr007_smoothed ?? '—'}%`);
    if (usd) lines.push(`- 美元流动性总分: ${fmtSignedNum(usd.total)}`);
    if (cds) lines.push(`- 中国 5Y CDS: ${cds.china_cds ?? '—'} bp`);
  }
  return lines.join('\n').trim();
}

export function createMarketHubController({
  api,
  onChange = () => {},
  getWatchlistSymbols = () => null,
  onToggleWatchlist = null,
  onOpenRecap = null,
} = {}) {
  const state = {
    activeView: 'dashboard',
    loading: false,
    macroLoading: false,
    livePollingActive: false,
    lastUpdatedAt: '',
    globalIndices: [],
    allQuotes: [],
    quotesTradeDate: '',
    quotesPreviousSession: false,
    crossAssetByCode: {},
    scaleSeriesByCode: {},
    industryFlows: [],
    flowsTradeDate: '',
    flowsPreviousSession: false,
    flowsFallbackPeriod: '',
    sectorFlowsByKey: {},
    limitUpRows: [],
    limitUpDate: '',
    sectorKind: 'industry',
    sectorPeriod: 'today',
    selectedBoardId: '',
    selectedBoardName: '',
    boardMembersById: {},
    boardMembersLoading: false,
    previewSymbol: '',
    previewName: '',
    previewTab: isMarketTradingSession() ? 'timeshare' : 'kline',
    previewLoading: false,
    previewTsLoading: false,
    previewBarsBySymbol: {},
    previewTsBySymbol: {},
    previewList: [],
    upcomingEvents: [],
    macroSixCycle: [],
    macroImpliedCycle: [],
    macroMultiAsset: [],
    macroTiming: [],
    macroUsdLiquidity: [],
    macroForeignSentiment: [],
    macroGoldDaily: [],
    macroGoldKline: [],
    watchedSet: null,
    cockpitLoading: false,
    cockpitBusy: false,
    cockpitError: '',
    cockpitProfile: 'aggressive',
    cockpitOverview: null,
    cockpitFactors: null,
    cockpitIndustries: null,
    cockpitJournal: null,
    cockpitFactorCategory: '',
    cockpitFactorAudit: '',
    cockpitFactorQuery: '',
    cockpitFactorSort: 'oos_icir',
    cockpitIndustrySort: 'ret_20d',
    loaded: { dashboard: false, ranking: false, sectors: false, macro: false, cockpit: false },
  };

  let generation = 0;
  let livePollTimer = null;

  function syncWatchedSet() {
    try {
      const s = getWatchlistSymbols?.();
      state.watchedSet = s instanceof Set ? s : null;
    } catch {
      state.watchedSet = null;
    }
  }

  function stopLivePolling() {
    if (livePollTimer) {
      clearInterval(livePollTimer);
      livePollTimer = null;
    }
    state.livePollingActive = false;
  }

  function stampNow() {
    try {
      return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date());
    } catch {
      return '';
    }
  }

  async function safeTool(tool, args, { scope = 'market', refresh = false, acceptPartial = false } = {}) {
    try {
      const res = await executeDataTool(api, tool, args, { scope, refresh });
      const rows = Array.isArray(res?.rows) ? res.rows : [];
      if (res && (res.data_success !== false || (acceptPartial && rows.length > 0)) && Array.isArray(res.rows)) {
        return { ok: true, rows, asOf: res.as_of || '', providerMetadata: res.provider_metadata || {} };
      }
      return { ok: false, rows: [], asOf: '', providerMetadata: {} };
    } catch (err) {
      safeLog('market_hub_tool_failed', { tool, status: err?.code || 'failed' });
      return { ok: false, rows: [], asOf: '', providerMetadata: {} };
    }
  }

  function startLivePolling() {
    stopLivePolling();
    const shouldPoll = ['dashboard', 'ranking', 'sectors'].includes(state.activeView) && isMarketTradingSession();
    state.livePollingActive = shouldPoll;
    if (!shouldPoll || typeof setInterval !== 'function') return;
    livePollTimer = setInterval(async () => {
      if (!isMarketTradingSession() || typeof document === 'undefined' || document.hidden) {
        if (!isMarketTradingSession()) {
          stopLivePolling();
          onChange();
        }
        return;
      }
      const ticket = generation;
      await Promise.allSettled([
        loadAllQuotes(true, ticket),
        state.activeView === 'dashboard'
          ? safeTool('get_index_quote', { index_set: 'global-v1', refresh: true }, { scope: 'market', refresh: true }).then((r) => {
              if (ticket === generation && r.ok && r.rows.length) state.globalIndices = r.rows;
            })
          : Promise.resolve(),
        state.activeView === 'sectors' || state.activeView === 'dashboard'
          ? loadSectorFlows(state.sectorKind, state.sectorPeriod, true)
          : Promise.resolve(),
      ]);
      if (ticket !== generation) return;
      state.lastUpdatedAt = stampNow();
      syncWatchedSet();
      onChange();
    }, 25000);
  }

  async function loadLimitUp(refresh = false) {
    const base = new Date();
    for (let offset = 0; offset <= 5; offset += 1) {
      const d = new Date(base.getTime() - offset * 86400000);
      const day = d.getDay();
      if (offset > 0 && (day === 0 || day === 6)) continue;
      let ymd;
      try {
        ymd = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d);
      } catch {
        ymd = d.toISOString().slice(0, 10);
      }
      const res = await safeTool('get_stock_board', { dataset: 'limit_up_pool', date: ymd }, { scope: 'market', refresh });
      if (res.ok && res.rows.length) {
        state.limitUpRows = normalizeLimitUpRows(res.rows);
        state.limitUpDate = ymd;
        return;
      }
    }
  }

  async function loadSectorFlows(kind, period, refresh = false) {
    const key = `${kind}:${period}`;
    if (!refresh && Array.isArray(state.sectorFlowsByKey[key]) && state.sectorFlowsByKey[key].length && !isPreOpenFlows(state.sectorFlowsByKey[key])) return;
    const res = await safeTool('get_index_profile', { dataset: 'flows', kind, period }, { scope: 'market', refresh });
    if (res.ok && res.rows.length && !isPreOpenFlows(res.rows)) {
      const tradeDate = String(res.providerMetadata?.fallback_trade_date || res.asOf || '').slice(0, 10);
      const isPrev = Boolean(res.providerMetadata?.previous_session_fallback) || (period === 'today' && Boolean(tradeDate) && tradeDate < beijingTodayYmd());
      state.sectorFlowsByKey = { ...state.sectorFlowsByKey, [key]: res.rows };
      if (kind === 'industry' && period === 'today') {
        state.industryFlows = res.rows;
        state.flowsTradeDate = tradeDate;
        state.flowsPreviousSession = isPrev;
        state.flowsFallbackPeriod = '';
      }
      if (period === 'today') saveCachedFlows(kind, res.rows, tradeDate);
      return;
    }
    if (period === 'today') {
      const cached = loadCachedFlows(kind);
      if (cached) {
        state.sectorFlowsByKey = { ...state.sectorFlowsByKey, [key]: cached.rows };
        if (kind === 'industry') {
          state.industryFlows = cached.rows;
          state.flowsTradeDate = cached.tradeDate || '';
          state.flowsPreviousSession = true;
          state.flowsFallbackPeriod = '';
        }
        return;
      }
      const fallback5d = await safeTool('get_index_profile', { dataset: 'flows', kind, period: '5d' }, { scope: 'market', refresh });
      if (fallback5d.ok && fallback5d.rows.length && !isPreOpenFlows(fallback5d.rows)) {
        state.sectorFlowsByKey = { ...state.sectorFlowsByKey, [key]: fallback5d.rows, [`${kind}:5d`]: fallback5d.rows };
        if (kind === 'industry') {
          state.industryFlows = fallback5d.rows;
          state.flowsTradeDate = String(fallback5d.asOf || '').slice(0, 10);
          state.flowsPreviousSession = true;
          state.flowsFallbackPeriod = '5d';
        }
      }
    }
  }

  async function loadAllQuotes(refresh = false, ticket = null) {
    if (!refresh && state.allQuotes.length && !isPreOpenQuotes(state.allQuotes)) return;
    const r = await safeTool('get_stock_quote', { exchange: 'ALL' }, { scope: 'market', refresh });
    if ((ticket === null || ticket === generation) && r.ok && r.rows.length) {
      if (isPreOpenQuotes(r.rows) && state.allQuotes.length && !isPreOpenQuotes(state.allQuotes)) {
        return;
      }
      if (!isPreOpenQuotes(r.rows)) {
        const tradeDate = String(r.providerMetadata?.fallback_trade_date || r.asOf || '').slice(0, 10);
        state.allQuotes = r.rows;
        state.quotesTradeDate = tradeDate;
        state.quotesPreviousSession = Boolean(r.providerMetadata?.previous_session_fallback) || (Boolean(tradeDate) && tradeDate < beijingTodayYmd());
      } else if (!state.allQuotes.length) {
        state.allQuotes = r.rows;
      }
    }
  }

  async function loadScaleIndices(refresh = false, ticket = null) {
    const endDate = beijingTodayYmd();
    const startObj = new Date(Date.now() - 100 * 86400000);
    let startDate;
    try {
      startDate = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(startObj);
    } catch {
      startDate = startObj.toISOString().slice(0, 10);
    }
    await Promise.allSettled(
      SCALE_BAROMETER_INDICES.map(async (item) => {
        if (!refresh && Array.isArray(state.scaleSeriesByCode[item.code]) && state.scaleSeriesByCode[item.code].length >= 5) return;
        const r = await safeTool('get_index_kline', { index: item.code, start_date: startDate, end_date: endDate }, { scope: 'market', refresh });
        if ((ticket === null || ticket === generation) && r.ok && r.rows.length) {
          state.scaleSeriesByCode = { ...state.scaleSeriesByCode, [item.code]: r.rows };
        }
      }),
    );
  }

  async function loadBoardMembers(boardId, boardName = '') {
    if (!boardId) return;
    state.selectedBoardId = boardId;
    if (boardName) state.selectedBoardName = boardName;
    if (Array.isArray(state.boardMembersById[boardId]) && state.boardMembersById[boardId].length) {
      onChange();
      return;
    }
    state.boardMembersLoading = true;
    onChange();
    const [res] = await Promise.all([
      safeTool('get_index_profile', { dataset: 'members', kind: state.sectorKind, board_id: boardId }, { scope: 'market' }),
      loadAllQuotes(false),
    ]);
    state.boardMembersLoading = false;
    if (res.ok && res.rows.length) {
      state.boardMembersById = { ...state.boardMembersById, [boardId]: res.rows };
    }
    onChange();
  }

  async function loadCrossAssetTape(refresh = false, ticket = null) {
    await Promise.allSettled(
      CROSS_ASSET_ETFS.map(async (item) => {
        if (!refresh && state.crossAssetByCode[item.code]) return;
        const r = await safeTool('get_fund_quote', { windcode: item.code }, { scope: 'market', refresh });
        if ((ticket === null || ticket === generation) && r.ok && r.rows.length) {
          const latest = r.rows.at(-1);
          if (latest) state.crossAssetByCode = { ...state.crossAssetByCode, [item.code]: latest };
        }
      }),
    );
  }

  async function loadPreviewTimeshare(symbol) {
    if (!symbol || /\.BJ$/i.test(symbol)) return;
    if (state.previewTsBySymbol[symbol]?.points?.length) return;
    state.previewTsLoading = true;
    onChange();
    const today = beijingTodayYmd(0);
    let minuteBars = [];
    const r1 = await safeTool('get_stock_quote', { assets: [symbol], begin: `${today} 09:25:00`, end: `${today} 15:00:00` }, { scope: 'market' });
    if (r1.ok && r1.rows.length) {
      minuteBars = normalizeMinuteBars(r1.rows, symbol);
    }
    if (!minuteBars.length) {
      const r2 = await safeTool('get_stock_kline', { asset: symbol, start_date: beijingTodayYmd(-7), end_date: today, period: '1m' }, { scope: 'market' });
      if (r2.ok && r2.rows.length) {
        minuteBars = normalizeMinuteBars(r2.rows, symbol);
      }
    }
    state.previewTsLoading = false;
    if (minuteBars.length) {
      const q = state.allQuotes.find((r) => r.asset === symbol) || null;
      const px = toNum(q?.price);
      const chg = toNum(q?.change);
      const prevClose = px !== null && chg !== null ? px - chg : toNum(q?.previous_close);
      const timeline = buildIntradayTimeline(minuteBars, { prevClose, days: 1 });
      if (timeline) {
        state.previewTsBySymbol = { ...state.previewTsBySymbol, [symbol]: timeline };
      }
    }
    onChange();
  }

  async function loadPreviewKline(symbol) {
    if (!symbol || /\.BJ$/i.test(symbol)) return;
    if (Array.isArray(state.previewBarsBySymbol[symbol]) && state.previewBarsBySymbol[symbol].length >= 2) return;
    state.previewLoading = true;
    onChange();
    const res = await safeTool(
      'get_stock_kline',
      { asset: symbol, view: 'history', adjustment: 'qfq', start_date: beijingTodayYmd(-100), end_date: beijingTodayYmd(-1) },
      { scope: 'market' },
    );
    state.previewLoading = false;
    if (res.ok && res.rows.length) {
      state.previewBarsBySymbol = { ...state.previewBarsBySymbol, [symbol]: res.rows };
    }
    onChange();
  }

  async function openStockPreview(symbol, name = '', siblingList = null) {
    if (!symbol) return;
    state.previewSymbol = symbol;
    state.previewName = name || symbol;
    if (Array.isArray(siblingList) && siblingList.length) {
      state.previewList = siblingList;
    }
    syncWatchedSet();
    onChange();
    if (state.previewTab === 'timeshare') {
      await loadPreviewTimeshare(symbol);
    } else {
      await loadPreviewKline(symbol);
    }
  }

  function stepPreview(delta) {
    const list = Array.isArray(state.previewList) ? state.previewList : [];
    if (!list.length || !state.previewSymbol) return;
    const idx = list.findIndex((it) => it.symbol === state.previewSymbol);
    const nextIdx = idx < 0 ? 0 : (idx + delta + list.length) % list.length;
    const item = list[nextIdx];
    if (item?.symbol) void openStockPreview(item.symbol, item.name);
  }

  async function loadGlobalIndices(refresh = false, ticket = null) {
    const hasLivePrice = (rows) => Array.isArray(rows) && rows.some((row) => toNum(row?.price) !== null);
    let r = await safeTool('get_index_quote', { index_set: 'global-v1', refresh }, { scope: 'market', refresh, acceptPartial: true });
    if ((!r.ok || !hasLivePrice(r.rows)) && !refresh) {
      r = await safeTool('get_index_quote', { index_set: 'global-v1', refresh: true }, { scope: 'market', refresh: true, acceptPartial: true });
    }
    let rows = r.ok && r.rows.length ? r.rows : [];
    const needsCnFill = !rows.length || rows.some((row) => String(row?.market || '').toUpperCase() === 'CN' && toNum(row?.price) === null);
    if (needsCnFill) {
      const core = await safeTool('get_index_quote', { index_set: 'core-v1', refresh: true }, { scope: 'market', refresh: true, acceptPartial: true });
      if (core.ok && core.rows.length) {
        const coreByCode = new Map(core.rows.map((c) => [String(c.asset || c.code || '').toUpperCase(), c]));
        if (rows.length) {
          rows = rows.map((row) => {
            if (toNum(row?.price) !== null) return row;
            const c = coreByCode.get(String(row.code || row.asset || '').toUpperCase());
            return c ? { ...row, price: c.price, change: c.change, change_pct: c.change_pct, as_of: c.as_of || row.as_of } : row;
          });
        } else {
          rows = core.rows
            .filter((c) => ['000001.SH', '000300.SH', '399006.SZ'].includes(String(c.asset || '').toUpperCase()))
            .map((c) => ({ ...c, market: 'CN', code: c.asset || c.code, index_id: c.asset || c.code }));
        }
      }
    }
    if ((ticket === null || ticket === generation) && rows.length) {
      state.globalIndices = rows;
      onChange();
    }
  }

  async function loadDashboard({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    syncWatchedSet();
    onChange();
    await Promise.allSettled([
      loadGlobalIndices(refresh, ticket),
      loadAllQuotes(refresh, ticket).then(() => { if (ticket === generation) onChange(); }),
      loadScaleIndices(refresh, ticket).then(() => { if (ticket === generation) onChange(); }),
      loadCrossAssetTape(refresh, ticket).then(() => { if (ticket === generation) onChange(); }),
      loadSectorFlows('industry', 'today', refresh).then(() => { if (ticket === generation) onChange(); }),
      loadLimitUp(refresh).then(() => { if (ticket === generation) onChange(); }),
      safeTool('get_macro_allocation_signals', { view: 'six_cycle' }, { scope: 'market', refresh }).then((r) => {
        if (ticket === generation && r.ok && r.rows.length) { state.macroSixCycle = r.rows; onChange(); }
      }),
      safeTool('get_macro_allocation_signals', { view: 'usd_liquidity' }, { scope: 'market', refresh }).then((r) => {
        if (ticket === generation && r.ok && r.rows.length) { state.macroUsdLiquidity = r.rows; onChange(); }
      }),
      safeTool('get_macro_allocation_signals', { view: 'foreign_sentiment' }, { scope: 'market', refresh }).then((r) => {
        if (ticket === generation && r.ok && r.rows.length) { state.macroForeignSentiment = r.rows; onChange(); }
      }),
      safeTool('get_economic_calendar', { scope: 'official_schedule', source_id: 'fed_fomc' }, { scope: 'calendar', refresh }).then((r) => {
        if (ticket === generation && r.ok && r.rows.length) { state.upcomingEvents = r.rows; onChange(); }
      }),
    ]);
    if (ticket !== generation) return;
    state.loading = false;
    state.loaded.dashboard = true;
    state.lastUpdatedAt = stampNow();
    syncWatchedSet();
    onChange();
  }

  async function loadRanking({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    onChange();
    await loadAllQuotes(refresh, ticket);
    if (ticket !== generation) return;
    state.loading = false;
    state.loaded.ranking = true;
    state.lastUpdatedAt = stampNow();
    onChange();
  }

  async function loadSectors({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    onChange();
    await Promise.allSettled([
      loadLimitUp(refresh),
      loadSectorFlows(state.sectorKind, state.sectorPeriod, refresh),
      loadAllQuotes(false, ticket),
    ]);
    if (ticket !== generation) return;
    state.loading = false;
    state.loaded.sectors = true;
    state.lastUpdatedAt = stampNow();
    onChange();
  }

  async function loadMacro({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    state.macroLoading = true;
    onChange();
    const bindView = (args, assign) =>
      safeTool('get_macro_allocation_signals', args, { scope: 'market', refresh }).then((r) => {
        if (ticket === generation && r.ok && r.rows.length) {
          assign(r.rows);
          onChange();
        }
      });
    await Promise.allSettled([
      bindView({ view: 'six_cycle' }, (rows) => { state.macroSixCycle = rows; }),
      bindView({ view: 'implied_cycle' }, (rows) => { state.macroImpliedCycle = rows; }),
      bindView({ view: 'gold_daily', limit: 60 }, (rows) => { state.macroGoldDaily = rows; }),
      bindView({ view: 'gold_kline', limit: 60 }, (rows) => { state.macroGoldKline = rows; }),
      bindView({ view: 'multi_asset' }, (rows) => { state.macroMultiAsset = rows; }),
      bindView({ view: 'usd_liquidity' }, (rows) => { state.macroUsdLiquidity = rows; }),
      bindView({ view: 'foreign_sentiment' }, (rows) => { state.macroForeignSentiment = rows; }),
      bindView({ view: 'timing' }, (rows) => { state.macroTiming = rows; }),
    ]);
    if (ticket !== generation) return;
    state.loading = false;
    state.macroLoading = false;
    state.loaded.macro = true;
    state.lastUpdatedAt = stampNow();
    onChange();
  }

  let cockpitOverviewSeq = 0;
  let cockpitFactorsSeq = 0;
  let cockpitIndustriesSeq = 0;

  async function loadCockpit({ refresh = false } = {}) {
    const ticket = ++generation;
    const ovSeq = ++cockpitOverviewSeq;
    const facSeq = ++cockpitFactorsSeq;
    const indSeq = ++cockpitIndustriesSeq;
    state.cockpitLoading = true;
    state.cockpitError = '';
    onChange();
    const safeGet = async (fn, fallback) => {
      if (typeof fn !== 'function') return fallback;
      try {
        return await fn();
      } catch (err) {
        state.cockpitError = err?.message || '指挥舱接口读取失败';
        return fallback;
      }
    };
    const requestedProfile = state.cockpitProfile;
    const [overview, factors, industries, journal] = await Promise.all([
      safeGet(() => api.pitCockpitOverview?.(requestedProfile), null),
      safeGet(
        () =>
          api.pitCockpitFactors?.({
            category: state.cockpitFactorCategory,
            audit_status: state.cockpitFactorAudit,
            q: state.cockpitFactorQuery,
            sort_by: state.cockpitFactorSort,
          }),
        null,
      ),
      safeGet(() => api.pitCockpitIndustries?.({ sort_by: state.cockpitIndustrySort }), null),
      safeGet(() => api.pitCockpitJournal?.({}), null),
    ]);
    if (ticket !== generation) return;
    if (overview !== null && ovSeq === cockpitOverviewSeq && requestedProfile === state.cockpitProfile) {
      state.cockpitOverview = overview;
    }
    if (factors !== null && facSeq === cockpitFactorsSeq) state.cockpitFactors = factors;
    if (industries !== null && indSeq === cockpitIndustriesSeq) state.cockpitIndustries = industries;
    if (journal !== null) state.cockpitJournal = journal;
    if (ovSeq === cockpitOverviewSeq) state.cockpitLoading = false;
    state.loaded.cockpit = true;
    if (refresh || !state.lastUpdatedAt) state.lastUpdatedAt = stampNow();
    onChange();
  }

  async function setCockpitProfile(profile) {
    const next = profile === 'balanced' ? 'balanced' : 'aggressive';
    if (next === state.cockpitProfile) return;
    state.cockpitProfile = next;
    const seq = ++cockpitOverviewSeq;
    if (typeof api.pitCockpitOverview === 'function') {
      state.cockpitLoading = true;
      onChange();
      try {
        const overview = await api.pitCockpitOverview(next);
        if (seq !== cockpitOverviewSeq || next !== state.cockpitProfile) return;
        state.cockpitOverview = overview;
        state.cockpitError = '';
      } catch (err) {
        if (seq !== cockpitOverviewSeq || next !== state.cockpitProfile) return;
        state.cockpitError = err?.message || '切换配置偏好失败';
      } finally {
        if (seq === cockpitOverviewSeq) {
          state.cockpitLoading = false;
          onChange();
        }
      }
    } else {
      onChange();
    }
  }

  async function filterCockpitFactors({ category, audit_status, q, sort_by } = {}) {
    if (category !== undefined) state.cockpitFactorCategory = category;
    if (audit_status !== undefined) state.cockpitFactorAudit = audit_status;
    if (q !== undefined) state.cockpitFactorQuery = q;
    if (sort_by !== undefined) state.cockpitFactorSort = sort_by;
    const seq = ++cockpitFactorsSeq;
    if (typeof api.pitCockpitFactors === 'function') {
      try {
        const res = await api.pitCockpitFactors({
          category: state.cockpitFactorCategory,
          audit_status: state.cockpitFactorAudit,
          q: state.cockpitFactorQuery,
          sort_by: state.cockpitFactorSort,
        });
        if (seq !== cockpitFactorsSeq) return;
        state.cockpitFactors = res;
      } catch (err) {
        if (seq !== cockpitFactorsSeq) return;
        state.cockpitError = err?.message || '筛选因子失败';
      }
    }
    onChange();
  }

  async function sortCockpitIndustries(sortBy = 'ret_20d') {
    state.cockpitIndustrySort = sortBy || 'ret_20d';
    const seq = ++cockpitIndustriesSeq;
    if (typeof api.pitCockpitIndustries === 'function') {
      try {
        const res = await api.pitCockpitIndustries({ sort_by: state.cockpitIndustrySort });
        if (seq !== cockpitIndustriesSeq) return;
        state.cockpitIndustries = res;
      } catch (err) {
        if (seq !== cockpitIndustriesSeq) return;
        state.cockpitError = err?.message || '排序行业周期失败';
      }
    }
    onChange();
  }

  async function refreshJournalOnly() {
    if (typeof api.pitCockpitJournal === 'function') {
      state.cockpitJournal = await api.pitCockpitJournal({});
    }
  }

  async function createCockpitJournal(payload) {
    if (typeof api.pitCockpitCreateJournal !== 'function') return null;
    state.cockpitBusy = true;
    state.cockpitError = '';
    onChange();
    try {
      const res = await api.pitCockpitCreateJournal(payload);
      await refreshJournalOnly();
      return res;
    } catch (err) {
      state.cockpitError = err?.message || '写入交易账本失败';
      throw err;
    } finally {
      state.cockpitBusy = false;
      onChange();
    }
  }

  async function updateCockpitJournal(entryId, payload) {
    if (typeof api.pitCockpitUpdateJournal !== 'function') return null;
    state.cockpitBusy = true;
    state.cockpitError = '';
    onChange();
    try {
      const res = await api.pitCockpitUpdateJournal(entryId, payload);
      await refreshJournalOnly();
      return res;
    } catch (err) {
      state.cockpitError = err?.message || '更新交易账本失败';
      throw err;
    } finally {
      state.cockpitBusy = false;
      onChange();
    }
  }

  async function deleteCockpitJournal(entryId) {
    if (typeof api.pitCockpitDeleteJournal !== 'function') return null;
    state.cockpitBusy = true;
    state.cockpitError = '';
    onChange();
    try {
      const res = await api.pitCockpitDeleteJournal(entryId);
      await refreshJournalOnly();
      return res;
    } catch (err) {
      state.cockpitError = err?.message || '删除交易记录失败';
      throw err;
    } finally {
      state.cockpitBusy = false;
      onChange();
    }
  }

  async function activate(route = {}, { refresh = false } = {}) {
    const view = resolveHubView(route?.marketView);
    state.activeView = view;
    syncWatchedSet();
    startLivePolling();
    if (view === 'ranking') {
      if (refresh || !state.loaded.ranking || !state.allQuotes.length) await loadRanking({ refresh });
      else onChange();
      return;
    }
    if (view === 'sectors') {
      if (route?.marketBoardId && route.marketBoardId !== state.selectedBoardId) {
        void loadBoardMembers(route.marketBoardId);
      }
      if (refresh || !state.loaded.sectors) await loadSectors({ refresh });
      else onChange();
      return;
    }
    if (view === 'macro') {
      if (refresh || !state.loaded.macro) await loadMacro({ refresh });
      else onChange();
      return;
    }
    if (view === 'cockpit') {
      if (refresh || !state.loaded.cockpit) await loadCockpit({ refresh });
      else onChange();
      return;
    }
    if (refresh || !state.loaded.dashboard) await loadDashboard({ refresh });
    else onChange();
  }

  function cancel() {
    generation += 1;
    stopLivePolling();
    state.loading = false;
    state.macroLoading = false;
  }

  function setPreviewTab(nextTab) {
    const resolved = nextTab === 'timeshare' ? 'timeshare' : 'kline';
    if (resolved === state.previewTab) return;
    state.previewTab = resolved;
    onChange();
    if (state.previewSymbol) {
      if (resolved === 'timeshare') void loadPreviewTimeshare(state.previewSymbol);
      else void loadPreviewKline(state.previewSymbol);
    }
  }

  function closePreview() {
    if (!state.previewSymbol) return;
    state.previewSymbol = '';
    state.previewName = '';
    onChange();
  }

  function toggleWatchlist(symbol, name = '') {
    if (!symbol || !onToggleWatchlist) return;
    return Promise.resolve(onToggleWatchlist({ symbol, name: name || symbol })).finally(() => {
      syncWatchedSet();
      onChange();
    });
  }

  function openRecap() {
    const breadth = computeMarketBreadth(state.allQuotes, state.limitUpRows);
    const prompt = buildMarketRecapPrompt(state, breadth);
    onOpenRecap?.(prompt);
  }

  function selectSectorKind(kind) {
    const next = kind === 'concept' ? 'concept' : 'industry';
    if (next === state.sectorKind) return;
    state.sectorKind = next;
    state.selectedBoardId = '';
    state.selectedBoardName = '';
    void loadSectors({ refresh: false });
  }

  function selectSectorPeriod(period) {
    if (!PERIOD_LABELS[period] || period === state.sectorPeriod) return;
    state.sectorPeriod = period;
    void loadSectors({ refresh: false });
  }

  function selectBoard(boardId, boardName = '') {
    if (boardId) void loadBoardMembers(boardId, boardName);
  }

  function closeBoard() {
    if (!state.selectedBoardId) return;
    state.selectedBoardId = '';
    state.selectedBoardName = '';
    onChange();
  }

  return {
    state,
    activate,
    cancel,
    openPreview: openStockPreview,
    setPreviewTab,
    stepPreview,
    closePreview,
    toggleWatchlist,
    openRecap,
    selectSectorKind,
    selectSectorPeriod,
    selectBoard,
    closeBoard,
    setCockpitProfile,
    filterCockpitFactors,
    sortCockpitIndustries,
    createCockpitJournal,
    updateCockpitJournal,
    deleteCockpitJournal,
  };
}

export function createMarketHubAdapter({
  api,
  getState,
  render,
  getToastController,
  safeLog,
  dispatchHarnessOpen,
  onOpenDetail,
}) {
  const account = () => String(globalThis.__RWB_USER_ID__ || 'single-user');
  let session = null;
  const isHubRoute = (r) => r?.page === 'market' || (r?.page === 'simulation' && ['cockpit', 'macro'].includes(r?.simulationView));
  const current = scope => scope && scope === session && scope.account === account() && isHubRoute(getState().route);
  const warn = message => getToastController?.()?.show(message, { tone: 'warning', duration: 3000 });

  async function readLists() {
    const result = await api.watchlists();
    if (!Array.isArray(result?.items) || result.items.some(list => !list?.id || !Array.isArray(list.items))) {
      throw new Error('Invalid watchlists response');
    }
    return result.items;
  }

  function watchedSymbols() {
    const out = new Set();
    if (!current(session)) return out;
    for (const list of session.lists || []) {
      for (const item of list.items) {
        if (item.asset_type !== 'stock') continue;
        const symbol = watchlistSymbol(item);
        out.add(symbol);
        if (/^\d{6}\.(SH|SZ|BJ)$/.test(symbol)) out.add(symbol.slice(0, 6));
      }
    }
    return out;
  }

  function selection(lists, symbol) {
    const matches = lists.flatMap(list => list.items
      .filter(item => watchlistSymbol(item) === symbol)
      .map(item => ({ list, item })));
    const first = matches[0];
    if (!first) return { key: '' };
    if (matches.length > 1 || first.list !== lists[0] || first.item.asset_type !== 'stock'
      || (first.item.asset !== symbol && !/^(?!0+\.)\d{1,5}\.HK$/.test(first.item.asset))) return null;
    return { key: first.item.asset, item: first.item };
  }

  const hub = createMarketHubController({
    api,
    onChange: () => { if (isHubRoute(getState().route)) render(); },
    getWatchlistSymbols: watchedSymbols,
    onToggleWatchlist: async ({ symbol, name }) => {
      const scope = session;
      if (!current(scope) || scope.busy) return;
      const asset = watchlistSymbol({ asset: symbol, asset_type: 'stock' });
      const before = scope.lists;
      scope.busy = true;
      try {
        const lists = await readLists();
        if (!current(scope)) return;
        scope.lists = lists;
        const primary = lists[0];
        if (!primary) return warn('请先在「资产 → 自选」中创建自选分组');
        const target = selection(lists, asset);
        if (!target) return warn('请到自选列表的「板块管理」中选择分组和原代码移除。');
        if (before?.[0]?.id !== primary.id || selection(before, asset)?.key !== target.key) {
          return warn('已刷新自选列表，请确认星标后再操作。');
        }
        const entry = { asset, name: name || asset, asset_type: 'stock' };
        if (target.key) {
          await api.request(`/watchlists/${encodeURIComponent(primary.id)}/items/${encodeURIComponent(target.key)}`, { method: 'DELETE', userAction: true });
        } else {
          await api.addWatchlistItem(primary.id, entry);
        }
        if (!current(scope)) return;
        const items = target.key ? primary.items.filter(item => item !== target.item) : [...primary.items, entry];
        scope.lists = [{ ...primary, items }, ...lists.slice(1)];
        globalThis.document?.dispatchEvent?.(new CustomEvent('rwb-watchlists-changed', { detail: { account: scope.account } }));
        getToastController?.()?.show(`已将 ${entry.name} ${target.key ? '移出' : '加入'}自选`, { tone: target.key ? 'info' : 'success', duration: 2000 });
      } catch (err) {
        safeLog?.('market_hub_watchlist_toggle_failed', { status: err?.code || 'failed' });
        if (current(scope)) warn(err?.status === 409 ? '请到自选列表的「板块管理」中按原代码移除。' : '更新自选失败，请稍后重试');
      } finally {
        scope.busy = false;
      }
    },
    onOpenRecap: (prompt) => {
      dispatchHarnessOpen({
        groupId: 'strategy',
        prompt,
        statusMessage: '已带入今日市场实盘复盘上下文',
      });
    },
  });

  const { activate, cancel } = hub;
  hub.activate = async (...args) => {
    const scope = { account: account(), lists: null, busy: true };
    session = scope;
    const load = readLists().then(lists => {
      if (current(scope)) scope.lists = lists;
    }).catch(err => {
      safeLog?.('market_hub_watchlist_load_failed', { status: err?.code || 'failed' });
      if (current(scope)) warn('读取自选失败，请刷新后重试');
    }).finally(() => {
      scope.busy = false;
      if (current(scope)) {
        hub.state.watchedSet = watchedSymbols();
        render();
      }
    });
    await Promise.all([activate(...args), load]);
  };
  hub.cancel = () => {
    session = null;
    hub.state.watchedSet = new Set();
    cancel();
  };

  const callbacks = Object.freeze({
    onOpenDetail,
    onRefresh: () => { void hub.activate({ marketView: hub.state.activeView }, { refresh: true }); },
    onOpenRecap: () => { hub.openRecap(); },
    onToggleWatchlist: (symbol, name) => hub.toggleWatchlist(symbol, name),
    onOpenPreview: (symbol, name, siblings) => { void hub.openPreview(symbol, name, siblings); },
    onPreviewTab: (tab) => { hub.setPreviewTab(tab); },
    onStepPreview: (delta) => { hub.stepPreview(delta); },
    onClosePreview: () => { hub.closePreview(); },
    onSelectSectorKind: (kind) => { hub.selectSectorKind(kind); },
    onSelectSectorPeriod: (period) => { hub.selectSectorPeriod(period); },
    onSelectBoard: (boardId, boardName) => { hub.selectBoard(boardId, boardName); },
    onCloseBoard: () => { hub.closeBoard(); },
    onCockpitProfileChange: (profile) => { void hub.setCockpitProfile(profile); },
    onCockpitFilterFactors: (filters) => { void hub.filterCockpitFactors(filters); },
    onCockpitSortIndustries: (sortBy) => { void hub.sortCockpitIndustries(sortBy); },
    onCockpitCreateJournal: (payload) => hub.createCockpitJournal(payload),
    onCockpitUpdateJournal: (entryId, payload) => hub.updateCockpitJournal(entryId, payload),
    onCockpitDeleteJournal: (entryId) => hub.deleteCockpitJournal(entryId),
  });

  function buildModel(route = {}) {
    const viewHint = route?.page === 'simulation' && ['cockpit', 'macro'].includes(route?.simulationView)
      ? route.simulationView
      : route.marketView;
    const activeView = resolveHubView(viewHint || hub.state.activeView || 'dashboard');
    return {
      ...hub.state,
      watchedSet: current(session) ? hub.state.watchedSet : new Set(),
      activeView,
      legacyQuotesBanner: route.marketView === 'quotes',
      ...callbacks,
    };
  }

  return Object.assign(hub, { buildModel });
}
