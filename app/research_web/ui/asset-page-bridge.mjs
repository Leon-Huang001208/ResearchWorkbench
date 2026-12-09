/**
 * Asset workspace DataHub + terminal K-line chart + personal metadata bridge.
 * Legacy `/assets/observations` and `asset-news` pipelines have been retired;
 * all market/fundamental/intel data flows through `asset-datahub.mjs`.
 */
import { createAssetChartController } from './asset-chart.mjs';
import { createAssetF9Controller } from './asset-f9-view.mjs';
import { createAssetDataHubController, detectAssetType, lookupCatalogAsset, normalizeAssetSymbol } from './asset-datahub.mjs';
import { normalizeChipSettings } from './asset-chips.mjs';
import { normalizeFavorites, normalizeIndicatorSettings, validIndicatorIds } from './asset-indicator-library.mjs';
import { assetHref } from './asset-navigation.mjs';
import { mountAssetSearch } from './asset-search.mjs';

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

function buildTerminalQuote(quote, bars = []) {
  const latestBar = Array.isArray(bars) && bars.length ? bars.at(-1) : null;
  const prevBar = Array.isArray(bars) && bars.length > 1 ? bars.at(-2) : null;
  const close = toNum(quote?.close ?? quote?.price ?? quote?.['收盘']) ?? toNum(latestBar?.close);
  const yclose = toNum(quote?.yclose ?? quote?.prev_close ?? quote?.['昨收']) ?? toNum(prevBar?.close);
  const open = toNum(quote?.open ?? quote?.['开盘']) ?? toNum(latestBar?.open);
  const high = toNum(quote?.high ?? quote?.['最高']) ?? toNum(latestBar?.high);
  const low = toNum(quote?.low ?? quote?.['最低']) ?? toNum(latestBar?.low);
  const volume = toNum(quote?.vol ?? quote?.volume ?? quote?.['成交量']) ?? toNum(latestBar?.volume);
  const amount = toNum(quote?.amount ?? quote?.turnover ?? quote?.['成交额']) ?? toNum(latestBar?.amount);
  const change = close !== null && yclose !== null ? close - yclose : toNum(quote?.change);
  const changePct =
    close !== null && yclose !== null && yclose !== 0
      ? ((close - yclose) / yclose) * 100
      : toNum(quote?.change_pct ?? quote?.pct_chg);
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
    date: String(quote?.['时间'] || quote?.date || latestBar?.date || '').slice(0, 10),
  };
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
  let assetTopicNavigation = 0;
  let configuredAssetHistory = null;
  let configuredAssetSignature = '';
  let eventMarkersEnabled = false;
  let personalAccount = String(globalThis.__RWB_USER_ID__ || 'single-user');
  let personalReadVersion = 0;
  let preferencesLoaded = false;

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
    onOpenF9: () => assetF9.open('overview'),
    onAnalyzeRange: ({ selection, result, context } = {}) => {
      if (!result?.range?.count || !window?.dispatchEvent) return false;
      const dh = activeDataHubSnapshot();
      const meta = context?.metadata || {};
      const sym = normalizeAssetSymbol(meta.asset || dh?.symbol || getState().route?.asset || '');
      const name = String(meta.name || dh?.quote?.['简称'] || dh?.quote?.name || sym || '当前标的').trim();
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
      const currentAdj = dh.klineAdjustment || 'qfq';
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

  const assetDataHub = createAssetDataHubController({
    api,
    onChange: () => {
      if (isAssetPage()) {
        render();
        assetF9.sync();
      }
    },
  });

  const assetF9 = createAssetF9Controller({
    getSnapshot: () => activeDataHubSnapshot(),
    getRoute: () => getState().route,
    isAssetDetail: () => {
      const route = getState().route;
      return (
        route?.page === 'assets' &&
        Boolean(root.querySelector('[data-asset-identity]')) &&
        Boolean(normalizeAssetSymbol(route.asset || assetDataHub.state.symbol || ''))
      );
    },
    getWatchlists: () => personalState.watchlists || [],
    onToggleWatchlist: async ({ watchlistId = '', asset = '', name = '', remove = false } = {}) => {
      const sym = normalizeAssetSymbol(asset);
      if (!sym) return false;
      try {
        if (remove && watchlistId) {
          await api.request(
            `/watchlists/${encodeURIComponent(watchlistId)}/items/${encodeURIComponent(sym)}`,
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
          await api.addWatchlistItem(listId, { asset: sym, asset_type: resolvedType, name: name || sym });
        }
        await loadPersonal({ reload: true });
        render();
        assetF9.sync();
        return true;
      } catch (err) {
        safeLog?.('asset_pinned_watchlist_toggle_failed', { status: err?.code || 'failed' });
        return false;
      }
    },
    onCreateWatchlist: async ({ groupName = '', asset = '', name = '' } = {}) => {
      const clean = String(groupName || '').trim();
      const sym = normalizeAssetSymbol(asset);
      if (!clean || !sym) return false;
      try {
        const created = await api.createWatchlist({ name: clean });
        if (created?.id) {
          const resolvedType = detectAssetType(sym, getState().route.assetType || 'stock');
          await api.addWatchlistItem(created.id, { asset: sym, asset_type: resolvedType, name: name || sym });
        }
        await loadPersonal({ reload: true });
        render();
        assetF9.sync();
        return true;
      } catch (err) {
        safeLog?.('asset_pinned_watchlist_create_failed', { status: err?.code || 'failed' });
        return false;
      }
    },
    onRefresh: async () => {
      const route = getState().route;
      if (route?.page !== 'assets') return;
      await assetDataHub.activate(route, { refresh: true });
      assetF9.sync();
    },
    onLoadTopic: (topic, options) => assetDataHub.loadTopic?.(topic, options),
    onLoadMore: (topic) => {
      if (topic === 'announcements') return assetDataHub.loadMoreAnnouncements?.();
      if (topic === 'margin') return assetDataHub.loadMoreMargin?.();
      if (topic === 'research') return assetDataHub.loadMoreResearch?.();
      return Promise.resolve(false);
    },
    onCloseRestore: () => {
      if (isAssetPage()) mountIndicators(true);
    },
  });

  const refreshWatchlists = async (event) => {
    const current = String(globalThis.__RWB_USER_ID__ || 'single-user');
    if (event?.detail?.account && event.detail.account !== current) return;
    if (typeof api.watchlists !== 'function') return;
    try {
      const result = await api.watchlists();
      personalState.watchlists = Array.isArray(result?.items) ? result.items : [];
      delete personalState.errors.watchlists;
      if (isAssetPage()) render();
    } catch (error) {
      personalState.errors.watchlists = '自选列表读取失败，请刷新核对。';
      safeLog?.('asset_watchlists_refresh_failed', { status: error?.code || 'request_failed' });
      if (isAssetPage()) render();
    }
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
      typeof api.watchlists === 'function'
        ? api.watchlists().then((res) => {
            if (version !== personalReadVersion) return;
            personalState.watchlists = Array.isArray(res?.items) ? res.items : [];
            delete personalState.errors.watchlists;
          }).catch((error) => {
            if (version !== personalReadVersion) return;
            personalState.errors.watchlists = error?.message || '自选列表读取失败';
            safeLog?.('asset_watchlists_load_failed', { status: error?.code || 'request_failed' });
          })
        : null,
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

  function syncEventMarkersToggleFromDom() {
    const btn = root?.querySelector?.('[data-kline-overlay="event_markers"]');
    if (!btn) return eventMarkersEnabled;
    eventMarkersEnabled = btn.getAttribute?.('aria-pressed') === 'true' || Boolean(btn.classList?.contains?.('is-active'));
    return eventMarkersEnabled;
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
      out.push({ date, title, kind: isEarnings(title) ? 'earnings' : 'announcement' });
    }
    for (const row of Array.isArray(dh.financials) ? dh.financials : []) {
      const date = String(row?.NOTICE_DATE || row?.UPDATE_DATE || row?.REPORT_DATE || '').slice(0, 10);
      const period = String(row?.REPORT_DATE_NAME || row?.REPORT_DATE || '').slice(0, 12).trim();
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || !period) continue;
      const title = `${period} 财务报告`;
      const key = `${date}|${title}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ date, title, kind: 'earnings' });
    }
    return out.sort((a, b) => b.date.localeCompare(a.date)).slice(0, 60);
  }

  function terminalMetadata(enrichedRows = null, { activePeriod = 'day', isTimeshare = false, isMinuteK = false, timeshareTimeline = null } = {}) {
    const route = getState().route;
    const dh = activeDataHubSnapshot();
    const resolvedAsset = normalizeAssetSymbol(route.asset || dh?.symbol || assetDataHub.state.symbol || '');
    const assetType = detectAssetType(resolvedAsset, dh?.assetType || route.assetType || 'stock');
    const chartMode = isTimeshare ? 'timeshare' : dh?.chartMode || (['fund', 'etf', 'bond', 'commodity'].includes(assetType) ? 'line' : 'kline');
    const hideChipPanel = assetType !== 'stock' || isTimeshare || isMinuteK;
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
    const upper = resolvedAsset.toUpperCase();
    const currency =
      dhQuote?.currency ||
      (upper.endsWith('.HK') || ['HSI', 'HSTECH', 'HSCEI'].includes(upper)
        ? 'HKD'
        : upper.endsWith('.US') || ['DJI', 'NASDAQ', 'SP500'].includes(upper)
          ? 'USD'
          : 'CNY');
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
    const currentAdjustment = assetType === 'stock' ? (dh?.klineAdjustment || dh?.klineMeta?.adjustment || 'qfq') : 'none';
    const canonicalVersion = `datahub-${isTimeshare ? 'ts' : isMinuteK ? activePeriod : 'daily'}-v1:${assetType}:${currentAdjustment}`;
    const supportsIntraday =
      assetType === 'stock' || (assetType === 'index' && /\.(SH|SZ|BJ)$/i.test(resolvedAsset));
    const showEventMarkers = eventMarkersEnabled && !isTimeshare && !isMinuteK;
    const eventMarkers = showEventMarkers ? buildKLineEventMarkers(dh) : [];
    return {
      accountIdentity: String(globalThis.__RWB_USER_ID__ || 'single-user'),
      frequency: isMinuteK ? 'minute' : 'daily',
      minute_k: isMinuteK,
      supportsIntraday,
      activePeriod,
      multidayCount: dh?.multidayCount || 5,
      intradayLoading: Boolean(dh?.intradayLoading),
      intradayError: String(dh?.intradayError || ''),
      showEventMarkers,
      eventMarkers,
      ...(isTimeshare ? { timeshareTimeline } : {}),
      adjustment: currentAdjustment,
      assetType,
      chartMode,
      hideChipPanel,
      currency,
      canonicalVersion,
      assetIdentity: `${assetType}:${resolvedAsset}`,
      historySource: dh?.klineMeta?.provider || 'datahub',
      canLoadHistory: !isTimeshare && Boolean(bars.length || dh?.klineRows?.length),
      historyPaging: isMinuteK || isTimeshare ? 'none' : 'datahub',
      defaultVisibleBars: isMinuteK ? 120 : computeEightMonthVisibleBars(bars),
      floatShares: deriveShareBasis(dh?.profile, dh?.holdersSummary) || null,
      lockPriceDomainToCandles: true,
      resetToLatestOnLeave: true,
      showF9Trigger: false,
      asset: resolvedAsset,
      name:
        dhQuote?.['简称'] ||
        dhQuote?.name ||
        dh?.profile?.SECURITY_NAME_ABBR ||
        lookupCatalogAsset(resolvedAsset)?.name ||
        resolvedAsset,
      currentQuote: buildTerminalQuote(dhQuote, bars),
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
        volume: { unit: '股' },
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
    const currentAdjustment = dh?.klineAdjustment || dh?.klineMeta?.adjustment || 'qfq';
    const supportsIntraday =
      resolvedType === 'stock' || (resolvedType === 'index' && /\.(SH|SZ|BJ)$/i.test(resolvedAsset));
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
      ? `${resolvedType}:${resolvedAsset}:ts:${activePeriod}:${dh?.multidayCount || 5}:${tsLastIdx}:${tsLastPt?.close ?? ''}`
      : isMinuteK
        ? `${resolvedType}:${resolvedAsset}:min:${activePeriod}:${currentAdjustment}:${rows.length}:${rows.at(-1)?.date || ''}`
        : `${resolvedType}:${resolvedAsset}:${currentAdjustment}:${dh?.klineMeta?.asOf || ''}`;
    const metadata = terminalMetadata(rows, { activePeriod, isTimeshare, isMinuteK, timeshareTimeline });
    const signature = JSON.stringify({
      key,
      assetType: resolvedType,
      activePeriod,
      multidayCount: dh?.multidayCount || 5,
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
      eventMarkerCount: Array.isArray(metadata.eventMarkers) ? metadata.eventMarkers.length : 0,
      accountIdentity: metadata.accountIdentity,
      historySource: metadata.historySource,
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
    const titleText = String(page.querySelector('.asset-page-head h1')?.textContent || '').trim();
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
            ? 'HKEX HKD'
            : upper.endsWith('.US')
              ? 'US USD'
              : '';
    if (titleText) stamp.dataset.railName = titleText;
    else delete stamp.dataset.railName;
    if (codeText) stamp.dataset.railCode = codeText;
    else delete stamp.dataset.railCode;
    const meta = [market, dateText].filter(Boolean).join(' · ');
    if (meta) hero.dataset.railMeta = meta;
    else delete hero.dataset.railMeta;
  }

  function mountIndicators(keepTerminal = false) {
    if (!isAssetPage()) {
      if (!keepTerminal) assetF9.hide();
      return;
    }
    const page = root.querySelector('[data-asset-identity]');
    if (!page) {
      assetF9.hide();
      return;
    }
    try {
      syncEventMarkersToggleFromDom();
      configureTerminal();
      syncRailHeroIdentity(page);
      const currentSym = normalizeAssetSymbol(getState().route?.asset || assetDataHub.state.symbol || '');
      const pendingFresh = pendingF9Request && Date.now() - pendingF9Request.ts <= 8000;
      if (pendingFresh && (!pendingF9Request.symbol || pendingF9Request.symbol === currentSym)) {
        const nextTab = pendingF9Request.tab || 'overview';
        pendingF9Request = null;
        assetF9.open(nextTab);
      } else {
        if (!pendingFresh) pendingF9Request = null;
        assetF9.sync();
      }
      const chartSlot = page.querySelector('[data-asset-chart-slot]');
      const slotMounted = typeof assetChart.hasSlot === 'function' ? assetChart.hasSlot(chartSlot) : Boolean(chartSlot?.childElementCount);
      if (chartSlot && (!keepTerminal || !chartSlot.childElementCount || !slotMounted)) {
        assetChart.mount(chartSlot);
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
      if (chartSlot && typeof assetChart.hasSlot === 'function' && assetChart.hasSlot(chartSlot)) {
        assetChart.refreshTheme?.();
      } else if (chartSlot && isAssetPage()) {
        assetChart.mount(chartSlot);
      }
      assetF9.sync();
    } catch (error) {
      safeLog?.('asset_theme_refresh_failed', { error: error?.name || 'error' });
    }
  }

  function mountSearchSlot() {
    const route = getState().route;
    const assetSearchSlot = root.querySelector('[data-asset-search-slot]');
    const currentAsset = normalizeAssetSymbol(route.asset || assetDataHub.state.symbol || '');
    if (!assetSearchSlot) {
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
      assetF9.hide();
      assetSearch?.dispose();
      assetSearch = null;
      mountedSearchSlot = null;
      assetChart.dispose();
    }
  }

  function requestOpenF9(symbol = '', tab = 'overview') {
    const sym = normalizeAssetSymbol(symbol);
    const currentSym = normalizeAssetSymbol(getState().route?.asset || assetDataHub.state.symbol || '');
    if (isAssetPage() && root.querySelector('[data-asset-identity]') && (!sym || sym === currentSym)) {
      pendingF9Request = null;
      assetF9.open(tab || 'overview');
      return true;
    }
    pendingF9Request = { symbol: sym, tab: tab || 'overview', ts: Date.now() };
    return true;
  }

  function cancel() {
    assetF9.hide();
    assetChart.cancel();
    assetDataHub.cancel();
  }

  async function handleClick(event) {
    if (!isAssetPage()) return false;
    if (event.target.closest?.('[data-kline-overlay="event_markers"]')) {
      const syncOverlay = () => {
        const enabled = syncEventMarkersToggleFromDom();
        if (enabled && typeof assetDataHub.loadTopic === 'function') {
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
    if (event.target.closest?.('[data-asset-metrics-toggle]')) {
      setMetricsDrawer(!root.querySelector('.asset-wind-metrics')?.classList.contains('is-open'));
      return true;
    }
    if (event.target.closest?.('[data-asset-metrics-close]')) {
      setMetricsDrawer(false);
      return true;
    }
    if (assetChart.handle(event)) return true;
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
    requestOpenF9,
    refreshTheme,
    mountSearchSlot,
    disposeBeforePaint,
    cancel,
    handleClick,
    handleKeydown,
  };
}
