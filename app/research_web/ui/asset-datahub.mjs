/**
 * Unified DataHub tool controller for the Asset single-stock workspace.
 * Routes quote, K-line, company profile, financials, capital/margin,
 * holders, announcements, news, and research reports through
 * `/api/research/data/tools/{tool}/execute` via `datahub-client.mjs`.
 */

import { executeDataTool } from './datahub-client.mjs';
import { safeLog } from './core.mjs';

export const DEFAULT_ASSET_SYMBOL = '600519.SH';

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

function daysAgoYmd(days) {
  const now = new Date();
  now.setDate(now.getDate() - days);
  return formatDateYmd(now);
}

/** Normalize user-entered A-share codes (e.g. 600519 -> 600519.SH, SH600519 -> 600519.SH). */
export function normalizeAssetSymbol(raw) {
  const text = String(raw || '').trim().toUpperCase();
  if (!text) return '';
  if (/^[0-9]{6}\.(SH|SZ|BJ|OF)$/.test(text)) return text;
  const prefixed = text.match(/^(SH|SZ|BJ|OF)([0-9]{6})$/);
  if (prefixed) return `${prefixed[2]}.${prefixed[1]}`;
  if (/^[0-9]{6}$/.test(text)) {
    if (text.startsWith('6') || text.startsWith('5')) return `${text}.SH`;
    if (text.startsWith('8') || text.startsWith('4') || text.startsWith('92')) return `${text}.BJ`;
    return `${text}.SZ`;
  }
  return text;
}

export function isCnEquitySymbol(symbol) {
  return /^[0-9]{6}\.(SH|SZ|BJ)$/.test(String(symbol || '').trim().toUpperCase());
}

/** Read recently viewed asset symbols from browser storage without coupling app.mjs to storage globals. */
export function readRecentAssetSymbols(accountId = 'single-user') {
  try {
    const storage = globalThis.localStorage;
    if (!storage || typeof storage.getItem !== 'function') return [];
    const raw = storage.getItem(`rwb.asset.recent.v1:${String(accountId || 'single-user')}`);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.map((row) => row?.symbol).filter(Boolean) : [];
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

function extractLimitation(result) {
  if (!result || typeof result !== 'object') return '';
  if (Array.isArray(result.limitations) && result.limitations.length) {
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

/** Normalize get_stock_kline (history or sina_recent) rows into asset-chart OHLCV bars. */
export function normalizeKlineRows(rawRows = [], symbol = '') {
  const out = [];
  for (const row of Array.isArray(rawRows) ? rawRows : []) {
    if (!row || typeof row !== 'object') continue;
    const rawDate = row.date || row.day || row['时间'] || row['日期'] || '';
    const date = String(rawDate).slice(0, 10);
    const close = toNum(row.close ?? row['收盘']);
    if (!date || close === null) continue;
    const open = toNum(row.open ?? row['开盘']) ?? close;
    const high = toNum(row.high ?? row['最高']) ?? Math.max(open, close);
    const low = toNum(row.low ?? row['最低']) ?? Math.min(open, close);
    const volume = toNum(row.volume ?? row.vol ?? row['成交量']) ?? 0;
    const amount = toNum(row.amount ?? row.turnover ?? row['成交额']) ?? null;
    out.push({
      asset: row.asset || symbol,
      date,
      open,
      high,
      low,
      close,
      volume,
      ...(amount !== null ? { amount, turnover: amount } : {}),
      ...(row.turnover_rate_pct != null ? { turnover_rate_pct: toNum(row.turnover_rate_pct) } : {}),
    });
  }
  out.sort((a, b) => a.date.localeCompare(b.date));
  return out;
}

function createEmptySnapshot(symbol = '', assetType = 'stock') {
  return {
    symbol,
    assetType,
    quote: null,
    quoteMeta: null,
    klineRows: [],
    klineMeta: null,
    profile: null,
    profileMeta: null,
    financials: [],
    financialsMeta: null,
    margin: [],
    marginMeta: null,
    fundFlow: [],
    fundFlowMeta: null,
    holdersSummary: null,
    holdersDetails: [],
    holdersMeta: null,
    news: [],
    newsMeta: null,
    announcements: [],
    announcementsMeta: null,
    research: [],
    researchMeta: null,
    loadedCore: false,
    loadedTopics: {},
    errors: {},
  };
}

export function createAssetDataHubController({ api, onChange = () => {} } = {}) {
  const cache = new Map();
  const watchlistQuoteCache = new Map();
  const previewKlineCache = new Map();
  const previewAttemptTs = new Map();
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
    watchlistLoading: false,
    previewSymbol: '',
    previewBars: [],
  };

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
    state.data = { ...entry, loadedTopics: { ...entry.loadedTopics }, errors: { ...entry.errors } };
    onChange();
  }

  function cancel() {
    generation += 1;
    abortController?.abort();
    abortController = null;
    watchlistGen += 1;
    watchlistAbort?.abort();
    watchlistAbort = null;
    state.loading = false;
    state.topicLoading = false;
    state.watchlistLoading = false;
  }

  async function callTool(toolName, args, { scope = 'market', refresh = false, signal } = {}) {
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

  async function loadCore(entry, { refresh = false, signal, ticket }) {
    const symbol = entry.symbol;
    const today = daysAgoYmd(0);
    const yesterday = daysAgoYmd(1);
    const startYear = daysAgoYmd(365);
    const isCurrent = () => ticket === generation && !signal?.aborted;

    const tasks = [
      (async () => {
        try {
          const res = await callTool('get_stock_quote', { assets: [symbol] }, { scope: 'market', refresh, signal });
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.quote = res.rows[0];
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
          const historyArgs = {
            asset: symbol,
            view: 'history',
            start_date: startYear,
            end_date: yesterday,
            frequency: 'daily',
            adjustment: 'none',
          };
          let res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh, signal });
          let bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
          if (!bars.length && isCurrent()) {
            res = await callTool('get_stock_kline', historyArgs, { scope: 'market', refresh: true, signal });
            bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
          }
          let degraded = false;
          if (!bars.length && isCurrent()) {
            res = await callTool(
              'get_stock_kline',
              { asset: symbol, view: 'sina_recent' },
              { scope: 'market', refresh, signal },
            );
            bars = res.ok ? normalizeKlineRows(res.rows, symbol) : [];
            degraded = bars.length > 0 && bars.length < 30;
          }
          if (!isCurrent()) return;
          if (bars.length) {
            entry.klineRows = bars;
            entry.klineDegraded = degraded;
            entry.klineMeta = {
              provider: res.provider,
              asOf: res.asOf || bars.at(-1)?.date || today,
              status: res.status,
              rowCount: bars.length,
              degraded,
            };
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
            'get_stock_company_profile',
            { asset: symbol, dataset: 'profile' },
            { scope: 'market', refresh, signal },
          );
          if (!isCurrent()) return;
          if (res.ok && res.rows.length) {
            entry.profile = res.rows[0];
            entry.profileMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
            delete entry.errors.profile;
          } else {
            entry.errors.profile = res.limitation || '暂无公司资料';
          }
        } catch (err) {
          if (!isCurrent()) return;
          entry.errors.profile = err?.message || '公司资料读取失败';
          safeLog('asset_datahub_tool_failed', { tool: 'get_stock_company_profile', status: err?.code || 'failed' });
        }
      })(),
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

    const loadFinancials = async () => {
      if (!refresh && entry.financials.length) return;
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
    };

    const tasks = [];
    if (topic === 'overview' || topic === 'financials') {
      tasks.push(loadFinancials());
    } else if (topic === 'capital') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool(
              'get_stock_margin_trading',
              { asset: symbol, start_date: start30, end_date: today },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.margin = res.rows;
              entry.marginMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.margin;
            } else {
              entry.errors.margin = res.limitation || '暂无两融数据';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.margin = err?.message || '两融数据读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_margin_trading', status: err?.code || 'failed' });
          }
        })(),
        (async () => {
          try {
            const res = await callTool(
              'get_stock_fund_flow',
              { asset: symbol, start_date: start30, end_date: today },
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
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_fund_flow', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'holders') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool(
              'get_stock_equity_holders',
              { asset: symbol, dataset: 'latest_top10_summary' },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.holdersSummary = res.rows[0];
              entry.holdersMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.holdersSummary;
            } else {
              entry.errors.holdersSummary = res.limitation || '暂无前十汇总';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.holdersSummary = err?.message || '前十汇总读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_equity_holders', status: err?.code || 'failed' });
          }
        })(),
        (async () => {
          try {
            const res = await callTool(
              'get_stock_equity_holders',
              { asset: symbol, dataset: 'latest_top10_details' },
              { scope: 'market', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.holdersDetails = res.rows;
              entry.holdersMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.holdersDetails;
            } else {
              entry.errors.holdersDetails = res.limitation || '暂无十大股东明细';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.holdersDetails = err?.message || '十大股东明细读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_equity_holders', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'news') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool(
              'get_stock_news',
              { asset: symbol, limit: 15 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.news = res.rows;
              entry.newsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.news;
            } else {
              entry.errors.news = res.limitation || '暂无个股资讯';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.news = err?.message || '个股资讯读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_stock_news', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'announcements') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool(
              'get_company_announcements',
              { asset: symbol, start_date: start30, end_date: today },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.announcements = res.rows;
              entry.announcementsMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.announcements;
            } else {
              entry.errors.announcements = res.limitation || '近 30 日暂无公告';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.announcements = err?.message || '公司公告读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'get_company_announcements', status: err?.code || 'failed' });
          }
        })(),
      );
    } else if (topic === 'research') {
      tasks.push(
        (async () => {
          try {
            const res = await callTool(
              'search_research_reports',
              { asset: symbol, start_date: start30, end_date: today, limit: 20 },
              { scope: 'intel', refresh, signal },
            );
            if (!isCurrent()) return;
            if (res.ok && res.rows.length) {
              entry.research = res.rows;
              entry.researchMeta = { provider: res.provider, asOf: res.asOf, status: res.status };
              delete entry.errors.research;
            } else {
              entry.errors.research = res.limitation || '近 30 日暂无研报';
            }
          } catch (err) {
            if (!isCurrent()) return;
            entry.errors.research = err?.message || '个股研报读取失败';
            safeLog('asset_datahub_tool_failed', { tool: 'search_research_reports', status: err?.code || 'failed' });
          }
        })(),
      );
    }

    if (tasks.length) {
      await Promise.allSettled(tasks);
    }
    if (!isCurrent()) return;
    entry.loadedTopics[topic] = true;
    syncSnapshot(entry);
  }

  async function activate(route = {}, { fallbackSymbol = '', refresh = false } = {}) {
    const rawSymbol = route?.asset || fallbackSymbol || DEFAULT_ASSET_SYMBOL;
    const symbol = normalizeAssetSymbol(rawSymbol);
    const assetType = String(route?.assetType || 'stock');
    const topic = String(route?.assetView || 'overview');

    if (!symbol || !isCnEquitySymbol(symbol)) {
      state.symbol = symbol;
      state.assetType = assetType;
      state.activeTopic = topic;
      state.loading = false;
      state.topicLoading = false;
      state.error = null;
      state.topicError = null;
      state.data = createEmptySnapshot(symbol, assetType);
      onChange();
      return state.data;
    }

    const entry = getOrCreateCache(symbol, assetType);
    const needsCore = refresh || !entry.loadedCore || Boolean(entry.klineDegraded);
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

    cancel();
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

  /** Sequentially fetch real-time quotes for watchlist symbols (respects single-session Tinysoft limit). */
  async function loadWatchlistQuotes(rawSymbols = [], { refresh = false } = {}) {
    const unique = [];
    const seen = new Set();
    for (const raw of Array.isArray(rawSymbols) ? rawSymbols : []) {
      const sym = normalizeAssetSymbol(raw);
      if (sym && isCnEquitySymbol(sym) && !seen.has(sym)) {
        seen.add(sym);
        unique.push(sym);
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
    const toFetch = unique.filter((sym) => {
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
    try {
      for (const sym of toFetch) {
        if (ticket !== watchlistGen || controller.signal.aborted) return;
        try {
          const res = await callTool(
            'get_stock_quote',
            { assets: [sym] },
            { scope: 'market', refresh, signal: controller.signal },
          );
          if (ticket !== watchlistGen || controller.signal.aborted) return;
          if (res.ok && res.rows.length) {
            const row = res.rows[0];
            watchlistQuoteCache.set(sym, { row, provider: res.provider, ts: Date.now() });
            state.watchlistQuotes = { ...state.watchlistQuotes, [sym]: { ...row, _provider: res.provider } };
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

  async function loadPreviewKline(rawSymbol) {
    const sym = normalizeAssetSymbol(rawSymbol);
    if (!sym || !isCnEquitySymbol(sym)) return;
    if (previewInflightSym === sym && previewInflightPromise) {
      return previewInflightPromise;
    }
    const cachedPreview = previewKlineCache.get(sym);
    if (cachedPreview?.length) {
      if (state.previewSymbol !== sym || state.previewBars !== cachedPreview) {
        state.previewSymbol = sym;
        state.previewBars = cachedPreview;
        onChange();
      }
      return;
    }
    const cachedEntry = cache.get(`stock:${sym}`);
    if (cachedEntry?.klineRows?.length) {
      const recent = cachedEntry.klineRows.slice(-60);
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
    const yesterday = daysAgoYmd(1);
    const start90 = daysAgoYmd(120);
    const task = (async () => {
      try {
        let res = await callTool(
          'get_stock_kline',
          { asset: sym, view: 'history', start_date: start90, end_date: yesterday, frequency: 'daily', adjustment: 'none' },
          { scope: 'market', refresh: false },
        );
        let bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
        if (!bars.length) {
          res = await callTool('get_stock_kline', { asset: sym, view: 'sina_recent' }, { scope: 'market', refresh: false });
          bars = res.ok ? normalizeKlineRows(res.rows, sym) : [];
        }
        if (bars.length) {
          const recent = bars.slice(-60);
          previewKlineCache.set(sym, recent);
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

  return {
    state,
    activate,
    loadWatchlistQuotes,
    loadPreviewKline,
    cancel,
    clearActive() {
      generation += 1;
      abortController?.abort();
      abortController = null;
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
      watchlistQuoteCache.clear();
      previewKlineCache.clear();
      previewAttemptTs.clear();
      previewGen += 1;
      previewInflightSym = '';
      previewInflightPromise = null;
      state.watchlistQuotes = {};
      state.previewSymbol = '';
      state.previewBars = [];
    },
  };
}
