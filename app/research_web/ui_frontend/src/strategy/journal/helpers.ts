import type { Tone } from '../../components';
import type {
  AlertCounts,
  AnyRow,
  PortfolioIndustryExposure,
  PortfolioSummary,
  PortfolioThemeExposure,
  PreTradeGatesResult,
  VetoCheckState,
} from './types';

export const NOOP = () => {};

export function toNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function fmtNum(val: unknown, digits = 2, signed = false): string {
  const n = toNum(val);
  if (n === null) return '--';
  const prefix = signed && n > 0 ? '+' : '';
  return `${prefix}${n.toFixed(digits)}`;
}

export function fmtPct(val: unknown, digits = 2, signed = true): string {
  const n = toNum(val);
  if (n === null) return '--';
  const prefix = signed && n > 0 ? '+' : '';
  return `${prefix}${n.toFixed(digits)}%`;
}

export function pctToneClass(v: unknown): string {
  const n = toNum(v);
  if (n === null || n === 0) return 'rwb-strat-num';
  return n > 0 ? 'rwb-strat-num rwb-strat-pos' : 'rwb-strat-num rwb-strat-neg';
}

export function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function extractCode6(raw: string): string {
  const m = String(raw || '').trim().match(/(\d{6})/);
  return m ? m[1] : String(raw || '').trim().toUpperCase();
}

export function readBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

export function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

export function logicAlertTone(rawTone?: string): Tone {
  const t = String(rawTone || '').toLowerCase();
  if (t === 'danger' || t === 'error') return 'danger';
  if (t === 'warning' || t === 'warn') return 'warning';
  if (t === 'ok' || t === 'success') return 'success';
  if (t === 'info') return 'info';
  return 'neutral';
}

export function riskTone(riskPct: number | null): Tone {
  if (riskPct === null) return 'neutral';
  if (riskPct > 2.0) return 'danger';
  if (riskPct > 1.0) return 'warning';
  return 'success';
}

export function decayShortTag(status: string): string {
  const s = String(status || '').toUpperCase();
  if (s === 'GREEN_HEALTHY' || s === 'GREEN') return '[绿灯]';
  if (s === 'YELLOW_DECAY_WATCH' || s === 'YELLOW') return '[黄灯]';
  if (s === 'RED_SUSPEND' || s === 'RED') return '[红灯]';
  return '';
}

export function computeEntryRiskPct(entry: AnyRow): number | null {
  const direct = toNum(entry.single_trade_risk_pct);
  if (direct !== null) return direct;
  if (entry.status !== 'OPEN') return null;
  const pos = toNum(entry.position_size_pct);
  const dist = toNum(entry.distance_to_stop_pct);
  if (pos === null || dist === null) return null;
  return Number(((pos * Math.max(0, dist)) / 100).toFixed(2));
}

export function openUrgencyScore(entry: AnyRow): number {
  const dist = toNum(entry.distance_to_stop_pct);
  const alertTone = String(entry.logic_alert?.tone || '').toLowerCase();
  const vetoed = Boolean(entry.veto_triggered_at_entry);
  let score = 0;
  if (dist !== null && dist <= 0) score += 10000;
  else if (dist !== null && dist <= 3) score += 3000 - dist * 100;
  if (vetoed) score += 4000;
  if (alertTone === 'danger' || alertTone === 'error') score += 2500;
  else if (alertTone === 'warning' || alertTone === 'warn') score += 1200;
  const risk = computeEntryRiskPct(entry);
  if (risk !== null) score += risk * 80;
  if (dist !== null) score += Math.max(0, 50 - dist);
  return score;
}

export function computePortfolioSummary(
  journal: any | null,
  openEntries: AnyRow[],
  entries: AnyRow[],
  overview: any | null,
): PortfolioSummary {
  const srv = journal?.portfolio_summary || {};
  const openTotalPos =
    toNum(srv.open_total_position_pct) ??
    Number(openEntries.reduce((acc, e) => acc + (toNum(e.position_size_pct) ?? 0), 0).toFixed(1));
  const targetEquity =
    toNum(srv.target_equity_budget_pct) ?? toNum(overview?.allocation?.asset_bar?.equity_pct);
  const budgetGap =
    toNum(srv.budget_gap_pct) ??
    (targetEquity !== null ? Number((openTotalPos - targetEquity).toFixed(1)) : null);
  const totalStopRisk =
    toNum(srv.total_stop_risk_pct) ??
    Number(openEntries.reduce((acc, e) => acc + (computeEntryRiskPct(e) ?? 0), 0).toFixed(2));
  const nearStopCount =
    toNum(srv.near_stop_count) ??
    openEntries.filter((e) => {
      const d = toNum(e.distance_to_stop_pct);
      return d !== null && d <= 3.0;
    }).length;
  const logicAlertCount =
    toNum(srv.logic_alert_count) ??
    openEntries.filter((e) => {
      const t = String(e.logic_alert?.tone || '').toLowerCase();
      return t === 'danger' || t === 'warning' || t === 'error' || t === 'warn';
    }).length;
  const vetoOpenCount =
    toNum(srv.veto_open_count) ?? openEntries.filter((e) => Boolean(e.veto_triggered_at_entry)).length;
  const maxSinglePos =
    toNum(srv.max_single_position_pct) ??
    openEntries.reduce((mx, e) => Math.max(mx, toNum(e.position_size_pct) ?? 0), 0);

  const topIndustries: PortfolioIndustryExposure[] = Array.isArray(srv.top_industries)
    ? srv.top_industries
    : (() => {
        const map = new Map<string, PortfolioIndustryExposure>();
        for (const e of openEntries) {
          const ind = String(e.sw1_industry || '').trim();
          if (!ind) continue;
          const prev = map.get(ind) || { name: ind, weight_pct: 0, count: 0 };
          prev.weight_pct = Number((prev.weight_pct + (toNum(e.position_size_pct) ?? 0)).toFixed(1));
          prev.count += 1;
          map.set(ind, prev);
        }
        return [...map.values()].sort((a, b) => b.weight_pct - a.weight_pct).slice(0, 3);
      })();

  const topThemes: PortfolioThemeExposure[] = Array.isArray(srv.top_themes)
    ? srv.top_themes
    : (() => {
        const map = new Map<
          string,
          { theme_slug: string; theme_name: string; weight_pct: number; stop_risk_pct: number; count: number; alert: boolean }
        >();
        for (const e of openEntries) {
          const slug = String(e.logic_link?.theme_slug || '').trim();
          if (!slug) continue;
          const name = String(e.logic_link?.theme_name || slug);
          const prev = map.get(slug) || {
            theme_slug: slug,
            theme_name: name,
            weight_pct: 0,
            stop_risk_pct: 0,
            count: 0,
            alert: false,
          };
          prev.weight_pct = Number((prev.weight_pct + (toNum(e.position_size_pct) ?? 0)).toFixed(1));
          prev.stop_risk_pct = Number((prev.stop_risk_pct + (computeEntryRiskPct(e) ?? 0)).toFixed(2));
          prev.count += 1;
          prev.alert = prev.weight_pct > 30 || prev.stop_risk_pct > 4;
          map.set(slug, prev);
        }
        return [...map.values()].sort((a, b) => b.weight_pct - a.weight_pct).slice(0, 5);
      })();

  const behaviorAudit = srv.behavior_audit || {};
  const frameworkAttribution: AnyRow[] = Array.isArray(srv.framework_attribution)
    ? srv.framework_attribution
    : (() => {
        const map = new Map<
          string,
          {
            framework_id: string;
            count: number;
            closed_count: number;
            wins: number;
            pnlSum: number;
            pnlCnt: number;
            alphaSum: number;
            alphaCnt: number;
          }
        >();
        for (const e of entries) {
          const fwId = String(e.framework_id || '未归类框架');
          const prev = map.get(fwId) || {
            framework_id: fwId,
            count: 0,
            closed_count: 0,
            wins: 0,
            pnlSum: 0,
            pnlCnt: 0,
            alphaSum: 0,
            alphaCnt: 0,
          };
          prev.count += 1;
          const pnl = toNum(e.realized_pnl_pct);
          if (e.status === 'CLOSED') {
            prev.closed_count += 1;
            if (pnl !== null) {
              prev.pnlSum += pnl;
              prev.pnlCnt += 1;
              if (pnl > 0) prev.wins += 1;
            }
          }
          const alpha = toNum(e.beta_alpha?.alpha_return_pct);
          if (alpha !== null) {
            prev.alphaSum += alpha;
            prev.alphaCnt += 1;
          }
          map.set(fwId, prev);
        }
        return [...map.values()].map((item) => ({
          framework_id: item.framework_id,
          count: item.count,
          closed_count: item.closed_count,
          win_rate_pct: item.pnlCnt > 0 ? Number(((item.wins / item.pnlCnt) * 100).toFixed(1)) : null,
          avg_pnl_pct: item.pnlCnt > 0 ? Number((item.pnlSum / item.pnlCnt).toFixed(2)) : null,
          avg_alpha_pct: item.alphaCnt > 0 ? Number((item.alphaSum / item.alphaCnt).toFixed(2)) : null,
        }));
      })();

  return {
    openTotalPos,
    targetEquity,
    budgetGap,
    totalStopRisk,
    nearStopCount,
    logicAlertCount,
    vetoOpenCount,
    maxSinglePos,
    topIndustries,
    topThemes,
    behaviorAudit,
    frameworkAttribution,
  };
}

export function computeBudgetStatus(budgetGap: number | null): { tone: Tone; label: string } {
  if (budgetGap === null) return { tone: 'neutral', label: '预算待同步' };
  if (budgetGap > 5) return { tone: 'danger', label: '超配预警' };
  if (budgetGap < -15) return { tone: 'neutral', label: '低配' };
  return { tone: 'success', label: '合规' };
}

export function evaluatePreTradeGates(opts: {
  vetoCheck: VetoCheckState;
  frameworkInput: string;
  frameworks: AnyRow[];
  fillInput: string;
  plannedInput: string;
  stopInput: string;
  sizeInput: string;
  actionInput: 'buy' | 'sell' | 'hold' | 'skip';
  targetEquity: number | null;
  openTotalPos: number;
}): PreTradeGatesResult {
  const {
    vetoCheck,
    frameworkInput,
    frameworks,
    fillInput,
    plannedInput,
    stopInput,
    sizeInput,
    actionInput,
    targetEquity,
    openTotalPos,
  } = opts;

  // 1. Veto gate
  let vetoTone: Tone = 'neutral';
  let vetoStatus = '待输入标的';
  let vetoDetail = '输入 6 位标的代码自动校验';
  if (vetoCheck.loading) {
    vetoTone = 'neutral';
    vetoStatus = '校验中…';
    vetoDetail = `正在核查 ${vetoCheck.checkedSymbol}`;
  } else if (vetoCheck.error) {
    vetoTone = 'warning';
    vetoStatus = '校验受限';
    vetoDetail = vetoCheck.error;
  } else if (vetoCheck.checkedSymbol) {
    if (vetoCheck.is_vetoed) {
      vetoTone = 'danger';
      vetoStatus = '触发红线否决';
      vetoDetail = vetoCheck.veto_reasons.join('；') || '命中排雷硬红线';
    } else {
      vetoTone = 'success';
      vetoStatus = '排雷通过';
      vetoDetail =
        [
          vetoCheck.name,
          vetoCheck.sw1_industry,
          vetoCheck.latest_close != null ? `最新 ${fmtNum(vetoCheck.latest_close)}` : '',
        ]
          .filter(Boolean)
          .join(' · ') || '未触及硬红线';
    }
  }

  // 2. Framework health gate
  let fwTone: Tone = 'neutral';
  let fwStatus = '未选框架';
  let fwDetail = '可选填所属常胜框架';
  if (frameworkInput) {
    const matchedFw = frameworks.find((f) => String(f.framework_id) === frameworkInput);
    const st = String(matchedFw?.status || '').toUpperCase();
    if (st === 'GREEN_HEALTHY' || st === 'GREEN') {
      fwTone = 'success';
      fwStatus = '绿灯健康';
      fwDetail = `${matchedFw?.name || frameworkInput} · 乘数 ${fmtNum(matchedFw?.recommended_weight_multiplier, 1)}x`;
    } else if (st === 'YELLOW_DECAY_WATCH' || st === 'YELLOW') {
      fwTone = 'warning';
      fwStatus = '黄灯降权';
      fwDetail = `${matchedFw?.name || frameworkInput} 处于观察降权期`;
    } else if (st === 'RED_SUSPEND' || st === 'RED') {
      fwTone = 'danger';
      fwStatus = '红灯停用';
      fwDetail = `${matchedFw?.name || frameworkInput} 处于停用期，禁止常规买入`;
    } else {
      fwTone = 'neutral';
      fwStatus = '自定义框架';
      fwDetail = frameworkInput;
    }
  }

  // 3. Single-trade risk <= 2% gate
  const refPrice = toNum(fillInput) ?? toNum(plannedInput) ?? vetoCheck.latest_close;
  const stopPrice = toNum(stopInput);
  const posPct = toNum(sizeInput);
  let riskGateTone: Tone = 'neutral';
  let riskGateStatus = '待填仓位与止损';
  let riskGateDetail = '铁律：仓位% × 距止损% <= 2.0%';
  if (actionInput === 'buy') {
    if (stopPrice === null) {
      riskGateTone = 'danger';
      riskGateStatus = '未设止损线';
      riskGateDetail = '买入决策必须设置盘中止损价';
    } else if (refPrice !== null && refPrice > 0 && posPct !== null && posPct > 0) {
      const distPct = Math.max(0, ((refPrice - stopPrice) / refPrice) * 100);
      const estRisk = (posPct * distPct) / 100;
      riskGateTone = riskTone(estRisk);
      riskGateStatus = estRisk > 2 ? `超 2% (${estRisk.toFixed(2)}%)` : `${estRisk.toFixed(2)}%`;
      riskGateDetail = `距止损 ${distPct.toFixed(1)}% · 单笔潜在风险 ${estRisk.toFixed(2)}%`;
    }
  } else {
    riskGateTone = 'success';
    riskGateStatus = '非开仓动作';
    riskGateDetail = `${actionInput.toUpperCase()} 不新增单笔止损敞口`;
  }

  // 4. Equity budget limit gate
  let budgetGateTone: Tone = 'neutral';
  let budgetGateStatus = '待核对预算';
  let budgetGateDetail = '对比「宏观与配置」当前权益建议上限';
  if (targetEquity !== null) {
    const addPos = actionInput === 'buy' ? (posPct ?? 0) : 0;
    const projected = Number((openTotalPos + addPos).toFixed(1));
    if (projected > targetEquity) {
      budgetGateTone = 'danger';
      budgetGateStatus = `超上限 (${projected.toFixed(1)}%)`;
      budgetGateDetail = `预计总仓位 ${projected.toFixed(1)}% > 权益预算 ${targetEquity.toFixed(1)}%`;
    } else {
      budgetGateTone = 'success';
      budgetGateStatus = `预算内 (${projected.toFixed(1)}%)`;
      budgetGateDetail = `当前 ${openTotalPos.toFixed(1)}% + 本笔 ${addPos.toFixed(1)}% <= 上限 ${targetEquity.toFixed(1)}%`;
    }
  }

  const hasRedAlert = [vetoTone, fwTone, riskGateTone, budgetGateTone].includes('danger');
  return {
    rules: [
      { key: 'veto', title: '1. 排雷硬红线', tone: vetoTone, status: vetoStatus, detail: vetoDetail },
      { key: 'fw', title: '2. 框架健康度', tone: fwTone, status: fwStatus, detail: fwDetail },
      { key: 'risk', title: '3. 单笔风控线 (<=2%)', tone: riskGateTone, status: riskGateStatus, detail: riskGateDetail },
      { key: 'budget', title: '4. 权益预算红线', tone: budgetGateTone, status: budgetGateStatus, detail: budgetGateDetail },
    ],
    hasRedAlert,
  };
}

export function computeAlertCounts(alerts: any | null, alertItems: AnyRow[]): AlertCounts {
  const raw = alerts?.counts;
  if (raw && typeof raw === 'object') {
    return {
      critical: Number(raw.critical) || 0,
      warning: Number(raw.warning) || 0,
      info: Number(raw.info) || 0,
      total: Number(raw.total) || 0,
    };
  }
  const critical = alertItems.filter((a) => a.severity === 'critical').length;
  const warning = alertItems.filter((a) => a.severity === 'warning').length;
  const info = alertItems.filter((a) => a.severity === 'info').length;
  return { critical, warning, info, total: alertItems.length };
}
