/**
 * Asset workspace DataHub + terminal K-line chart + personal metadata bridge.
 * Legacy `/assets/observations` and `asset-news` pipelines have been retired;
 * all market/fundamental/intel data flows through `asset-datahub.mjs`.
 */
import { createAssetChartController } from './asset-chart.mjs';
import { createAssetF9Controller, tabsForAssetType } from './asset-f9-view.mjs';
import { indexQuoteSession, quoteBarContext, overseasMarket } from './asset-format.mjs';
import { cleanSecurityName, isCnEquitySymbol, createAssetDataHubController, detectAssetType, hsiPriceSymbol, indexAnnualHistory, indexCloseNotice, lookupCatalogAsset, normalizeAssetSymbol, searchMultiAssetCatalog, watchlistNavigationSymbol, watchlistSymbol } from './asset-datahub.mjs';
import { normalizeChipSettings } from './asset-chips.mjs';
import { normalizeFavorites, normalizeIndicatorSettings, validIndicatorIds } from './asset-indicator-library.mjs';
import { ASSET_VIEWS, assetHref } from './asset-navigation.mjs';
import { valuationSymbol } from './asset-valuation.mjs';
import { mountAssetSearch } from './asset-search.mjs';
import { buildWindRailViewModel, renderWindRailBodyHtml } from './asset-wind-rail.mjs';
import { isSettingsOverlayRoute } from './settings-overlay-guard.mjs';

const RAIL_LAYOUT_STORAGE_KEY = 'rwb.asset.railLayout.v1';
const RAIL_OB_UNIT_STORAGE_KEY = 'rwb.asset.obUnit.v1';

const emptyAssetHistory = Object.freeze([]);
const DEFAULT_PREFERENCES = Object.freeze({ panels: ['volume', 'macd'] });

function computeEightMonthVisibleBars(bars = []) {
  if (!Array.isArray(bars) || !bars.length) return 167;
  const latest = bars.at(-1)?.date;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(latest || ''));
  if (!m) return 167;
  const cutoffDate = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1 - 8, Number(m[3])));
  const cutoff = `${cutoffDate.getUTCFullYear()}-${String(cutoffDate.getUTCMonth() + 1).padStart(2, '0')}-${String(cutoffDate.getUTCDate()).padStart(2, '0')}`;
  let count = 0;
  for (let i = bars.length - 1; i >= 0; i -= 1) {
    if (bars[i]?.date >= cutoff) count += 1;
    else break;
  }
  return count > 0 ? Math.max(60, Math.min(220, count)) : 167;
}

function toNum(value) {
  if (value === null || value === undefined || value === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function deriveShareBasis(profile, holdersSummary) {
  const regCapitalWan = toNum(profile?.REG_CAPITAL);
  if (regCapitalWan !== null && regCapitalWan > 0) {
    // A-share par value is 1 RMB/share, so REG_CAPITAL (in 10,000 RMB) * 10,000 approximates total shares.
    return regCapitalWan * 1e4;
  }
  const top10Qty = toNum(holdersSummary?.top10_quantity);
  const top10Pct = toNum(holdersSummary?.top10_pct);
  if (top10Qty !== null && top10Qty > 0 && top10Pct !== null && top10Pct > 1 && top10Pct <= 100) {
    return top10Qty / (top10Pct / 100);
  }
  return null;
}

function appendLiveQuoteBar(bars, quote, asset = '', adjustment = 'qfq') {
  if (adjustment === 'hfq') return bars;
  if (!Array.isArray(bars) || !bars.length || !quote || typeof quote !== 'object') return bars;
  const rawDate = String(quote['时间'] || quote.date || '').slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(rawDate)) return bars;
  const lastDate = bars.at(-1)?.date || '';
  if (!lastDate || rawDate <= lastDate) return bars;
  const close = toNum(quote.close ?? quote.price ?? quote['收盘']);
  const open = toNum(quote.open ?? quote['开盘']) ?? close;
  const high = toNum(quote.high ?? quote['最高']) ?? (open !== null && close !== null ? Math.max(open, close) : close);
  const low = toNum(quote.low ?? quote['最低']) ?? (open !== null && close !== null ? Math.min(open, close) : close);
  if (close === null || open === null || high === null || low === null || close <= 0 || open <= 0 || low <= 0) return bars;
  const adjHigh = Math.max(high, open, close);
  const adjLow = Math.min(low, open, close);
  const volume = toNum(quote.vol ?? quote.volume ?? quote['成交量']) ?? 0;
  const amount = toNum(quote.amount ?? quote.turnover ?? quote['成交额']);
  return [
    ...bars,
    {
      asset: asset || bars[0]?.asset || '',
      date: rawDate,
      open,
      high: adjHigh,
      low: adjLow,
      close,
      volume: Math.max(0, volume),
      ...(amount !== null && amount >= 0 ? { amount, turnover: amount } : {}),
    },
  ];
}

function enrichBarsForChips(bars, { profile, holdersSummary, asset = '' } = {}) {
  if (!Array.isArray(bars) || !bars.length) return emptyAssetHistory;
  const shares = deriveShareBasis(profile, holdersSummary);
  const resolvedAsset = asset || bars[0]?.asset || '';
  return bars.map((bar) => {
    const open = toNum(bar.open);
    const high = toNum(bar.high);
    const low = toNum(bar.low);
    const close = toNum(bar.close);
    const volume = toNum(bar.volume);
    const amount = toNum(bar.amount ?? bar.turnover);
    let vwap = toNum(bar.vwap);
    if (vwap === null && amount !== null && volume !== null && volume > 0) {
      const candidate = amount / volume;
      if (low !== null && high !== null && candidate >= low * 0.98 && candidate <= high * 1.02) {
        vwap = Math.min(high, Math.max(low, candidate));
      }
    }
    if (vwap === null && open !== null && high !== null && low !== null && close !== null) {
      vwap = (open + high + low + close) / 4;
    }
    if (vwap !== null && low !== null && high !== null) {
      vwap = Math.min(high, Math.max(low, vwap));
    }
    let turnoverRatePct = toNum(bar.turnover_rate_pct);
    if (turnoverRatePct === null && shares !== null && shares > 0 && volume !== null && volume >= 0) {
      turnoverRatePct = (volume / shares) * 100;
    }
    if (volume === 0 && turnoverRatePct !== null) {
      turnoverRatePct = 0;
    }
    return {
      ...bar,
      ...(resolvedAsset ? { asset: resolvedAsset } : {}),
      ...(vwap !== null ? { vwap } : {}),
      ...(turnoverRatePct !== null ? { turnover_rate_pct: turnoverRatePct } : {}),
    };
  });
}

function chartAdjustment(dh, symbol, type) {
  if (type !== 'stock') return 'none';
  if (overseasMarket(symbol)) return dh?.klineMeta?.adjustment || 'none';
  return dh?.klineAdjustment || dh?.klineMeta?.adjustment || 'qfq';
}

function supportsMinuteBars(type, symbol) {
  return (['stock', 'index'].includes(type) && isCnEquitySymbol(symbol))
    || (type === 'etf' && /^(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)$/i.test(symbol));
}

function buildTerminalQuote(quote, bars, symbol, assetType) {
  const { latestBar, priorClose, sessionDate, reportedChange, reportedPct } = quoteBarContext(symbol, assetType, quote, bars);
  const close = toNum(quote?.close ?? quote?.price ?? quote?.['收盘']) ?? toNum(latestBar?.close);
  const yclose = toNum(quote?.yclose ?? quote?.prev_close ?? quote?.previous_close ?? quote?.['昨收']) ?? toNum(priorClose);
  const open = toNum(quote?.open ?? quote?.['开盘']) ?? toNum(latestBar?.open);
  const high = toNum(quote?.high ?? quote?.['最高']) ?? toNum(latestBar?.high);
  const low = toNum(quote?.low ?? quote?.['最低']) ?? toNum(latestBar?.low);
  const volume = toNum(quote?.vol ?? quote?.volume ?? quote?.['成交量']) ?? toNum(latestBar?.volume);
  const amount = toNum(quote?.amount ?? quote?.turnover ?? quote?.['成交额']) ?? toNum(latestBar?.amount);
  const change = reportedChange ?? (close !== null && yclose !== null ? close - yclose : sessionDate != null ? null : toNum(quote?.change));
  const changePct = reportedPct ?? (
    close !== null && yclose !== null && yclose !== 0
      ? ((close - yclose) / yclose) * 100
      : sessionDate != null ? null : toNum(quote?.change_pct ?? quote?.pct_chg));
  return {
    close,
    yclose,
    open,
    high,
    low,
    volume,
    amount,
    change,
    change_pct: changePct,
    date: sessionDate ?? String(quote?.['时间'] || quote?.date || latestBar?.date || '').slice(0, 10),
  };
}

function normalizeWatchlistItems(lists) {
  if (!Array.isArray(lists)) return [];
  return lists.map((wl) => {
    if (!wl || typeof wl !== 'object') return wl;
    if (!Array.isArray(wl.items)) return wl;
    const items = [];
    let hasNasdaq100 = false;
    for (const item of wl.items) {
      if (item?.asset_type === 'index' && watchlistSymbol(item) === 'NDX.GI') {
        if (hasNasdaq100) continue;
        hasNasdaq100 = true;
        items.push({ ...item, asset: 'NDX.GI', asset_type: 'index', name: cleanSecurityName(item.name) || lookupCatalogAsset('NDX.GI').name });
      } else {
        items.push(typeof item?.name === 'string' ? { ...item, name: cleanSecurityName(item.name) || item.name } : item);
      }
    }
    return { ...wl, items };
  });
}

function normalizePreferencesPayload(data) {
  if (!data || typeof data !== 'object') return { ...DEFAULT_PREFERENCES };
  const panels = Array.isArray(data.panels) ? validIndicatorIds(data.panels) : DEFAULT_PREFERENCES.panels;
  return {
    panels: panels.length ? panels : DEFAULT_PREFERENCES.panels,
    ...(data.chip_settings ? { chip_settings: normalizeChipSettings(data.chip_settings) } : {}),
    ...(Object.hasOwn(data, 'favorites') ? { favorites: normalizeFavorites(data.favorites) } : {}),
    ...(Object.hasOwn(data, 'indicator_settings')
      ? { indicator_settings: normalizeIndicatorSettings(data.indicator_settings) }
      : {}),
  };
}

export function createAssetPageBridge({
  api,
  notify,
  root,
  getState,
  render,
  safeLog,
  document = globalThis.document,
  window = globalThis.window,
  location = globalThis.location,
}) {
  const personalState = {
    watchlists: [],
    notes: [],
    alerts: [],
    notifications: [],
    errors: {},
    preferences: { ...DEFAULT_PREFERENCES },
  };
  let assetSearch = null;
  let mountedSearchSlot = null;
  let pendingF9Request = null;
  const reactF9State = {
    mode: 'f5',
    activeTab: 'overview',
    resonanceOpen: false,
  };
  const isReactF9Mounted = () => Boolean(root?.querySelector?.('[data-rwb-react-f9="true"]'));
  let assetTopicNavigation = 0;
  let configuredAssetHistory = null;
  let configuredAssetSignature = '';
  const klineOverlays = {
    volume_anomaly: false,
    platform_breakout: false,
    chanlun_stroke: false,
    morphology: false,
    event_markers: false,
  };
  let personalAccount = String(globalThis.__RWB_USER_ID__ || 'single-user');
  let personalReadVersion = 0;
  let watchlistReadVersion = 0;
  const currentAccount = () => String(globalThis.__RWB_USER_ID__ || 'single-user');
  let preferencesLoaded = false;
  let railLayoutPref = (() => {
    try {
      const saved = globalThis.localStorage?.getItem?.(RAIL_LAYOUT_STORAGE_KEY);
      return saved === 'single' ? 'single' : 'dual';
    } catch {
      return 'dual';
    }
  })();
  let railActiveTab = 'basic';
  let railObUnit = (() => {
    try {
      const saved = globalThis.localStorage?.getItem?.(RAIL_OB_UNIT_STORAGE_KEY);
      return saved === 'lots' ? 'lots' : 'amount';
    } catch {
      return 'amount';
    }
  })();
  let railLastSymbol = '';

  function persistRailObUnit(nextUnit) {
    railObUnit = nextUnit === 'lots' ? 'lots' : 'amount';
    try {
      globalThis.localStorage?.setItem?.(RAIL_OB_UNIT_STORAGE_KEY, railObUnit);
    } catch {
      // Ignore storage failures.
    }
  }
  let railLoadingTab = '';
  let lastWideViewport = null;
  const extendedRequestedSymbols = new Set();
  const dualPrefetchedSymbols = new Set();

  function isWideRailViewport() {
    if (typeof window?.matchMedia === 'function') {
      return Boolean(window.matchMedia('(min-width: 90rem)').matches);
    }
    if (typeof window?.innerWidth === 'number') {
      return window.innerWidth >= 1440;
    }
    return true;
  }

  function persistRailLayoutPref(nextPref) {
    railLayoutPref = nextPref === 'single' ? 'single' : 'dual';
    try {
      globalThis.localStorage?.setItem?.(RAIL_LAYOUT_STORAGE_KEY, railLayoutPref);
    } catch {
      // Ignore storage quota / private mode failures.
    }
  }

  const isAssetPage = () => {
    const route = getState().route;
    return ['assets', 'workbench'].includes(route.page) && route.section === 'assets' && route.assetView !== 'dossiers';
  };

  async function savePreferences(panels, chipSettings, extra = {}) {
    const next = normalizePreferencesPayload({
      ...personalState.preferences,
      ...extra,
      ...(panels ? { panels } : {}),
      ...(chipSettings !== undefined ? { chip_settings: chipSettings } : {}),
    });
    personalState.preferences = next;
    if (typeof api.saveChartPreferences !== 'function') return;
    try {
      const saved = await api.saveChartPreferences(next);
      if (saved && typeof saved === 'object') {
        personalState.preferences = normalizePreferencesPayload(saved);
      }
    } catch (error) {
      safeLog?.('asset_chart_preferences_save_failed', { status: error?.code || 'request_failed' });
    }
  }

  const assetChartOptions = {
    onIndicatorPreferencesChange: (preferences) => {
      void savePreferences(
        preferences.panels,
        preferences.chip_settings !== undefined ? preferences.chip_settings : personalState.preferences.chip_settings,
        preferences,
      );
    },
    onPanelsChange: (panels) => {
      void savePreferences(panels);
    },
    onChipSettingsChange: (settings) => {
      void savePreferences(personalState.preferences.panels, settings);
    },
    onOpenF9: () => openF9View('overview'),
    onBenchmarkChange: (sym, name = '') => assetDataHub.setBenchmarkOverlay?.(sym, name),
    onBenchmarkSearch: async (query) => {
      const q = String(query || '').trim();
      if (!q) return [];
      const currentSym = normalizeAssetSymbol(getState().route?.asset || assetDataHub.state.symbol || '');
      const seen = new Set();
      const out = [];
      const pushHit = (rawSym, rawName, rawType) => {
        const sym = normalizeAssetSymbol(rawSym);
        if (!sym || sym === currentSym || seen.has(sym)) return;
        const assetType = detectAssetType(sym, rawType);
        if (!['stock', 'index', 'etf', 'bond'].includes(assetType)) return;
        seen.add(sym);
        out.push({ symbol: sym, name: cleanSecurityName(rawName) || sym, assetType });
      };
      for (const hit of searchMultiAssetCatalog(q, { limit: 6 }) || []) {
        pushHit(hit.asset || hit.symbol || hit.code, hit.name, hit.assetType || hit.asset_type);
      }
      if (typeof api.searchAssets === 'function') {
        try {
          const data = await api.searchAssets(q, { limit: 12 });
          for (const item of Array.isArray(data?.items) ? data.items : []) {
            pushHit(item.asset || item.symbol || item.code, item.name || item.title, item.asset_type || item.type);
          }
        } catch {
          // Keep local catalog matches if search API fails.
        }
      }
      return out.slice(0, 8);
    },
    onOverlayToggle: (id, enabled) => {
      if (id === '__all__') {
        for (const k of Object.keys(klineOverlays)) klineOverlays[k] = Boolean(enabled);
      } else if (Object.hasOwn(klineOverlays, id)) {
        klineOverlays[id] = Boolean(enabled);
      } else {
        return false;
      }
      if (klineOverlays.event_markers && typeof assetDataHub.loadTopic === 'function') {
        const dh = activeDataHubSnapshot();
        if (!dh?.loadedTopics?.announcements && !(dh?.announcements?.length)) {
          void assetDataHub.loadTopic('announcements');
        }
      }
      configureTerminal();
      return true;
    },
    onEventMarkerClick: (markerData) => {
      const url = String(markerData?.eventUrl || '').trim();
      if (url && /^https?:\/\//i.test(url) && typeof window?.open === 'function') {
        window.open(url, '_blank', 'noopener,noreferrer');
        return true;
      }
      openF9View('announcements');
      return true;
    },
    onAnalyzeRange: ({ selection, result, context } = {}) => {
      if (!result?.range?.count || !window?.dispatchEvent) return false;
      const dh = activeDataHubSnapshot();
      const meta = context?.metadata || {};
      const sym = normalizeAssetSymbol(meta.asset || dh?.symbol || getState().route?.asset || '');
      const name = cleanSecurityName(meta.name || dh?.quote?.['简称'] || dh?.quote?.name || sym || '当前标的');
      const range = result.range;
      const metrics = result.metrics || {};
      const fmtVal = (key, suffix = '') => {
        const m = metrics[key];
        if (!m || m.status !== 'ok' || !Number.isFinite(Number(m.value))) return '';
        const n = Number(m.value);
        const sign = ['changePct', 'changeAmount', 'annualizedPct', 'maxDrawdownPct', 'maxRisePct'].includes(key) && n > 0 ? '+' : '';
        return `${sign}${n.toFixed(2)}${suffix}`;
      };
      const startStr = String(range.startDate || selection?.startDate || '');
      const endStr = String(range.endDate || selection?.endDate || '');
      const unitLabel = range.isTimeshare ? '分钟' : range.isMinute ? '根分钟K' : '个交易日';
      const rangeLabel = `${startStr.replace('T', ' ').slice(0, 16)} 至 ${endStr.replace('T', ' ').slice(0, 16)}（${range.count}${unitLabel}）`;
      const parts = [
        fmtVal('changePct', '%') ? `涨跌幅 ${fmtVal('changePct', '%')}` : '',
        fmtVal('changeAmount') ? `涨跌额 ${fmtVal('changeAmount')}` : '',
        fmtVal('amplitudePct', '%') ? `振幅 ${fmtVal('amplitudePct', '%')}` : '',
        fmtVal('high') && fmtVal('low') ? `高/低 ${fmtVal('high')} / ${fmtVal('low')}` : '',
        fmtVal('turnoverPct', '%') ? `区间换手 ${fmtVal('turnoverPct', '%')}` : '',
        fmtVal('maxDrawdownPct', '%') ? `极值回撤 ${fmtVal('maxDrawdownPct', '%')}` : '',
        metrics.amount?.status === 'ok' && Number.isFinite(Number(metrics.amount.value))
          ? `成交额 ${(Number(metrics.amount.value) >= 1e8 ? `${(Number(metrics.amount.value) / 1e8).toFixed(2)}亿` : `${(Number(metrics.amount.value) / 1e4).toFixed(1)}万`)}`
          : '',
      ].filter(Boolean);
      const startDay = startStr.slice(0, 10);
      const endDay = endStr.slice(0, 10);
      const shiftDay = (ymd, delta) => {
        const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(ymd);
        if (!m) return ymd;
        const dt = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + delta));
        return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, '0')}-${String(dt.getUTCDate()).padStart(2, '0')}`;
      };
      const winStart = /^\d{4}-\d{2}-\d{2}$/.test(startDay) ? shiftDay(startDay, -2) : '';
      const winEnd = /^\d{4}-\d{2}-\d{2}$/.test(endDay) ? shiftDay(endDay, 1) : '';
      const overlapEvents = [];
      const seenTitle = new Set();
      const pushEvents = (list, tag) => {
        for (const item of Array.isArray(list) ? list : []) {
          const d = String(item?.document_date || item?.notice_date || item?.published_at || '').slice(0, 10);
          const title = String(item?.title || '').trim();
          if (!d || !title || seenTitle.has(title)) continue;
          if (winStart && winEnd && (d < winStart || d > winEnd)) continue;
          seenTitle.add(title);
          overlapEvents.push(`${d} [${tag}] ${title}`);
          if (overlapEvents.length >= 6) break;
        }
      };
      pushEvents(dh?.announcements, '公告');
      if (overlapEvents.length < 6) pushEvents(dh?.news, '资讯');
      const eventsBlock = overlapEvents.length
        ? `\n- 区间同期公告/资讯（已拉取）：\n${overlapEvents.map((line) => `  · ${line}`).join('\n')}`
        : '';
      const prompt = `请对 ${name}（${sym}）在 ${rangeLabel} 区间的行情走势做归因复盘：\n- 区间统计：${parts.join('，') || '见当前图表区间'}${eventsBlock}\n请结合基本面/业绩催化、行业景气度、资金量能结构与关键事件时间点，拆解该区间涨跌的核心驱动因素、关键转折点及后续跟踪要点。`;
      window.dispatchEvent(new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: 'strategy',
          prompt,
          statusMessage: `已带入 ${name} 区间统计数据，正在发起 AI 归因复盘…`,
        },
      }));
      return true;
    },
    onPeriodRequest: (period) => {
      const dh = activeDataHubSnapshot();
      const route = getState().route;
      const sym = normalizeAssetSymbol(route?.asset || dh?.symbol || assetDataHub.state.symbol || '');
      if (!sym || typeof assetDataHub.switchPeriod !== 'function') return false;
      const assetType = detectAssetType(sym, dh?.assetType || route?.assetType || 'stock');
      return assetDataHub.switchPeriod(sym, period, { assetType });
    },
    onHistoryRequest: ({ action, scope, adjustment } = {}) => {
      if (action !== 'load') return false;
      const dh = activeDataHubSnapshot();
      if (!dh?.symbol) return false;
      const assetType = getState().route.assetType || 'stock';
      const currentAdj = chartAdjustment(dh, dh.symbol, assetType);
      if (overseasMarket(dh.symbol) && adjustment && adjustment !== currentAdj) return false;
      if (adjustment && adjustment !== currentAdj && typeof assetDataHub.switchKlineAdjustment === 'function') {
        return assetDataHub.switchKlineAdjustment(dh.symbol, adjustment, { assetType });
      }
      if ((scope === 'older' || scope === 'all') && typeof assetDataHub.loadOlderKline === 'function') {
        return assetDataHub.loadOlderKline(dh.symbol, { assetType });
      }
      return false;
    },
  };
  const assetChart = createAssetChartController(assetChartOptions);
  Object.defineProperty(personalState, 'chartController', {
    value: assetChart,
    enumerable: false,
    configurable: true,
  });

  const assetDataHub = createAssetDataHubController({
    api,
    onChange: () => {
      if (isAssetPage()) {
        render();
        syncF9View();
      }
    },
  });

  const hasOverlayAssetBackground = () => {
    const route = getState().route;
    return (
      isSettingsOverlayRoute(route, Boolean(globalThis.__RWB_ACCOUNT__)) &&
      Boolean(root.querySelector('[data-asset-identity]'))
    );
  };

  const handleF9ToggleWatchlist = async ({ watchlistId = '', asset = '', name = '', remove = false } = {}) => {
    const sym = normalizeAssetSymbol(asset);
    if (!sym) return false;
    const removingHK = remove && watchlistId && /^\d{1,5}\.HK$/.test(sym);
    const removingIndex = remove && watchlistId && Boolean(hsiPriceSymbol(sym));
    const subject = removingIndex ? '指数' : '港股';
    const conflictMessage = `该${subject}在本组有多条记录，请打开自选列表的「板块管理」，按原代码移除。`;
    try {
      if (remove && watchlistId) {
        let key = sym;
        if (removingHK || removingIndex) {
          const group = personalState.watchlists.find(list => list.id === watchlistId);
          const matches = group?.items?.filter(item => (removingIndex ? hsiPriceSymbol(item?.asset) : watchlistSymbol(item)) === sym) || [];
          if (matches.length > 1) {
            notify?.(conflictMessage);
            return false;
          }
          const item = matches[0];
          const valid = removingIndex ? item?.asset_type === 'index'
            : item?.asset_type === 'stock' && /^(?!0+\.)\d{1,5}\.HK$/i.test(item.asset);
          if (personalAccount !== currentAccount() || !valid) {
            notify?.(`无法确认该${subject}的自选记录，请刷新后到「板块管理」核对。`);
            return false;
          }
          key = item.asset;
        }
        await api.request(
          `/watchlists/${encodeURIComponent(watchlistId)}/items/${encodeURIComponent(key)}`,
          { method: 'DELETE', userAction: true },
        );
      } else {
        let listId = String(watchlistId || '').trim() || personalState.watchlists?.[0]?.id || '';
        if (!listId) {
          const created = await api.createWatchlist({ name: '我的自选' });
          listId = created?.id || '';
        }
        if (!listId) return false;
        const resolvedType = detectAssetType(sym, getState().route.assetType || 'stock');
        await api.addWatchlistItem(listId, { asset: sym, asset_type: resolvedType, name: cleanSecurityName(name) || sym });
      }
      await loadPersonal({ reload: true });
      render();
      syncF9View();
      return true;
    } catch (err) {
      safeLog?.('asset_pinned_watchlist_toggle_failed', { status: err?.code || 'failed' });
      if ((removingHK || removingIndex) && err?.status === 409) notify?.(conflictMessage);
      if (!remove && err?.status === 409) notify?.('该组已有相同代码，请到「板块管理」核对证券类型。');
      return false;
    }
  };

  const handleF9CreateWatchlist = async ({ groupName = '', asset = '', name = '' } = {}) => {
    const clean = String(groupName || '').trim();
    const sym = normalizeAssetSymbol(asset);
    if (!clean || !sym) return false;
    try {
      const created = await api.createWatchlist({ name: clean });
      if (created?.id) {
        const resolvedType = detectAssetType(sym, getState().route.assetType || 'stock');
        await api.addWatchlistItem(created.id, { asset: sym, asset_type: resolvedType, name: cleanSecurityName(name) || sym });
      }
      await loadPersonal({ reload: true });
      render();
      syncF9View();
      return true;
    } catch (err) {
      safeLog?.('asset_pinned_watchlist_create_failed', { status: err?.code || 'failed' });
      return false;
    }
  };

  const handleF9Refresh = async () => {
    const route = getState().route;
    if (route?.page !== 'assets') return;
    await assetDataHub.activate(route, { refresh: true });
    syncF9View();
  };

  const handleF9LoadTopic = (topic, options) => {
    const dh = activeDataHubSnapshot();
    if (dh?.assetType === 'stock' && overseasMarket(dh.symbol)
      && ['capital', 'holders', 'pit'].includes(topic)) return Promise.resolve(false);
    return assetDataHub.loadTopic?.(topic, options);
  };

  const handleF9LoadMore = (topic) => {
    if (topic === 'announcements') return assetDataHub.loadMoreAnnouncements?.();
    if (topic === 'margin') return assetDataHub.loadMoreMargin?.();
    if (topic === 'research') return assetDataHub.loadMoreResearch?.();
    return Promise.resolve(false);
  };

  const handleF9CloseRestore = () => {
    if (isAssetPage()) mountIndicators(true);
  };

  // Only F9 compares raw asset keys. Keep the original keys for list editing and ordering.
  function getF9Watchlists() {
    return personalState.watchlists.map(list => {
      if (!Array.isArray(list?.items)) return list;
      const items = list.items.map(item => {
        const key = String(item?.asset || item?.symbol || '').trim();
        const hkStock = item?.asset_type === 'stock' && /^(?!0+\.)\d{1,5}\.HK$/i.test(key);
        if (!hkStock && !(item?.asset_type === 'index' && hsiPriceSymbol(key))) return item;
        const asset = watchlistSymbol(item);
        return asset === item.asset ? item : { ...item, asset };
      });
      return { ...list, items };
    });
  }

  const assetF9 = createAssetF9Controller({
    getSnapshot: () => activeDataHubSnapshot(),
    getRoute: () => {
      const route = getState().route;
      if (hasOverlayAssetBackground()) {
        const page = root.querySelector('[data-asset-identity]');
        const idParts = String(page?.dataset?.assetIdentity || '').split(':');
        const bgAsset = normalizeAssetSymbol(assetDataHub.state.symbol || idParts[1] || '');
        const bgType = idParts[0] || assetDataHub.state.assetType || 'stock';
        return { ...route, page: 'assets', section: 'assets', asset: bgAsset, assetType: bgType };
      }
      return route;
    },
    isAssetDetail: () => {
      const route = getState().route;
      const page = root.querySelector('[data-asset-identity]');
      const inAssetRoute = route?.page === 'assets' || hasOverlayAssetBackground();
      const bgAsset = String(page?.dataset?.assetIdentity || '').split(':')[1] || '';
      return (
        inAssetRoute &&
        Boolean(page) &&
        Boolean(normalizeAssetSymbol(route?.asset || assetDataHub.state.symbol || bgAsset))
      );
    },
    getWatchlists: getF9Watchlists,
    onToggleWatchlist: handleF9ToggleWatchlist,
    onCreateWatchlist: handleF9CreateWatchlist,
    onRefresh: handleF9Refresh,
    onLoadTopic: handleF9LoadTopic,
    onLoadMore: handleF9LoadMore,
    onCloseRestore: handleF9CloseRestore,
  });

  function openF9View(tab = 'overview') {
    if (isReactF9Mounted()) {
      reactF9State.mode = 'f9';
      reactF9State.activeTab = tab || 'overview';
      render();
      return true;
    }
    return assetF9.open(tab);
  }

  function hideF9View() {
    reactF9State.mode = 'f5';
    reactF9State.resonanceOpen = false;
    if (!isReactF9Mounted()) {
      assetF9.hide();
    }
  }

  function syncF9View() {
    if (isReactF9Mounted()) return;
    assetF9.sync();
  }

  function getF9Props() {
    const route = getState().route;
    const sym = normalizeAssetSymbol(route?.asset || assetDataHub.state.symbol || '');
    if (!sym) return null;
    const data = activeDataHubSnapshot();
    const snapshot = data?.assetType === 'index' ? {
      ...data,
      ...(data.quoteMeta?.provider === 'ext_gjresearch' ? { quoteMeta: { ...data.quoteMeta, provider: '国金研究' } } : {}),
      ...(data.klineMeta?.provider === 'ext_gjresearch' ? { klineMeta: { ...data.klineMeta, provider: '国金研究' } } : {}),
      indexAnnual: indexAnnualHistory(data.klineRows || [],
        indexQuoteSession(sym, data.assetType, data.quote) ?? (data.quote?.['时间'] || data.quote?.date || data.quoteMeta?.asOf || data.klineRows?.at(-1)?.date), data.quote),
    } : data;
    const overseas = overseasMarket(sym);
    const validTabs = tabsForAssetType(snapshot?.assetType || route?.assetType || 'stock', sym);
    if (overseas && !validTabs.some(tab => tab.id === reactF9State.activeTab)) reactF9State.activeTab = 'overview';
    if (overseas) reactF9State.resonanceOpen = false;
    return {
      mode: reactF9State.mode,
      activeTab: reactF9State.activeTab,
      resonanceOpen: reactF9State.resonanceOpen,
      snapshot,
      watchlists: getF9Watchlists(),
      onModeChange: (nextMode) => {
        reactF9State.mode = nextMode === 'f9' ? 'f9' : 'f5';
        render();
      },
      onTabChange: (nextTab) => {
        reactF9State.activeTab = nextTab || 'overview';
        render();
      },
      onResonanceOpenChange: (open) => {
        reactF9State.resonanceOpen = Boolean(open);
        render();
      },
      onToggleWatchlist: handleF9ToggleWatchlist,
      onCreateWatchlist: handleF9CreateWatchlist,
      onRefresh: handleF9Refresh,
      onLoadTopic: handleF9LoadTopic,
      onLoadMore: handleF9LoadMore,
      onCloseRestore: handleF9CloseRestore,
    };
  }

  async function readWatchlists(account, refresh = false) {
    const version = ++watchlistReadVersion;
    const isCurrent = () => version === watchlistReadVersion && account === personalAccount && account === currentAccount();
    try {
      const result = await api.watchlists();
      if (!isCurrent()) return;
      personalState.watchlists = normalizeWatchlistItems(result?.items);
      delete personalState.errors.watchlists;
    } catch (error) {
      if (!isCurrent()) return;
      personalState.errors.watchlists = refresh ? '自选列表读取失败，请刷新核对。' : error?.message || '自选列表读取失败';
      safeLog?.(refresh ? 'asset_watchlists_refresh_failed' : 'asset_watchlists_load_failed', { status: error?.code || 'request_failed' });
    }
    if (refresh && isAssetPage()) render();
  }

  const refreshWatchlists = (event) => {
    const account = currentAccount();
    if (event?.detail?.account && event.detail.account !== account) return;
    if (typeof api.watchlists !== 'function' || account !== personalAccount) return;
    return readWatchlists(account, true);
  };
  for (const eventName of ['rwb-watchlists-changed', 'rwb-watchlist-import-committed']) {
    document?.addEventListener?.(eventName, refreshWatchlists);
  }

  window?.addEventListener?.('blur', () => assetChart.cancel());
  window?.addEventListener?.('pointerup', () => assetChart.cancel());
  window?.addEventListener?.('pointercancel', () => assetChart.cancel());

  async function loadPersonal({ reload = false } = {}) {
    const account = String(globalThis.__RWB_USER_ID__ || 'single-user');
    if (account !== personalAccount) {
      personalAccount = account;
      preferencesLoaded = false;
      personalState.watchlists = [];
      personalState.notes = [];
      personalState.alerts = [];
      personalState.notifications = [];
      personalState.errors = {};
      personalState.preferences = { ...DEFAULT_PREFERENCES };
    }
    const version = ++personalReadVersion;
    const tasks = [
      typeof api.watchlists === 'function' ? readWatchlists(account) : null,
      typeof api.notes === 'function'
        ? api.notes().then((res) => {
            if (version !== personalReadVersion) return;
            personalState.notes = Array.isArray(res?.items) ? res.items : [];
          }).catch((error) => {
            safeLog?.('asset_notes_load_failed', { status: error?.code || 'request_failed' });
          })
        : null,
      typeof api.alerts === 'function'
        ? api.alerts().then((res) => {
            if (version !== personalReadVersion) return;
            personalState.alerts = Array.isArray(res?.items) ? res.items : [];
          }).catch((error) => {
            safeLog?.('asset_alerts_load_failed', { status: error?.code || 'request_failed' });
          })
        : null,
      typeof api.notifications === 'function'
        ? api.notifications().then((res) => {
            if (version !== personalReadVersion) return;
            personalState.notifications = Array.isArray(res?.items) ? res.items : [];
          }).catch((error) => {
            safeLog?.('asset_notifications_load_failed', { status: error?.code || 'request_failed' });
          })
        : null,
      (!preferencesLoaded || reload) && typeof api.chartPreferences === 'function'
        ? api.chartPreferences().then((res) => {
            if (version !== personalReadVersion) return;
            personalState.preferences = normalizePreferencesPayload(res);
            preferencesLoaded = true;
          }).catch((error) => {
            safeLog?.('asset_chart_preferences_load_failed', { status: error?.code || 'request_failed' });
          })
        : null,
    ].filter(Boolean);
    await Promise.allSettled(tasks);
  }

  function activeDataHubSnapshot() {
    const route = getState().route;
    const expected = normalizeAssetSymbol(route.asset || assetDataHub.state.symbol || '');
    const snap = assetDataHub.state.data;
    if (!expected || !snap || normalizeAssetSymbol(snap.symbol) !== expected) return null;
    return snap;
  }

  function syncKlineOverlaysFromDom() {
    const buttons = root?.querySelectorAll?.('[data-kline-overlay]') || [];
    if (!buttons.length) return { ...klineOverlays };
    for (const btn of buttons) {
      const id = String(btn.getAttribute?.('data-kline-overlay') || btn.dataset?.klineOverlay || '').trim();
      if (Object.hasOwn(klineOverlays, id)) {
        klineOverlays[id] = btn.getAttribute?.('aria-pressed') === 'true' || Boolean(btn.classList?.contains?.('is-active'));
      }
    }
    return { ...klineOverlays };
  }

  function buildKLineEventMarkers(dh) {
    if (!dh) return [];
    const seen = new Set();
    const out = [];
    const isEarnings = (title) => /业绩|年报|半年报|季报|财务报告|分红|权益分派|利润分配|快报|预告/.test(title);
    for (const row of Array.isArray(dh.announcements) ? dh.announcements : []) {
      const date = String(row?.document_date || row?.notice_date || row?.published_at || '').slice(0, 10);
      const title = String(row?.title || '').trim();
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !title) continue;
      const key = `${date}|${title}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({
        date,
        title,
        kind: isEarnings(title) ? 'earnings' : 'announcement',
        url: typeof row?.url === 'string' ? row.url : '',
      });
    }
    for (const row of Array.isArray(dh.financials) ? dh.financials : []) {
      const date = String(row?.NOTICE_DATE || row?.UPDATE_DATE || row?.REPORT_DATE || '').slice(0, 10);
      const period = String(row?.REPORT_DATE_NAME || row?.REPORT_DATE || '').slice(0, 12).trim();
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !period) continue;
      const title = `${period} 财务报告`;
      const key = `${date}|${title}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ date, title, kind: 'earnings', url: '' });
    }
    return out.sort((a, b) => b.date.localeCompare(a.date)).slice(0, 60);
  }

  function terminalMetadata(enrichedRows = null, { activePeriod = 'day', isTimeshare = false, isMinuteK = false, timeshareTimeline = null } = {}) {
    const route = getState().route;
    const dh = activeDataHubSnapshot();
    const resolvedAsset = normalizeAssetSymbol(route.asset || dh?.symbol || assetDataHub.state.symbol || '');
    const assetType = detectAssetType(resolvedAsset, dh?.assetType || route.assetType || 'stock');
    const closeNotice = assetType === 'index' ? indexCloseNotice(resolvedAsset, dh?.klineRows || []) : '';
    const chartMode = isTimeshare
      ? 'timeshare'
      : isMinuteK
        ? 'kline'
        : closeNotice ? 'line' : dh?.chartMode || (['fund', 'etf', 'bond', 'commodity'].includes(assetType) ? 'line' : 'kline');
    const overseas = overseasMarket(resolvedAsset);
    const hideChipPanel = !isCnEquitySymbol(resolvedAsset) || assetType !== 'stock' || isTimeshare || isMinuteK;
    const dhQuote = dh?.quote || null;
    const bars = Array.isArray(enrichedRows) ? enrichedRows : dh?.klineRows || emptyAssetHistory;
    let firstDate = null;
    let lastDate = null;
    let hasTurnover = false;
    let chipInputsComplete = !hideChipPanel && bars.length >= 5 && Boolean(resolvedAsset);
    for (const row of bars) {
      const d = typeof row?.date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(row.date) ? row.date : null;
      if (d) {
        if (!firstDate || d < firstDate) firstDate = d;
        if (!lastDate || d > lastDate) lastDate = d;
      }
      const tr = toNum(row?.turnover_rate_pct);
      const vw = toNum(row?.vwap);
      if (!hasTurnover && tr !== null) {
        hasTurnover = true;
      }
      if (chipInputsComplete && (tr === null || tr < 0 || vw === null || !d)) {
        chipInputsComplete = false;
      }
    }
    const currency =
      dhQuote?.currency || dh?.klineMeta?.currency ||
      (overseas ? '' : 'CNY');
    const priceField =
      assetType === 'index'
        ? { unit: '点', currency }
        : assetType === 'fund' || assetType === 'etf'
          ? { unit: '元/份', currency: 'CNY' }
          : currency === 'CNY'
            ? { unit: '元/股', currency: 'CNY' }
            : { unit: 'currency_per_share', currency };
    const amountField = currency === 'CNY'
      ? { unit: '元', currency: 'CNY' }
      : { unit: 'currency', currency };
    const scannedRanges = firstDate && lastDate
      ? [{ start_date: firstDate, end_date: lastDate }]
      : [];
    const currentAdjustment = chartAdjustment(dh, resolvedAsset, assetType);
    const canonicalVersion = `datahub-${isTimeshare ? 'ts' : isMinuteK ? activePeriod : 'daily'}-v1:${assetType}:${currentAdjustment}`;
    const supportsIntraday = supportsMinuteBars(assetType, resolvedAsset);
    const showEventMarkers = klineOverlays.event_markers && !isTimeshare && !isMinuteK;
    const showVolumeAnomaly = klineOverlays.volume_anomaly && !isTimeshare;
    const showPlatformBreakout = klineOverlays.platform_breakout && !isTimeshare && !isMinuteK;
    const showChanlunStroke = klineOverlays.chanlun_stroke && !isTimeshare;
    const showMorphology = klineOverlays.morphology && !isTimeshare && !isMinuteK;
    const eventMarkers = showEventMarkers ? buildKLineEventMarkers(dh) : [];
    const benchmarkWatchlist = [];
    const wlSeen = new Set([resolvedAsset]);
    for (const wl of personalState.watchlists || []) {
      for (const item of Array.isArray(wl?.items) ? wl.items : []) {
        const sym = watchlistNavigationSymbol(item);
        if (!sym || wlSeen.has(sym)) continue;
        const t = detectAssetType(sym, item?.asset_type || '');
        if (!['stock', 'index', 'etf', 'bond'].includes(t)) continue;
        wlSeen.add(sym);
        benchmarkWatchlist.push({ symbol: sym, name: cleanSecurityName(item?.name) || sym, assetType: t });
        if (benchmarkWatchlist.length >= 6) break;
      }
      if (benchmarkWatchlist.length >= 6) break;
    }
    const chartLoading = isTimeshare
      ? Boolean(dh?.intradayLoading) && !timeshareTimeline?.points?.length
      : isMinuteK
        ? Boolean(dh?.intradayLoading) && !bars.length
        : Boolean((!dh?.loadedCore || assetDataHub.state.loading) && !bars.length);
    return {
      accountIdentity: String(globalThis.__RWB_USER_ID__ || 'single-user'),
      frequency: isMinuteK ? 'minute' : 'daily',
      minute_k: isMinuteK,
      supportsIntraday,
      supportsAdjustment: !overseas,
      activePeriod: overseas ? '' : activePeriod,
      multidayCount: dh?.multidayCount || 1,
      chartLoading,
      intradayLoading: Boolean(dh?.intradayLoading),
      intradayError: String(dh?.intradayError || ''),
      showEventMarkers,
      showVolumeAnomaly,
      showPlatformBreakout,
      showChanlunStroke,
      showMorphology,
      eventMarkers,
      benchmarkWatchlist,
      benchmark: assetDataHub.state.benchmarkSymbol
        ? {
            symbol: assetDataHub.state.benchmarkSymbol,
            name: assetDataHub.state.benchmarkName,
            bars: assetDataHub.state.benchmarkBars,
            loading: Boolean(assetDataHub.state.benchmarkLoading),
            error: assetDataHub.state.benchmarkError || '',
          }
        : null,
      ...(isTimeshare ? { timeshareTimeline } : {}),
      adjustment: currentAdjustment,
      assetType,
      chartMode,
      hideChipPanel,
      currency,
      canonicalVersion,
      assetIdentity: `${assetType}:${resolvedAsset}`,
      historySource: dh?.klineMeta?.provider || 'datahub',
      historyNotice: isTimeshare || isMinuteK ? '' : dh?.klineMeta?.historyNotice || closeNotice,
      canLoadHistory: !isTimeshare && !dh?.klineMeta?.olderUnavailable && Boolean(bars.length || dh?.klineRows?.length),
      historyPaging: isMinuteK || isTimeshare ? 'none' : 'datahub',
      defaultVisibleBars: isMinuteK ? 120 : computeEightMonthVisibleBars(bars),
      floatShares: overseas ? null : deriveShareBasis(dh?.profile, dh?.holdersSummary) || null,
      lockPriceDomainToCandles: true,
      resetToLatestOnLeave: true,
      showF9Trigger: false,
      asset: resolvedAsset,
      name: cleanSecurityName(
        dhQuote?.['简称'] ||
        dhQuote?.name ||
        dh?.profile?.SECURITY_NAME_ABBR ||
        lookupCatalogAsset(resolvedAsset)?.name ||
        resolvedAsset,
      ),
      currentQuote: buildTerminalQuote(dhQuote, bars, resolvedAsset, assetType),
      asset_history: {
        canonical_version: canonicalVersion,
        adjustment: currentAdjustment,
        source: dh?.klineMeta?.provider || 'datahub',
        ...(chipInputsComplete
          ? {
              chip_inputs: {
                status: 'complete',
                contract_version: 'chip-turnover-1',
                turnover_unit: 'percent',
              },
            }
          : {}),
        coverage: scannedRanges.length
          ? {
              scanned_ranges: scannedRanges,
              full_history: Boolean(dh?.klineMeta?.fullHistory),
              scope: dh?.klineMeta?.fullHistory ? 'all' : 'recent',
            }
          : {},
      },
      fields: {
        open: priceField,
        high: priceField,
        low: priceField,
        close: priceField,
        vwap: priceField,
        volume: { unit: overseas ? dhQuote?.volumeUnit || '' : '股' },
        amount: amountField,
        ...(hasTurnover ? { turnover_rate_pct: { unit: '%' } } : {}),
      },
    };
  }

  function configureTerminal() {
    const route = getState().route;
    const dh = activeDataHubSnapshot();
    const resolvedAsset = normalizeAssetSymbol(route.asset || dh?.symbol || assetDataHub.state.symbol || '');
    const resolvedType = detectAssetType(resolvedAsset, dh?.assetType || route.assetType || 'stock');
    const currentAdjustment = chartAdjustment(dh, resolvedAsset, resolvedType);
    const supportsIntraday = supportsMinuteBars(resolvedType, resolvedAsset);
    const activePeriod = supportsIntraday ? (dh?.activePeriod || 'day') : 'day';
    const isTimeshare = supportsIntraday && (activePeriod === 'timeshare' || activePeriod === 'multiday');
    const isMinuteK = supportsIntraday && ['1m', '5m', '15m', '30m', '60m', '120m'].includes(activePeriod);

    let rawRows = dh?.klineRows?.length ? dh.klineRows : emptyAssetHistory;
    let rows = emptyAssetHistory;
    let timeshareTimeline = null;

    if (isTimeshare) {
      rawRows = emptyAssetHistory;
      timeshareTimeline = dh?.activeTimeshareTimeline || null;
    } else if (isMinuteK) {
      rawRows = Array.isArray(dh?.activeMinuteRows) && dh.activeMinuteRows.length ? dh.activeMinuteRows : emptyAssetHistory;
      rows = rawRows;
    } else if (overseasMarket(resolvedAsset)) {
      // Preserve the source daily series without an A-share live or chip overlay.
      rows = rawRows;
    } else {
      const mergedRawRows = rawRows.length ? appendLiveQuoteBar(rawRows, dh?.quote, resolvedAsset, currentAdjustment) : emptyAssetHistory;
      rows = mergedRawRows.length
        ? enrichBarsForChips(mergedRawRows, { profile: dh?.profile, holdersSummary: dh?.holdersSummary, asset: resolvedAsset })
        : emptyAssetHistory;
    }

    const shareBasis = deriveShareBasis(dh?.profile, dh?.holdersSummary);
    const tsLastIdx = timeshareTimeline?.lastValidIndex ?? -1;
    const tsLastPt = tsLastIdx >= 0 ? timeshareTimeline?.points?.[tsLastIdx] : null;
    const key = isTimeshare
      ? `${resolvedType}:${resolvedAsset}:ts:${activePeriod}:${dh?.multidayCount || 1}:${tsLastIdx}:${tsLastPt?.close ?? ''}`
      : isMinuteK
        ? `${resolvedType}:${resolvedAsset}:min:${activePeriod}:${currentAdjustment}:${rows.length}:${rows.at(-1)?.date || ''}`
        : `${resolvedType}:${resolvedAsset}:${currentAdjustment}:${dh?.klineMeta?.asOf || ''}`;
    const metadata = terminalMetadata(rows, { activePeriod, isTimeshare, isMinuteK, timeshareTimeline });
    const signature = JSON.stringify({
      key,
      assetType: resolvedType,
      activePeriod,
      multidayCount: dh?.multidayCount || 1,
      chartLoading: Boolean(metadata.chartLoading),
      intradayLoading: Boolean(dh?.intradayLoading),
      intradayError: dh?.intradayError || '',
      chartMode: metadata.chartMode,
      hideChipPanel: metadata.hideChipPanel,
      adjustment: currentAdjustment,
      rowCount: rows.length,
      lastDate: rows.at(-1)?.date || '',
      lastClose: rows.at(-1)?.close ?? tsLastPt?.close ?? null,
      tsPoints: timeshareTimeline?.points?.length || 0,
      loadedStartDate: dh?.klineMeta?.loadedStartDate || '',
      fullHistory: Boolean(dh?.klineMeta?.fullHistory),
      chipInputsReady: metadata.asset_history?.chip_inputs?.status === 'complete',
      shareBasis: shareBasis ? Math.round(shareBasis) : 0,
      hasTurnover: Boolean(metadata.fields?.turnover_rate_pct),
      showEventMarkers: Boolean(metadata.showEventMarkers),
      showVolumeAnomaly: Boolean(metadata.showVolumeAnomaly),
      showPlatformBreakout: Boolean(metadata.showPlatformBreakout),
      showChanlunStroke: Boolean(metadata.showChanlunStroke),
      showMorphology: Boolean(metadata.showMorphology),
      eventMarkerCount: Array.isArray(metadata.eventMarkers) ? metadata.eventMarkers.length : 0,
      benchmarkSymbol: metadata.benchmark?.symbol || '',
      benchmarkBars: metadata.benchmark?.bars?.length || 0,
      benchmarkLoading: Boolean(metadata.benchmark?.loading),
      benchmarkError: metadata.benchmark?.error || '',
      currency: metadata.currency,
      currentQuote: resolvedType === 'index' && overseasMarket(resolvedAsset) ? metadata.currentQuote : undefined,
      accountIdentity: metadata.accountIdentity,
      historySource: metadata.historySource,
      historyNotice: metadata.historyNotice,
      panels: personalState.preferences?.panels,
      chipSettings: personalState.preferences?.chip_settings,
      favorites: personalState.preferences?.favorites,
      indicatorSettings: personalState.preferences?.indicator_settings,
    });
    if (configuredAssetHistory === rawRows && configuredAssetSignature === signature) return;
    if (assetChart.configure(rows, key, metadata, personalState.preferences) !== false) {
      configuredAssetHistory = rawRows;
      configuredAssetSignature = signature;
    }
  }

  function setMetricsDrawer(open, focus = true) {
    const panel = root.querySelector('.asset-wind-metrics');
    const trigger = root.querySelector('[data-asset-metrics-toggle]');
    if (!panel || !trigger) return;
    panel.classList.toggle('is-open', open);
    trigger.setAttribute('aria-expanded', String(open));
    if (open) {
      panel.setAttribute('role', 'dialog');
      panel.setAttribute('aria-modal', 'true');
      if (focus) panel.querySelector('[data-asset-metrics-close]')?.focus({ preventScroll: true });
    } else {
      panel.removeAttribute('role');
      panel.removeAttribute('aria-modal');
      if (focus) trigger.focus({ preventScroll: true });
    }
  }

  function syncRailHeroIdentity(page) {
    const hero = page?.querySelector?.('.asset-rail-hero');
    const stamp = hero?.querySelector?.('.asset-rail-stamp');
    if (!hero || !stamp || hero.querySelector('.asset-rail-identity')) return;
    const titleText = cleanSecurityName(page.querySelector('.asset-page-head h1')?.textContent || '');
    const codeText = String(page.querySelector('.asset-page-head .asset-code-chip')?.textContent || '').trim();
    const dateText = String(stamp.querySelector('span')?.textContent || '').trim();
    const upper = codeText.toUpperCase();
    const market = upper.endsWith('.SH')
      ? 'SSE CNY'
      : upper.endsWith('.SZ')
        ? 'SZSE CNY'
        : upper.endsWith('.BJ')
          ? 'BSE CNY'
          : upper.endsWith('.HK')
            ? 'HKEX'
            : upper.endsWith('.US')
              ? 'US'
              : '';
    if (titleText) stamp.dataset.railName = titleText;
    else delete stamp.dataset.railName;
    if (codeText) stamp.dataset.railCode = codeText;
    else delete stamp.dataset.railCode;
    const meta = [market, dateText].filter(Boolean).join(' · ');
    if (meta) hero.dataset.railMeta = meta;
    else delete hero.dataset.railMeta;
  }

  function syncWindRightRail(page) {
    const rail = page?.querySelector?.('.asset-cockpit-rail');
    const cockpit = page?.querySelector?.('.asset-wind-cockpit');
    if (!rail) return;
    const isReactRail = Boolean(
      rail.querySelector?.('[data-rwb-react-wind-rail="true"]') ||
        page?.dataset?.rwbReactAsset === 'true' ||
        page?.getAttribute?.('data-rwb-react-asset') === 'true',
    );
    const dh = activeDataHubSnapshot();
    const isStock = dh?.assetType === 'stock';
    const existingBody = isReactRail ? null : rail.querySelector?.('[data-rwb-wind-rail]');
    const existingTools = isReactRail ? null : rail.querySelector?.('[data-rwb-rail-head-tools]');
    const existingLiveStamp = isReactRail ? null : rail.querySelector?.('[data-rwb-rail-live-stamp]');
    if (!isReactRail) {
      const legacyOb = rail.querySelector?.('[data-rwb-orderbook]');
      legacyOb?.remove?.();
    }

    if (!isStock || !rail.querySelector?.('.asset-rail-hero')) {
      if (!isReactRail) {
        existingBody?.remove?.();
        existingTools?.remove?.();
        existingLiveStamp?.remove?.();
        rail.classList?.remove?.('rwb-has-wind-rail', 'is-dual', 'is-single');
        cockpit?.classList?.remove?.('rwb-rail-dual', 'rwb-rail-single');
      }
      return;
    }

    const sym = normalizeAssetSymbol(dh.symbol || getState().route?.asset || '');
    if (sym && sym !== railLastSymbol) {
      railLastSymbol = sym;
      railActiveTab = 'basic';
      railLoadingTab = '';
    }

    const ext = sym ? assetDataHub.state.watchlistExtended?.[sym] || null : null;
    if (isCnEquitySymbol(sym) && !ext?.total_market_cap && !extendedRequestedSymbols.has(sym) && typeof assetDataHub.loadWatchlistExtendedMetrics === 'function') {
      extendedRequestedSymbols.add(sym);
      void assetDataHub.loadWatchlistExtendedMetrics([sym], {
        needMarketSnapshot: true,
        needSparkline: false,
        needProfile: false,
        needMargin: false,
      });
    }

    const vm = buildWindRailViewModel({ dh, ext });
    if (!vm) return;

    const wide = isWideRailViewport();
    lastWideViewport = wide;
    const isDual = railLayoutPref === 'dual' && wide;

    // Dual mode shows capital + news/announcements inline; prefetch silently once per symbol (non-TinySoft endpoints).
    if (isDual && isCnEquitySymbol(sym) && !dualPrefetchedSymbols.has(sym) && typeof assetDataHub.loadTopic === 'function') {
      dualPrefetchedSymbols.add(sym);
      const runDualPrefetch = () => {
        if (!isAssetPage()) return;
        const curDh = activeDataHubSnapshot();
        if (normalizeAssetSymbol(curDh?.symbol || '') !== sym) return;
        const tasks = [];
        if (!curDh?.loadedTopics?.capital) tasks.push(Promise.resolve(assetDataHub.loadTopic('capital')));
        if (!curDh?.loadedTopics?.announcements && !(curDh?.announcements?.length)) {
          tasks.push(Promise.resolve(assetDataHub.loadTopic('announcements')));
        }
        if (!curDh?.loadedTopics?.news && !(curDh?.news?.length)) {
          tasks.push(Promise.resolve(assetDataHub.loadTopic('news')));
        }
        if (tasks.length) {
          void Promise.allSettled(tasks).finally(() => {
            if (isReactRail) {
              render();
              return;
            }
            const curPage = root.querySelector('[data-asset-identity]');
            if (curPage) syncWindRightRail(curPage);
          });
        }
      };
      if (typeof globalThis.setTimeout === 'function') globalThis.setTimeout(runDualPrefetch, 200);
      else runDualPrefetch();
    }

    if (isReactRail) return;

    rail.classList?.add?.('rwb-has-wind-rail');
    rail.classList?.toggle?.('is-dual', isDual);
    rail.classList?.toggle?.('is-single', !isDual);
    cockpit?.classList?.toggle?.('rwb-rail-dual', isDual);
    cockpit?.classList?.toggle?.('rwb-rail-single', !isDual);

    // Enhance hero meta line: live timestamp/status + board badges + dual/single layout toggle
    const metaBar = rail.querySelector?.('.asset-rail-meta');
    const metaStamp = metaBar?.querySelector?.('.asset-rail-meta-stamp');
    if (metaStamp && document?.createElement) {
      let liveEl = existingLiveStamp;
      if (vm.liveTime || vm.tradingStatus) {
        if (!liveEl) {
          liveEl = document.createElement('span');
          liveEl.className = 'rwb-rail-live-stamp';
          liveEl.setAttribute('data-rwb-rail-live-stamp', '1');
          metaStamp.appendChild?.(liveEl);
        }
        const statusDot = vm.tradingStatus === '交易中' ? '<i class="rwb-rail-status-dot"></i>' : '';
        const stampText = [vm.liveTime, vm.tradingStatus].filter(Boolean).join(' ');
        const stampHtml = `${statusDot}<span>${stampText}</span>`;
        if (liveEl.innerHTML !== stampHtml) liveEl.innerHTML = stampHtml;
      } else {
        liveEl?.remove?.();
      }
    }

    if (metaBar && document?.createElement) {
      let toolsEl = existingTools;
      if (!toolsEl) {
        toolsEl = document.createElement('div');
        toolsEl.className = 'rwb-rail-head-tools';
        toolsEl.setAttribute('data-rwb-rail-head-tools', '1');
        metaBar.appendChild?.(toolsEl);
      }
      const badgesHtml = vm.badges
        .map((b) => `<span class="rwb-rail-tag">${b}</span>`)
        .join('');
      const toggleLabel = isDual ? '切单栏' : '切双栏';
      const toggleTitle = isDual ? '收起为单栏以扩大 K 线主图区' : '展开为 Wind 双栏全览';
      const toggleHtml = wide
        ? `<button type="button" class="rwb-rail-mode-btn" data-rwb-rail-layout-toggle="1" title="${toggleTitle}" aria-pressed="${isDual}">${toggleLabel}</button>`
        : '';
      const toolsHtml = `${badgesHtml}${toggleHtml}`;
      if (toolsEl.innerHTML !== toolsHtml) toolsEl.innerHTML = toolsHtml;
    }

    const bodyHtml = renderWindRailBodyHtml(vm, {
      activeTab: railActiveTab,
      isDual,
      loadingTab: railLoadingTab,
      orderBookUnit: railObUnit,
    });
    let host = existingBody;
    if (!host && document?.createElement) {
      host = document.createElement('div');
      host.className = 'rwb-wind-rail-host';
      host.setAttribute('data-rwb-wind-rail', '1');
      rail.appendChild?.(host);
    }
    if (host && host.innerHTML !== bodyHtml) {
      const savedScrolls = {
        scroll: host.querySelector?.('.rwb-wr-scroll')?.scrollTop || 0,
        left: host.querySelector?.('.rwb-wr-left')?.scrollTop || 0,
        pane: host.querySelector?.('.rwb-wr-pane')?.scrollTop || 0,
      };
      host.innerHTML = bodyHtml;
      if (savedScrolls.scroll > 0) {
        const el = host.querySelector?.('.rwb-wr-scroll');
        if (el) el.scrollTop = savedScrolls.scroll;
      }
      if (savedScrolls.left > 0) {
        const el = host.querySelector?.('.rwb-wr-left');
        if (el) el.scrollTop = savedScrolls.left;
      }
      if (savedScrolls.pane > 0) {
        const el = host.querySelector?.('.rwb-wr-pane');
        if (el) el.scrollTop = savedScrolls.pane;
      }
    }
  }

  function toggleWindRailOrderBookUnit() {
    persistRailObUnit(railObUnit === 'amount' ? 'lots' : 'amount');
    render();
  }

  function toggleWindRailLayout() {
    persistRailLayoutPref(railLayoutPref === 'dual' ? 'single' : 'dual');
    render();
    if (typeof window?.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(() => {
        try {
          window.dispatchEvent(new Event('resize'));
        } catch {
          // ignore
        }
      });
    }
  }

  function selectWindRailTab(nextTab) {
    if (!['basic', 'capital', 'news'].includes(nextTab)) return;
    railActiveTab = nextTab;
    const dh = activeDataHubSnapshot();
    if (nextTab === 'capital' && isCnEquitySymbol(dh?.symbol) && !dh?.loadedTopics?.capital && typeof assetDataHub.loadTopic === 'function') {
      railLoadingTab = 'capital';
      render();
      void Promise.resolve(assetDataHub.loadTopic('capital')).finally(() => {
        if (railLoadingTab === 'capital') railLoadingTab = '';
        render();
      });
      return;
    }
    if (nextTab === 'news' && dh?.symbol && !overseasMarket(dh.symbol) && typeof assetDataHub.loadTopic === 'function') {
      const needNews = !dh?.loadedTopics?.news && !(dh?.news?.length);
      const needAnn = !dh?.loadedTopics?.announcements && !(dh?.announcements?.length);
      if (needNews || needAnn) {
        railLoadingTab = 'news';
        render();
        const tasks = [];
        if (needNews) tasks.push(Promise.resolve(assetDataHub.loadTopic('news')));
        if (needAnn) tasks.push(Promise.resolve(assetDataHub.loadTopic('announcements')));
        void Promise.allSettled(tasks).finally(() => {
          if (railLoadingTab === 'news') railLoadingTab = '';
          render();
        });
        return;
      }
    }
    render();
  }

  function openWindRailF9(targetTab = 'overview') {
    openF9View(targetTab || 'overview');
  }

  function getWindRailModel() {
    const dh = activeDataHubSnapshot();
    if (!dh || dh.assetType !== 'stock') return null;
    const sym = normalizeAssetSymbol(dh.symbol || getState().route?.asset || '');
    if (sym && sym !== railLastSymbol) {
      railLastSymbol = sym;
      railActiveTab = 'basic';
      railLoadingTab = '';
    }
    const ext = sym ? assetDataHub.state.watchlistExtended?.[sym] || null : null;
    const vm = buildWindRailViewModel({ dh, ext });
    if (!vm) return null;
    const wideViewport = isWideRailViewport();
    lastWideViewport = wideViewport;
    const isDual = railLayoutPref === 'dual' && wideViewport;
    return {
      vm,
      layoutPref: railLayoutPref,
      isDual,
      wideViewport,
      activeTab: railActiveTab,
      loadingTab: railLoadingTab,
      orderBookUnit: railObUnit,
      onToggleLayout: toggleWindRailLayout,
      onToggleOrderBookUnit: toggleWindRailOrderBookUnit,
      onSelectTab: selectWindRailTab,
      onOpenF9: openWindRailF9,
    };
  }

  function getAssetSearchModel() {
    return {
      searchAssets: (query, options) => api.searchAssets(query, options),
      searchLocalCatalog: (query, options) => searchMultiAssetCatalog(query, options),
      onSelect: (item) => {
        const sym = normalizeAssetSymbol(item?.asset || '');
        if (!sym) return;
        const type = item?.asset_type || detectAssetType(sym);
        location.hash = assetHref(sym, type, getState().route?.assetView || 'overview');
      },
    };
  }

  let resizeListenerBound = false;
  function handleRailViewportResize() {
    if (!isAssetPage()) return;
    const wide = isWideRailViewport();
    if (wide === lastWideViewport) return;
    const page = root.querySelector('[data-asset-identity]');
    if (!page) return;
    if (
      page.querySelector?.('[data-rwb-react-wind-rail="true"]') ||
      page.dataset?.rwbReactAsset === 'true' ||
      page.getAttribute?.('data-rwb-react-asset') === 'true'
    ) {
      lastWideViewport = wide;
      render();
      return;
    }
    syncWindRightRail(page);
  }
  if (typeof window?.addEventListener === 'function' && !resizeListenerBound) {
    resizeListenerBound = true;
    window.addEventListener('resize', handleRailViewportResize);
  }

  function mountIndicators(keepTerminal = false) {
    if (valuationSymbol(getState().route || {})) {
      pendingF9Request = null;
      hideF9View();
      return;
    }
    if (!isAssetPage()) {
      if (!keepTerminal) hideF9View();
      return;
    }
    const page = root.querySelector('[data-asset-identity]');
    if (!page) {
      hideF9View();
      return;
    }
    try {
      configureTerminal();
      syncRailHeroIdentity(page);
      syncWindRightRail(page);
      const currentSym = normalizeAssetSymbol(getState().route?.asset || assetDataHub.state.symbol || '');
      const pendingFresh = pendingF9Request && Date.now() - pendingF9Request.ts <= 8000;
      if (pendingFresh && (!pendingF9Request.symbol || pendingF9Request.symbol === currentSym)) {
        const nextTab = pendingF9Request.tab || 'overview';
        pendingF9Request = null;
        openF9View(nextTab);
      } else {
        if (!pendingFresh) pendingF9Request = null;
        syncF9View();
      }
      const chartSlot = page.querySelector('[data-asset-chart-slot]');
      const reactOwnedChart = Boolean(
        chartSlot?.querySelector?.('[data-rwb-react-chart="true"]') || assetChart.isReactHosted?.(),
      );
      if (chartSlot && !reactOwnedChart) {
        const slotMounted = typeof assetChart.hasSlot === 'function' ? assetChart.hasSlot(chartSlot) : Boolean(chartSlot?.childElementCount);
        if (!keepTerminal || !chartSlot.childElementCount || !slotMounted) {
          assetChart.mount(chartSlot);
        }
      }
    } catch (error) {
      safeLog?.('asset_indicators_mount_failed', { error: error?.name || 'error' });
    }
  }

  function refreshTheme({ allowBackground = false } = {}) {
    if (!isAssetPage() && !allowBackground) return;
    const page = root.querySelector('[data-asset-identity]');
    if (!page) return;
    try {
      const chartSlot = page.querySelector('[data-asset-chart-slot]');
      if (assetChart.isReactHosted?.()) {
        assetChart.refreshTheme?.();
      } else if (chartSlot && typeof assetChart.hasSlot === 'function' && assetChart.hasSlot(chartSlot)) {
        assetChart.refreshTheme?.();
      } else if (chartSlot && isAssetPage() && !chartSlot.querySelector?.('[data-rwb-react-chart="true"]')) {
        assetChart.mount(chartSlot);
      }
      syncF9View();
    } catch (error) {
      safeLog?.('asset_theme_refresh_failed', { error: error?.name || 'error' });
    }
  }

  function mountSearchSlot() {
    const route = getState().route;
    const assetSearchSlot = root.querySelector('[data-asset-search-slot]');
    const currentAsset = normalizeAssetSymbol(route.asset || assetDataHub.state.symbol || '');
    const isReactSearch = Boolean(
      assetSearchSlot &&
        (assetSearchSlot.dataset?.rwbReactAssetSearch === 'true' ||
          assetSearchSlot.getAttribute?.('data-rwb-react-asset-search') === 'true' ||
          assetSearchSlot.closest?.('[data-rwb-react-asset="true"]')),
    );
    if (!assetSearchSlot || isReactSearch) {
      assetSearch?.dispose();
      assetSearch = null;
      mountedSearchSlot = null;
      return;
    }
    if (
      assetSearch &&
      mountedSearchSlot === assetSearchSlot &&
      assetSearchSlot.querySelector?.('#asset-search-input')
    ) {
      assetSearch.update({ asset: currentAsset });
      return;
    }
    assetSearch?.dispose();
    mountedSearchSlot = assetSearchSlot;
    assetSearch = mountAssetSearch(assetSearchSlot, {
      api,
      account: () => globalThis.__RWB_USER_ID__ || 'single-user',
      asset: currentAsset,
      multiAsset: true,
      onSelect: (item) => {
        const sym = normalizeAssetSymbol(item.asset);
        const type = item.asset_type || detectAssetType(sym);
        location.hash = assetHref(sym, type, route.assetView || 'overview');
      },
    });
  }

  function disposeBeforePaint(keepAssetChartAlive) {
    if (!keepAssetChartAlive) {
      hideF9View();
      assetSearch?.dispose();
      assetSearch = null;
      mountedSearchSlot = null;
      if (!assetChart.isReactHosted?.()) {
        assetChart.dispose();
      }
    }
  }

  function requestOpenF9(symbol = '', tab = 'overview') {
    const sym = normalizeAssetSymbol(symbol);
    const assetView = ASSET_VIEWS.includes(tab) ? tab : 'overview';
    // F9 requires a terminal snapshot and starts additional topic loads.
    if (valuationSymbol({ page: 'assets', section: 'assets', asset: sym, assetView })) {
      pendingF9Request = null;
      notify?.('估值页暂不支持 F9。点击「资料」可查看 F10 公司档案。');
      return false;
    }
    const currentSym = normalizeAssetSymbol(getState().route?.asset || assetDataHub.state.symbol || '');
    if (isAssetPage() && root.querySelector('[data-asset-identity]') && (!sym || sym === currentSym)) {
      pendingF9Request = null;
      openF9View(tab || 'overview');
      return true;
    }
    pendingF9Request = { symbol: sym, tab: tab || 'overview', ts: Date.now() };
    return true;
  }

  function cancel(nextRoute) {
    const current = getState().route;
    const nextSymbol = normalizeAssetSymbol(nextRoute?.asset || '');
    if (reactF9State.mode === 'f9' && current?.page === 'assets' && current.asset &&
        nextRoute?.page === 'assets' && nextSymbol && nextSymbol !== normalizeAssetSymbol(current.asset) &&
        !valuationSymbol(nextRoute) && !pendingF9Request) {
      pendingF9Request = { symbol: nextSymbol, tab: reactF9State.activeTab, ts: Date.now() };
    }
    hideF9View();
    assetChart.cancel();
    assetDataHub.cancel();
  }

  async function handleClick(event) {
    if (!isAssetPage()) return false;
    if (event.target.closest?.('[data-kline-overlay]')) {
      const syncOverlay = () => {
        const nextOverlays = syncKlineOverlaysFromDom();
        if (nextOverlays.event_markers && typeof assetDataHub.loadTopic === 'function') {
          const dh = activeDataHubSnapshot();
          if (!dh?.loadedTopics?.announcements && !(dh?.announcements?.length)) {
            void assetDataHub.loadTopic('announcements');
          }
        }
        configureTerminal();
      };
      Promise.resolve().then(() => {
        if (typeof window?.requestAnimationFrame === 'function') {
          window.requestAnimationFrame(syncOverlay);
        } else {
          syncOverlay();
        }
      });
      return false;
    }
    const isReactRailClick = Boolean(
      event.target?.closest?.('[data-rwb-react-wind-rail="true"]') ||
        event.target?.closest?.('.asset-cockpit-rail')?.querySelector?.('[data-rwb-react-wind-rail="true"]'),
    );
    if (event.target.closest?.('[data-rwb-ob-unit-toggle]')) {
      if (isReactRailClick) return false;
      event.preventDefault();
      persistRailObUnit(railObUnit === 'amount' ? 'lots' : 'amount');
      const page = root.querySelector('[data-asset-identity]');
      if (page) syncWindRightRail(page);
      return true;
    }
    const railToggle = event.target.closest?.('[data-rwb-rail-layout-toggle]');
    if (railToggle) {
      if (isReactRailClick) return false;
      event.preventDefault();
      persistRailLayoutPref(railLayoutPref === 'dual' ? 'single' : 'dual');
      const page = root.querySelector('[data-asset-identity]');
      if (page) syncWindRightRail(page);
      if (typeof window?.requestAnimationFrame === 'function') {
        window.requestAnimationFrame(() => {
          try {
            window.dispatchEvent(new Event('resize'));
          } catch {
            // ignore
          }
        });
      }
      return true;
    }
    const railTabBtn = event.target.closest?.('[data-rwb-rail-tab]');
    if (railTabBtn) {
      if (isReactRailClick) return false;
      event.preventDefault();
      const nextTab = String(railTabBtn.getAttribute('data-rwb-rail-tab') || 'basic');
      if (['basic', 'capital', 'news'].includes(nextTab)) {
        railActiveTab = nextTab;
        const dh = activeDataHubSnapshot();
        const page = root.querySelector('[data-asset-identity]');
        const syncAndRevealTab = () => {
          if (!page) return;
          syncWindRightRail(page);
          if (nextTab !== 'basic') {
            page.querySelector?.('.rwb-wr-body.is-single .rwb-wr-pane')?.scrollIntoView?.({ block: 'start', behavior: 'smooth' });
          }
        };
        if (nextTab === 'capital' && isCnEquitySymbol(dh?.symbol) && !dh?.loadedTopics?.capital && typeof assetDataHub.loadTopic === 'function') {
          railLoadingTab = 'capital';
          syncAndRevealTab();
          void Promise.resolve(assetDataHub.loadTopic('capital')).finally(() => {
            if (railLoadingTab === 'capital') railLoadingTab = '';
            const curPage = root.querySelector('[data-asset-identity]');
            if (curPage) syncWindRightRail(curPage);
          });
          return true;
        }
        if (nextTab === 'news' && dh?.symbol && !overseasMarket(dh.symbol) && typeof assetDataHub.loadTopic === 'function') {
          const needNews = !dh?.loadedTopics?.news && !(dh?.news?.length);
          const needAnn = !dh?.loadedTopics?.announcements && !(dh?.announcements?.length);
          if (needNews || needAnn) {
            railLoadingTab = 'news';
            syncAndRevealTab();
            const tasks = [];
            if (needNews) tasks.push(Promise.resolve(assetDataHub.loadTopic('news')));
            if (needAnn) tasks.push(Promise.resolve(assetDataHub.loadTopic('announcements')));
            void Promise.allSettled(tasks).finally(() => {
              if (railLoadingTab === 'news') railLoadingTab = '';
              const curPage = root.querySelector('[data-asset-identity]');
              if (curPage) syncWindRightRail(curPage);
            });
            return true;
          }
        }
        syncAndRevealTab();
      }
      return true;
    }
    const railF9Btn = event.target.closest?.('[data-rwb-rail-f9-tab]');
    if (railF9Btn) {
      if (isReactRailClick) return false;
      event.preventDefault();
      const targetTab = String(railF9Btn.getAttribute('data-rwb-rail-f9-tab') || 'overview');
      openF9View(targetTab);
      return true;
    }
    if (event.target.closest?.('[data-asset-metrics-toggle]')) {
      setMetricsDrawer(!root.querySelector('.asset-wind-metrics')?.classList.contains('is-open'));
      return true;
    }
    if (event.target.closest?.('[data-asset-metrics-close]')) {
      setMetricsDrawer(false);
      return true;
    }
    if (!assetChart.isReactHosted?.() && assetChart.handle(event)) return true;
    return false;
  }

  function handleKeydown(event) {
    if (!isAssetPage()) return false;
    const metrics = root.querySelector('.asset-wind-metrics.is-open');
    if (metrics && event.key === 'Escape') {
      event.preventDefault();
      setMetricsDrawer(false);
      return true;
    }
    if (metrics && event.key === 'Tab') {
      const focusable = [
        ...metrics.querySelectorAll('button, a[href], input, select, textarea, [tabindex="0"]'),
      ].filter((item) => !item.disabled);
      const first = focusable[0];
      const last = focusable.at(-1);
      if (
        (event.shiftKey && document.activeElement === first) ||
        (!event.shiftKey && document.activeElement === last)
      ) {
        event.preventDefault();
        (event.shiftKey ? last : first)?.focus();
        return true;
      }
    }
    if (event.key === 'Escape') {
      if (!assetChart.isReactHosted?.()) {
        const openBench = root.querySelector('[data-asset-chart-benchmark].is-open');
        if (openBench) {
          event.preventDefault();
          openBench.classList.remove('is-open');
          const panel = openBench.querySelector('[data-asset-benchmark-panel]');
          if (panel) panel.hidden = true;
          const trigger = openBench.querySelector('[data-asset-benchmark-toggle]');
          trigger?.setAttribute?.('aria-expanded', 'false');
          trigger?.focus?.();
          return true;
        }
        const openAnnotate = root.querySelector('[data-asset-chart-annotate].is-open');
        if (openAnnotate) {
          event.preventDefault();
          openAnnotate.classList.remove('is-open');
          const panel = openAnnotate.querySelector('[data-asset-annotate-panel]');
          if (panel) panel.hidden = true;
          const trigger = openAnnotate.querySelector('[data-asset-annotate-toggle]');
          trigger?.setAttribute?.('aria-expanded', 'false');
          trigger?.focus?.();
          return true;
        }
      }
      const menu = event.target.closest?.('.asset-header-actions details[open]');
      if (menu) {
        event.preventDefault();
        menu.open = false;
        menu.querySelector('summary')?.focus();
        return true;
      }
    }
    return false;
  }

  return {
    get state() {
      return personalState;
    },
    get topicNavigation() {
      return assetTopicNavigation;
    },
    set topicNavigation(val) {
      assetTopicNavigation = val;
    },
    isAssetPage,
    assetDataHub,
    assetChart,
    loadPersonal,
    configureTerminal,
    setMetricsDrawer,
    mountIndicators,
    getWindRailModel,
    getAssetSearchModel,
    requestOpenF9,
    getF9Props,
    refreshTheme,
    mountSearchSlot,
    disposeBeforePaint,
    cancel,
    handleClick,
    handleKeydown,
  };
}
