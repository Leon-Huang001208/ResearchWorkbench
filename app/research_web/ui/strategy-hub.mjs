/**
 * Strategy Hub — Dedicated data controller & React adapter for the 4-seat Strategy Workspace:
 * 1. macro   : 宏观与配置 (Dual-source PIT Soil & Risk Budget + GS/Huayuan Macro Signals)
 * 2. cockpit : 框架与轮动 (Frameworks & Decay + Patterns + 3D SW1 Industries + Vetoes + Factors)
 * 3. journal : 持仓与风控 (Portfolio Budget & Dual-Concentration + 4-Rule Pre-Trade Gate + Journal)
 * 4. etf     : ETF 组合模拟 (PIT-Lake ETF Universe + Total-Return Backtest + Crisis Stress Windows)
 */
import { safeLog } from './core.mjs';
import { executeDataTool } from './datahub-client.mjs';

export const REPORT_DRAFT_HANDOFF_KEY = 'rwb.reports.logic_draft_handoff.v1';

export const STRATEGY_HUB_VIEWS = Object.freeze([
  { id: 'macro', label: '宏观与配置', href: '#/simulation/macro' },
  { id: 'cockpit', label: '框架与轮动', href: '#/simulation/cockpit' },
  { id: 'journal', label: '持仓与风控', href: '#/simulation/journal' },
  { id: 'etf', label: 'ETF 组合模拟', href: '#/simulation/etf' },
]);

export function isStrategyHubRoute(route = {}) {
  return route?.page === 'simulation' && ['macro', 'cockpit', 'journal', 'etf'].includes(route?.simulationView);
}

export function resolveStrategyView(rawView = 'macro') {
  if (rawView === 'cockpit' || rawView === 'journal' || rawView === 'etf') return rawView;
  return 'macro';
}

export function createStrategyHubController({ api, onChange = () => {}, onNavigate = null } = {}) {
  const state = {
    activeView: 'macro',
    loading: false,
    macroLoading: false,
    busy: false,
    error: '',
    profile: 'aggressive',
    overview: null,
    overviewProfile: '',
    patterns: null,
    factors: null,
    industries: null,
    vetoes: null,
    journal: null,
    alerts: null,
    alertsLoading: false,
    pushingAlerts: false,
    creatingDraft: false,
    factorCategory: '',
    factorAudit: 'passed',
    factorQuery: '',
    factorSort: 'oos_icir',
    industrySort: 'ret_20d',
    vetoQuery: '',
    vetoReason: '',
    vetoOffset: 0,
    vetoLimit: 50,
    macroSixCycle: [],
    macroImpliedCycle: [],
    macroGoldDaily: [],
    macroGoldKline: [],
    macroMultiAsset: [],
    macroUsdLiquidity: [],
    macroForeignSentiment: [],
    macroTiming: [],
    gsStyleRotation: [],
    gsIndustryEtfRotation: [],
    etfUniverse: null,
    etfLoading: false,
    etfRunning: false,
    etfError: '',
    etfResult: null,
    etfInitialDraft: null,
    loaded: { macro: false, cockpit: false, journal: false, etf: false },
  };

  let generation = 0;
  let overviewSeq = 0;
  let alertsSeq = 0;
  let factorsSeq = 0;
  let industriesSeq = 0;
  let vetoesSeq = 0;
  let etfSeq = 0;

  async function safeTool(tool, args, { scope = 'market', refresh = false } = {}) {
    try {
      const res = await executeDataTool(api, tool, args, { scope, refresh });
      const rows = Array.isArray(res?.rows) ? res.rows : [];
      if (res && res.data_success !== false && Array.isArray(res.rows)) {
        return { ok: true, rows };
      }
      return { ok: false, rows: [] };
    } catch (err) {
      safeLog('strategy_hub_tool_failed', { tool, status: err?.code || 'failed' });
      return { ok: false, rows: [] };
    }
  }

  async function safePitGet(fn, fallback, { setErrorOnFail = true, errorMessage = '策略接口读取失败' } = {}) {
    if (typeof fn !== 'function') return fallback;
    try {
      return await fn();
    } catch (err) {
      if (setErrorOnFail) state.error = err?.message || errorMessage;
      safeLog('strategy_hub_pit_failed', { status: err?.code || 'failed' });
      return fallback;
    }
  }

  async function fetchOverview(requestedProfile, ticket) {
    const seq = ++overviewSeq;
    const overview = await safePitGet(
      () => api.pitCockpitOverview?.(requestedProfile),
      null,
      { errorMessage: '市场土壤与配置接口读取失败' },
    );
    if (ticket !== generation || seq !== overviewSeq || requestedProfile !== state.profile) return;
    if (overview !== null) {
      state.overview = overview;
      state.overviewProfile = requestedProfile;
    }
  }

  async function fetchAlerts(ticket) {
    if (typeof api.pitCockpitAlerts !== 'function') return null;
    const seq = ++alertsSeq;
    state.alertsLoading = true;
    try {
      const res = await api.pitCockpitAlerts();
      if (ticket !== generation || seq !== alertsSeq) return null;
      if (res && typeof res === 'object') {
        state.alerts = res;
        return res;
      }
      return null;
    } catch (err) {
      safeLog('strategy_hub_alerts_failed', { status: err?.code || 'failed' });
      return null;
    } finally {
      if (seq === alertsSeq) {
        state.alertsLoading = false;
      }
    }
  }

  async function refreshAlerts() {
    const res = await fetchAlerts(generation);
    onChange();
    return res;
  }

  async function pushAlerts(payload = {}) {
    if (typeof api.pitCockpitPushAlerts !== 'function') {
      return {
        pushed: false,
        dry_run: Boolean(payload?.dry_run),
        alert_count: 0,
        reason: 'api_unavailable',
        message: '预警推送接口暂不可用',
      };
    }
    state.pushingAlerts = true;
    onChange();
    try {
      return await api.pitCockpitPushAlerts(payload);
    } catch (err) {
      safeLog('strategy_hub_push_alerts_failed', { status: err?.code || 'failed' });
      throw err;
    } finally {
      state.pushingAlerts = false;
      onChange();
    }
  }

  async function createReportDraft(options = {}) {
    if (typeof api.pitCockpitReportDraft !== 'function') return null;
    state.creatingDraft = true;
    onChange();
    try {
      const body = {
        profile: options.profile || state.profile || 'aggressive',
        include_macro: options.include_macro !== false,
        include_frameworks: options.include_frameworks !== false,
        include_journal: options.include_journal !== false,
        ...(options.title ? { title: options.title } : {}),
        ...(options.etf_backtest_snapshot ? { etf_backtest_snapshot: options.etf_backtest_snapshot } : {}),
      };
      const draft = await api.pitCockpitReportDraft(body);
      const handoffPayload = {
        ...(draft && typeof draft === 'object' ? draft : {}),
        source: draft?.source || 'strategy_workbench',
        created_at: draft?.generated_at || draft?.created_at || new Date().toISOString(),
      };
      try {
        globalThis.localStorage?.setItem(REPORT_DRAFT_HANDOFF_KEY, JSON.stringify(handoffPayload));
      } catch {
        // Ignore storage errors silently
      }
      try {
        globalThis.sessionStorage?.removeItem(REPORT_DRAFT_HANDOFF_KEY);
      } catch {
        // Ignore storage errors silently
      }
      if (typeof onNavigate === 'function') {
        onNavigate('#/reports');
      } else if (globalThis.location) {
        globalThis.location.hash = '#/reports';
      }
      return handoffPayload;
    } catch (err) {
      safeLog('strategy_hub_report_draft_failed', { status: err?.code || 'failed' });
      throw err;
    } finally {
      state.creatingDraft = false;
      onChange();
    }
  }

  async function loadMacro({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    state.macroLoading = true;
    state.error = '';
    onChange();

    const needsOverview = refresh || !state.overview || state.overviewProfile !== state.profile;
    const needsAlerts = refresh || !state.alerts;
    const bindMacro = (args, assign) =>
      safeTool('get_macro_allocation_signals', args, { scope: 'market', refresh }).then((r) => {
        if (ticket === generation && r.ok && r.rows.length) {
          assign(r.rows);
          onChange();
        }
      });

    await Promise.allSettled([
      needsOverview ? fetchOverview(state.profile, ticket).then(() => { if (ticket === generation) onChange(); }) : Promise.resolve(),
      needsAlerts ? fetchAlerts(ticket).then(() => { if (ticket === generation) onChange(); }) : Promise.resolve(),
      bindMacro({ view: 'six_cycle' }, (rows) => { state.macroSixCycle = rows; }),
      bindMacro({ view: 'implied_cycle' }, (rows) => { state.macroImpliedCycle = rows; }),
      bindMacro({ view: 'gold_daily', limit: 60 }, (rows) => { state.macroGoldDaily = rows; }),
      bindMacro({ view: 'gold_kline', limit: 60 }, (rows) => { state.macroGoldKline = rows; }),
      bindMacro({ view: 'multi_asset' }, (rows) => { state.macroMultiAsset = rows; }),
      bindMacro({ view: 'usd_liquidity' }, (rows) => { state.macroUsdLiquidity = rows; }),
      bindMacro({ view: 'foreign_sentiment' }, (rows) => { state.macroForeignSentiment = rows; }),
      bindMacro({ view: 'timing' }, (rows) => { state.macroTiming = rows; }),
      safeTool('get_quant_portfolios_signals', { view: 'style_latest' }, { scope: 'market', refresh }).then((r) => {
        if (ticket === generation && r.ok) {
          state.gsStyleRotation = r.rows;
          onChange();
        }
      }),
    ]);

    if (ticket !== generation) return;
    state.loading = false;
    state.macroLoading = false;
    state.loaded.macro = true;
    onChange();
  }

  async function loadCockpit({ refresh = false } = {}) {
    const ticket = ++generation;
    const facSeq = ++factorsSeq;
    const indSeq = ++industriesSeq;
    const vetSeq = ++vetoesSeq;
    state.loading = true;
    state.error = '';
    onChange();

    const needsOverview = refresh || !state.overview || state.overviewProfile !== state.profile;
    const [, patterns, factors, industries, vetoes] = await Promise.all([
      needsOverview ? fetchOverview(state.profile, ticket) : Promise.resolve(),
      safePitGet(() => api.pitCockpitPatterns?.({}), null, { setErrorOnFail: false }),
      safePitGet(
        () =>
          api.pitCockpitFactors?.({
            category: state.factorCategory,
            audit_status: state.factorAudit,
            q: state.factorQuery,
            sort_by: state.factorSort,
          }),
        null,
        { errorMessage: '量化因子货架读取失败' },
      ),
      safePitGet(
        () => api.pitCockpitIndustries?.({ sort_by: state.industrySort }),
        null,
        { errorMessage: '行业周期矩阵读取失败' },
      ),
      safePitGet(
        () =>
          api.pitCockpitVetoes?.({
            q: state.vetoQuery,
            reason: state.vetoReason,
            limit: state.vetoLimit,
            offset: state.vetoOffset,
          }),
        null,
        { setErrorOnFail: false },
      ),
      safeTool('get_quant_portfolios_signals', { view: 'industry_etf_latest' }, { scope: 'market', refresh }).then((r) => {
        if (ticket === generation && r.ok) {
          state.gsIndustryEtfRotation = r.rows;
        }
      }),
    ]);

    if (ticket !== generation) return;
    if (patterns !== null) state.patterns = patterns;
    if (factors !== null && facSeq === factorsSeq) state.factors = factors;
    if (industries !== null && indSeq === industriesSeq) state.industries = industries;
    if (vetoes !== null && vetSeq === vetoesSeq) state.vetoes = vetoes;
    state.loading = false;
    state.loaded.cockpit = true;
    onChange();
  }

  async function loadJournal({ refresh = false } = {}) {
    const ticket = ++generation;
    state.loading = true;
    state.error = '';
    onChange();

    const needsOverview = refresh || !state.overview || state.overviewProfile !== state.profile;
    const [, journal] = await Promise.all([
      needsOverview ? fetchOverview(state.profile, ticket) : Promise.resolve(),
      safePitGet(() => api.pitCockpitJournal?.({}), null, { errorMessage: '持仓与止损账本读取失败' }),
      fetchAlerts(ticket),
    ]);

    if (ticket !== generation) return;
    if (journal !== null) state.journal = journal;
    state.loading = false;
    state.loaded.journal = true;
    onChange();
  }

  async function loadEtf({ refresh = false } = {}) {
    const ticket = ++generation;
    const seq = ++etfSeq;
    state.etfLoading = true;
    state.etfError = '';
    onChange();

    const needsOverview = refresh || !state.overview || state.overviewProfile !== state.profile;
    const needsMultiAsset = refresh || !state.macroMultiAsset.length;
    const fetchUniverse = async () => {
      if (typeof api.pitCockpitEtfUniverse !== 'function') return null;
      try {
        return await api.pitCockpitEtfUniverse({ limit: 200 });
      } catch (err) {
        if (seq === etfSeq) state.etfError = err?.message || 'ETF 资产目录读取失败';
        safeLog('strategy_hub_etf_universe_failed', { status: err?.code || 'failed' });
        return null;
      }
    };

    const [universe] = await Promise.all([
      fetchUniverse(),
      needsOverview ? fetchOverview(state.profile, ticket) : Promise.resolve(),
      needsMultiAsset
        ? safeTool('get_macro_allocation_signals', { view: 'multi_asset' }, { scope: 'market', refresh }).then((r) => {
            if (ticket === generation && r.ok && r.rows.length) {
              state.macroMultiAsset = r.rows;
            }
          })
        : Promise.resolve(),
    ]);

    if (ticket !== generation || seq !== etfSeq) return;
    if (universe !== null) state.etfUniverse = universe;
    state.etfLoading = false;
    state.loaded.etf = true;
    onChange();
  }

  async function runEtfBacktest(payload) {
    if (typeof api.pitCockpitEtfBacktest !== 'function') return null;
    state.etfRunning = true;
    state.etfError = '';
    onChange();
    try {
      const res = await api.pitCockpitEtfBacktest(payload);
      state.etfResult = res;
      return res;
    } catch (err) {
      state.etfError = err?.message || 'ETF 组合回测计算失败';
      safeLog('strategy_hub_etf_backtest_failed', { status: err?.code || 'failed' });
      throw err;
    } finally {
      state.etfRunning = false;
      onChange();
    }
  }

  function sendToEtfSim(draft) {
    if (draft && typeof draft === 'object') {
      state.etfInitialDraft = { ...draft, _ts: Date.now() };
    }
    onChange();
    if (typeof onNavigate === 'function') {
      onNavigate('#/simulation/etf');
    } else if (globalThis.location) {
      globalThis.location.hash = '#/simulation/etf';
    }
  }

  async function setProfile(profile) {
    const next = profile === 'balanced' ? 'balanced' : 'aggressive';
    if (next === state.profile) return;
    state.profile = next;
    const seq = ++overviewSeq;
    if (typeof api.pitCockpitOverview === 'function') {
      state.loading = true;
      onChange();
      try {
        const overview = await api.pitCockpitOverview(next);
        if (seq !== overviewSeq || next !== state.profile) return;
        state.overview = overview;
        state.overviewProfile = next;
        state.error = '';
      } catch (err) {
        if (seq !== overviewSeq || next !== state.profile) return;
        state.error = err?.message || '切换配置偏好失败';
      } finally {
        if (seq === overviewSeq) {
          state.loading = false;
          onChange();
        }
      }
    } else {
      onChange();
    }
  }

  async function filterFactors({ category, audit_status, q, sort_by } = {}) {
    if (category !== undefined) state.factorCategory = category;
    if (audit_status !== undefined) state.factorAudit = audit_status;
    if (q !== undefined) state.factorQuery = q;
    if (sort_by !== undefined) state.factorSort = sort_by;
    const seq = ++factorsSeq;
    if (typeof api.pitCockpitFactors === 'function') {
      try {
        const res = await api.pitCockpitFactors({
          category: state.factorCategory,
          audit_status: state.factorAudit,
          q: state.factorQuery,
          sort_by: state.factorSort,
        });
        if (seq !== factorsSeq) return;
        state.factors = res;
      } catch (err) {
        if (seq !== factorsSeq) return;
        state.error = err?.message || '筛选量化因子失败';
      }
    }
    onChange();
  }

  async function sortIndustries(sortBy = 'ret_20d') {
    state.industrySort = sortBy || 'ret_20d';
    const seq = ++industriesSeq;
    if (typeof api.pitCockpitIndustries === 'function') {
      try {
        const res = await api.pitCockpitIndustries({ sort_by: state.industrySort });
        if (seq !== industriesSeq) return;
        state.industries = res;
      } catch (err) {
        if (seq !== industriesSeq) return;
        state.error = err?.message || '排序行业周期失败';
      }
    }
    onChange();
  }

  async function filterVetoes({ q, reason, offset, limit } = {}) {
    const queryChanged = (q !== undefined && q !== state.vetoQuery) || (reason !== undefined && reason !== state.vetoReason);
    if (q !== undefined) state.vetoQuery = q;
    if (reason !== undefined) state.vetoReason = reason;
    if (limit !== undefined && Number.isFinite(Number(limit))) state.vetoLimit = Number(limit);
    if (offset !== undefined && Number.isFinite(Number(offset))) state.vetoOffset = Math.max(0, Number(offset));
    else if (queryChanged) state.vetoOffset = 0;

    const seq = ++vetoesSeq;
    if (typeof api.pitCockpitVetoes === 'function') {
      try {
        const res = await api.pitCockpitVetoes({
          q: state.vetoQuery,
          reason: state.vetoReason,
          limit: state.vetoLimit,
          offset: state.vetoOffset,
        });
        if (seq !== vetoesSeq) return;
        state.vetoes = res;
      } catch (err) {
        if (seq !== vetoesSeq) return;
        state.error = err?.message || '筛选排雷名单失败';
      }
    }
    onChange();
  }

  async function vetoCheck(symbol) {
    const clean = String(symbol || '').trim();
    if (!clean || typeof api.pitCockpitVetoCheck !== 'function') {
      return { available: false, symbol: clean, is_vetoed: false, veto_reasons: [] };
    }
    try {
      return await api.pitCockpitVetoCheck(clean);
    } catch (err) {
      safeLog('strategy_hub_veto_check_failed', { status: err?.code || 'failed' });
      return { available: false, symbol: clean, is_vetoed: false, veto_reasons: [], error: err?.message || '排雷核验失败' };
    }
  }

  async function refreshJournalAndOverlap() {
    const tasks = [];
    if (typeof api.pitCockpitJournal === 'function') {
      tasks.push(
        api.pitCockpitJournal({}).then((res) => {
          state.journal = res;
        }),
      );
    }
    if (state.loaded.cockpit && typeof api.pitCockpitVetoes === 'function') {
      tasks.push(
        api
          .pitCockpitVetoes({
            q: state.vetoQuery,
            reason: state.vetoReason,
            limit: state.vetoLimit,
            offset: state.vetoOffset,
          })
          .then((res) => {
            state.vetoes = res;
          })
          .catch(() => {}),
      );
    }
    if (typeof api.pitCockpitAlerts === 'function') {
      tasks.push(
        fetchAlerts(generation).catch(() => {}),
      );
    }
    await Promise.all(tasks);
  }

  async function createJournal(payload) {
    if (typeof api.pitCockpitCreateJournal !== 'function') return null;
    state.busy = true;
    state.error = '';
    onChange();
    try {
      const res = await api.pitCockpitCreateJournal(payload);
      await refreshJournalAndOverlap();
      return res;
    } catch (err) {
      state.error = err?.message || '写入交易账本失败';
      throw err;
    } finally {
      state.busy = false;
      onChange();
    }
  }

  async function updateJournal(entryId, payload) {
    if (typeof api.pitCockpitUpdateJournal !== 'function') return null;
    state.busy = true;
    state.error = '';
    onChange();
    try {
      const res = await api.pitCockpitUpdateJournal(entryId, payload);
      await refreshJournalAndOverlap();
      return res;
    } catch (err) {
      state.error = err?.message || '更新交易账本失败';
      throw err;
    } finally {
      state.busy = false;
      onChange();
    }
  }

  async function deleteJournal(entryId) {
    if (typeof api.pitCockpitDeleteJournal !== 'function') return null;
    state.busy = true;
    state.error = '';
    onChange();
    try {
      const res = await api.pitCockpitDeleteJournal(entryId);
      await refreshJournalAndOverlap();
      return res;
    } catch (err) {
      state.error = err?.message || '删除交易记录失败';
      throw err;
    } finally {
      state.busy = false;
      onChange();
    }
  }

  async function activate(route = {}, { refresh = false } = {}) {
    const view = resolveStrategyView(route?.simulationView || route?.view);
    state.activeView = view;
    if (view === 'cockpit') {
      if (refresh || !state.loaded.cockpit) await loadCockpit({ refresh });
      else onChange();
      return;
    }
    if (view === 'journal') {
      if (refresh || !state.loaded.journal) await loadJournal({ refresh });
      else onChange();
      return;
    }
    if (view === 'etf') {
      if (refresh || !state.loaded.etf) await loadEtf({ refresh });
      else onChange();
      return;
    }
    if (refresh || !state.loaded.macro) await loadMacro({ refresh });
    else onChange();
  }

  function cancel() {
    generation += 1;
    state.loading = false;
    state.macroLoading = false;
    state.etfLoading = false;
    state.alertsLoading = false;
  }

  return {
    state,
    activate,
    cancel,
    setProfile,
    filterFactors,
    sortIndustries,
    filterVetoes,
    vetoCheck,
    createJournal,
    updateJournal,
    deleteJournal,
    loadEtf,
    runEtfBacktest,
    sendToEtfSim,
    refreshAlerts,
    pushAlerts,
    createReportDraft,
  };
}

export function createStrategyHubAdapter({
  api,
  getState,
  render,
  onOpenAsset,
  onNavigate,
} = {}) {
  const hub = createStrategyHubController({
    api,
    onChange: () => {
      if (isStrategyHubRoute(getState?.().route)) render?.();
    },
    onNavigate,
  });

  const callbacks = Object.freeze({
    onProfileChange: (profile) => { void hub.setProfile(profile); },
    onRefresh: () => { void hub.activate({ simulationView: hub.state.activeView }, { refresh: true }); },
    onFilterFactors: (filters) => { void hub.filterFactors(filters); },
    onSortIndustries: (sortBy) => { void hub.sortIndustries(sortBy); },
    onFilterVetoes: (filters) => { void hub.filterVetoes(filters); },
    onCreateJournal: (payload) => hub.createJournal(payload),
    onUpdateJournal: (entryId, payload) => hub.updateJournal(entryId, payload),
    onDeleteJournal: (entryId) => hub.deleteJournal(entryId),
    onVetoCheck: (symbol) => hub.vetoCheck(symbol),
    onSendToEtfSim: (draft) => { hub.sendToEtfSim(draft); },
    onRunEtfBacktest: (payload) => hub.runEtfBacktest(payload),
    onRefreshEtfUniverse: () => { void hub.loadEtf({ refresh: true }); },
    onRefreshAlerts: () => hub.refreshAlerts(),
    onPushAlerts: (payload) => hub.pushAlerts(payload),
    onCreateReportDraft: (options) => hub.createReportDraft(options),
    onOpenAsset,
  });

  function buildMacroModel() {
    return {
      loading: hub.state.loading,
      macroLoading: hub.state.macroLoading,
      creatingDraft: hub.state.creatingDraft,
      error: hub.state.error,
      profile: hub.state.profile,
      overview: hub.state.overview,
      alerts: hub.state.alerts,
      macroSixCycle: hub.state.macroSixCycle,
      macroImpliedCycle: hub.state.macroImpliedCycle,
      macroGoldDaily: hub.state.macroGoldDaily,
      macroGoldKline: hub.state.macroGoldKline,
      macroMultiAsset: hub.state.macroMultiAsset,
      macroUsdLiquidity: hub.state.macroUsdLiquidity,
      macroForeignSentiment: hub.state.macroForeignSentiment,
      macroTiming: hub.state.macroTiming,
      gsStyleRotation: hub.state.gsStyleRotation,
      onProfileChange: callbacks.onProfileChange,
      onRefresh: callbacks.onRefresh,
      onOpenAsset: callbacks.onOpenAsset,
      onSendToEtfSim: callbacks.onSendToEtfSim,
      onCreateReportDraft: callbacks.onCreateReportDraft,
    };
  }

  function buildFrameworksModel() {
    return {
      loading: hub.state.loading,
      error: hub.state.error,
      profile: hub.state.profile,
      overview: hub.state.overview,
      patterns: hub.state.patterns,
      factors: hub.state.factors,
      industries: hub.state.industries,
      vetoes: hub.state.vetoes,
      gsIndustryEtfRotation: hub.state.gsIndustryEtfRotation,
      factorCategory: hub.state.factorCategory,
      factorAudit: hub.state.factorAudit,
      factorQuery: hub.state.factorQuery,
      factorSort: hub.state.factorSort,
      industrySort: hub.state.industrySort,
      vetoQuery: hub.state.vetoQuery,
      vetoReason: hub.state.vetoReason,
      onProfileChange: callbacks.onProfileChange,
      onRefresh: callbacks.onRefresh,
      onFilterFactors: callbacks.onFilterFactors,
      onSortIndustries: callbacks.onSortIndustries,
      onFilterVetoes: callbacks.onFilterVetoes,
      onOpenAsset: callbacks.onOpenAsset,
    };
  }

  function buildJournalModel() {
    return {
      loading: hub.state.loading,
      busy: hub.state.busy,
      alertsLoading: hub.state.alertsLoading,
      pushingAlerts: hub.state.pushingAlerts,
      creatingDraft: hub.state.creatingDraft,
      error: hub.state.error,
      overview: hub.state.overview,
      journal: hub.state.journal,
      alerts: hub.state.alerts,
      onRefresh: callbacks.onRefresh,
      onRefreshAlerts: callbacks.onRefreshAlerts,
      onPushAlerts: callbacks.onPushAlerts,
      onCreateReportDraft: callbacks.onCreateReportDraft,
      onCreateJournal: callbacks.onCreateJournal,
      onUpdateJournal: callbacks.onUpdateJournal,
      onDeleteJournal: callbacks.onDeleteJournal,
      onVetoCheck: callbacks.onVetoCheck,
      onOpenAsset: callbacks.onOpenAsset,
    };
  }

  function buildEtfModel() {
    return {
      loading: hub.state.etfLoading,
      running: hub.state.etfRunning,
      creatingDraft: hub.state.creatingDraft,
      error: hub.state.etfError,
      universe: hub.state.etfUniverse,
      result: hub.state.etfResult,
      overview: hub.state.overview,
      alerts: hub.state.alerts,
      macroMultiAsset: hub.state.macroMultiAsset,
      initialDraft: hub.state.etfInitialDraft,
      onRunBacktest: callbacks.onRunEtfBacktest,
      onRefreshUniverse: callbacks.onRefreshEtfUniverse,
      onCreateReportDraft: callbacks.onCreateReportDraft,
      onOpenAsset: callbacks.onOpenAsset,
    };
  }

  function buildModel(route = {}) {
    const view = resolveStrategyView(route?.simulationView || hub.state.activeView);
    if (view === 'cockpit') return buildFrameworksModel();
    if (view === 'journal') return buildJournalModel();
    if (view === 'etf') return buildEtfModel();
    return buildMacroModel();
  }

  return Object.assign(hub, {
    buildMacroModel,
    buildFrameworksModel,
    buildJournalModel,
    buildEtfModel,
    buildModel,
  });
}
