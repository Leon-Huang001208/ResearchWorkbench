import React, { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { RefreshButton } from './components';
import { ShellIcon } from './icons';
import { PitCockpitWorkspace } from './PitCockpitWorkspace';
import { sanitizeHref } from './workspace-utils';
import type { MarketHubProps, MarketHubView, MarketWorkspaceProps } from './workspace-types';

const NOOP = () => {};

const STAGE_NAMES: Record<number, string> = {
  1: '货币衰退',
  2: '信用扩张',
  3: '增长复苏',
  4: '信用退潮',
  5: '货币收紧',
  6: '货币扩张',
};

const MARKET_GROUP_META = [
  { id: 'CN', label: 'A 股' },
  { id: 'HK', label: '港股' },
  { id: 'US', label: '美股' },
] as const;

const SIX_CYCLE_SERIES_OPTS = [
  { id: 'dr007', field: 'money_dr007_smoothed', label: 'DR007', unit: '%', zeroLine: false },
  { id: 'money', field: 'money', label: '货币', unit: '', zeroLine: true },
  { id: 'credit', field: 'credit', label: '信用', unit: '', zeroLine: true },
  { id: 'growth', field: 'growth', label: '增长', unit: '', zeroLine: true },
] as const;

const GOLD_SEVEN_FACTORS = [
  ['bottom_rebound', '底部反弹'],
  ['top_reversal', '顶部反转'],
  ['range_breakout', '区间突破'],
  ['gold_etf_divergence', 'ETF背离'],
  ['cpi_reaction', 'CPI反应'],
  ['fomc_reaction', 'FOMC反应'],
  ['rapid_pulse', '脉冲信号'],
] as const;

const PERIOD_LABELS: Record<string, string> = {
  today: '今日',
  '5d': '5日',
  '10d': '10日',
};

const SCOPE_OPTIONS = [
  { id: 'all', label: '全A' },
  { id: 'sh', label: '上证' },
  { id: 'sz', label: '深证' },
  { id: 'bj', label: '北交' },
  { id: 'cyb', label: '创业' },
  { id: 'kcb', label: '科创' },
] as const;

const SCALE_BAROMETER_INDICES = [
  { code: '000016.SH', label: '上证50', slot: 1 },
  { code: '000300.SH', label: '沪深300', slot: 2 },
  { code: '000905.SH', label: '中证500', slot: 3 },
  { code: '000852.SH', label: '中证1000', slot: 4 },
  { code: '399006.SZ', label: '创业板指', slot: 5 },
  { code: '000688.SH', label: '科创50', slot: 6 },
] as const;

const CROSS_ASSET_ETFS = [
  { code: '518880.SH', label: '黄金ETF' },
  { code: '511090.SH', label: '30年国债ETF' },
  { code: '512400.SH', label: '有色ETF' },
  { code: '159981.SZ', label: '能化ETF' },
  { code: '510880.SH', label: '红利ETF' },
] as const;

type AnyRow = Record<string, any>;

function toNum(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function toneOf(v: unknown): 'up' | 'down' | 'flat' {
  const n = toNum(v);
  if (n === null || n === 0) return 'flat';
  return n > 0 ? 'up' : 'down';
}

function fmtPrice(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === null) return '—';
  return n.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function fmtSignedPct(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}%`;
}

function fmtSignedNum(v: unknown, digits = 2): string {
  const n = toNum(v);
  if (n === null) return '—';
  return `${n > 0 ? '+' : ''}${n.toFixed(digits)}`;
}

function fmtMoney(v: unknown, { signed = false } = {}): string {
  const n = toNum(v);
  if (n === null) return '—';
  const sign = signed && n > 0 ? '+' : n < 0 ? '-' : '';
  const abs = Math.abs(n);
  if (abs >= 1e12) return `${sign}${(abs / 1e12).toFixed(2)}万亿`;
  if (abs >= 1e8) return `${sign}${(abs / 1e8).toFixed(abs >= 1e10 ? 1 : 2)}亿`;
  if (abs >= 1e4) return `${sign}${(abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1)}万`;
  return `${sign}${abs.toFixed(0)}`;
}

function fmtYmd(raw: unknown): string {
  const s = String(raw || '').trim();
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  return s || '—';
}

function beijingTodayYmd(): string {
  const target = new Date();
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Shanghai',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(target);
  } catch {
    return target.toISOString().slice(0, 10);
  }
}

function cleanSecurityName(raw: unknown): string {
  return String(raw || '')
    .replace(/\u3000/g, ' ')
    .replace(/([\u4e00-\u9fff])\s+([\u4e00-\u9fff])/g, '$1$2')
    .replace(/\s+/g, ' ')
    .trim();
}

function isStName(name: unknown): boolean {
  return /^(?:\*?ST|S\*?ST|退市)/i.test(cleanSecurityName(name));
}

function extractCode6(rowOrSym: unknown): string {
  const raw =
    typeof rowOrSym === 'string'
      ? rowOrSym
      : String((rowOrSym as AnyRow)?.asset || (rowOrSym as AnyRow)?.symbol || (rowOrSym as AnyRow)?.code || '');
  const m = raw.trim().match(/(\d{6})/);
  return m ? m[1] : raw.trim().toUpperCase();
}

function normalizeSymbol(row: AnyRow): string {
  const raw = String(row?.asset || row?.symbol || row?.code || '').trim().toUpperCase();
  if (!raw) return '';
  if (raw.includes('.')) return raw;
  const c6 = extractCode6(raw);
  if (!/^\d{6}$/.test(c6)) return raw;
  const mkt =
    c6.startsWith('6')
      ? 'SH'
      : c6.startsWith('8') || c6.startsWith('4') || c6.startsWith('92')
        ? 'BJ'
        : 'SZ';
  return `${c6}.${mkt}`;
}

function assetHref(symbol: string, type: 'stock' | 'index' | 'etf' = 'stock', view?: string): string {
  const sym = String(symbol || '').trim();
  const base = `#/assets/${encodeURIComponent(sym)}?type=${encodeURIComponent(type)}`;
  return view ? `${base}&view=${encodeURIComponent(view)}` : base;
}

function indexTargetHref(item: AnyRow): string {
  const code = String(item?.code || item?.asset || item?.index_id || '').trim();
  if (!code) return '#/assets?tab=stocks';
  return assetHref(code, 'index');
}

function filterQuotesByScope(quoteRows: AnyRow[], scope = 'all'): AnyRow[] {
  if (!Array.isArray(quoteRows) || !quoteRows.length) return [];
  if (!scope || scope === 'all') return quoteRows;
  return quoteRows.filter((r) => {
    if (!r || typeof r !== 'object') return false;
    const sym = normalizeSymbol(r);
    const c6 = extractCode6(sym);
    const ex = String(r.exchange || '').toUpperCase() || (sym.endsWith('.SH') ? 'SH' : sym.endsWith('.BJ') ? 'BJ' : 'SZ');
    if (scope === 'sh') return ex === 'SH';
    if (scope === 'sz') return ex === 'SZ';
    if (scope === 'bj') return ex === 'BJ' || c6.startsWith('8') || c6.startsWith('4') || c6.startsWith('92');
    if (scope === 'cyb') return c6.startsWith('300') || c6.startsWith('301');
    if (scope === 'kcb') return c6.startsWith('688') || c6.startsWith('689');
    return true;
  });
}

function computeMarketBreadth(quoteRows: AnyRow[], limitUpRows: AnyRow[]) {
  let up = 0;
  let down = 0;
  let flat = 0;
  let limitUp = 0;
  let limitDown = 0;
  let totalAmount = 0;
  const pcts: number[] = [];
  const validRows: Array<{
    symbol: string;
    name: string;
    price: number;
    changePct: number;
    amount: number | null;
    turnoverPct: number | null;
  }> = [];
  const bins = [
    { label: '跌停', min: -Infinity, max: -9.85, count: 0, tone: 'down' as const },
    { label: '-7~-10', min: -9.85, max: -7, count: 0, tone: 'down' as const },
    { label: '-5~-7', min: -7, max: -5, count: 0, tone: 'down' as const },
    { label: '-3~-5', min: -5, max: -3, count: 0, tone: 'down' as const },
    { label: '-1~-3', min: -3, max: -1, count: 0, tone: 'down' as const },
    { label: '-1~0', min: -1, max: 0, count: 0, tone: 'down' as const },
    { label: '0~1', min: 0, max: 1, count: 0, tone: 'up' as const },
    { label: '1~3', min: 1, max: 3, count: 0, tone: 'up' as const },
    { label: '3~5', min: 3, max: 5, count: 0, tone: 'up' as const },
    { label: '5~7', min: 5, max: 7, count: 0, tone: 'up' as const },
    { label: '7~10', min: 7, max: 9.85, count: 0, tone: 'up' as const },
    { label: '涨停', min: 9.85, max: Infinity, count: 0, tone: 'up' as const },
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

function heatBucket(val: unknown, maxAbs = 5): number {
  const n = toNum(val);
  if (n === null || Math.abs(n) < 0.05) return 0;
  const r = Math.min(1, Math.abs(n) / Math.max(0.5, maxAbs));
  if (r < 0.25) return 1;
  if (r < 0.55) return 2;
  if (r < 0.82) return 3;
  return 4;
}

function computeSquarifiedTreemap<T extends { weight?: number }>(
  items: T[],
  width = 100,
  height = 100,
): Array<T & { x: number; y: number; w: number; h: number }> {
  const valid = (Array.isArray(items) ? items : [])
    .filter((it) => it && toNum(it.weight) !== null && Number(it.weight) > 0)
    .sort((a, b) => Number(b.weight) - Number(a.weight));
  if (!valid.length || width <= 0 || height <= 0) return [];
  const totalW = valid.reduce((s, it) => s + Number(it.weight), 0);
  const scale = (width * height) / totalW;
  const scaled = valid.map((it) => ({ ...it, _area: Number(it.weight) * scale }));
  const result: Array<T & { x: number; y: number; w: number; h: number }> = [];
  let rx = 0;
  let ry = 0;
  let rw = width;
  let rh = height;
  let idx = 0;

  const worst = (row: Array<{ _area: number }>, side: number) => {
    const sum = row.reduce((s, r) => s + r._area, 0);
    if (sum <= 0 || side <= 0) return Infinity;
    let hi = 0;
    let lo = Infinity;
    for (const r of row) {
      if (r._area > hi) hi = r._area;
      if (r._area < lo) lo = r._area;
    }
    const s2 = side * side;
    const sum2 = sum * sum;
    return Math.max((s2 * hi) / sum2, sum2 / (s2 * lo));
  };

  while (idx < scaled.length && rw > 1e-6 && rh > 1e-6) {
    const horizontal = rw >= rh;
    const side = horizontal ? rh : rw;
    const row = [scaled[idx++]];
    let currWorst = worst(row, side);
    while (idx < scaled.length) {
      const next = scaled[idx];
      const test = [...row, next];
      const nextWorst = worst(test, side);
      if (nextWorst <= currWorst) {
        row.push(next);
        currWorst = nextWorst;
        idx += 1;
      } else {
        break;
      }
    }
    const rowSum = row.reduce((s, r) => s + r._area, 0);
    const thick = side > 0 ? rowSum / side : 0;
    let cursor = 0;
    for (const item of row) {
      const len = thick > 0 ? item._area / thick : 0;
      if (horizontal) {
        result.push({ ...item, x: rx, y: ry + cursor, w: thick, h: len });
      } else {
        result.push({ ...item, x: rx + cursor, y: ry, w: len, h: thick });
      }
      cursor += len;
    }
    if (horizontal) {
      rx += thick;
      rw = Math.max(0, rw - thick);
    } else {
      ry += thick;
      rh = Math.max(0, rh - thick);
    }
  }
  return result;
}

function normalizeIndexSeries(rows: AnyRow[] = []) {
  const out: Array<{ date: string; close: number }> = [];
  for (const r of Array.isArray(rows) ? rows : []) {
    if (!r || typeof r !== 'object') continue;
    const date = String(r.date || r['时间'] || r.trade_date || '').slice(0, 10);
    const close = toNum(r.close ?? r['收盘价']);
    if (!date || close === null || close <= 0) continue;
    out.push({ date, close });
  }
  out.sort((a, b) => a.date.localeCompare(b.date));
  return out;
}

function computeRankingPanels(quoteRows: AnyRow[], { scope = 'all', excludeSt = false, limit = 10 } = {}) {
  const scoped = filterQuotesByScope(quoteRows, scope);
  const valid: Array<{
    symbol: string;
    code6: string;
    name: string;
    price: number;
    changePct: number | null;
    change5mPct: number | null;
    turnoverPct: number | null;
    amount: number | null;
    amplitudePct: number | null;
    volumeRatio: number | null;
    change60dPct: number | null;
    totalMv: number | null;
  }> = [];

  for (const r of scoped) {
    if (!r || typeof r !== 'object') continue;
    const status = String(r.trade_status || '').toLowerCase();
    if (status === 'suspended' || status === 'unlisted' || status === 'delisted') continue;
    const price = toNum(r.price);
    if (price === null || price <= 0) continue;
    const symbol = normalizeSymbol(r);
    if (!symbol) continue;
    const name = cleanSecurityName(r.name || symbol);
    if (excludeSt && isStName(name)) continue;
    valid.push({
      symbol,
      code6: extractCode6(symbol),
      name,
      price,
      changePct: toNum(r.change_pct),
      change5mPct: toNum(r.change_5m_pct),
      turnoverPct: toNum(r.turnover_rate_pct),
      amount: toNum(r.amount),
      amplitudePct: toNum(r.amplitude_pct),
      volumeRatio: toNum(r.volume_ratio),
      change60dPct: toNum(r.change_60d_pct),
      totalMv: toNum(r.total_market_cap),
    });
  }

  const pickTop = (
    field: keyof (typeof valid)[number],
    {
      asc = false,
      predicate = () => true,
      fmt,
      toneOfRow,
    }: {
      asc?: boolean;
      predicate?: (r: (typeof valid)[number]) => boolean;
      fmt: (v: number) => string;
      toneOfRow: (r: (typeof valid)[number]) => 'up' | 'down' | 'flat';
    },
  ) => {
    const rows = valid
      .filter((r) => toNum(r[field]) !== null && predicate(r))
      .sort((a, b) => (asc ? Number(a[field]) - Number(b[field]) : Number(b[field]) - Number(a[field])))
      .slice(0, limit);
    const maxAbs = Math.max(0.01, ...rows.map((r) => Math.abs(Number(r[field]) || 0)));
    return rows.map((r) => ({
      ...r,
      metricText: fmt(Number(r[field])),
      metricTone: toneOfRow(r),
      relPct: Math.max(8, Math.min(100, Math.round((Math.abs(Number(r[field]) || 0) / maxAbs) * 100))),
    }));
  };

  return [
    { id: 'gainers', title: '涨幅', colLabel: '涨幅', showPct: false, rows: pickTop('changePct', { fmt: (v) => fmtSignedPct(v), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'speed_up', title: '5分钟涨', colLabel: '5分钟', showPct: false, rows: pickTop('change5mPct', { predicate: (r) => (r.change5mPct ?? 0) > 0, fmt: (v) => fmtSignedPct(v), toneOfRow: () => 'up' }) },
    { id: 'turnover', title: '换手率', colLabel: '换手', showPct: true, rows: pickTop('turnoverPct', { predicate: (r) => (r.turnoverPct ?? 0) > 0, fmt: (v) => `${v.toFixed(2)}%`, toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'losers', title: '跌幅', colLabel: '跌幅', showPct: false, rows: pickTop('changePct', { asc: true, fmt: (v) => fmtSignedPct(v), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'speed_down', title: '5分钟跌', colLabel: '5分钟', showPct: false, rows: pickTop('change5mPct', { asc: true, predicate: (r) => (r.change5mPct ?? 0) < 0, fmt: (v) => fmtSignedPct(v), toneOfRow: () => 'down' }) },
    { id: 'amount', title: '成交额', colLabel: '成交额', showPct: true, rows: pickTop('amount', { predicate: (r) => (r.amount ?? 0) > 0, fmt: (v) => fmtMoney(v), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'amplitude', title: '振幅', colLabel: '振幅', showPct: true, rows: pickTop('amplitudePct', { predicate: (r) => (r.amplitudePct ?? 0) > 0, fmt: (v) => `${v.toFixed(2)}%`, toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'vol_ratio', title: '量比', colLabel: '量比', showPct: true, rows: pickTop('volumeRatio', { predicate: (r) => (r.volumeRatio ?? 0) > 0, fmt: (v) => v.toFixed(2), toneOfRow: (r) => toneOf(r.changePct) }) },
    { id: 'gain_60d', title: '60日涨', colLabel: '60日', showPct: false, rows: pickTop('change60dPct', { fmt: (v) => fmtSignedPct(v), toneOfRow: (r) => toneOf(r.change60dPct) }) },
  ];
}

function HubSkeleton({ kind = 'rows', count = 5 }: { kind?: 'rows' | 'chart' | 'timing' | 'grid9' | 'regions'; count?: number }) {
  if (kind === 'regions') {
    return (
      <section className="rwb-mkt-region-grid rwb-mkt-skel-regions" role="status" aria-label="全球核心指数加载中">
        {MARKET_GROUP_META.map((grp) => (
          <article key={grp.id} className="rwb-mkt-region-card">
            <header className="rwb-mkt-region-head">
              <h2>{grp.label}</h2>
              <span className="rwb-mkt-region-tag">{grp.id}</span>
            </header>
            <div className="rwb-inline-skel-rows rwb-mkt-skel-pad">
              {[0, 1, 2].map((i) => (
                <span key={i} className="rwb-skel-bar" style={{ width: `${92 - i * 8}%`, height: '1.875rem' }} />
              ))}
            </div>
          </article>
        ))}
      </section>
    );
  }
  if (kind === 'timing') {
    return (
      <div className="rwb-mkt-timing-grid" role="status" aria-label="量化择时信号加载中">
        {[0, 1, 2].map((i) => (
          <article key={i} className="rwb-mkt-timing-card">
            <div className="rwb-inline-skel-rows">
              <span className="rwb-skel-bar" style={{ width: '52%', height: '0.875rem' }} />
              <span className="rwb-skel-bar" style={{ width: '100%', height: '0.5rem' }} />
              <span className="rwb-skel-bar" style={{ width: '84%', height: '1.75rem' }} />
            </div>
          </article>
        ))}
      </div>
    );
  }
  if (kind === 'grid9') {
    return (
      <div className="rwb-mkt-skel-grid9" role="status" aria-label="综合排名加载中">
        {Array.from({ length: 9 }, (_, i) => (
          <div key={i} className="rwb-mkt-skel-cell">
            <div className="rwb-inline-skel-rows">
              <span className="rwb-skel-bar" style={{ width: '48%', height: '0.875rem' }} />
              <span className="rwb-skel-bar" style={{ width: '92%', height: '0.75rem' }} />
              <span className="rwb-skel-bar" style={{ width: '84%', height: '0.75rem' }} />
              <span className="rwb-skel-bar" style={{ width: '88%', height: '0.75rem' }} />
            </div>
          </div>
        ))}
      </div>
    );
  }
  if (kind === 'chart') {
    return (
      <div className="rwb-inline-skel-chart" role="status" aria-label="图表数据加载中">
        <span className="rwb-skel-bar" style={{ width: '100%', height: '5.5rem' }} />
      </div>
    );
  }
  const widths = [94, 86, 91, 78, 88, 82, 90, 74];
  return (
    <div className="rwb-inline-skel-rows" role="status" aria-label="数据加载中">
      {Array.from({ length: count }, (_, idx) => (
        <span key={idx} className="rwb-skel-bar" style={{ width: `${widths[idx % widths.length]}%`, height: '1.125rem' }} />
      ))}
    </div>
  );
}

function EmptyAction({
  text,
  label = '重试',
  onAction,
}: {
  text: string;
  label?: string;
  onAction?: () => void;
}) {
  return (
    <div className="rwb-mkt-empty">
      <span>{text}</span>
      {onAction ? (
        <button type="button" className="rwb-mkt-empty-btn" onClick={onAction}>
          {label}
        </button>
      ) : null}
    </div>
  );
}

function isWatchedSymbol(symbol: string, watchedSet: Set<string> | null | undefined): boolean {
  if (!(watchedSet instanceof Set) || !symbol) return false;
  const upper = symbol.toUpperCase();
  return watchedSet.has(upper) || watchedSet.has(extractCode6(upper));
}

function WatchlistStarBtn({
  symbol,
  name,
  watchedSet,
  onToggle,
}: {
  symbol: string;
  name: string;
  watchedSet: Set<string> | null | undefined;
  onToggle: (symbol: string, name: string) => void;
}) {
  const watched = isWatchedSymbol(symbol, watchedSet);
  return (
    <button
      type="button"
      className={`rwb-mkt-star-btn${watched ? ' is-watched' : ''}`}
      data-mkt-star={symbol}
      aria-pressed={watched}
      aria-label={watched ? `移出自选 ${name}` : `加入自选 ${name}`}
      data-tooltip={watched ? '已在自选（点击移出）' : '加入自选'}
      onClick={(ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        onToggle(symbol, name);
      }}
    >
      {watched ? '★' : '☆'}
    </button>
  );
}

function ScopePills({
  activeScope,
  onChange,
  attrName,
}: {
  activeScope: string;
  onChange: (scope: string) => void;
  attrName: 'breadth' | 'ranking';
}) {
  return (
    <div className="rwb-mkt-scope-bar" role="group" aria-label="板块范围筛选">
      {SCOPE_OPTIONS.map((opt) => (
        <button
          key={opt.id}
          type="button"
          className={`rwb-mkt-scope-btn${activeScope === opt.id ? ' is-active' : ''}`}
          {...(attrName === 'breadth' ? { 'data-mkt-breadth-scope': opt.id } : { 'data-mkt-ranking-scope': opt.id })}
          onClick={() => onChange(opt.id)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

function IndexSparklineSvg({
  bars,
  prevClose,
  tone,
  compact = false,
}: {
  bars?: AnyRow[];
  prevClose?: number | null;
  tone: 'up' | 'down' | 'flat';
  compact?: boolean;
}) {
  const valid = useMemo(
    () =>
      (Array.isArray(bars) ? bars : [])
        .map((b) => ({
          date: String(b?.date || b?.time || '').slice(0, 10),
          close: toNum(b?.close ?? b?.price),
        }))
        .filter((b): b is { date: string; close: number } => b.close !== null)
        .slice(-45),
    [bars],
  );
  if (valid.length < 2) {
    return <div className={`rwb-mkt-spark-empty${compact ? ' is-compact' : ''}`}>—</div>;
  }
  const vals = valid.map((b) => b.close);
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const span = Math.max(hi - lo, hi * 0.004 || 1);
  const w = compact ? 160 : 220;
  const h = compact ? 34 : 58;
  const padX = compact ? 2 : 4;
  const padTop = compact ? 4 : 6;
  const padBot = compact ? 4 : 14;
  const plotH = h - padTop - padBot;
  const xAt = (i: number) => padX + (i / (valid.length - 1)) * (w - padX * 2);
  const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
  const pts = valid.map((b, i) => `${xAt(i).toFixed(1)},${yAt(b.close).toFixed(1)}`).join(' ');
  const area = `${padX},${(padTop + plotH).toFixed(1)} ${pts} ${(w - padX).toFixed(1)},${(padTop + plotH).toFixed(1)}`;
  const refVal = toNum(prevClose);
  const showRef = refVal !== null && refVal >= lo && refVal <= hi;
  if (compact) {
    return (
      <svg className={`rwb-mkt-spark is-compact tone-${tone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="近期指数走势">
        {showRef ? <line className="rwb-mkt-spark-ref" x1={padX} y1={yAt(refVal!).toFixed(1)} x2={w - padX} y2={yAt(refVal!).toFixed(1)} vectorEffect="non-scaling-stroke" /> : null}
        <polygon className="rwb-mkt-spark-area" points={area} />
        <polyline className="rwb-mkt-spark-line" points={pts} fill="none" vectorEffect="non-scaling-stroke" />
      </svg>
    );
  }
  const startLbl = valid[0].date ? valid[0].date.slice(5) : '';
  const endLbl = valid[valid.length - 1]?.date ? valid[valid.length - 1].date.slice(5) : '';
  return (
    <svg className={`rwb-mkt-spark tone-${tone}`} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="近期指数走势">
      {showRef ? <line className="rwb-mkt-spark-ref" x1={padX} y1={yAt(refVal!).toFixed(1)} x2={w - padX} y2={yAt(refVal!).toFixed(1)} vectorEffect="non-scaling-stroke" /> : null}
      <polygon className="rwb-mkt-spark-area" points={area} />
      <polyline className="rwb-mkt-spark-line" points={pts} fill="none" />
      <text className="rwb-mkt-spark-lbl" x={padX} y={h - 2}>{startLbl}</text>
      <text className="rwb-mkt-spark-lbl" x={w - padX} y={h - 2} textAnchor="end">{endLbl}</text>
    </svg>
  );
}

const MacroSeriesChart = memo(function MacroSeriesChart({
  rows,
  valueKey,
  zeroLine = true,
  tone = 'accent',
  label = '数值',
  unit = '',
}: {
  rows: AnyRow[];
  valueKey: string;
  zeroLine?: boolean;
  tone?: string;
  label?: string;
  unit?: string;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const valid = useMemo(
    () =>
      (Array.isArray(rows) ? rows : [])
        .map((r) => ({ date: fmtYmd(r?.date), val: toNum(r?.[valueKey]) }))
        .filter((r): r is { date: string; val: number } => r.val !== null)
        .slice(-60),
    [rows, valueKey],
  );

  if (valid.length < 2) {
    return <div className="rwb-mkt-spark-empty">暂无历史序列</div>;
  }

  const vals = valid.map((r) => r.val);
  let lo = Math.min(...vals);
  let hi = Math.max(...vals);
  if (zeroLine) {
    lo = Math.min(lo, 0);
    hi = Math.max(hi, 0);
  }
  const span = Math.max(hi - lo, 0.01);
  const w = 600;
  const h = 100;
  const padTop = 8;
  const padBot = 8;
  const plotH = h - padTop - padBot;
  const xAt = (i: number) => (i / (valid.length - 1)) * w;
  const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
  const pts = valid.map((r, i) => `${xAt(i).toFixed(1)},${yAt(r.val).toFixed(1)}`).join(' ');
  const area = `0,${(padTop + plotH).toFixed(1)} ${pts} ${w},${(padTop + plotH).toFixed(1)}`;
  const pctLeft = hoverIdx !== null ? (hoverIdx / Math.max(1, valid.length - 1)) * 100 : 0;
  const hovered = hoverIdx !== null ? valid[hoverIdx] : null;

  return (
    <div className="rwb-mkt-macro-chart">
      <div
        className="rwb-mkt-macro-canvas"
        onMouseMove={(ev) => {
          const rect = ev.currentTarget.getBoundingClientRect();
          if (!rect.width) return;
          const rel = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
          setHoverIdx(Math.round(rel * (valid.length - 1)));
        }}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <svg className={`rwb-mkt-spark rwb-mkt-macro-svg tone-${tone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="宏观指标走势">
          {zeroLine ? <line className="rwb-mkt-spark-ref" x1={0} y1={yAt(0).toFixed(1)} x2={w} y2={yAt(0).toFixed(1)} vectorEffect="non-scaling-stroke" /> : null}
          <polygon className="rwb-mkt-spark-area" points={area} />
          <polyline className="rwb-mkt-spark-line" points={pts} fill="none" vectorEffect="non-scaling-stroke" />
        </svg>
        {hovered ? (
          <>
            <div className="rwb-mkt-crosshair" style={{ left: `${pctLeft.toFixed(2)}%` }} />
            <div
              className={`rwb-mkt-tooltip${pctLeft > 62 ? ' is-left' : ''}`}
              style={{ left: `${Math.min(96, Math.max(4, pctLeft)).toFixed(2)}%` }}
            >
              <div className="rwb-mkt-tip-date">{hovered.date}</div>
              <div className="rwb-mkt-tip-row">
                <span>{label}</span>
                <strong>{`${hovered.val.toFixed(2)}${unit}`}</strong>
              </div>
            </div>
          </>
        ) : null}
      </div>
      <div className="rwb-mkt-macro-xaxis">
        <span>{valid[0].date.slice(5)}</span>
        <span>{valid[valid.length - 1].date.slice(5)}</span>
      </div>
    </div>
  );
});

const CompactStatus = memo(function CompactStatus({
  activeView,
  loading,
  livePollingActive,
  lastUpdatedAt,
  previousSessionDate,
  onRefresh,
  onOpenRecap,
}: {
  activeView: MarketHubView;
  loading: boolean;
  livePollingActive: boolean;
  lastUpdatedAt: string;
  previousSessionDate?: string;
  onRefresh: () => void;
  onOpenRecap: () => void;
}) {
  const shortPrev = previousSessionDate ? previousSessionDate.slice(5) : '';
  const stamp = previousSessionDate
    ? `盘前 · ${shortPrev} 收盘`
    : lastUpdatedAt || (loading ? '同步中' : '—');
  const liveTitle = previousSessionDate
    ? `A 股尚未开盘，当前展示前一交易日（${previousSessionDate}）数据，开盘后将自动切换为实时行情`
    : livePollingActive
      ? '盘中每 25 秒自动刷新'
      : '非交易时段';
  const showRecap = activeView === 'dashboard' || activeView === 'sectors' || activeView === 'macro';
  return (
    <div className="rwb-mkt-top-right">
      {showRecap ? (
        <button
          type="button"
          className="rwb-mkt-recap-btn"
          data-mkt-action="recap"
          data-tooltip="将当前页面实盘数据带入 AI 生成盘后复盘"
          onClick={onOpenRecap}
        >
          AI 复盘
        </button>
      ) : null}
      <span className={`rwb-mkt-live-badge${livePollingActive ? ' is-live' : ''}`} data-tooltip={liveTitle}>
        <span>{stamp}</span>
      </span>
      <RefreshButton
        size="sm"
        iconOnly
        loading={loading}
        aria-label="刷新"
        title=""
        data-tooltip="立即刷新实盘数据"
        data-mkt-action="refresh"
        onClick={onRefresh}
      />
    </div>
  );
});

function CompactPulse({ allQuotes, limitUpRows }: { allQuotes: AnyRow[]; limitUpRows: AnyRow[] }) {
  const b = useMemo(() => (allQuotes.length ? computeMarketBreadth(allQuotes, limitUpRows) : null), [allQuotes, limitUpRows]);
  if (!b || !b.totalValid) return null;
  return (
    <span className="rwb-mkt-pulse-pill">
      <em className="tone-up">{b.up}↑</em>
      <em className="tone-down">{b.down}↓</em>
      <i>·</i>
      <span>{fmtMoney(b.totalAmount)}</span>
    </span>
  );
}

function MacroPulse({
  macroSixCycle,
  macroUsdLiquidity,
  macroForeignSentiment,
}: {
  macroSixCycle: AnyRow[];
  macroUsdLiquidity: AnyRow[];
  macroForeignSentiment: AnyRow[];
}) {
  const six = macroSixCycle.length ? macroSixCycle[macroSixCycle.length - 1] : null;
  const usd = macroUsdLiquidity.length ? macroUsdLiquidity[macroUsdLiquidity.length - 1] : null;
  const cds = macroForeignSentiment.length ? macroForeignSentiment[macroForeignSentiment.length - 1] : null;
  const parts: React.ReactNode[] = [];
  if (six) {
    parts.push(
      <span key="six">
        Stage {String(six.stage ?? '—')} {six.stage_name || STAGE_NAMES[Number(six.stage)] || ''}
      </span>,
    );
  }
  if (six?.money_dr007_smoothed != null) {
    parts.push(<span key="dr007">DR007 {Number(six.money_dr007_smoothed).toFixed(2)}%</span>);
  }
  if (usd?.total != null) {
    parts.push(
      <span key="usd">
        美元流动性 <em className={`tone-${toneOf(usd.total)}`}>{fmtSignedNum(usd.total)}</em>
      </span>,
    );
  }
  if (cds?.china_cds != null) {
    parts.push(<span key="cds">5Y CDS {Number(cds.china_cds).toFixed(1)}bp</span>);
  }
  if (!parts.length) return null;
  return (
    <span className="rwb-mkt-pulse-pill is-leading">
      {parts.map((p, idx) => (
        <React.Fragment key={idx}>
          {idx > 0 ? <i>·</i> : null}
          {p}
        </React.Fragment>
      ))}
    </span>
  );
}

/* ── Dashboard Independent Memoized Sections ── */

const GlobalIndicesSection = memo(function GlobalIndicesSection({
  globalIndices,
  loading,
  onRefresh,
}: {
  globalIndices: AnyRow[];
  loading: boolean;
  onRefresh: () => void;
}) {
  const groups = useMemo(
    () =>
      MARKET_GROUP_META.map((grp) => ({
        ...grp,
        items: globalIndices.filter((item) => String(item?.market || '').toUpperCase() === grp.id),
      })).filter((g) => g.items.length > 0),
    [globalIndices],
  );

  if (!groups.length) {
    if (loading) return <HubSkeleton kind="regions" />;
    return (
      <section className="rwb-mkt-card">
        <div className="rwb-mkt-sec-head">
          <h2>全球核心指数</h2>
          <span className="rwb-mkt-meta">A 股 · 港股 · 美股</span>
        </div>
        <EmptyAction text="暂无全球指数快照" onAction={onRefresh} />
      </section>
    );
  }

  return (
    <section className="rwb-mkt-region-grid" aria-label="全球核心指数">
      {groups.map((grp) => (
        <article key={grp.id} className="rwb-mkt-region-card">
          <header className="rwb-mkt-region-head">
            <h2>{grp.label}</h2>
            <span className="rwb-mkt-region-tag">{grp.id}</span>
          </header>
          <div className="rwb-mkt-idx-rows">
            {grp.items.map((item) => {
              const tone = toneOf(item.change_pct);
              const name = cleanSecurityName(item.name || item.index_id || '');
              const code = String(item.code || item.index_id || '');
              return (
                <a
                  key={code || name}
                  className="rwb-mkt-idx-row"
                  href={indexTargetHref(item)}
                  data-tooltip={`点击进入 ${name} F5 看盘`}
                >
                  <div className="rwb-mkt-idx-id">
                    <strong className="rwb-mkt-idx-name">{name}</strong>
                    <span className="rwb-mkt-idx-code">{code}</span>
                  </div>
                  <div className="rwb-mkt-idx-spark-slot">
                    <IndexSparklineSvg bars={item.daily_bars} prevClose={item.previous_close} tone={tone} compact />
                  </div>
                  <div className="rwb-mkt-idx-quote">
                    <span className={`rwb-mkt-idx-px tone-${tone}`}>{fmtPrice(item.price)}</span>
                    <span className="rwb-mkt-idx-delta-row">
                      <span className={`rwb-mkt-idx-chg tone-${tone}`}>{fmtSignedNum(item.change)}</span>
                      <span className={`rwb-mkt-idx-pill tone-${tone}`}>{fmtSignedPct(item.change_pct)}</span>
                    </span>
                  </div>
                </a>
              );
            })}
          </div>
        </article>
      ))}
    </section>
  );
});

const CrossAssetTapeSection = memo(function CrossAssetTapeSection({
  crossAssetByCode,
  macroSixCycle,
  macroUsdLiquidity,
  macroForeignSentiment,
}: {
  crossAssetByCode: Record<string, AnyRow>;
  macroSixCycle: AnyRow[];
  macroUsdLiquidity: AnyRow[];
  macroForeignSentiment: AnyRow[];
}) {
  const sixLatest = macroSixCycle.length ? macroSixCycle[macroSixCycle.length - 1] : null;
  const usdLatest = macroUsdLiquidity.length ? macroUsdLiquidity[macroUsdLiquidity.length - 1] : null;
  const foreignLatest = macroForeignSentiment.length ? macroForeignSentiment[macroForeignSentiment.length - 1] : null;

  const hasAny =
    CROSS_ASSET_ETFS.some((m) => Boolean(crossAssetByCode?.[m.code])) ||
    sixLatest?.money_dr007_smoothed != null ||
    usdLatest?.total != null ||
    foreignLatest?.china_cds != null;

  if (!hasAny) return null;

  return (
    <section className="rwb-mkt-macro-tape" aria-label="跨资产宏观指标带">
      {CROSS_ASSET_ETFS.map((meta) => {
        const q = crossAssetByCode?.[meta.code];
        if (!q) return null;
        const chg = toNum(q.daily_change_pct);
        const nav = toNum(q.unit_nav);
        return (
          <a
            key={meta.code}
            className="rwb-mkt-tape-item"
            href={assetHref(meta.code, 'etf')}
            data-tooltip={`${meta.label} (${meta.code}) 截至 ${q.date || '—'}`}
          >
            <span className="rwb-mkt-tape-lbl">{meta.label}</span>
            <strong className="rwb-mkt-tape-val">{nav !== null ? nav.toFixed(nav >= 10 ? 2 : 3) : '—'}</strong>
            <em className={`tone-${toneOf(chg)}`}>{fmtSignedPct(chg)}</em>
          </a>
        );
      })}
      {sixLatest?.money_dr007_smoothed != null ? (
        <a className="rwb-mkt-tape-item" href="#/market?view=macro">
          <span className="rwb-mkt-tape-lbl">DR007</span>
          <strong className="rwb-mkt-tape-val">{Number(sixLatest.money_dr007_smoothed).toFixed(2)}%</strong>
        </a>
      ) : null}
      {usdLatest?.total != null ? (
        <a className="rwb-mkt-tape-item" href="#/market?view=macro">
          <span className="rwb-mkt-tape-lbl">美元流动性</span>
          <strong className={`rwb-mkt-tape-val tone-${toneOf(usdLatest.total)}`}>{fmtSignedNum(usdLatest.total)}</strong>
        </a>
      ) : null}
      {foreignLatest?.china_cds != null ? (
        <a className="rwb-mkt-tape-item" href="#/market?view=macro">
          <span className="rwb-mkt-tape-lbl">中国 5Y CDS</span>
          <strong className="rwb-mkt-tape-val">{Number(foreignLatest.china_cds).toFixed(1)}bp</strong>
        </a>
      ) : null}
    </section>
  );
});

const BreadthCard = memo(function BreadthCard({
  allQuotes,
  limitUpRows,
  quotesTradeDate,
  quotesPreviousSession,
}: {
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  quotesTradeDate?: string;
  quotesPreviousSession?: boolean;
}) {
  const [scope, setScope] = useState('all');
  const breadth = useMemo(() => {
    const scopedQuotes = filterQuotesByScope(allQuotes, scope);
    return computeMarketBreadth(scopedQuotes, scope === 'all' ? limitUpRows : []);
  }, [allQuotes, limitUpRows, scope]);

  const totalV = Math.max(1, breadth.totalValid);
  const upPct = ((breadth.up / totalV) * 100).toFixed(1);
  const flatPct = ((breadth.flat / totalV) * 100).toFixed(1);
  const downPct = ((breadth.down / totalV) * 100).toFixed(1);
  const maxBin = Math.max(1, ...breadth.bins.map((b) => b.count));

  const tempRatio = breadth.totalValid ? (breadth.up / breadth.totalValid) * 100 : null;
  let tempLabel = '中性';
  let tempTone: 'up' | 'down' | 'flat' = 'flat';
  if (tempRatio !== null) {
    if (tempRatio >= 70) { tempLabel = '过热'; tempTone = 'up'; }
    else if (tempRatio >= 55) { tempLabel = '偏暖'; tempTone = 'up'; }
    else if (tempRatio < 25) { tempLabel = '冰点'; tempTone = 'down'; }
    else if (tempRatio < 42) { tempLabel = '偏冷'; tempTone = 'down'; }
  }

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-breadth">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>A 股广度</h2>
          {tempRatio !== null ? (
            <span className={`rwb-mkt-temp-badge tone-${tempTone}`}>
              {tempLabel} · {tempRatio.toFixed(0)}%
            </span>
          ) : null}
          {quotesPreviousSession && quotesTradeDate ? (
            <span className="rwb-mkt-meta" data-tooltip={`未开盘，当前显示前一交易日 ${quotesTradeDate} 收盘广度`}>
              {quotesTradeDate.slice(5)} 收盘
            </span>
          ) : null}
        </div>
        <ScopePills activeScope={scope} onChange={setScope} attrName="breadth" />
      </div>
      <div className="rwb-mkt-kpi-strip">
        <div className="rwb-mkt-kpi-cell">
          <span className="rwb-mkt-k">涨 / 跌</span>
          <strong className="rwb-mkt-v">
            <em className="tone-up">{breadth.up}</em> / <em className="tone-down">{breadth.down}</em>
          </strong>
        </div>
        <div className="rwb-mkt-kpi-cell">
          <span className="rwb-mkt-k">涨停 / 跌停</span>
          <strong className="rwb-mkt-v">
            <em className="tone-up">{breadth.limitUp}</em> / <em className="tone-down">{breadth.limitDown}</em>
          </strong>
        </div>
        <div className="rwb-mkt-kpi-cell">
          <span className="rwb-mkt-k">成交额</span>
          <strong className="rwb-mkt-v">{breadth.totalAmount > 0 ? fmtMoney(breadth.totalAmount) : '—'}</strong>
        </div>
        <div className="rwb-mkt-kpi-cell">
          <span className="rwb-mkt-k">中位数</span>
          <strong className={`rwb-mkt-v tone-${toneOf(breadth.medianPct)}`}>{fmtSignedPct(breadth.medianPct)}</strong>
        </div>
      </div>
      {breadth.totalValid > 0 ? (
        <div className="rwb-mkt-breadth-bar" role="img" aria-label={`上涨 ${breadth.up} 平盘 ${breadth.flat} 下跌 ${breadth.down}`}>
          <span className="is-up" style={{ width: `${upPct}%` }} />
          <span className="is-flat" style={{ width: `${flatPct}%` }} />
          <span className="is-down" style={{ width: `${downPct}%` }} />
        </div>
      ) : null}
      <div className="rwb-mkt-hist" role="img" aria-label="全市场涨跌幅分布直方图">
        {breadth.bins.map((bin) => {
          const hPct = bin.count > 0 ? Math.max(5, Math.round((bin.count / maxBin) * 100)) : 0;
          const sharePct = breadth.totalValid > 0 ? ((bin.count / breadth.totalValid) * 100).toFixed(1) : '0.0';
          return (
            <div key={bin.label} className="rwb-mkt-hist-col" data-tooltip={`${bin.label}%：${bin.count} 只（占 ${sharePct}%）`}>
              <span className="rwb-mkt-hist-cnt">{bin.count || ''}</span>
              <div className="rwb-mkt-hist-track">
                <span className={`rwb-mkt-hist-bar is-${bin.tone}`} style={{ height: `${hPct}%` }} />
              </div>
              <span className="rwb-mkt-hist-lbl">{bin.label}</span>
            </div>
          );
        })}
      </div>
    </section>
  );
});

const SectorFlowsCard = memo(function SectorFlowsCard({
  industryFlows,
  macroSixCycle,
  flowsTradeDate,
  flowsPreviousSession,
  flowsFallbackPeriod,
  loading,
  onRefresh,
}: {
  industryFlows: AnyRow[];
  macroSixCycle: AnyRow[];
  flowsTradeDate?: string;
  flowsPreviousSession?: boolean;
  flowsFallbackPeriod?: string;
  loading: boolean;
  onRefresh: () => void;
}) {
  const [flowDir, setFlowDir] = useState<'in' | 'out'>('in');
  const topSectors = useMemo(
    () =>
      [...industryFlows]
        .filter((r) => toNum(r.main_net) !== null)
        .sort((a, b) =>
          flowDir === 'out'
            ? (toNum(a.main_net) ?? Infinity) - (toNum(b.main_net) ?? Infinity)
            : (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity),
        )
        .slice(0, 8),
    [industryFlows, flowDir],
  );
  const maxFlow = Math.max(1, ...topSectors.map((r) => Math.abs(toNum(r.main_net) || 0)));
  const sixLatest = macroSixCycle.length ? macroSixCycle[macroSixCycle.length - 1] : null;

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-flows">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>主力资金 Top 8</h2>
          {flowsPreviousSession ? (
            <span
              className="rwb-mkt-meta"
              data-tooltip={
                flowsFallbackPeriod === '5d'
                  ? 'A 股尚未开盘且无前日缓存，暂以近 5 日主力资金作为参考'
                  : `未开盘，当前显示前一交易日${flowsTradeDate ? ` ${flowsTradeDate}` : ''}行业资金流向`
              }
            >
              {flowsFallbackPeriod === '5d'
                ? '盘前 · 5日'
                : flowsTradeDate
                  ? `${flowsTradeDate.slice(5)} 收盘`
                  : '前一交易日'}
            </span>
          ) : null}
          <div className="rwb-mkt-seg" role="group" aria-label="主力资金方向">
            <button
              type="button"
              className={`rwb-mkt-seg-btn${flowDir === 'in' ? ' is-active' : ''}`}
              data-mkt-flow-dir="in"
              onClick={() => setFlowDir('in')}
            >
              净流入
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${flowDir === 'out' ? ' is-active' : ''}`}
              data-mkt-flow-dir="out"
              onClick={() => setFlowDir('out')}
            >
              净流出
            </button>
          </div>
        </div>
        <a className="rwb-mkt-sec-link" href="#/market?view=sectors">板块 →</a>
      </div>
      <div className="rwb-mkt-flow-list">
        {topSectors.length ? (
          topSectors.map((r, idx) => {
            const net = toNum(r.main_net) || 0;
            const pctW = Math.max(8, Math.round((Math.abs(net) / maxFlow) * 100));
            const tone = toneOf(net);
            const boardHref = r.board_id ? `#/market?view=sectors&board_id=${encodeURIComponent(r.board_id)}` : '#/market?view=sectors';
            return (
              <a key={r.board_id || r.name || idx} className="rwb-mkt-flow-row" href={boardHref}>
                <span className={`rwb-mkt-flow-idx${idx < 3 ? ' is-top' : ''}`}>{idx + 1}</span>
                <span className="rwb-mkt-flow-name" data-tooltip={r.name}>{r.name}</span>
                <span className={`rwb-mkt-flow-chg tone-${toneOf(r.change_pct)}`}>{fmtSignedPct(r.change_pct)}</span>
                <span className="rwb-mkt-flow-track">
                  <i className={`is-${tone}`} style={{ width: `${pctW}%` }} />
                </span>
                <strong className={`rwb-mkt-flow-val tone-${tone}`}>{fmtMoney(net, { signed: true })}</strong>
              </a>
            );
          })
        ) : loading ? (
          <HubSkeleton kind="rows" count={8} />
        ) : (
          <EmptyAction text="暂无行业资金流向" onAction={onRefresh} />
        )}
      </div>
      {sixLatest ? (
        <a className="rwb-mkt-macro-strip" href="#/market?view=macro">
          <span className="rwb-mkt-macro-pill">
            宏观六周期 · Stage {String(sixLatest.stage ?? '—')} {sixLatest.stage_name || STAGE_NAMES[Number(sixLatest.stage)] || ''}
          </span>
          <span className="rwb-mkt-macro-rec">
            推荐 <strong>{sixLatest.recommend_assets || '—'}</strong>
          </span>
          <span className="rwb-mkt-link-inline">宏观择时 →</span>
        </a>
      ) : null}
    </section>
  );
});

const ScaleBarometerCard = memo(function ScaleBarometerCard({
  scaleSeriesByCode,
  loading,
  onRefresh,
}: {
  scaleSeriesByCode: Record<string, AnyRow[]>;
  loading: boolean;
  onRefresh: () => void;
}) {
  const [rangeDays, setRangeDays] = useState<5 | 20 | 60>(20);
  const [focusCode, setFocusCode] = useState('');
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const built = useMemo(
    () =>
      SCALE_BAROMETER_INDICES.map((meta) => {
        const raw = normalizeIndexSeries(scaleSeriesByCode?.[meta.code] || []);
        const slice = raw.slice(-(rangeDays + 1));
        if (slice.length < 2) return { ...meta, points: [] as Array<{ date: string; pct: number }>, latestCum: null as number | null };
        const base = slice[0].close;
        const points = slice.map((p) => ({
          date: p.date,
          pct: ((p.close - base) / base) * 100,
        }));
        return { ...meta, points, latestCum: points[points.length - 1]?.pct ?? null };
      }),
    [scaleSeriesByCode, rangeDays],
  );

  const activeSeries = useMemo(() => built.filter((s) => s.points.length >= 2), [built]);
  const styleSpread = useMemo(() => {
    if (activeSeries.length < 2) return null;
    const byCode = new Map<string, (typeof activeSeries)[number]>(activeSeries.map((s) => [s.code, s]));
    const growth = byCode.get('000688.SH') || byCode.get('399006.SZ');
    const large = byCode.get('000016.SH') || byCode.get('000300.SH');
    if (growth?.latestCum == null || large?.latestCum == null || growth.code === large.code) return null;
    const spread = growth.latestCum - large.latestCum;
    const bias = Math.abs(spread) < 0.8 ? '风格均衡' : spread > 0 ? '成长占优' : '权重占优';
    const tone: 'up' | 'down' | 'flat' = Math.abs(spread) < 0.8 ? 'flat' : spread > 0 ? 'up' : 'down';
    return {
      tone,
      text: `${bias} · ${growth.label}−${large.label} ${fmtSignedPct(spread, 1)}`,
      tooltip: `${rangeDays}日区间：${growth.label} ${fmtSignedPct(growth.latestCum)} vs ${large.label} ${fmtSignedPct(large.latestCum)}`,
    };
  }, [activeSeries, rangeDays]);

  const chartModel = useMemo(() => {
    if (!activeSeries.length) return null;
    const allDates = [...new Set(activeSeries.flatMap((s) => s.points.map((p) => p.date)))].sort();
    const dateIdx = new Map(allDates.map((d, i) => [d, i]));
    const allVals = activeSeries.flatMap((s) => s.points.map((p) => p.pct));
    let lo = Math.min(0, ...allVals);
    let hi = Math.max(0, ...allVals);
    const padVal = Math.max(0.5, (hi - lo) * 0.12);
    lo -= padVal;
    hi += padVal;
    const span = Math.max(1, hi - lo);
    const w = 1000;
    const h = 210;
    const padTop = 10;
    const padBot = 10;
    const plotH = h - padTop - padBot;
    const xAt = (i: number) => (allDates.length > 1 ? (i / (allDates.length - 1)) * w : w / 2);
    const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
    const zeroPct = Math.max(4, Math.min(96, ((hi - 0) / span) * 100));
    const lines = activeSeries.map((s) => {
      const valByDate = new Map(s.points.map((p) => [p.date, p.pct]));
      return {
        ...s,
        pts: s.points.map((p) => `${xAt(dateIdx.get(p.date) || 0).toFixed(1)},${yAt(p.pct).toFixed(1)}`).join(' '),
        values: allDates.map((d) => (valByDate.has(d) ? Number(valByDate.get(d)!.toFixed(2)) : null)),
      };
    });
    const ranked = [...activeSeries].sort((a, b) => (b.latestCum ?? -999) - (a.latestCum ?? -999));
    const maxAbsCum = Math.max(0.5, ...ranked.map((s) => Math.abs(s.latestCum ?? 0)));
    return { allDates, lo, hi, w, h, yZero: yAt(0), yTop: yAt(hi), yBot: yAt(lo), zeroPct, lines, ranked, maxAbsCum };
  }, [activeSeries]);

  const pctLeft = chartModel && hoverIdx !== null ? (hoverIdx / Math.max(1, chartModel.allDates.length - 1)) * 100 : 0;

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-scale">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>规模风向标</h2>
          {styleSpread ? (
            <span className={`rwb-mkt-temp-badge tone-${styleSpread.tone}`} data-tooltip={styleSpread.tooltip}>
              {styleSpread.text}
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-seg" role="group" aria-label="规模风向标周期">
          {([5, 20, 60] as const).map((d) => (
            <button
              key={d}
              type="button"
              className={`rwb-mkt-seg-btn${rangeDays === d ? ' is-active' : ''}`}
              data-mkt-scale-range={d}
              onClick={() => {
                setRangeDays(d);
                setHoverIdx(null);
              }}
            >
              {d}日
            </button>
          ))}
        </div>
      </div>
      {chartModel ? (
        <div className="rwb-mkt-scale-layout">
          <div className="rwb-mkt-scale-chart-wrap">
            <div className="rwb-mkt-scale-plot-row">
              <div className="rwb-mkt-scale-yaxis" aria-hidden="true">
                <span>{fmtSignedPct(chartModel.hi, 1)}</span>
                <span className="is-zero" style={{ top: `${chartModel.zeroPct.toFixed(1)}%` }}>0.0%</span>
                <span>{fmtSignedPct(chartModel.lo, 1)}</span>
              </div>
              <div
                className="rwb-mkt-scale-canvas"
                onMouseMove={(ev) => {
                  const rect = ev.currentTarget.getBoundingClientRect();
                  if (!rect.width) return;
                  const rel = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
                  setHoverIdx(Math.round(rel * (chartModel.allDates.length - 1)));
                }}
                onMouseLeave={() => setHoverIdx(null)}
              >
                <svg className="rwb-mkt-scale-svg" viewBox={`0 0 ${chartModel.w} ${chartModel.h}`} preserveAspectRatio="none" role="img" aria-label="规模风向标多指数累计涨跌幅对比">
                  <line className="rwb-mkt-scale-grid" x1={0} y1={chartModel.yTop.toFixed(1)} x2={chartModel.w} y2={chartModel.yTop.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  <line className="rwb-mkt-scale-zero" x1={0} y1={chartModel.yZero.toFixed(1)} x2={chartModel.w} y2={chartModel.yZero.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  <line className="rwb-mkt-scale-grid" x1={0} y1={chartModel.yBot.toFixed(1)} x2={chartModel.w} y2={chartModel.yBot.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  {chartModel.lines.map((s) => {
                    const cls = focusCode ? (focusCode === s.code ? ' is-focused' : ' is-dimmed') : '';
                    return (
                      <polyline
                        key={s.code}
                        className={`rwb-mkt-scale-line is-slot-${s.slot}${cls}`}
                        points={s.pts}
                        fill="none"
                        vectorEffect="non-scaling-stroke"
                      />
                    );
                  })}
                </svg>
                {hoverIdx !== null ? (
                  <>
                    <div className="rwb-mkt-crosshair" style={{ left: `${pctLeft.toFixed(2)}%` }} />
                    <div
                      className={`rwb-mkt-tooltip${pctLeft > 62 ? ' is-left' : ''}`}
                      style={{ left: `${Math.min(96, Math.max(4, pctLeft)).toFixed(2)}%` }}
                    >
                      <div className="rwb-mkt-tip-date">{chartModel.allDates[hoverIdx]}</div>
                      {chartModel.lines
                        .flatMap((s) => {
                          const v = s.values[hoverIdx];
                          return typeof v === 'number' ? [{ label: String(s.label), slot: Number(s.slot), v }] : [];
                        })
                        .sort((a, b) => b.v - a.v)
                        .map((r) => (
                          <div key={r.label} className="rwb-mkt-tip-row">
                            <span>
                              <i className={`rwb-mkt-scale-dot is-slot-${r.slot}`} />
                              {r.label}
                            </span>
                            <strong className={`tone-${r.v > 0 ? 'up' : r.v < 0 ? 'down' : 'flat'}`}>
                              {`${r.v > 0 ? '+' : ''}${r.v.toFixed(2)}%`}
                            </strong>
                          </div>
                        ))}
                    </div>
                  </>
                ) : null}
              </div>
            </div>
            <div className="rwb-mkt-scale-xaxis">
              <span>{chartModel.allDates[0]?.slice(5) || ''}</span>
              <span>{chartModel.allDates[Math.floor(chartModel.allDates.length / 2)]?.slice(5) || ''}</span>
              <span>{chartModel.allDates[chartModel.allDates.length - 1]?.slice(5) || ''}</span>
            </div>
          </div>
          <div className="rwb-mkt-scale-rank">
            {chartModel.ranked.map((s) => {
              const barW = Math.max(6, Math.round((Math.abs(s.latestCum ?? 0) / chartModel.maxAbsCum) * 100));
              const isFocused = focusCode === s.code;
              return (
                <div key={s.code} className={`rwb-mkt-scale-rank-row${isFocused ? ' is-focused' : ''}`}>
                  <button
                    type="button"
                    className="rwb-mkt-scale-focus-btn"
                    data-mkt-scale-focus={s.code}
                    data-tooltip={`点击高亮/取消聚焦 ${s.label} 走势`}
                    onClick={() => setFocusCode((prev) => (prev === s.code ? '' : s.code))}
                  >
                    <span className="rwb-mkt-scale-rank-lbl">
                      <i className={`rwb-mkt-scale-dot is-slot-${s.slot}`} />
                      {s.label}
                    </span>
                    <span className="rwb-mkt-scale-rank-bar">
                      <i className={`is-slot-${s.slot}`} style={{ width: `${barW}%` }} />
                    </span>
                    <strong className={`tone-${toneOf(s.latestCum)}`}>{fmtSignedPct(s.latestCum)}</strong>
                  </button>
                  <a className="rwb-mkt-mini-jump" href={assetHref(s.code, 'index')} data-tooltip={`进入 ${s.label} 看盘`} aria-label={`进入 ${s.label} 看盘`}>
                    ↗
                  </a>
                </div>
              );
            })}
          </div>
        </div>
      ) : loading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂无规模指数历史走势" onAction={onRefresh} />
      )}
    </section>
  );
});

const MoversCard = memo(function MoversCard({
  allQuotes,
  limitUpRows,
  limitUpDate,
  quotesTradeDate,
  quotesPreviousSession,
  watchedSet,
  previewSymbol,
  loading,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: {
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  limitUpDate?: string;
  quotesTradeDate?: string;
  quotesPreviousSession?: boolean;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
  const [moverTab, setMoverTab] = useState<'limitup' | 'gainers' | 'losers'>('limitup');
  const allBreadth = useMemo(() => computeMarketBreadth(allQuotes, limitUpRows), [allQuotes, limitUpRows]);
  const moverRows = useMemo(() => {
    if (moverTab === 'gainers') {
      return allBreadth.gainers.map((r) => ({ symbol: r.symbol, name: r.name, tag: fmtPrice(r.price), right: fmtSignedPct(r.changePct), tone: 'up' as const, sub: fmtMoney(r.amount) }));
    }
    if (moverTab === 'losers') {
      return allBreadth.losers.map((r) => ({ symbol: r.symbol, name: r.name, tag: fmtPrice(r.price), right: fmtSignedPct(r.changePct), tone: 'down' as const, sub: fmtMoney(r.amount) }));
    }
    return limitUpRows.slice(0, 10).map((r) => ({
      symbol: r.symbol,
      name: r.name,
      tag: `${r.streak}连板`,
      right: fmtSignedPct(r.changePct),
      tone: 'up' as const,
      sub: `${r.industry} · 封${fmtMoney(r.sealFund)}`,
    }));
  }, [moverTab, allBreadth, limitUpRows]);

  const siblings = useMemo(() => moverRows.map((r) => ({ symbol: r.symbol, name: r.name })), [moverRows]);

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-movers">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-mini-tabs" role="tablist" aria-label="市场焦点榜单">
          <button
            type="button"
            className={`rwb-mkt-mini-tab${moverTab === 'limitup' ? ' is-active' : ''}`}
            data-mkt-mover-tab="limitup"
            onClick={() => setMoverTab('limitup')}
          >
            连板焦点{limitUpRows.length ? ` (${limitUpRows.length})` : ''}
          </button>
          <button
            type="button"
            className={`rwb-mkt-mini-tab${moverTab === 'gainers' ? ' is-active' : ''}`}
            data-mkt-mover-tab="gainers"
            onClick={() => setMoverTab('gainers')}
          >
            涨幅前十
          </button>
          <button
            type="button"
            className={`rwb-mkt-mini-tab${moverTab === 'losers' ? ' is-active' : ''}`}
            data-mkt-mover-tab="losers"
            onClick={() => setMoverTab('losers')}
          >
            跌幅前十
          </button>
          {(() => {
            const activeDate = moverTab === 'limitup' ? limitUpDate : quotesPreviousSession ? quotesTradeDate : '';
            const todayStr = beijingTodayYmd();
            if (!activeDate || activeDate >= todayStr) return null;
            return (
              <span className="rwb-mkt-meta" data-tooltip={`当前显示前一交易日 ${activeDate} 榜单`}>
                {activeDate.slice(5)}
              </span>
            );
          })()}
        </div>
        <a className="rwb-mkt-sec-link" href="#/market?view=ranking">综合排名 →</a>
      </div>
      <div className="rwb-mkt-rank-list">
        {moverRows.length ? (
          moverRows.map((r, idx) => (
            <div key={r.symbol} className={`rwb-mkt-rank-row${previewSymbol === r.symbol ? ' is-active' : ''}`}>
              <span className="rwb-mkt-rank-idx">{idx + 1}</span>
              <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
              <button
                type="button"
                className="rwb-mkt-rank-trigger"
                data-mkt-preview={r.symbol}
                onClick={() => onOpenPreview(r.symbol, r.name, siblings)}
              >
                <span className="rwb-mkt-rank-name" data-tooltip={`${r.name} ${r.symbol}`}>
                  {r.name}
                  <small>{r.symbol}</small>
                </span>
                <span className="rwb-mkt-rank-tag">{r.tag}</span>
                <span className="rwb-mkt-rank-sub" data-tooltip={r.sub}>{r.sub}</span>
                <strong className={`rwb-mkt-rank-pct tone-${r.tone}`}>{r.right}</strong>
              </button>
            </div>
          ))
        ) : loading ? (
          <HubSkeleton kind="rows" count={8} />
        ) : (
          <EmptyAction text="暂无排行数据" onAction={onRefresh} />
        )}
      </div>
    </section>
  );
});

const MACRO_EVENT_TITLE_MAP: Record<string, string> = {
  'fomc meeting': '美联储 FOMC 议息会议',
  'ecb monetary policy meeting': '欧洲央行议息会议',
  'boj monetary policy meeting': '日本央行议息会议',
  'non-farm payrolls': '美国非农就业报告',
  'us cpi': '美国 CPI 通胀数据',
  'china lpr': '中国 LPR 报价',
};

function formatMacroEventTitle(raw: string): string {
  const trimmed = String(raw || '').trim();
  if (!trimmed) return '宏观日程';
  return MACRO_EVENT_TITLE_MAP[trimmed.toLowerCase()] || trimmed;
}

const MacroEventsCard = memo(function MacroEventsCard({
  upcomingEvents,
  loading,
  onRefresh,
}: {
  upcomingEvents: AnyRow[];
  loading: boolean;
  onRefresh: () => void;
}) {
  const todayStr = beijingTodayYmd();
  const todayYear = todayStr.slice(0, 4);
  const displayEvents = useMemo(() => {
    const up = upcomingEvents
      .filter((ev) => String(ev?.occurrence_start || '').slice(0, 10) >= todayStr)
      .sort((a, b) => String(a?.occurrence_start || '').localeCompare(String(b?.occurrence_start || '')))
      .slice(0, 8);
    return up.length ? up : upcomingEvents.slice(-6).reverse();
  }, [upcomingEvents, todayStr]);

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-events">
      <div className="rwb-mkt-sec-head">
        <h2>宏观日程</h2>
        <a className="rwb-mkt-sec-link" href="#/intel/timeline">财经日历 →</a>
      </div>
      <div className="rwb-mkt-ev-list">
        {displayEvents.length ? (
          displayEvents.map((ev, i) => {
            const dt = String(ev?.occurrence_start || '').slice(0, 10);
            const endDt = String(ev?.occurrence_end || '').slice(0, 10);
            const crossYear = Boolean(dt && dt.slice(0, 4) !== todayYear);
            const startLabel = crossYear ? dt : dt.slice(5);
            const endLabel = endDt && endDt !== dt
              ? (endDt.slice(0, 4) !== dt.slice(0, 4) ? endDt : endDt.slice(5))
              : '';
            const dateLabel = endLabel ? `${startLabel} ~ ${endLabel}` : startLabel;
            const isToday = dt === todayStr;
            const mkts = Array.isArray(ev?.markets) ? ev.markets.join('/') : '';
            const rawTitle = String(ev?.title || '').trim() || '宏观日程';
            const title = formatMacroEventTitle(rawTitle);
            const safeUrl = sanitizeHref(ev?.href || ev?.source_url || '');
            const isExternal = safeUrl && /^https?:\/\//i.test(safeUrl);
            return (
              <div key={`${dt}-${rawTitle}-${i}`} className={`rwb-mkt-ev-row${isToday ? ' is-today' : ''}`}>
                <span className="rwb-mkt-ev-date">{dateLabel || '—'}</span>
                {safeUrl ? (
                  <a
                    className="rwb-mkt-ev-title rwb-mkt-ev-link"
                    href={safeUrl}
                    target={isExternal ? '_blank' : undefined}
                    rel={isExternal ? 'noopener noreferrer' : undefined}
                    data-tooltip={rawTitle}
                  >
                    {title}
                  </a>
                ) : (
                  <span className="rwb-mkt-ev-title" data-tooltip={rawTitle}>{title}</span>
                )}
                <span className="rwb-mkt-ev-mkt">{mkts || 'MACRO'}</span>
              </div>
            );
          })
        ) : loading ? (
          <HubSkeleton kind="rows" count={6} />
        ) : (
          <EmptyAction text="暂无近期宏观日程" onAction={onRefresh} />
        )}
      </div>
    </section>
  );
});

/* ── Ranking View (综合排名) ── */

const RankingView = memo(function RankingView({
  allQuotes,
  limitUpRows,
  watchedSet,
  previewSymbol,
  loading,
  livePollingActive,
  lastUpdatedAt,
  previousSessionDate,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
  onOpenRecap,
}: {
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  livePollingActive: boolean;
  lastUpdatedAt: string;
  previousSessionDate?: string;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
  onOpenRecap: () => void;
}) {
  const [mode, setMode] = useState<'grid' | 'heatmap'>('grid');
  const [scope, setScope] = useState('all');
  const [excludeSt, setExcludeSt] = useState(true);
  const [expandId, setExpandId] = useState('');
  const [sizeBy, setSizeBy] = useState<'total_market_cap' | 'amount'>('total_market_cap');
  const [colorBy, setColorBy] = useState<'change_pct' | 'change_5m_pct' | 'change_60d_pct'>('change_pct');
  const [limit, setLimit] = useState<40 | 80 | 120>(80);

  const panels10 = useMemo(
    () => (mode === 'grid' && !expandId && allQuotes.length ? computeRankingPanels(allQuotes, { scope, excludeSt, limit: 10 }) : []),
    [allQuotes, mode, expandId, scope, excludeSt],
  );
  const expandedPanel = useMemo(() => {
    if (mode !== 'grid' || !expandId || !allQuotes.length) return null;
    const panels50 = computeRankingPanels(allQuotes, { scope, excludeSt, limit: 50 });
    return panels50.find((p) => p.id === expandId) || panels50[0] || null;
  }, [allQuotes, mode, expandId, scope, excludeSt]);

  const stockTreemapRects = useMemo(() => {
    if (mode !== 'heatmap' || !allQuotes.length) return [];
    const scoped = filterQuotesByScope(allQuotes, scope);
    const items = scoped
      .filter((r) => {
        if (!r || typeof r !== 'object') return false;
        const st = String(r.trade_status || '').toLowerCase();
        if (st === 'suspended' || st === 'unlisted' || st === 'delisted') return false;
        const w = toNum(r[sizeBy]);
        if (w === null || w <= 0) return false;
        if (excludeSt && isStName(r.name || '')) return false;
        return toNum(r[colorBy]) !== null;
      })
      .map((r) => ({
        symbol: normalizeSymbol(r),
        name: cleanSecurityName(r.name || r.asset || ''),
        price: toNum(r.price),
        metric: toNum(r[colorBy]),
        amount: toNum(r.amount),
        mv: toNum(r.total_market_cap),
        weight: toNum(r[sizeBy]) || 0,
      }))
      .sort((a, b) => b.weight - a.weight)
      .slice(0, limit);
    const vw = 340;
    const vh = 160;
    return computeSquarifiedTreemap(items, vw, vh).map((r) => ({
      ...r,
      xp: (r.x / vw) * 100,
      yp: (r.y / vh) * 100,
      wp: (r.w / vw) * 100,
      hp: (r.h / vh) * 100,
    }));
  }, [allQuotes, mode, scope, excludeSt, sizeBy, colorBy, limit]);

  const heatmapSiblings = useMemo(
    () => stockTreemapRects.map((r) => ({ symbol: r.symbol, name: r.name })),
    [stockTreemapRects],
  );
  const maxAbs = colorBy === 'change_60d_pct' ? 60 : colorBy === 'change_5m_pct' ? 3 : 8;

  return (
    <section className="rwb-mkt-card is-ranking-shell">
      <div className="rwb-mkt-rank-toolbar is-sticky-bar">
        <div className="rwb-mkt-rank-tb-left">
          <ScopePills activeScope={scope} onChange={setScope} attrName="ranking" />
          <CompactPulse allQuotes={allQuotes} limitUpRows={limitUpRows} />
        </div>
        <div className="rwb-mkt-controls">
          <div className="rwb-mkt-seg" role="group" aria-label="视图模式">
            <button
              type="button"
              className={`rwb-mkt-seg-btn${mode === 'grid' ? ' is-active' : ''}`}
              data-mkt-ranking-mode="grid"
              onClick={() => {
                setMode('grid');
                setExpandId('');
              }}
            >
              九宫格
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${mode === 'heatmap' ? ' is-active' : ''}`}
              data-mkt-ranking-mode="heatmap"
              onClick={() => {
                setMode('heatmap');
                setExpandId('');
              }}
            >
              热图
            </button>
          </div>
          <label className="rwb-toggle rwb-mkt-toggle" data-tooltip="剔除 ST 与 *ST 风险警示股">
            <span className="rwb-toggle-control">
              <input
                type="checkbox"
                role="switch"
                aria-checked={excludeSt}
                data-mkt-ranking-nost=""
                checked={excludeSt}
                onChange={(ev) => setExcludeSt(ev.target.checked)}
              />
              <span className="rwb-toggle-track" aria-hidden="true">
                <span className="rwb-toggle-thumb" />
              </span>
            </span>
            <span className="rwb-toggle-copy">
              <span className="rwb-toggle-label">去ST</span>
            </span>
          </label>
          <span className="rwb-mkt-vsep" aria-hidden="true" />
          <CompactStatus
            activeView="ranking"
            loading={loading}
            livePollingActive={livePollingActive}
            lastUpdatedAt={lastUpdatedAt}
            previousSessionDate={previousSessionDate}
            onRefresh={onRefresh}
            onOpenRecap={onOpenRecap}
          />
        </div>
      </div>

      <div className="rwb-mkt-rank-content">
        {!allQuotes.length ? (
          loading ? (
            <HubSkeleton kind="grid9" />
          ) : (
            <EmptyAction text="暂无全市场行情数据" onAction={onRefresh} />
          )
        ) : mode === 'heatmap' ? (
          <>
            <div className="rwb-mkt-hm-toolbar">
              <div className="rwb-mkt-seg" role="group" aria-label="热图面积">
                <button type="button" className={`rwb-mkt-seg-btn${sizeBy === 'total_market_cap' ? ' is-active' : ''}`} onClick={() => setSizeBy('total_market_cap')}>
                  总市值
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${sizeBy === 'amount' ? ' is-active' : ''}`} onClick={() => setSizeBy('amount')}>
                  成交额
                </button>
              </div>
              <div className="rwb-mkt-seg" role="group" aria-label="热图口径">
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_pct')}>
                  当日
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_5m_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_5m_pct')}>
                  5分钟
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_60d_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_60d_pct')}>
                  60日
                </button>
              </div>
              <div className="rwb-mkt-seg" role="group" aria-label="显示数量">
                {([40, 80, 120] as const).map((n) => (
                  <button key={n} type="button" className={`rwb-mkt-seg-btn${limit === n ? ' is-active' : ''}`} onClick={() => setLimit(n)}>
                    {n}
                  </button>
                ))}
              </div>
              <div className="rwb-mkt-hm-legend" aria-label="涨跌幅热力色阶">
                <span className="tone-down is-heat-4">-5%</span>
                <span className="tone-down is-heat-3">-3%</span>
                <span className="tone-down is-heat-2">-1%</span>
                <span className="is-heat-0">0%</span>
                <span className="tone-up is-heat-2">+1%</span>
                <span className="tone-up is-heat-3">+3%</span>
                <span className="tone-up is-heat-4">+5%</span>
              </div>
            </div>
            {stockTreemapRects.length ? (
              <div className="rwb-mkt-treemap is-tall" role="region" aria-label="全市场个股面积加权热力图">
                {stockTreemapRects.map((r) => {
                  const tone = toneOf(r.metric);
                  const bucket = heatBucket(r.metric, maxAbs);
                  const compact = r.wp < 7.5 || r.hp < 9;
                  const tiny = r.wp < 4.5 || r.hp < 5.5;
                  return (
                    <button
                      key={r.symbol}
                      type="button"
                      className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}`}
                      data-mkt-preview={r.symbol}
                      style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
                      data-tooltip={`${r.name} (${r.symbol}) · 现价 ${fmtPrice(r.price)} · ${fmtSignedPct(r.metric)} · 成交 ${fmtMoney(r.amount)} · 总值 ${fmtMoney(r.mv)}`}
                      onClick={() => onOpenPreview(r.symbol, r.name, heatmapSiblings)}
                    >
                      <span className="rwb-mkt-tm-name">{r.name}</span>
                      <strong className="rwb-mkt-tm-pct">{fmtSignedPct(r.metric, 1)}</strong>
                      {!compact ? <span className="rwb-mkt-tm-sub">{fmtMoney(sizeBy === 'amount' ? r.amount : r.mv)}</span> : null}
                    </button>
                  );
                })}
              </div>
            ) : (
              <EmptyAction text="当前筛选暂无满足条件个股" onAction={onRefresh} />
            )}
          </>
        ) : expandedPanel ? (
          <>
            <div className="rwb-mkt-expand-bar">
              <button type="button" className="rwb-mkt-back-btn" data-mkt-rank-expand="" onClick={() => setExpandId('')}>
                ← 九宫格
              </button>
              <strong>
                {expandedPanel.title} · Top {expandedPanel.rows.length}
              </strong>
            </div>
            <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label={`${expandedPanel.title}排行表`}>
              <table className="rwb-mkt-table">
                <thead>
                  <tr>
                    <th scope="col" className="is-num">#</th>
                    <th scope="col">标的</th>
                    <th scope="col" className="is-num">现价</th>
                    <th scope="col" className="is-num">涨幅</th>
                    <th scope="col" className="is-num">5分钟</th>
                    <th scope="col" className="is-num">换手</th>
                    <th scope="col" className="is-num">成交额</th>
                    <th scope="col" className="is-num">振幅</th>
                    <th scope="col" className="is-num">量比</th>
                    <th scope="col" className="is-num">60日</th>
                    <th scope="col" className="is-num">总值</th>
                  </tr>
                </thead>
                <tbody>
                  {expandedPanel.rows.map((r, i) => {
                    const sibs = expandedPanel.rows.map((x) => ({ symbol: x.symbol, name: x.name }));
                    return (
                      <tr key={r.symbol} className={previewSymbol === r.symbol ? 'is-selected' : undefined}>
                        <td className="is-num">
                          <span className={`rwb-mkt-r9-i${i < 3 ? ' is-top' : ''}`}>{i + 1}</span>
                        </td>
                        <td>
                          <span className="rwb-mkt-cell-ops">
                            <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                            <button type="button" className="rwb-mkt-stock-btn" data-mkt-preview={r.symbol} onClick={() => onOpenPreview(r.symbol, r.name, sibs)}>
                              <strong>{r.name}</strong>
                              <small>{r.symbol}</small>
                            </button>
                          </span>
                        </td>
                        <td className={`is-num tone-${toneOf(r.changePct)}`}>{fmtPrice(r.price)}</td>
                        <td className={`is-num tone-${toneOf(r.changePct)}`}><strong>{fmtSignedPct(r.changePct)}</strong></td>
                        <td className={`is-num tone-${toneOf(r.change5mPct)}`}>{fmtSignedPct(r.change5mPct)}</td>
                        <td className="is-num">{r.turnoverPct !== null ? `${r.turnoverPct.toFixed(2)}%` : '—'}</td>
                        <td className="is-num">{fmtMoney(r.amount)}</td>
                        <td className="is-num">{r.amplitudePct !== null ? `${r.amplitudePct.toFixed(2)}%` : '—'}</td>
                        <td className="is-num">{r.volumeRatio !== null ? r.volumeRatio.toFixed(2) : '—'}</td>
                        <td className={`is-num tone-${toneOf(r.change60dPct)}`}>{fmtSignedPct(r.change60dPct)}</td>
                        <td className="is-num">{fmtMoney(r.totalMv)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <div className="rwb-mkt-rank9-grid">
            {panels10.map((panel) => {
              const sibs = panel.rows.map((x) => ({ symbol: x.symbol, name: x.name }));
              return (
                <article key={panel.id} className="rwb-mkt-rank9-panel" data-mkt-rank-panel={panel.id}>
                  <header className="rwb-mkt-rank9-head">
                    <div className="rwb-mkt-rank9-head-left">
                      <h3>{panel.title}</h3>
                      <button
                        type="button"
                        className="rwb-mkt-rank9-more"
                        data-mkt-rank-expand={panel.id}
                        data-tooltip={`展开 ${panel.title} Top 50`}
                        aria-label={`展开 ${panel.title} Top 50`}
                        onClick={() => setExpandId(panel.id)}
                      >
                        <span>Top 50</span>›
                      </button>
                    </div>
                    <div className={`rwb-mkt-rank9-cols${panel.showPct ? ' has-pct' : ''}`} aria-hidden="true">
                      <span>现价</span>
                      {panel.showPct ? <span>涨幅</span> : null}
                      <span>{panel.colLabel || panel.title}</span>
                    </div>
                  </header>
                  <div className="rwb-mkt-rank9-rows">
                    {panel.rows.length ? (
                      panel.rows.map((r, i) => (
                        <div key={r.symbol} className={`rwb-mkt-rank9-row${previewSymbol === r.symbol ? ' is-active' : ''}`}>
                          <span className={`rwb-mkt-r9-i${i < 3 ? ' is-top' : ''}`}>{i + 1}</span>
                          <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                          <button
                            type="button"
                            className={`rwb-mkt-r9-trigger${panel.showPct ? ' has-pct' : ''}`}
                            data-mkt-preview={r.symbol}
                            onClick={() => onOpenPreview(r.symbol, r.name, sibs)}
                          >
                            <span className="rwb-mkt-r9-code">{r.symbol}</span>
                            <span className="rwb-mkt-r9-name" data-tooltip={`${r.name} · ${r.symbol}`}>{r.name}</span>
                            <span className={`rwb-mkt-r9-px tone-${toneOf(r.changePct)}`}>{fmtPrice(r.price)}</span>
                            {panel.showPct ? <span className={`rwb-mkt-r9-chg tone-${toneOf(r.changePct)}`}>{fmtSignedPct(r.changePct, 1)}</span> : null}
                            <strong className={`rwb-mkt-r9-val tone-${r.metricTone}`}>
                              <i className={`rwb-mkt-r9-bar is-${r.metricTone}`} style={{ width: `${r.relPct}%` }} />
                              <span>{r.metricText}</span>
                            </strong>
                          </button>
                        </div>
                      ))
                    ) : (
                      <div className="rwb-mkt-rank9-empty">无异动</div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
});

/* ── Sectors View (板块与情绪) ── */

const LimitUpSentimentCard = memo(function LimitUpSentimentCard({
  limitUpRows,
  limitUpDate,
  watchedSet,
  previewSymbol,
  loading,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: {
  limitUpRows: AnyRow[];
  limitUpDate: string;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
  const [selectedInd, setSelectedInd] = useState('');
  const [selectedStreak, setSelectedStreak] = useState<number | null>(null);
  const [query, setQuery] = useState('');
  const [nonOneWord, setNonOneWord] = useState(false);
  const [brokenOnly, setBrokenOnly] = useState(false);
  const [excludeSt, setExcludeSt] = useState(false);

  const resetFilters = useCallback(() => {
    setSelectedInd('');
    setSelectedStreak(null);
    setQuery('');
    setNonOneWord(false);
    setBrokenOnly(false);
    setExcludeSt(false);
  }, []);

  const stats = useMemo(() => {
    const maxStreakRow = limitUpRows[0] || null;
    const multiBoardCount = limitUpRows.filter((r) => r.streak >= 2).length;
    const firstBoardCount = Math.max(0, limitUpRows.length - multiBoardCount);
    const brokenEverCount = limitUpRows.filter((r) => r.brokenCount > 0).length;
    const oneWordCount = limitUpRows.filter((r) => r.isOneWord).length;
    const cleanSealPct = limitUpRows.length ? Math.round(((limitUpRows.length - brokenEverCount) / limitUpRows.length) * 100) : null;
    const totalSealFund = limitUpRows.reduce((acc, r) => acc + (r.sealFund || 0), 0);
    const indCounts = new Map<string, number>();
    const streakGroups = new Map<number, AnyRow[]>();
    for (const r of limitUpRows) {
      indCounts.set(r.industry, (indCounts.get(r.industry) || 0) + 1);
      const k = Math.max(1, Number(r.streak) || 1);
      if (!streakGroups.has(k)) streakGroups.set(k, []);
      streakGroups.get(k)!.push(r);
    }
    const topIndChips = [...indCounts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
    const tiers = [...streakGroups.entries()].sort((a, b) => b[0] - a[0]).slice(0, 6);
    return { maxStreakRow, multiBoardCount, firstBoardCount, brokenEverCount, oneWordCount, cleanSealPct, totalSealFund, topIndChips, tiers };
  }, [limitUpRows]);

  const limitFilter = query.trim().toLowerCase();
  const hasLuFilters = Boolean(selectedInd || selectedStreak || limitFilter || nonOneWord || brokenOnly || excludeSt);
  const filteredLimitUps = useMemo(
    () =>
      limitUpRows.filter((r) => {
        if (selectedInd && r.industry !== selectedInd) return false;
        if (selectedStreak && Number(r.streak) !== Number(selectedStreak)) return false;
        if (nonOneWord && r.isOneWord) return false;
        if (brokenOnly && !(r.brokenCount > 0)) return false;
        if (excludeSt && r.isSt) return false;
        if (
          limitFilter &&
          !String(r.name || '').toLowerCase().includes(limitFilter) &&
          !String(r.symbol || '').toLowerCase().includes(limitFilter) &&
          !String(r.industry || '').toLowerCase().includes(limitFilter)
        ) {
          return false;
        }
        return true;
      }),
    [limitUpRows, selectedInd, selectedStreak, nonOneWord, brokenOnly, excludeSt, limitFilter],
  );

  const siblings = useMemo(() => filteredLimitUps.slice(0, 60).map((r) => ({ symbol: r.symbol, name: r.name })), [filteredLimitUps]);

  return (
    <section className="rwb-mkt-card" data-mkt-slot="sec-sentiment">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>涨停情绪</h2>
          {stats.cleanSealPct !== null ? (
            <span className={`rwb-mkt-temp-badge tone-${stats.cleanSealPct >= 65 ? 'up' : stats.cleanSealPct < 45 ? 'down' : 'flat'}`}>
              封板率 {stats.cleanSealPct}%
            </span>
          ) : null}
        </div>
        <span className="rwb-mkt-meta">{limitUpDate || beijingTodayYmd()}</span>
      </div>
      <div className="rwb-mkt-kpi-row">
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">今日涨停</span>
          <strong className="rwb-mkt-v tone-up">
            {limitUpRows.length} 只<small className="rwb-mkt-kpi-sub">首 {stats.firstBoardCount} · 连 {stats.multiBoardCount}</small>
          </strong>
        </div>
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">最高连板</span>
          <strong className="rwb-mkt-v tone-up">
            {stats.maxStreakRow ? `${stats.maxStreakRow.streak}连板 · ${stats.maxStreakRow.name}` : '—'}
          </strong>
        </div>
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">封板资金</span>
          <strong className="rwb-mkt-v">
            {fmtMoney(stats.totalSealFund)}
            <small className="rwb-mkt-kpi-sub">一字 {stats.oneWordCount} 只</small>
          </strong>
        </div>
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">曾炸板</span>
          <strong className="rwb-mkt-v">
            {stats.brokenEverCount} 只<small className="rwb-mkt-kpi-sub">换手 {Math.max(0, limitUpRows.length - stats.oneWordCount)} 只</small>
          </strong>
        </div>
      </div>

      {stats.tiers.length ? (
        <div className="rwb-mkt-ladder" role="group" aria-label="连板梯队金字塔">
          {stats.tiers.map(([streak, rows]) => {
            const isSelected = selectedStreak === streak;
            const label = streak === 1 ? '首板' : `${streak}连板`;
            const names = rows.slice(0, 3).map((r) => r.name).join(' · ');
            const extra = rows.length > 3 ? ' 等' : '';
            const allNames = rows.slice(0, 10).map((r) => r.name).join('、');
            return (
              <button
                key={streak}
                type="button"
                className={`rwb-mkt-ladder-tier${streak >= 3 ? ' is-high' : ''}${isSelected ? ' is-active' : ''}`}
                data-mkt-lu-streak={streak}
                data-tooltip={`${label}（${rows.length}只）：${allNames}`}
                onClick={() => setSelectedStreak((prev) => (prev === streak ? null : streak))}
              >
                <div className="rwb-mkt-ladder-top">
                  <strong>{label}</strong>
                  <span>{rows.length} 只</span>
                </div>
                <div className="rwb-mkt-ladder-names">
                  {names}
                  {extra}
                </div>
              </button>
            );
          })}
        </div>
      ) : null}

      {stats.topIndChips.length ? (
        <>
          <div className="rwb-mkt-lu-filters">
            <div className="rwb-mkt-lu-flags" role="group" aria-label="涨停形态过滤">
              <button type="button" className={`rwb-mkt-flag-btn${nonOneWord ? ' is-active' : ''}`} onClick={() => setNonOneWord((v) => !v)}>
                非一字
              </button>
              <button type="button" className={`rwb-mkt-flag-btn${brokenOnly ? ' is-active' : ''}`} onClick={() => setBrokenOnly((v) => !v)}>
                曾破板
              </button>
              <button type="button" className={`rwb-mkt-flag-btn${excludeSt ? ' is-active' : ''}`} onClick={() => setExcludeSt((v) => !v)}>
                去ST
              </button>
              {hasLuFilters ? (
                <button type="button" className="rwb-mkt-reset-btn" data-mkt-lu-reset="" onClick={resetFilters}>
                  重置
                </button>
              ) : null}
            </div>
            <span className={`rwb-search-box rwb-mkt-search-wrap${query ? ' has-value' : ''}`}>
              <input
                type="search"
                className="rwb-mkt-search"
                data-mkt-lu-query=""
                value={query}
                placeholder="筛代码/名称/行业…"
                aria-label="筛选涨停股"
                onChange={(ev) => setQuery(ev.target.value)}
                onKeyDown={(ev) => {
                  if (ev.key === 'Escape' && query) {
                    ev.preventDefault();
                    setQuery('');
                  }
                }}
              />
            </span>
          </div>
          <div className="rwb-mkt-chips" role="group" aria-label="按涨停行业筛选">
            <button type="button" className={`rwb-mkt-chip${!selectedInd ? ' is-active' : ''}`} onClick={() => setSelectedInd('')}>
              全部 ({limitUpRows.length})
            </button>
            {stats.topIndChips.map(([ind, cnt]) => (
              <button key={ind} type="button" className={`rwb-mkt-chip${selectedInd === ind ? ' is-active' : ''}`} onClick={() => setSelectedInd(ind)}>
                {ind} ({cnt})
              </button>
            ))}
          </div>
        </>
      ) : null}

      {filteredLimitUps.length ? (
        <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="涨停连板明细表">
          <table className="rwb-mkt-table">
            <thead>
              <tr>
                <th scope="col">标的</th>
                <th scope="col">行业</th>
                <th scope="col" className="is-num">现价</th>
                <th scope="col" className="is-num">涨幅</th>
                <th scope="col">连板</th>
                <th scope="col" className="is-num">首封</th>
                <th scope="col" className="is-num">炸板</th>
                <th scope="col" className="is-num">封板资金</th>
                <th scope="col" className="is-num">封单占比</th>
                <th scope="col" className="is-num">成交额</th>
                <th scope="col" className="is-num">换手</th>
              </tr>
            </thead>
            <tbody>
              {filteredLimitUps.slice(0, 60).map((r) => (
                <tr key={r.symbol} className={previewSymbol === r.symbol ? 'is-selected' : undefined}>
                  <td>
                    <span className="rwb-mkt-cell-ops">
                      <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                      <button type="button" className="rwb-mkt-stock-btn" data-mkt-preview={r.symbol} onClick={() => onOpenPreview(r.symbol, r.name, siblings)}>
                        <strong>{r.name}</strong>
                        <small>{r.symbol}</small>
                      </button>
                    </span>
                  </td>
                  <td>
                    <span className="rwb-mkt-ind-badge">{r.industry}</span>
                  </td>
                  <td className="is-num">{fmtPrice(r.price)}</td>
                  <td className="is-num tone-up">{fmtSignedPct(r.changePct)}</td>
                  <td>
                    <span className={`rwb-mkt-streak${r.streak >= 3 ? ' is-hot' : ''}`}>{r.streak}连板</span>
                    {r.streakDesc ? <small className="rwb-mkt-streak-sub">{r.streakDesc}</small> : null}
                  </td>
                  <td className="is-num">{r.firstSeal}</td>
                  <td className="is-num">{r.brokenCount}</td>
                  <td className="is-num">{fmtMoney(r.sealFund)}</td>
                  <td className="is-num">{r.sealRatioPct !== null ? `${Number(r.sealRatioPct).toFixed(2)}%` : '—'}</td>
                  <td className="is-num">{fmtMoney(r.amount)}</td>
                  <td className="is-num">{r.turnoverPct !== null ? `${Number(r.turnoverPct).toFixed(1)}%` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : loading ? (
        <HubSkeleton kind="rows" count={6} />
      ) : hasLuFilters ? (
        <div className="rwb-mkt-empty">
          <span>暂无符合条件的涨停股记录</span>
          <button type="button" className="rwb-mkt-empty-btn" data-mkt-lu-reset="" onClick={resetFilters}>
            重置筛选
          </button>
        </div>
      ) : (
        <EmptyAction text="暂无今日涨停股记录" onAction={onRefresh} />
      )}
    </section>
  );
});

const SectorHeatmapCard = memo(function SectorHeatmapCard({
  sectorKind,
  sectorPeriod,
  sectorFlowsByKey,
  industryFlows,
  selectedBoardId,
  selectedBoardName,
  boardMembersById,
  boardMembersLoading,
  allQuotes,
  watchedSet,
  previewSymbol,
  loading,
  onSelectSectorKind,
  onSelectSectorPeriod,
  onSelectBoard,
  onCloseBoard,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: {
  sectorKind: 'industry' | 'concept';
  sectorPeriod: 'today' | '5d' | '10d';
  sectorFlowsByKey: Record<string, AnyRow[]>;
  industryFlows: AnyRow[];
  selectedBoardId: string;
  selectedBoardName: string;
  boardMembersById: Record<string, AnyRow[]>;
  boardMembersLoading: boolean;
  allQuotes: AnyRow[];
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  onSelectSectorKind: (kind: 'industry' | 'concept') => void;
  onSelectSectorPeriod: (period: 'today' | '5d' | '10d') => void;
  onSelectBoard: (boardId: string, boardName: string) => void;
  onCloseBoard: () => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
  const [sortMode, setSortMode] = useState<'main_net_desc' | 'main_net_asc' | 'change_desc'>('main_net_desc');
  const [treeSize, setTreeSize] = useState<'flow' | 'equal'>('flow');
  const [drillView, setDrillView] = useState<'table' | 'heatmap'>('table');

  const flowRows = useMemo(() => {
    const key = `${sectorKind}:${sectorPeriod}`;
    if (Array.isArray(sectorFlowsByKey?.[key])) return sectorFlowsByKey[key];
    return sectorKind === 'industry' && sectorPeriod === 'today' ? industryFlows : [];
  }, [sectorKind, sectorPeriod, sectorFlowsByKey, industryFlows]);

  const treemapRects = useMemo(() => {
    const topByFlow = [...flowRows]
      .filter((r) => r?.name)
      .sort((a, b) => Math.abs(toNum(b.main_net) || 0) - Math.abs(toNum(a.main_net) || 0))
      .slice(0, 32);
    if (!topByFlow.length) return [];
    const weighted = topByFlow.map((r) => ({
      name: String(r.name || ''),
      change_pct: r.change_pct,
      main_net: r.main_net,
      boardId: String(r.board_id || r.code || ''),
      weight: treeSize === 'equal' ? 1 : Math.max(1e6, Math.abs(toNum(r.main_net) || 0)),
    }));
    const vw = 340;
    const vh = 100;
    return computeSquarifiedTreemap(weighted, vw, vh).map((r) => ({
      ...r,
      xp: (r.x / vw) * 100,
      yp: (r.y / vh) * 100,
      wp: (r.w / vw) * 100,
      hp: (r.h / vh) * 100,
    }));
  }, [flowRows, treeSize]);

  const sortedFlows = useMemo(
    () =>
      [...flowRows].sort((a, b) => {
        if (sortMode === 'main_net_asc') return (toNum(a.main_net) ?? Infinity) - (toNum(b.main_net) ?? Infinity);
        if (sortMode === 'change_desc') return (toNum(b.change_pct) ?? -Infinity) - (toNum(a.change_pct) ?? -Infinity);
        return (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity);
      }),
    [flowRows, sortMode],
  );

  const drillMembers = useMemo(() => {
    if (!selectedBoardId) return [];
    const rawMembers = Array.isArray(boardMembersById?.[selectedBoardId]) ? boardMembersById[selectedBoardId] : [];
    const quoteByCode = new Map<string, AnyRow>();
    for (const q of allQuotes) {
      const c6 = extractCode6(q);
      if (c6) quoteByCode.set(c6, q);
    }
    return rawMembers
      .map((m) => {
        const c6 = extractCode6(m.code || m.symbol || m.asset || '');
        const q = quoteByCode.get(c6) || null;
        const symbol = q ? normalizeSymbol(q) : normalizeSymbol({ code: c6, market: m.market });
        return {
          symbol,
          name: cleanSecurityName(q?.name || m.name || symbol),
          price: toNum(q?.price),
          changePct: toNum(q?.change_pct),
          change5mPct: toNum(q?.change_5m_pct),
          amount: toNum(q?.amount),
          turnoverPct: toNum(q?.turnover_rate_pct),
          mv: toNum(q?.total_market_cap),
        };
      })
      .filter((r) => r.symbol)
      .sort((a, b) => (b.changePct ?? -999) - (a.changePct ?? -999));
  }, [selectedBoardId, boardMembersById, allQuotes]);

  const drillTitle = useMemo(() => {
    if (selectedBoardName) return selectedBoardName;
    const hit = flowRows.find((r) => String(r.board_id || r.code || '') === selectedBoardId);
    return hit?.name || selectedBoardId;
  }, [selectedBoardName, flowRows, selectedBoardId]);

  const drillSiblings = useMemo(() => drillMembers.slice(0, 60).map((m) => ({ symbol: m.symbol, name: m.name })), [drillMembers]);
  const secUpCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) > 0).length;
  const secDownCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) < 0).length;
  const nextFlowSort = sortMode === 'main_net_desc' ? 'main_net_asc' : 'main_net_desc';
  const flowSortGlyph = sortMode === 'main_net_desc' ? '↓' : sortMode === 'main_net_asc' ? '↑' : '↕';
  const chgSortGlyph = sortMode === 'change_desc' ? '↓' : '↕';

  return (
    <section className="rwb-mkt-card" data-mkt-slot="sec-sectors">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>{sectorKind === 'industry' ? '行业' : '概念'}热图与资金</h2>
          {flowRows.length ? (
            <span className="rwb-mkt-meta">
              <em className="tone-up">{secUpCount}↑</em> <em className="tone-down">{secDownCount}↓</em>
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-controls">
          <div className="rwb-mkt-seg" role="group" aria-label="板块分类">
            <button type="button" className={`rwb-mkt-seg-btn${sectorKind === 'industry' ? ' is-active' : ''}`} onClick={() => onSelectSectorKind('industry')}>
              行业
            </button>
            <button type="button" className={`rwb-mkt-seg-btn${sectorKind === 'concept' ? ' is-active' : ''}`} onClick={() => onSelectSectorKind('concept')}>
              概念
            </button>
          </div>
          <div className="rwb-mkt-seg" role="group" aria-label="资金周期">
            {(['today', '5d', '10d'] as const).map((pid) => (
              <button key={pid} type="button" className={`rwb-mkt-seg-btn${sectorPeriod === pid ? ' is-active' : ''}`} onClick={() => onSelectSectorPeriod(pid)}>
                {PERIOD_LABELS[pid]}
              </button>
            ))}
          </div>
          <div className="rwb-mkt-seg" role="group" aria-label="热图面积">
            <button type="button" className={`rwb-mkt-seg-btn${treeSize === 'flow' ? ' is-active' : ''}`} onClick={() => setTreeSize('flow')}>
              净流面积
            </button>
            <button type="button" className={`rwb-mkt-seg-btn${treeSize === 'equal' ? ' is-active' : ''}`} onClick={() => setTreeSize('equal')}>
              均等
            </button>
          </div>
        </div>
      </div>

      {treemapRects.length ? (
        <div className="rwb-mkt-treemap" role="region" aria-label="板块资金与涨跌幅加权热力图">
          {treemapRects.map((r) => {
            const pct = toNum(r.change_pct);
            const tone = toneOf(pct);
            const bucket = heatBucket(pct, 5);
            const active = Boolean(selectedBoardId && selectedBoardId === r.boardId);
            const compact = r.wp < 9 || r.hp < 14;
            const tiny = r.wp < 5.5 || r.hp < 9;
            return (
              <button
                key={r.boardId || r.name}
                type="button"
                className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${active ? ' is-selected' : ''}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}`}
                style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
                data-tooltip={`${r.name} · 涨幅 ${fmtSignedPct(pct)} · 主力净流 ${fmtMoney(r.main_net, { signed: true })} · 点击展开成分股`}
                onClick={() => onSelectBoard(r.boardId, r.name)}
              >
                <span className="rwb-mkt-tm-name">{r.name}</span>
                <strong className="rwb-mkt-tm-pct">{fmtSignedPct(pct, 1)}</strong>
                {!compact ? <span className="rwb-mkt-tm-sub">{fmtMoney(r.main_net, { signed: true })}</span> : null}
              </button>
            );
          })}
        </div>
      ) : loading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂无板块热力数据" onAction={onRefresh} />
      )}

      {selectedBoardId ? (
        <div className="rwb-mkt-drill">
          <div className="rwb-mkt-drill-head">
            <div className="rwb-mkt-head-left">
              <h3>{drillTitle} · 成分股联动</h3>
              <span className="rwb-mkt-meta">
                {boardMembersLoading ? '正在加载成分股…' : `共 ${drillMembers.length} 只`}
              </span>
            </div>
            <div className="rwb-mkt-controls">
              <div className="rwb-mkt-seg" role="group" aria-label="成分股视图">
                <button type="button" className={`rwb-mkt-seg-btn${drillView === 'table' ? ' is-active' : ''}`} onClick={() => setDrillView('table')}>
                  列表
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${drillView === 'heatmap' ? ' is-active' : ''}`} onClick={() => setDrillView('heatmap')}>
                  热图
                </button>
              </div>
              <button type="button" className="rwb-mkt-close-btn" onClick={onCloseBoard} aria-label="关闭成分股联动">
                收起 ×
              </button>
            </div>
          </div>
          {boardMembersLoading ? (
            <HubSkeleton kind="rows" count={5} />
          ) : !drillMembers.length ? (
            <EmptyAction text="暂未获取到该板块成分股" onAction={() => onSelectBoard(selectedBoardId, drillTitle)} />
          ) : drillView === 'heatmap' ? (
            <div className="rwb-mkt-treemap" role="region" aria-label="板块成分股热图">
              {computeSquarifiedTreemap(
                drillMembers
                  .filter((m) => (m.mv || m.amount || 0) > 0)
                  .map((m) => ({ ...m, weight: Math.max(1, m.mv || m.amount || 1) }))
                  .slice(0, 60),
                340,
                100,
              ).map((r) => {
                const tone = toneOf(r.changePct);
                const bucket = heatBucket(r.changePct, 8);
                const wp = (r.w / 340) * 100;
                const hp = (r.h / 100) * 100;
                const compact = wp < 8 || hp < 14;
                const tiny = wp < 5 || hp < 9;
                return (
                  <button
                    key={r.symbol}
                    type="button"
                    className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}`}
                    style={{ left: `${((r.x / 340) * 100).toFixed(3)}%`, top: `${((r.y / 100) * 100).toFixed(3)}%`, width: `${wp.toFixed(3)}%`, height: `${hp.toFixed(3)}%` }}
                    data-tooltip={`${r.name} (${r.symbol}) · ${fmtPrice(r.price)} · ${fmtSignedPct(r.changePct)}`}
                    onClick={() => onOpenPreview(r.symbol, r.name, drillSiblings)}
                  >
                    <span className="rwb-mkt-tm-name">{r.name}</span>
                    <strong className="rwb-mkt-tm-pct">{fmtSignedPct(r.changePct, 1)}</strong>
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="板块成分股表">
              <table className="rwb-mkt-table">
                <thead>
                  <tr>
                    <th scope="col">标的</th>
                    <th scope="col" className="is-num">现价</th>
                    <th scope="col" className="is-num">涨幅</th>
                    <th scope="col" className="is-num">5分钟</th>
                    <th scope="col" className="is-num">成交额</th>
                    <th scope="col" className="is-num">换手</th>
                    <th scope="col" className="is-num">总市值</th>
                  </tr>
                </thead>
                <tbody>
                  {drillMembers.slice(0, 60).map((m) => (
                    <tr key={m.symbol} className={previewSymbol === m.symbol ? 'is-selected' : undefined}>
                      <td>
                        <span className="rwb-mkt-cell-ops">
                          <WatchlistStarBtn symbol={m.symbol} name={m.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                          <button type="button" className="rwb-mkt-stock-btn" onClick={() => onOpenPreview(m.symbol, m.name, drillSiblings)}>
                            <strong>{m.name}</strong>
                            <small>{m.symbol}</small>
                          </button>
                        </span>
                      </td>
                      <td className="is-num">{fmtPrice(m.price)}</td>
                      <td className={`is-num tone-${toneOf(m.changePct)}`}><strong>{fmtSignedPct(m.changePct)}</strong></td>
                      <td className={`is-num tone-${toneOf(m.change5mPct)}`}>{fmtSignedPct(m.change5mPct)}</td>
                      <td className="is-num">{fmtMoney(m.amount)}</td>
                      <td className="is-num">{m.turnoverPct !== null ? `${m.turnoverPct.toFixed(2)}%` : '—'}</td>
                      <td className="is-num">{fmtMoney(m.mv)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}

      {sortedFlows.length ? (
        <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="板块主力资金流向表">
          <table className="rwb-mkt-table">
            <thead>
              <tr>
                <th scope="col">板块</th>
                <th scope="col" className="is-num">
                  <button
                    type="button"
                    className={`rwb-mkt-th-sort${sortMode === 'change_desc' ? ' is-active' : ''}`}
                    data-tooltip="按涨跌幅排序"
                    onClick={() => setSortMode('change_desc')}
                  >
                    涨幅 <span>{chgSortGlyph}</span>
                  </button>
                </th>
                <th scope="col" className="is-num">
                  <button
                    type="button"
                    className={`rwb-mkt-th-sort${sortMode !== 'change_desc' ? ' is-active' : ''}`}
                    data-tooltip="切换主力净流入/净流出排序"
                    onClick={() => setSortMode(nextFlowSort)}
                  >
                    主力净流 <span>{flowSortGlyph}</span>
                  </button>
                </th>
                <th scope="col" className="is-num">净占比</th>
                <th scope="col" className="is-num">超大单</th>
                <th scope="col" className="is-num">大单</th>
                <th scope="col" className="is-num">中单</th>
                <th scope="col" className="is-num">小单</th>
              </tr>
            </thead>
            <tbody>
              {sortedFlows.slice(0, 40).map((r) => {
                const bid = String(r.board_id || r.code || '');
                return (
                  <tr key={bid || r.name} className={selectedBoardId && selectedBoardId === bid ? 'is-selected' : undefined}>
                    <td>
                      <button type="button" className="rwb-mkt-board-btn" onClick={() => onSelectBoard(bid, r.name)}>
                        {r.name}
                      </button>
                    </td>
                    <td className={`is-num tone-${toneOf(r.change_pct)}`}>{fmtSignedPct(r.change_pct)}</td>
                    <td className={`is-num tone-${toneOf(r.main_net)}`}><strong>{fmtMoney(r.main_net, { signed: true })}</strong></td>
                    <td className={`is-num tone-${toneOf(r.main_ratio_pct)}`}>{fmtSignedPct(r.main_ratio_pct)}</td>
                    <td className={`is-num tone-${toneOf(r.super_net)}`}>{fmtMoney(r.super_net, { signed: true })}</td>
                    <td className={`is-num tone-${toneOf(r.large_net)}`}>{fmtMoney(r.large_net, { signed: true })}</td>
                    <td className={`is-num tone-${toneOf(r.medium_net)}`}>{fmtMoney(r.medium_net, { signed: true })}</td>
                    <td className={`is-num tone-${toneOf(r.small_net)}`}>{fmtMoney(r.small_net, { signed: true })}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : loading ? (
        <HubSkeleton kind="rows" count={8} />
      ) : (
        <EmptyAction text="暂无该分类资金流数据" onAction={onRefresh} />
      )}
    </section>
  );
});

/* ── Macro View Independent Cards (宏观与择时) ── */

const SixCycleCard = memo(function SixCycleCard({
  sixRows,
  macroLoading,
  onRefresh,
}: {
  sixRows: AnyRow[];
  macroLoading: boolean;
  onRefresh: () => void;
}) {
  const [seriesId, setSeriesId] = useState<'dr007' | 'money' | 'credit' | 'growth'>('dr007');
  const sixLatest = sixRows.length ? sixRows[sixRows.length - 1] : null;
  const activeOpt = SIX_CYCLE_SERIES_OPTS.find((o) => o.id === seriesId) || SIX_CYCLE_SERIES_OPTS[0];
  const recItems = String(sixLatest?.recommend_assets || '').split(/[、,，\s]+/).filter(Boolean);

  return (
    <section className="rwb-mkt-card" data-mkt-slot="macro-six">
      <div className="rwb-mkt-sec-head">
        <h2>宏观六周期</h2>
        <span className="rwb-mkt-meta">{sixLatest ? `截至 ${fmtYmd(sixLatest.date)}` : macroLoading ? '同步中…' : '—'}</span>
      </div>
      {sixLatest ? (
        <>
          <div className="rwb-mkt-stage-hero">
            <div className="rwb-mkt-stage-badge">Stage {String(sixLatest.stage ?? '—')}</div>
            <div className="rwb-mkt-stage-info">
              <strong>{sixLatest.stage_name || STAGE_NAMES[Number(sixLatest.stage)] || '阶段待更新'}</strong>
              <div className="rwb-mkt-rec-row">
                <span>推荐</span>
                {recItems.length ? recItems.map((it) => <span key={it} className="rwb-mkt-rec-tag">{it}</span>) : <span>—</span>}
              </div>
            </div>
          </div>
          <div className="rwb-mkt-kpi-row">
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">货币</span><strong className={`rwb-mkt-v tone-${toneOf(sixLatest.money)}`}>{fmtSignedNum(sixLatest.money)}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">信用</span><strong className={`rwb-mkt-v tone-${toneOf(sixLatest.credit)}`}>{fmtSignedNum(sixLatest.credit)}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">增长</span><strong className={`rwb-mkt-v tone-${toneOf(sixLatest.growth)}`}>{fmtSignedNum(sixLatest.growth)}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">DR007</span><strong className="rwb-mkt-v">{sixLatest.money_dr007_smoothed != null ? `${Number(sixLatest.money_dr007_smoothed).toFixed(2)}%` : '—'}</strong></div>
          </div>
          <div className="rwb-mkt-sub-bar">
            <span className="rwb-mkt-sub-lbl">近 60 日 {activeOpt.label} 走势</span>
            <div className="rwb-mkt-seg" role="group" aria-label="六周期趋势指标">
              {SIX_CYCLE_SERIES_OPTS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className={`rwb-mkt-seg-btn${opt.id === activeOpt.id ? ' is-active' : ''}`}
                  data-mkt-six-series={opt.id}
                  onClick={() => setSeriesId(opt.id)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
          <MacroSeriesChart rows={sixRows} valueKey={activeOpt.field} zeroLine={activeOpt.zeroLine} tone="accent" label={activeOpt.label} unit={activeOpt.unit} />
        </>
      ) : macroLoading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂未获取到六周期数据" onAction={onRefresh} />
      )}
    </section>
  );
});

const ImpliedCycleCard = memo(function ImpliedCycleCard({
  impliedRows,
  macroLoading,
  onRefresh,
}: {
  impliedRows: AnyRow[];
  macroLoading: boolean;
  onRefresh: () => void;
}) {
  const implied = impliedRows.length ? impliedRows[0] : null;
  const probs = useMemo(
    () =>
      implied
        ? [1, 2, 3, 4, 5, 6].map((idx) => ({
            stage: idx,
            label: `S${idx} ${STAGE_NAMES[idx]}`,
            val: toNum(implied[`p${idx}`]) ?? 0,
            chg: toNum(implied[`p${idx}_chg_1w`]),
            isImplied: Math.round(toNum(implied.implied_stage) ?? -1) === idx,
            isTrue: Math.round(toNum(implied.true_stage) ?? -1) === idx,
          }))
        : [],
    [implied],
  );

  return (
    <section className="rwb-mkt-card" data-mkt-slot="macro-implied">
      <div className="rwb-mkt-sec-head">
        <h2>市场隐含周期概率分布</h2>
        <span className="rwb-mkt-meta">{implied ? `截至 ${fmtYmd(implied.latest_date || implied.as_of)}` : macroLoading ? '同步中…' : '—'}</span>
      </div>
      {implied ? (
        <>
          <div className="rwb-mkt-kpi-row is-3">
            <div className="rwb-mkt-kpi">
              <span className="rwb-mkt-k">市场隐含阶段</span>
              <strong className="rwb-mkt-v">Stage {Math.round(toNum(implied.implied_stage) || 0)} · {STAGE_NAMES[Math.round(toNum(implied.implied_stage) || 0)] || ''}</strong>
            </div>
            <div className="rwb-mkt-kpi">
              <span className="rwb-mkt-k">宏观真实阶段</span>
              <strong className="rwb-mkt-v">Stage {Math.round(toNum(implied.true_stage) || 0)} · {STAGE_NAMES[Math.round(toNum(implied.true_stage) || 0)] || ''}</strong>
            </div>
            <div className="rwb-mkt-kpi">
              <span className="rwb-mkt-k">周期偏离度</span>
              <strong className="rwb-mkt-v">{implied.error != null ? `${(Number(implied.error) * 100).toFixed(1)}%` : '—'}</strong>
            </div>
          </div>
          <div className="rwb-mkt-prob-list">
            {probs.map((p) => (
              <div key={p.stage} className={`rwb-mkt-prob-row${p.isImplied ? ' is-implied' : ''}${p.isTrue ? ' is-true' : ''}`}>
                <span className="rwb-mkt-prob-lbl">
                  {p.label}
                  {p.isImplied ? <> <em>隐含</em></> : null}
                  {p.isTrue ? <> <i>宏观</i></> : null}
                </span>
                <span className="rwb-mkt-prob-track">
                  <i style={{ width: `${Math.min(100, Math.max(2, Math.round(p.val * 100)))}%` }} />
                </span>
                <strong className="rwb-mkt-prob-val">{(p.val * 100).toFixed(1)}%</strong>
                <span className={`rwb-mkt-prob-chg tone-${toneOf(p.chg)}`}>{p.chg !== null ? fmtSignedPct(p.chg * 100, 1) : '—'}</span>
              </div>
            ))}
          </div>
        </>
      ) : macroLoading ? (
        <HubSkeleton kind="rows" count={6} />
      ) : (
        <EmptyAction text="暂无隐含周期数据" onAction={onRefresh} />
      )}
    </section>
  );
});

const GoldTimingCard = memo(function GoldTimingCard({
  goldDaily,
  goldKline,
}: {
  goldDaily: AnyRow[];
  goldKline: AnyRow[];
}) {
  const dailySorted = useMemo(
    () =>
      [...goldDaily]
        .filter((r) => r && typeof r === 'object')
        .sort((a, b) => String(a.bar_date || a.date || '').localeCompare(String(b.bar_date || b.date || ''))),
    [goldDaily],
  );
  const klineSorted = useMemo(
    () =>
      [...goldKline]
        .filter((r) => r && typeof r === 'object' && toNum(r.bid_close ?? r.close) !== null)
        .sort((a, b) => String(a.bar_date || a.date || '').localeCompare(String(b.bar_date || b.date || ''))),
    [goldKline],
  );
  const goldLatest = dailySorted.length ? dailySorted[dailySorted.length - 1] : null;
  const goldLastBar = klineSorted.length ? klineSorted[klineSorted.length - 1] : null;
  const goldFirstBar = klineSorted.length >= 2 ? klineSorted[0] : null;
  if (!goldLatest && !klineSorted.length) return null;

  const goldClose = toNum(goldLastBar?.bid_close ?? goldLastBar?.close);
  const goldFirstClose = toNum(goldFirstBar?.bid_close ?? goldFirstBar?.close);
  const gold60Ret = goldClose !== null && goldFirstClose !== null && goldFirstClose > 0 ? ((goldClose - goldFirstClose) / goldFirstClose) * 100 : null;
  const goldLatestVol = [...klineSorted].reverse().find((r) => toNum(r.comex_volume) !== null)?.comex_volume ?? null;
  const goldFused = toNum(goldLatest?.fused_signal);
  const goldSignalLabel = goldFused === null ? '—' : goldFused > 0 ? '看多' : goldFused < 0 ? '偏空' : '中性';
  const goldSignalTone = goldFused === null ? 'flat' : goldFused > 0 ? 'up' : goldFused < 0 ? 'down' : 'flat';
  const goldNormalized = klineSorted.map((r) => ({ date: r.bar_date || r.date, close: toNum(r.bid_close ?? r.close) }));

  return (
    <section className="rwb-mkt-card" data-mkt-slot="macro-gold">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>黄金七因子择时 · 伦敦金</h2>
          <span className={`rwb-mkt-temp-badge tone-${goldSignalTone}`}>
            融合信号 · {goldSignalLabel}
            {goldFused !== null ? ` (${goldFused > 0 ? '+' : ''}${goldFused})` : ''}
          </span>
        </div>
        <span className="rwb-mkt-meta">
          {goldLatest?.bar_date ? `截至 ${fmtYmd(goldLatest.bar_date)}` : goldLastBar?.bar_date ? `截至 ${fmtYmd(goldLastBar.bar_date)}` : ''}
        </span>
      </div>
      <div className="rwb-mkt-gold-layout">
        <div className="rwb-mkt-gold-left">
          <div className="rwb-mkt-kpi-row is-3">
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">伦敦金 XAU</span><strong className="rwb-mkt-v">{goldClose !== null ? `$${fmtPrice(goldClose)}` : '—'}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">近 60 日涨幅</span><strong className={`rwb-mkt-v tone-${toneOf(gold60Ret)}`}>{fmtSignedPct(gold60Ret)}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">COMEX 成交量</span><strong className="rwb-mkt-v">{goldLatestVol != null ? fmtMoney(goldLatestVol) : '—'}</strong></div>
          </div>
          {goldLatest ? (
            <div className="rwb-mkt-gold-factors">
              {GOLD_SEVEN_FACTORS.map(([key, label]) => {
                const v = toNum(goldLatest[key]) ?? 0;
                const cls = v > 0 ? 'is-bull' : v < 0 ? 'is-bear' : 'is-flat';
                const tag = v > 0 ? '多' : v < 0 ? '空' : '平';
                return (
                  <span key={key} className={`rwb-mkt-gold-chip ${cls}`}>
                    <span>{label}</span>
                    <b>{tag}</b>
                  </span>
                );
              })}
            </div>
          ) : null}
        </div>
        <div className="rwb-mkt-gold-right">
          <MacroSeriesChart rows={goldNormalized} valueKey="close" zeroLine={false} tone={toneOf(gold60Ret)} label="伦敦金 XAU" unit=" USD" />
        </div>
      </div>
    </section>
  );
});

const TimingSectionCard = memo(function TimingSectionCard({
  timingRows,
  macroLoading,
  onRefresh,
}: {
  timingRows: AnyRow[];
  macroLoading: boolean;
  onRefresh: () => void;
}) {
  return (
    <section className="rwb-mkt-card" data-mkt-slot="macro-timing">
      <div className="rwb-mkt-sec-head">
        <h2>大类资产量化择时信号</h2>
        <span className="rwb-mkt-meta">A股 · 美股 · 黄金</span>
      </div>
      {timingRows.length ? (
        <div className="rwb-mkt-timing-grid">
          {timingRows.map((r) => {
            const pos = Math.max(0, Math.min(1, toNum(r.position) ?? 0));
            const posPct = Math.round(pos * 100);
            const nav = toNum(r.nav);
            const navChg = toNum(r.nav_chg_1w);
            const bench = toNum(r.bench_nav);
            const benchChg = toNum(r.bench_nav_chg_1w);
            return (
              <article key={r.entity_key || r.display_name} className="rwb-mkt-timing-card">
                <div className="rwb-mkt-timing-head">
                  <strong>{r.display_name || r.entity_key}</strong>
                  <span className="rwb-mkt-idx-code">{r.code || ''}</span>
                </div>
                <div className="rwb-mkt-pos-row">
                  <span className="rwb-mkt-k">建议仓位</span>
                  <strong className={`rwb-mkt-pos-val${posPct > 0 ? ' tone-up' : ''}`}>{posPct}%</strong>
                </div>
                <div className="rwb-mkt-pos-track">
                  <i style={{ width: `${posPct}%` }} />
                </div>
                <div className="rwb-mkt-timing-kv">
                  <div>
                    <span>策略净值</span>
                    <strong>{nav !== null ? nav.toFixed(2) : '—'}</strong>
                    <em className={`tone-${toneOf(navChg)}`}>{navChg !== null ? fmtSignedNum(navChg, 3) : '—'}</em>
                  </div>
                  <div>
                    <span>基准净值</span>
                    <strong>{bench !== null ? bench.toFixed(2) : '—'}</strong>
                    <em className={`tone-${toneOf(benchChg)}`}>{benchChg !== null ? fmtSignedNum(benchChg, 3) : '—'}</em>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      ) : macroLoading ? (
        <HubSkeleton kind="timing" />
      ) : (
        <EmptyAction text="暂无择时信号" onAction={onRefresh} />
      )}
    </section>
  );
});

const MultiAssetWeightsCard = memo(function MultiAssetWeightsCard({
  multiRows,
  macroLoading,
  onRefresh,
}: {
  multiRows: AnyRow[];
  macroLoading: boolean;
  onRefresh: () => void;
}) {
  const strategies = useMemo(() => multiRows.filter((r) => r.category === 'strategy'), [multiRows]);
  const assetWeights = useMemo(
    () =>
      multiRows
        .filter((r) => r.category !== 'strategy')
        .sort((a, b) => (toNum(b.weight) ?? 0) - (toNum(a.weight) ?? 0) || (toNum(b.cycle_weight) ?? 0) - (toNum(a.cycle_weight) ?? 0)),
    [multiRows],
  );

  return (
    <section className="rwb-mkt-card" data-mkt-slot="macro-multi">
      <div className="rwb-mkt-sec-head">
        <h2>多资产 ETF 配置权重</h2>
        <span className="rwb-mkt-meta">{multiRows[0] ? `截至 ${fmtYmd(multiRows[0].latest_date || multiRows[0].as_of)}` : macroLoading ? '同步中…' : '—'}</span>
      </div>
      {strategies.length ? (
        <div className="rwb-mkt-strat-row">
          {strategies.map((s) => (
            <div key={s.display_name} className="rwb-mkt-strat-pill">
              <span className="rwb-mkt-k">{s.display_name}</span>
              <strong>NAV {toNum(s.nav) !== null ? Number(s.nav).toFixed(3) : '—'}</strong>
              <em className={`tone-${toneOf(s.nav_chg_1w)}`}>周 {s.nav_chg_1w != null ? fmtSignedNum(s.nav_chg_1w, 3) : '—'}</em>
              {s.risk_off === 1 ? <span className="rwb-mkt-risk-badge">避险模式 ON</span> : null}
            </div>
          ))}
        </div>
      ) : null}
      {assetWeights.length ? (
        <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="多资产配置权重表">
          <table className="rwb-mkt-table">
            <thead>
              <tr>
                <th scope="col">标的</th>
                <th scope="col">大类</th>
                <th scope="col" className="is-num">综合权重</th>
                <th scope="col">占比</th>
                <th scope="col" className="is-num">周变动</th>
                <th scope="col" className="is-num">六周期权重</th>
              </tr>
            </thead>
            <tbody>
              {assetWeights.map((r) => {
                const w = toNum(r.weight);
                const cw = toNum(r.cycle_weight);
                const wPct = w !== null ? w * 100 : null;
                const cwPct = cw !== null ? cw * 100 : null;
                const wChg = toNum(r.weight_chg_1w);
                return (
                  <tr key={r.entity_key || r.display_name}>
                    <td><strong>{r.display_name || r.entity_key}</strong></td>
                    <td><span className="rwb-mkt-ind-badge">{r.category || '—'}</span></td>
                    <td className="is-num"><strong>{wPct !== null ? `${wPct.toFixed(1)}%` : '—'}</strong></td>
                    <td className="rwb-mkt-wbar-cell">
                      <span className="rwb-mkt-wbar">
                        <i style={{ width: `${wPct !== null ? Math.min(100, Math.round(wPct)) : 0}%` }} />
                      </span>
                    </td>
                    <td className={`is-num tone-${toneOf(wChg)}`}>{wChg !== null ? fmtSignedPct(wChg * 100, 2) : '—'}</td>
                    <td className="is-num">{cwPct !== null ? `${cwPct.toFixed(1)}%` : '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : macroLoading ? (
        <HubSkeleton kind="rows" count={6} />
      ) : (
        <EmptyAction text="暂无配置权重数据" onAction={onRefresh} />
      )}
    </section>
  );
});

const UsdLiquidityCard = memo(function UsdLiquidityCard({
  usdRows,
  macroLoading,
  onRefresh,
}: {
  usdRows: AnyRow[];
  macroLoading: boolean;
  onRefresh: () => void;
}) {
  const usdLatest = usdRows.length ? usdRows[usdRows.length - 1] : null;
  return (
    <section className="rwb-mkt-card" data-mkt-slot="macro-usd">
      <div className="rwb-mkt-sec-head">
        <h2>美元流动性监测</h2>
        <span className="rwb-mkt-meta">{usdLatest ? `截至 ${fmtYmd(usdLatest.date)}` : macroLoading ? '同步中…' : '—'}</span>
      </div>
      {usdLatest ? (
        <>
          <div className="rwb-mkt-kpi-row is-3">
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">流动性总分</span><strong className={`rwb-mkt-v tone-${toneOf(usdLatest.total)}`}>{fmtSignedNum(usdLatest.total)}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">净流动性 / 信贷</span><strong className="rwb-mkt-v">{fmtSignedNum(usdLatest.net_liquidity, 1)} / {fmtSignedNum(usdLatest.fed_credit, 1)}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">预期 / 意外</span><strong className="rwb-mkt-v">{fmtSignedNum(usdLatest.market_implied, 1)} / {fmtSignedNum(usdLatest.surprise, 1)}</strong></div>
          </div>
          <MacroSeriesChart rows={usdRows} valueKey="total" zeroLine tone={toneOf(usdLatest.total)} label="美元流动性" />
        </>
      ) : macroLoading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂无美元流动性数据" onAction={onRefresh} />
      )}
    </section>
  );
});

const ForeignCdsCard = memo(function ForeignCdsCard({
  foreignRows,
  macroLoading,
  onRefresh,
}: {
  foreignRows: AnyRow[];
  macroLoading: boolean;
  onRefresh: () => void;
}) {
  const foreignLatest = foreignRows.length ? foreignRows[foreignRows.length - 1] : null;
  return (
    <section className="rwb-mkt-card" data-mkt-slot="macro-foreign">
      <div className="rwb-mkt-sec-head">
        <h2>外资情绪与中国主权 CDS</h2>
        <span className="rwb-mkt-meta">{foreignLatest ? `截至 ${fmtYmd(foreignLatest.date)}` : macroLoading ? '同步中…' : '—'}</span>
      </div>
      {foreignLatest ? (
        <>
          <div className="rwb-mkt-kpi-row is-3">
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">中国 5Y CDS</span><strong className="rwb-mkt-v">{foreignLatest.china_cds != null ? `${Number(foreignLatest.china_cds).toFixed(2)} bp` : '—'}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">近 1 年分位</span><strong className="rwb-mkt-v">{foreignLatest.cds_pct_1y != null ? `${(Number(foreignLatest.cds_pct_1y) * 100).toFixed(1)}%` : '—'}</strong></div>
            <div className="rwb-mkt-kpi"><span className="rwb-mkt-k">CDS 5日均线</span><strong className="rwb-mkt-v">{foreignLatest.china_cds_ma5 != null ? `${Number(foreignLatest.china_cds_ma5).toFixed(2)} bp` : '—'}</strong></div>
          </div>
          <MacroSeriesChart rows={foreignRows} valueKey="china_cds" zeroLine={false} tone="accent" label="中国 5Y CDS" unit=" bp" />
        </>
      ) : macroLoading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂无外资情绪数据" onAction={onRefresh} />
      )}
    </section>
  );
});

/* ── Calendar Host (preserves official verified calendar controller) ── */

const CalendarHostView = memo(function CalendarHostView({
  calendarHtml,
  onCalendarClick,
  onCalendarChange,
}: {
  calendarHtml: string;
  onCalendarClick?: (ev: MouseEvent) => void;
  onCalendarChange?: (ev: Event) => void;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const lastHtmlRef = useRef<string>('');
  useLayoutEffect(() => {
    const node = hostRef.current;
    if (!node || lastHtmlRef.current === calendarHtml) return;
    node.innerHTML = calendarHtml;
    lastHtmlRef.current = calendarHtml;
  }, [calendarHtml]);

  return (
    <div
      ref={hostRef}
      className="rwb-mkt-cal-wrap"
      onClick={(ev) => onCalendarClick?.(ev.nativeEvent)}
      onChange={(ev) => onCalendarChange?.(ev.nativeEvent)}
    />
  );
});

/* ── Right Slide-Over Quick Stock Preview Drawer ── */

const MarketPreviewDrawer = memo(function MarketPreviewDrawer({
  symbol,
  previewName,
  previewTab,
  previewList,
  allQuotes,
  previewBarsBySymbol,
  previewTsBySymbol,
  previewLoading,
  previewTsLoading,
  watchedSet,
  onChangeTab,
  onStep,
  onClose,
  onToggleWatchlist,
}: {
  symbol: string;
  previewName: string;
  previewTab: 'timeshare' | 'kline';
  previewList: Array<{ symbol: string; name: string }>;
  allQuotes: AnyRow[];
  previewBarsBySymbol: Record<string, AnyRow[]>;
  previewTsBySymbol: Record<string, AnyRow>;
  previewLoading: boolean;
  previewTsLoading: boolean;
  watchedSet: Set<string> | null | undefined;
  onChangeTab: (tab: 'timeshare' | 'kline') => void;
  onStep: (delta: number) => void;
  onClose: () => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
}) {
  if (!symbol) return null;
  const c6 = extractCode6(symbol);
  const q = allQuotes.find((r) => r.asset === symbol || extractCode6(r) === c6) || null;
  const name = cleanSecurityName(q?.name || previewName || symbol);
  const price = toNum(q?.price);
  const pct = toNum(q?.change_pct);
  const chg = toNum(q?.change);
  const tone = toneOf(pct);

  const rawBars = Array.isArray(previewBarsBySymbol?.[symbol]) ? previewBarsBySymbol[symbol] : [];
  const bars = rawBars
    .map((b) => ({
      date: String(b?.date || b?.['时间'] || '').slice(0, 10),
      close: toNum(b?.close ?? b?.['收盘价']),
    }))
    .filter((b): b is { date: string; close: number } => Boolean(b.date && b.close !== null))
    .slice(-60);

  const tsTimeline = previewTsBySymbol?.[symbol] || null;
  const periodRet = previewTab === 'kline' && bars.length >= 2 ? ((bars[bars.length - 1].close - bars[0].close) / bars[0].close) * 100 : null;
  const curIdx = previewList.findIndex((it) => it.symbol === symbol);

  const hiDay = toNum(q?.high);
  const loDay = toNum(q?.low);
  const rangePos = hiDay !== null && loDay !== null && price !== null && hiDay > loDay ? Math.max(0, Math.min(100, ((price - loDay) / (hiDay - loDay)) * 100)) : null;

  const turnoverRate = toNum(q?.turnover_rate_pct);
  const volRatio = toNum(q?.volume_ratio);
  const ampPct = toNum(q?.amplitude_pct);
  const peDyn = toNum(q?.pe_dynamic);
  const pbVal = toNum(q?.pb);

  const kvRows = [
    ['成交额', fmtMoney(q?.amount)],
    ['换手', turnoverRate !== null ? `${turnoverRate.toFixed(2)}%` : '—'],
    ['5分钟', fmtSignedPct(q?.change_5m_pct), toneOf(q?.change_5m_pct)],
    ['量比', volRatio !== null ? volRatio.toFixed(2) : '—'],
    ['振幅', ampPct !== null ? `${ampPct.toFixed(2)}%` : '—'],
    ['60日', fmtSignedPct(q?.change_60d_pct), toneOf(q?.change_60d_pct)],
    ['总值', fmtMoney(q?.total_market_cap)],
    ['流值', fmtMoney(q?.float_market_cap)],
    ['PE(动)', peDyn !== null ? peDyn.toFixed(1) : '—'],
    ['PB', pbVal !== null ? pbVal.toFixed(2) : '—'],
  ] as const;

  const renderTimeshareSvg = () => {
    const pts = Array.isArray(tsTimeline?.points) ? tsTimeline.points : [];
    const validPts = pts.filter((p: AnyRow) => toNum(p?.price) !== null);
    if (validPts.length < 2) {
      return <div className="rwb-mkt-empty">暂无当日分时数据</div>;
    }
    const prev = toNum(tsTimeline.prevClose) ?? toNum(validPts[0].price) ?? 1;
    const vals = validPts.flatMap((p: AnyRow) => [Number(p.price), ...(toNum(p.vwap) !== null ? [Number(p.vwap)] : [])]);
    const maxDev = Math.max(prev * 0.005, ...vals.map((v: number) => Math.abs(v - prev)));
    const lo = prev - maxDev * 1.08;
    const hi = prev + maxDev * 1.08;
    const span = Math.max(0.01, hi - lo);
    const w = 320;
    const h = 110;
    const padY = 8;
    const plotH = h - padY * 2;
    const totalSlots = Math.max(validPts.length - 1, Number(tsTimeline.totalSlots) || 240);
    const xAt = (i: number) => (i / Math.max(1, totalSlots)) * w;
    const yAt = (v: number) => padY + (1 - (v - lo) / span) * plotH;
    const pricePts = validPts.map((p: AnyRow, i: number) => `${xAt(p.slot ?? i).toFixed(1)},${yAt(Number(p.price)).toFixed(1)}`).join(' ');
    const lastX = xAt(validPts[validPts.length - 1].slot ?? validPts.length - 1);
    const areaPts = `0,${(padY + plotH).toFixed(1)} ${pricePts} ${lastX.toFixed(1)},${(padY + plotH).toFixed(1)}`;
    const vwapPts = validPts
      .filter((p: AnyRow) => toNum(p.vwap) !== null)
      .map((p: AnyRow, i: number) => `${xAt(p.slot ?? i).toFixed(1)},${yAt(Number(p.vwap)).toFixed(1)}`)
      .join(' ');
    const lastPx = Number(validPts[validPts.length - 1].price);
    const tsTone = lastPx > prev ? 'up' : lastPx < prev ? 'down' : 'flat';
    return (
      <div className="rwb-mkt-drawer-ts">
        <svg className={`rwb-mkt-spark tone-${tsTone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="当日分时走势">
          <line className="rwb-mkt-spark-ref" x1={0} y1={yAt(prev).toFixed(1)} x2={w} y2={yAt(prev).toFixed(1)} vectorEffect="non-scaling-stroke" />
          <polygon className="rwb-mkt-spark-area" points={areaPts} />
          <polyline className="rwb-mkt-spark-line" points={pricePts} fill="none" vectorEffect="non-scaling-stroke" />
          {vwapPts ? <polyline stroke="var(--warning, var(--accent))" strokeWidth="1.2" strokeDasharray="3 2" points={vwapPts} fill="none" vectorEffect="non-scaling-stroke" /> : null}
        </svg>
        <div className="rwb-mkt-macro-xaxis">
          <span>09:30</span>
          <span>11:30 / 13:00</span>
          <span>15:00</span>
        </div>
      </div>
    );
  };

  const renderKlineSvg = () => {
    if (bars.length < 2) return <div className="rwb-mkt-empty">暂无近期日线走势</div>;
    const vals = bars.map((b) => b.close);
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = Math.max(0.01, hi - lo);
    const w = 320;
    const h = 110;
    const padY = 8;
    const plotH = h - padY * 2;
    const xAt = (i: number) => (i / (bars.length - 1)) * w;
    const yAt = (v: number) => padY + (1 - (v - lo) / span) * plotH;
    const pts = bars.map((b, i) => `${xAt(i).toFixed(1)},${yAt(b.close).toFixed(1)}`).join(' ');
    const area = `0,${(padY + plotH).toFixed(1)} ${pts} ${w},${(padY + plotH).toFixed(1)}`;
    const kTone = bars[bars.length - 1].close >= bars[0].close ? 'up' : 'down';
    return (
      <>
        <svg className={`rwb-mkt-spark rwb-mkt-drawer-svg tone-${kTone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="近60日收盘走势">
          <polygon className="rwb-mkt-spark-area" points={area} />
          <polyline className="rwb-mkt-spark-line" points={pts} fill="none" vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="rwb-mkt-macro-xaxis">
          <span>{bars[0].date.slice(5)}</span>
          <span>低 {fmtPrice(lo)} / 高 {fmtPrice(hi)}</span>
          <span>{bars[bars.length - 1].date.slice(5)}</span>
        </div>
      </>
    );
  };

  return (
    <aside className="rwb-mkt-drawer" role="complementary" aria-label="标的快速预览">
      <header className="rwb-mkt-drawer-head">
        <div>
          <div className="rwb-mkt-drawer-title-row">
            <strong>{name}</strong>
            <span className="rwb-mkt-idx-code">{symbol}</span>
            <WatchlistStarBtn symbol={symbol} name={name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
          </div>
          <div className="rwb-mkt-drawer-px-row">
            <span className={`rwb-mkt-drawer-px tone-${tone}`}>{fmtPrice(price)}</span>
            <span className={`tone-${tone}`}>{fmtSignedNum(chg)}</span>
            <span className={`rwb-mkt-idx-pill tone-${tone}`}>{fmtSignedPct(pct)}</span>
          </div>
        </div>
        <div className="rwb-mkt-drawer-head-right">
          {previewList.length > 1 ? (
            <span className="rwb-mkt-drawer-step">
              <button type="button" className="rwb-mkt-step-btn" data-tooltip="上一个（↑）" aria-label="上一个标的" onClick={() => onStep(-1)}>
                <ShellIcon name="arrowUp" />
              </button>
              <span>{curIdx >= 0 ? `${curIdx + 1}/${previewList.length}` : ''}</span>
              <button type="button" className="rwb-mkt-step-btn" data-tooltip="下一个（↓）" aria-label="下一个标的" onClick={() => onStep(1)}>
                <ShellIcon name="arrowDown" />
              </button>
            </span>
          ) : null}
          <button type="button" className="rwb-mkt-close-btn" data-tooltip="关闭（Esc）" aria-label="关闭快速预览" onClick={onClose}>
            <ShellIcon name="close" />
          </button>
        </div>
      </header>
      <div className="rwb-mkt-drawer-body">
        <div className="rwb-mkt-drawer-sec-head">
          <div className="rwb-mkt-seg" role="tablist" aria-label="速览图表切换">
            <button type="button" className={`rwb-mkt-seg-btn${previewTab === 'timeshare' ? ' is-active' : ''}`} data-mkt-preview-tab="timeshare" onClick={() => onChangeTab('timeshare')}>
              当日分时
            </button>
            <button type="button" className={`rwb-mkt-seg-btn${previewTab === 'kline' ? ' is-active' : ''}`} data-mkt-preview-tab="kline" onClick={() => onChangeTab('kline')}>
              近60日
            </button>
          </div>
          {periodRet !== null ? <strong className={`tone-${toneOf(periodRet)}`}>区间 {fmtSignedPct(periodRet)}</strong> : null}
        </div>
        {previewTab === 'timeshare'
          ? previewTsLoading && !tsTimeline
            ? <HubSkeleton kind="chart" />
            : renderTimeshareSvg()
          : previewLoading && bars.length < 2
            ? <HubSkeleton kind="chart" />
            : renderKlineSvg()}
        {rangePos !== null ? (
          <div className="rwb-mkt-drawer-range" data-tooltip={`当日低 ${fmtPrice(loDay)} · 高 ${fmtPrice(hiDay)} · 当前位于 ${rangePos.toFixed(0)}%`}>
            <div className="rwb-mkt-drawer-range-lbls">
              <span>日低 {fmtPrice(loDay)}</span>
              <span>日内振幅位置 {rangePos.toFixed(0)}%</span>
              <span>日高 {fmtPrice(hiDay)}</span>
            </div>
            <div className="rwb-mkt-drawer-range-track">
              <i className={`is-${tone}`} style={{ width: `${rangePos.toFixed(1)}%` }} />
              <em className={`is-${tone}`} style={{ left: `${rangePos.toFixed(1)}%` }} />
            </div>
          </div>
        ) : null}
        <div className="rwb-mkt-drawer-kv">
          {kvRows.map(([k, v, t]) => (
            <div key={k}>
              <span>{k}</span>
              <strong className={t ? `tone-${t}` : undefined}>{v}</strong>
            </div>
          ))}
        </div>
      </div>
      <footer className="rwb-mkt-drawer-foot">
        <a className="rwb-mkt-drawer-cta is-primary" href={assetHref(symbol, 'stock')} data-tooltip="打开完整 K 线与分时终端（Enter）">
          F5 看盘 ↗
        </a>
        <a className="rwb-mkt-drawer-cta" href={assetHref(symbol, 'stock', 'f9')} data-tooltip="打开财务、主营与一致预期深度资料">
          F9 资料 ↗
        </a>
      </footer>
    </aside>
  );
});

/* ── Root Unified React Market Hub Workspace ── */

export function MarketWorkspace(rawProps: MarketWorkspaceProps) {
  const props: Partial<MarketHubProps> = rawProps.hub ? { ...rawProps, ...rawProps.hub } : rawProps;
  const {
    activeView = 'dashboard',
    legacyQuotesBanner = false,
    loading = false,
    macroLoading = false,
    livePollingActive = false,
    lastUpdatedAt = '',
    globalIndices = [],
    allQuotes = [],
    quotesTradeDate = '',
    quotesPreviousSession = false,
    crossAssetByCode = {},
    scaleSeriesByCode = {},
    industryFlows = [],
    flowsTradeDate = '',
    flowsPreviousSession = false,
    flowsFallbackPeriod = '',
    sectorFlowsByKey = {},
    limitUpRows = [],
    limitUpDate = '',
    sectorKind = 'industry',
    sectorPeriod = 'today',
    selectedBoardId = '',
    selectedBoardName = '',
    boardMembersById = {},
    boardMembersLoading = false,
    upcomingEvents = [],
    macroSixCycle = [],
    macroImpliedCycle = [],
    macroMultiAsset = [],
    macroTiming = [],
    macroUsdLiquidity = [],
    macroForeignSentiment = [],
    macroGoldDaily = [],
    macroGoldKline = [],
    previewSymbol = '',
    previewName = '',
    previewTab = 'kline',
    previewLoading = false,
    previewTsLoading = false,
    previewBarsBySymbol = {},
    previewTsBySymbol = {},
    previewList = [],
    watchedSet = null,
    calendarHtml = '',
    cockpitLoading = false,
    cockpitBusy = false,
    cockpitError = '',
    cockpitProfile = 'aggressive',
    cockpitOverview = null,
    cockpitFactors = null,
    cockpitIndustries = null,
    cockpitJournal = null,
    cockpitFactorCategory = '',
    cockpitFactorAudit = '',
    cockpitFactorQuery = '',
    cockpitFactorSort = 'oos_icir',
    cockpitIndustrySort = 'ret_20d',
    onRefresh = NOOP,
    onCockpitProfileChange = NOOP,
    onCockpitFilterFactors = NOOP,
    onCockpitSortIndustries = NOOP,
    onCockpitCreateJournal = NOOP,
    onCockpitUpdateJournal = NOOP,
    onCockpitDeleteJournal = NOOP,
    onOpenRecap = NOOP,
    onToggleWatchlist = NOOP,
    onOpenPreview = NOOP,
    onPreviewTab = NOOP,
    onStepPreview = NOOP,
    onClosePreview = NOOP,
    onSelectSectorKind = NOOP,
    onSelectSectorPeriod = NOOP,
    onSelectBoard = NOOP,
    onCloseBoard = NOOP,
    onCalendarClick,
    onCalendarChange,
  } = props;

  // Bind keyboard shortcuts (Esc / ArrowUp / ArrowDown / s / Enter) when preview drawer is open
  useEffect(() => {
    if (!previewSymbol) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      const el = ev.target as HTMLElement | null;
      const tag = String(el?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || el?.isContentEditable) return;
      if (ev.key === 'Escape') {
        ev.preventDefault();
        onClosePreview();
      } else if (ev.key === 'ArrowDown') {
        ev.preventDefault();
        onStepPreview(1);
      } else if (ev.key === 'ArrowUp') {
        ev.preventDefault();
        onStepPreview(-1);
      } else if ((ev.key === 's' || ev.key === 'S') && !ev.metaKey && !ev.ctrlKey) {
        ev.preventDefault();
        onToggleWatchlist(previewSymbol, previewName || previewSymbol);
      } else if (ev.key === 'Enter' && !ev.metaKey && !ev.ctrlKey) {
        ev.preventDefault();
        if (globalThis.location) globalThis.location.hash = assetHref(previewSymbol, 'stock');
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [previewSymbol, previewName, onClosePreview, onStepPreview, onToggleWatchlist]);

  const showTopHeader = activeView !== 'ranking' && activeView !== 'calendar' && activeView !== 'cockpit';

  return (
    <div
      className={`rwb-mkt-hub${previewSymbol ? ' has-drawer' : ''}`}
      data-market-hub={activeView}
      data-rwb-react-market="true"
    >
      {showTopHeader ? (
        <header className="rwb-mkt-topbar rwb-sticky-page-head">
          <div className="rwb-mkt-title-block">
            {activeView === 'dashboard' || activeView === 'sectors' ? (
              <CompactPulse allQuotes={allQuotes} limitUpRows={limitUpRows} />
            ) : activeView === 'macro' ? (
              <MacroPulse
                macroSixCycle={macroSixCycle}
                macroUsdLiquidity={macroUsdLiquidity}
                macroForeignSentiment={macroForeignSentiment}
              />
            ) : null}
          </div>
          <CompactStatus
            activeView={activeView}
            loading={loading}
            livePollingActive={livePollingActive}
            lastUpdatedAt={lastUpdatedAt}
            previousSessionDate={quotesPreviousSession ? quotesTradeDate : undefined}
            onRefresh={onRefresh}
            onOpenRecap={onOpenRecap}
          />
        </header>
      ) : null}

      {legacyQuotesBanner ? (
        <div className="rwb-mkt-banner">
          全市场沪深北个股行情表已整合至「资产 → 股票」终端（支持自定义指标与同屏矩阵）。
          <a href="#/assets?tab=stocks">立即前往 →</a>
        </div>
      ) : null}

      <div className="rwb-mkt-body" key={activeView}>
        {activeView === 'dashboard' ? (
          <>
            <GlobalIndicesSection globalIndices={globalIndices} loading={loading} onRefresh={onRefresh} />
            <CrossAssetTapeSection
              crossAssetByCode={crossAssetByCode}
              macroSixCycle={macroSixCycle}
              macroUsdLiquidity={macroUsdLiquidity}
              macroForeignSentiment={macroForeignSentiment}
            />
            <div className="rwb-mkt-grid-2">
              <BreadthCard
                allQuotes={allQuotes}
                limitUpRows={limitUpRows}
                quotesTradeDate={quotesTradeDate}
                quotesPreviousSession={quotesPreviousSession}
              />
              <SectorFlowsCard
                industryFlows={industryFlows}
                macroSixCycle={macroSixCycle}
                flowsTradeDate={flowsTradeDate}
                flowsPreviousSession={flowsPreviousSession}
                flowsFallbackPeriod={flowsFallbackPeriod}
                loading={loading}
                onRefresh={onRefresh}
              />
            </div>
            <ScaleBarometerCard scaleSeriesByCode={scaleSeriesByCode} loading={loading} onRefresh={onRefresh} />
            <div className="rwb-mkt-grid-2">
              <MoversCard
                allQuotes={allQuotes}
                limitUpRows={limitUpRows}
                limitUpDate={limitUpDate}
                quotesTradeDate={quotesTradeDate}
                quotesPreviousSession={quotesPreviousSession}
                watchedSet={watchedSet}
                previewSymbol={previewSymbol}
                loading={loading}
                onToggleWatchlist={onToggleWatchlist}
                onOpenPreview={onOpenPreview}
                onRefresh={onRefresh}
              />
              <MacroEventsCard upcomingEvents={upcomingEvents} loading={loading} onRefresh={onRefresh} />
            </div>
          </>
        ) : activeView === 'ranking' ? (
          <RankingView
            allQuotes={allQuotes}
            limitUpRows={limitUpRows}
            watchedSet={watchedSet}
            previewSymbol={previewSymbol}
            loading={loading}
            livePollingActive={livePollingActive}
            lastUpdatedAt={lastUpdatedAt}
            previousSessionDate={quotesPreviousSession ? quotesTradeDate : undefined}
            onToggleWatchlist={onToggleWatchlist}
            onOpenPreview={onOpenPreview}
            onRefresh={onRefresh}
            onOpenRecap={onOpenRecap}
          />
        ) : activeView === 'sectors' ? (
          <>
            <LimitUpSentimentCard
              limitUpRows={limitUpRows}
              limitUpDate={limitUpDate}
              watchedSet={watchedSet}
              previewSymbol={previewSymbol}
              loading={loading}
              onToggleWatchlist={onToggleWatchlist}
              onOpenPreview={onOpenPreview}
              onRefresh={onRefresh}
            />
            <SectorHeatmapCard
              sectorKind={sectorKind}
              sectorPeriod={sectorPeriod}
              sectorFlowsByKey={sectorFlowsByKey}
              industryFlows={industryFlows}
              selectedBoardId={selectedBoardId}
              selectedBoardName={selectedBoardName}
              boardMembersById={boardMembersById}
              boardMembersLoading={boardMembersLoading}
              allQuotes={allQuotes}
              watchedSet={watchedSet}
              previewSymbol={previewSymbol}
              loading={loading}
              onSelectSectorKind={onSelectSectorKind}
              onSelectSectorPeriod={onSelectSectorPeriod}
              onSelectBoard={onSelectBoard}
              onCloseBoard={onCloseBoard}
              onToggleWatchlist={onToggleWatchlist}
              onOpenPreview={onOpenPreview}
              onRefresh={onRefresh}
            />
          </>
        ) : activeView === 'macro' ? (
          <>
            <div className="rwb-mkt-grid-2">
              <SixCycleCard sixRows={macroSixCycle} macroLoading={macroLoading} onRefresh={onRefresh} />
              <ImpliedCycleCard impliedRows={macroImpliedCycle} macroLoading={macroLoading} onRefresh={onRefresh} />
            </div>
            <GoldTimingCard goldDaily={macroGoldDaily} goldKline={macroGoldKline} />
            <TimingSectionCard timingRows={macroTiming} macroLoading={macroLoading} onRefresh={onRefresh} />
            <MultiAssetWeightsCard multiRows={macroMultiAsset} macroLoading={macroLoading} onRefresh={onRefresh} />
            <div className="rwb-mkt-grid-2">
              <UsdLiquidityCard usdRows={macroUsdLiquidity} macroLoading={macroLoading} onRefresh={onRefresh} />
              <ForeignCdsCard foreignRows={macroForeignSentiment} macroLoading={macroLoading} onRefresh={onRefresh} />
            </div>
          </>
        ) : activeView === 'cockpit' ? (
          <PitCockpitWorkspace
            loading={cockpitLoading}
            busy={cockpitBusy}
            error={cockpitError}
            profile={cockpitProfile}
            overview={cockpitOverview}
            factors={cockpitFactors}
            industries={cockpitIndustries}
            journal={cockpitJournal}
            factorCategory={cockpitFactorCategory}
            factorAudit={cockpitFactorAudit}
            factorQuery={cockpitFactorQuery}
            factorSort={cockpitFactorSort}
            industrySort={cockpitIndustrySort}
            onRefresh={onRefresh}
            onProfileChange={onCockpitProfileChange}
            onFilterFactors={onCockpitFilterFactors}
            onSortIndustries={onCockpitSortIndustries}
            onCreateJournal={onCockpitCreateJournal}
            onUpdateJournal={onCockpitUpdateJournal}
            onDeleteJournal={onCockpitDeleteJournal}
          />
        ) : (
          <CalendarHostView
            calendarHtml={calendarHtml}
            onCalendarClick={onCalendarClick}
            onCalendarChange={onCalendarChange}
          />
        )}
      </div>

      <MarketPreviewDrawer
        symbol={previewSymbol}
        previewName={previewName}
        previewTab={previewTab}
        previewList={previewList}
        allQuotes={allQuotes}
        previewBarsBySymbol={previewBarsBySymbol}
        previewTsBySymbol={previewTsBySymbol}
        previewLoading={previewLoading}
        previewTsLoading={previewTsLoading}
        watchedSet={watchedSet}
        onChangeTab={onPreviewTab}
        onStep={onStepPreview}
        onClose={onClosePreview}
        onToggleWatchlist={onToggleWatchlist}
      />
    </div>
  );
}

export const MarketHubWorkspace = MarketWorkspace;
