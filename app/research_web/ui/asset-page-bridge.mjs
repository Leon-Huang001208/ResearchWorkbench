/**
 * Asset workspace DataHub + terminal K-line chart + personal metadata bridge.
 * Legacy `/assets/observations` and `asset-news` pipelines have been retired;
 * all market/fundamental/intel data flows through `asset-datahub.mjs`.
 */
import { createAssetChartController } from './asset-chart.mjs';
import { createAssetDataHubController, normalizeAssetSymbol } from './asset-datahub.mjs';
import { normalizeChipSettings } from './asset-chips.mjs';
import { normalizeFavorites, normalizeIndicatorSettings, validIndicatorIds } from './asset-indicator-library.mjs';
import { assetHref } from './asset-navigation.mjs';
import { mountAssetSearch } from './asset-search.mjs';

const emptyAssetHistory = Object.freeze([]);
const DEFAULT_PREFERENCES = Object.freeze({ panels: ['volume', 'macd'] });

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

function enrichBarsForChips(bars, { profile, holdersSummary } = {}) {
  if (!Array.isArray(bars) || !bars.length) return emptyAssetHistory;
  const shares = deriveShareBasis(profile, holdersSummary);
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
    let turnoverRatePct = toNum(bar.turnover_rate_pct);
    if (turnoverRatePct === null && shares !== null && shares > 0 && volume !== null && volume >= 0) {
      turnoverRatePct = (volume / shares) * 100;
    }
    return {
      ...bar,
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
  let assetTopicNavigation = 0;
  let configuredAssetHistory = null;
  let configuredAssetSignature = '';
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
      void savePreferences(preferences.panels, personalState.preferences.chip_settings, preferences);
    },
    onPanelsChange: (panels) => {
      void savePreferences(panels);
    },
    onChipSettingsChange: (settings) => {
      void savePreferences(personalState.preferences.panels, settings);
    },
  };
  const assetChart = createAssetChartController(assetChartOptions);

  const assetDataHub = createAssetDataHubController({
    api,
    onChange: () => {
      if (isAssetPage()) render();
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

  function terminalMetadata() {
    const route = getState().route;
    const dh = activeDataHubSnapshot();
    const resolvedAsset = normalizeAssetSymbol(route.asset || dh?.symbol || assetDataHub.state.symbol || '');
    const dhQuote = dh?.quote || null;
    const bars = dh?.klineRows || emptyAssetHistory;
    return {
      accountIdentity: String(globalThis.__RWB_USER_ID__ || 'single-user'),
      frequency: 'daily',
      adjustment: 'none',
      assetIdentity: `${route.assetType || 'stock'}:${resolvedAsset}`,
      historySource: dh?.klineMeta?.provider || 'datahub',
      canLoadHistory: false,
      asset: resolvedAsset,
      name:
        dhQuote?.['简称'] ||
        dhQuote?.name ||
        dh?.profile?.SECURITY_NAME_ABBR ||
        resolvedAsset,
      currentQuote: buildTerminalQuote(dhQuote, bars),
      fields: {
        volume: { unit: '股' },
        amount: { unit: '元' },
      },
    };
  }

  function configureTerminal() {
    const route = getState().route;
    const dh = activeDataHubSnapshot();
    const rawRows = dh?.klineRows?.length ? dh.klineRows : emptyAssetHistory;
    const rows = rawRows.length
      ? enrichBarsForChips(rawRows, { profile: dh?.profile, holdersSummary: dh?.holdersSummary })
      : emptyAssetHistory;
    const resolvedAsset = normalizeAssetSymbol(route.asset || dh?.symbol || assetDataHub.state.symbol || '');
    const shareBasis = deriveShareBasis(dh?.profile, dh?.holdersSummary);
    const key = `${route.assetType || 'stock'}:${resolvedAsset}:${dh?.klineMeta?.asOf || ''}`;
    const metadata = terminalMetadata();
    const signature = JSON.stringify({
      key,
      rowCount: rows.length,
      shareBasis: shareBasis ? Math.round(shareBasis) : 0,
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

  function mountIndicators(keepTerminal = false) {
    if (!isAssetPage()) return;
    const page = root.querySelector('[data-asset-identity]');
    if (!page) return;
    try {
      configureTerminal();
      const chartSlot = page.querySelector('[data-asset-chart-slot]');
      if (chartSlot && (!keepTerminal || !chartSlot.childElementCount)) {
        assetChart.mount(chartSlot);
      }
    } catch (error) {
      safeLog?.('asset_indicators_mount_failed', { error: error?.name || 'error' });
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
      account: () => globalThis.__RWB_USER_ID__ || 'local',
      asset: currentAsset,
      onSelect: (item) => {
        location.hash = assetHref(normalizeAssetSymbol(item.asset), 'stock', route.assetView || 'overview');
      },
    });
  }

  function disposeBeforePaint(keepAssetChartAlive) {
    if (!keepAssetChartAlive) {
      assetSearch?.dispose();
      assetSearch = null;
      mountedSearchSlot = null;
      assetChart.dispose();
    }
  }

  function cancel() {
    assetChart.cancel();
    assetDataHub.cancel();
  }

  async function handleClick(event) {
    if (!isAssetPage()) return false;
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
    mountSearchSlot,
    disposeBeforePaint,
    cancel,
    handleClick,
    handleKeydown,
  };
}
