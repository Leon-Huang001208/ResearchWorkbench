import type { Tone } from '../components';
import {
  CANONICAL_REGIMES,
  DEFAULT_REGIME_MATRICES,
  MAX_SAVED_PLANS,
  REGIME_LABELS,
  SAVED_PLANS_KEY,
  WARNING_LABELS,
  type AnyRow,
  type SavedEtfPlan,
  type StrategyEtfSimHoldingDraft,
  type StrategyRegimeWeightsMatrix,
} from './etfSimTypes';

export function cloneMatrix(profile: 'aggressive' | 'balanced'): StrategyRegimeWeightsMatrix {
  const src = DEFAULT_REGIME_MATRICES[profile];
  const out: StrategyRegimeWeightsMatrix = {};
  for (const r of CANONICAL_REGIMES) {
    out[r.key] = { ...src[r.key] };
  }
  return out;
}

export function regimeDisplayLabel(code?: string | null): string {
  const raw = String(code || '').trim();
  if (!raw) return '--';
  return REGIME_LABELS[raw] ? `${REGIME_LABELS[raw]} (${raw})` : raw;
}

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

export function returnTierMeta(tier?: string | null): { tone: Tone; label: string } {
  const t = String(tier || '').toLowerCase();
  if (t === 'adj_qfq') return { tone: 'success', label: '复权总回报' };
  if (t === 'nav_tr' || t === 'adj_tr') return { tone: 'success', label: 'NAV总回报' };
  if (t === 'cash_1y') return { tone: 'info', label: '现金1Y' };
  if (t === 'raw_close') return { tone: 'warning', label: '原始收盘价' };
  return { tone: 'neutral', label: tier || '--' };
}

export function formatWarningText(code: string): string {
  const raw = String(code || '').trim();
  if (!raw) return '';
  if (WARNING_LABELS[raw]) return WARNING_LABELS[raw];
  if (raw.startsWith('window_clamped_to_inception:')) {
    const rest = raw.slice('window_clamped_to_inception:'.length);
    const [sym, dt] = rest.split('@');
    return `回测起点受限于 ${sym || '--'} 上市日（已对齐至 ${dt || '--'}）`;
  }
  if (raw.startsWith('missing_bars:')) {
    return `${raw.slice('missing_bars:'.length)} 缺少日线数据`;
  }
  const colonIdx = raw.indexOf(':');
  if (colonIdx > 0) {
    const sym = raw.slice(0, colonIdx);
    const reason = raw.slice(colonIdx + 1);
    const label = WARNING_LABELS[reason];
    if (label) return `${sym}：${label}`;
  }
  return raw;
}

export function normalizeWeightsTo100(list: StrategyEtfSimHoldingDraft[]): StrategyEtfSimHoldingDraft[] {
  const filtered = list.filter((item) => item.symbol.trim());
  if (!filtered.length) return [];
  const total = filtered.reduce((acc, item) => acc + Math.max(0, Number(item.weight_pct) || 0), 0);
  if (total <= 0) {
    const eq = Number((100 / filtered.length).toFixed(1));
    return filtered.map((item, idx) => ({
      ...item,
      weight_pct:
        idx === filtered.length - 1
          ? Number((100 - eq * (filtered.length - 1)).toFixed(1))
          : eq,
    }));
  }
  const scaled = filtered.map((item) => ({
    ...item,
    weight_pct: Number(((Math.max(0, Number(item.weight_pct) || 0) / total) * 100).toFixed(1)),
  }));
  const roundedSum = scaled.reduce((acc, item) => acc + item.weight_pct, 0);
  const diff = Number((100 - roundedSum).toFixed(1));
  if (scaled.length && Math.abs(diff) >= 0.05) {
    scaled[0].weight_pct = Number(Math.max(0.1, scaled[0].weight_pct + diff).toFixed(1));
  }
  return scaled;
}

export function mapGsMultiAssetToHoldings(
  multiRows: AnyRow[],
  universeBySym: Map<string, AnyRow>,
): StrategyEtfSimHoldingDraft[] {
  const rows = (Array.isArray(multiRows) ? multiRows : []).filter((r) => r && r.category !== 'strategy');
  if (!rows.length) return [];

  const buckets = new Map<string, { symbol: string; name: string; weight: number }>();

  const addBucket = (symbol: string, name: string, weight: number) => {
    if (weight <= 0) return;
    const prev = buckets.get(symbol);
    if (prev) {
      prev.weight += weight;
    } else {
      buckets.set(symbol, {
        symbol,
        name: universeBySym.get(symbol)?.name || name,
        weight,
      });
    }
  };

  for (const r of rows) {
    const rawW = toNum(r.weight);
    if (rawW === null || rawW <= 0) continue;
    const wPct = rawW <= 1.0001 ? rawW * 100 : rawW;
    const rawCode = String(r.code || r.symbol || '').trim().toUpperCase();
    if (rawCode && universeBySym.has(rawCode)) {
      addBucket(rawCode, String(r.display_name || rawCode), wPct);
      continue;
    }
    const text = `${r.entity_key || ''} ${r.display_name || ''} ${r.category || ''}`.toLowerCase();
    if (/恒生科技|hstech/.test(text)) addBucket('513180.SH', '恒生科技指数ETF', wPct);
    else if (/港股|恒生|hsi/.test(text)) addBucket('159920.SZ', '恒生ETF', wPct);
    else if (/纳指|纳斯达克|nasdaq/.test(text)) addBucket('513100.SH', '纳指ETF', wPct);
    else if (/标普|美股|spx|us/.test(text)) addBucket('513500.SH', '标普500ETF', wPct);
    else if (/日经|日股|nikkei/.test(text)) addBucket('513520.SH', '日经ETF', wPct);
    else if (/可转债|转债/.test(text)) addBucket('511380.SH', '可转债ETF', wPct);
    else if (/30年|超长债/.test(text)) addBucket('511090.SH', '30年国债ETF', wPct);
    else if (/国债|长债|固收|利率债|bond/.test(text)) addBucket('511260.SH', '十年国债ETF', wPct);
    else if (/黄金|gold|xau/.test(text)) addBucket('518880.SH', '黄金ETF', wPct);
    else if (/商品|能源|原油|有色|commodity/.test(text)) addBucket('159981.SZ', '能源化工ETF', wPct);
    else if (/现金|货基|短债|cash|短融/.test(text)) addBucket('CASH_CN', '现金(中债1Y)', wPct);
    else if (/红利|高股息|dividend/.test(text)) addBucket('510880.SH', '红利ETF', wPct);
    else if (/中证1000|小盘/.test(text)) addBucket('512100.SH', '中证1000ETF', wPct);
    else if (/中证500|中盘/.test(text)) addBucket('510500.SH', '中证500ETF', wPct);
    else if (/创业板|成长/.test(text)) addBucket('159915.SZ', '创业板ETF', wPct);
    else addBucket('510300.SH', '沪深300ETF', wPct);
  }

  const sorted = [...buckets.values()]
    .sort((a, b) => b.weight - a.weight)
    .slice(0, 8)
    .map((b) => ({ symbol: b.symbol, name: b.name, weight_pct: b.weight }));

  return normalizeWeightsTo100(sorted);
}

export function readSavedPlans(): SavedEtfPlan[] {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return [];
    const raw = window.localStorage.getItem(SAVED_PLANS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.slice(0, MAX_SAVED_PLANS) : [];
  } catch {
    return [];
  }
}

export function writeSavedPlans(plans: SavedEtfPlan[]): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return;
    window.localStorage.setItem(SAVED_PLANS_KEY, JSON.stringify(plans.slice(0, MAX_SAVED_PLANS)));
  } catch {
    // Ignore storage quota errors silently
  }
}
